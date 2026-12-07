import contextlib
import io
import json
import os
import tempfile
import unittest
from nlweb_schema_org_query_bridge import (
    NlWebQueryBridge,
    extract_jsonld_items,
    parse_iso8601_duration_minutes,
    parse_nl_query,
)
from nlweb_schema_org_query_bridge.cli import main


class TestNlWebSchemaOrgQueryBridge(unittest.TestCase):
    def test_parses_product_price_range_and_rating(self):
        intent = parse_nl_query("wireless keyboard between $50 and $120 with at least 4.5 stars in stock")
        self.assertEqual(intent.target_type, "Product")
        self.assertEqual(intent.min_price, 50.0)
        self.assertEqual(intent.max_price, 120.0)
        self.assertEqual(intent.min_rating, 4.5)
        self.assertTrue(intent.in_stock_only)
        self.assertIn("keyboard", intent.keywords)
        sa = intent.to_search_action()
        self.assertEqual(sa["@type"], "SearchAction")
        self.assertEqual(sa["object"]["@type"], "Product")

    def test_parses_recipe_duration_and_iso8601_helper(self):
        intent = parse_nl_query("pasta recipe under 30 minutes")
        self.assertEqual(intent.target_type, "Recipe")
        self.assertEqual(intent.max_duration_minutes, 30)
        self.assertEqual(parse_iso8601_duration_minutes("PT1H15M"), 75)
        self.assertEqual(parse_iso8601_duration_minutes("PT25M"), 25)

    def test_extracts_jsonld_graph_and_ranks_constraints(self):
        catalog = {
            "@context": "https://schema.org",
            "@graph": [
                {
                    "@type": "Product",
                    "name": "Expensive Keyboard",
                    "offers": {"price": 250.0, "availability": "https://schema.org/InStock"},
                    "aggregateRating": {"ratingValue": 4.9},
                },
                {
                    "@type": "Product",
                    "name": "Budget Mechanical Keyboard",
                    "offers": {"price": 69.0, "availability": "https://schema.org/InStock"},
                    "aggregateRating": {"ratingValue": 4.6},
                },
            ],
        }
        items = extract_jsonld_items(catalog)
        self.assertEqual(len(items), 2)
        resp = NlWebQueryBridge().query("keyboard under $100 with 4.5 stars in stock", catalog)
        self.assertEqual(resp.results[0].item["name"], "Budget Mechanical Keyboard")
        self.assertGreater(resp.results[0].score, resp.results[1].score)
        jsonld = resp.to_jsonld()
        self.assertEqual(jsonld["@type"], "ItemList")
        self.assertEqual(jsonld["numberOfItems"], 2)

    def test_strict_constraints_excludes_non_matching_items(self):
        items = [
            {"@type": "Event", "name": "AI Summit", "location": {"address": {"addressLocality": "Seattle"}}, "offers": {"price": 0}},
            {"@type": "Event", "name": "Paid Expo", "location": {"address": {"addressLocality": "Boston"}}, "offers": {"price": 199}},
        ]
        resp = NlWebQueryBridge(strict_constraints=True).query("free event in Seattle", items)
        self.assertEqual(len(resp.results), 1)
        self.assertEqual(resp.results[0].item["name"], "AI Summit")

    def test_recipe_duration_filtering(self):
        items = [
            {"@type": "Recipe", "name": "Fast Pasta", "totalTime": "PT20M"},
            {"@type": "Recipe", "name": "Slow Ragu", "totalTime": "PT2H"},
        ]
        resp = NlWebQueryBridge(strict_constraints=True).query("pasta recipe under 30 minutes", items)
        self.assertEqual(len(resp.results), 1)
        self.assertEqual(resp.results[0].item["name"], "Fast Pasta")

    def test_cli_demo_and_file_query(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = main([])
        self.assertEqual(rc, 0)
        data = json.loads(buf.getvalue())
        self.assertEqual(data["topResults"][0]["name"], "Compact Mechanical Keyboard")

        with tempfile.TemporaryDirectory() as tmp:
            ip = os.path.join(tmp, "items.json")
            with open(ip, "w", encoding="utf-8") as fh:
                json.dump([{"@type": "Recipe", "name": "Quick Salad", "totalTime": "PT10M"}], fh)
            buf2 = io.StringIO()
            with contextlib.redirect_stdout(buf2):
                rc2 = main(["--items", ip, "--query", "salad recipe under 15 minutes", "--strict-constraints"])
            self.assertEqual(rc2, 0)
            self.assertEqual(json.loads(buf2.getvalue())["topResults"][0]["name"], "Quick Salad")
