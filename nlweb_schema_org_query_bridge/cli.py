"""CLI for NLWeb Schema.org Query Bridge."""
import argparse
import json
from typing import List, Optional
from .core import NlWebQueryBridge

_DEMO_CATALOG = {
    "@context": "https://schema.org",
    "@graph": [
        {
            "@type": "Product",
            "name": "Compact Mechanical Keyboard",
            "description": "Tactile hot-swappable wireless keyboard.",
            "offers": {"@type": "Offer", "price": 85.0, "priceCurrency": "USD", "availability": "https://schema.org/InStock"},
            "aggregateRating": {"@type": "AggregateRating", "ratingValue": 4.7},
        },
        {
            "@type": "Product",
            "name": "Aluminum Custom Keyboard",
            "description": "Heavy CNC mechanical keyboard.",
            "offers": {"@type": "Offer", "price": 220.0, "priceCurrency": "USD", "availability": "https://schema.org/InStock"},
            "aggregateRating": {"@type": "AggregateRating", "ratingValue": 4.9},
        },
        {
            "@type": "Recipe",
            "name": "20-Minute Garlic Pasta",
            "description": "Quick weeknight pasta recipe.",
            "totalTime": "PT20M",
            "aggregateRating": {"@type": "AggregateRating", "ratingValue": 4.6},
        },
    ],
}


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Parse NL queries into Schema.org SearchAction and rank JSON-LD items")
    parser.add_argument("--query", default="wireless keyboard under $100 with at least 4.5 stars in stock", help="Natural-language query")
    parser.add_argument("--items", help="Path to Schema.org JSON-LD file")
    parser.add_argument("--top-k", type=int, default=5, help="Maximum ranked results")
    parser.add_argument("--strict-constraints", action="store_true", help="Exclude items failing any constraint")
    args = parser.parse_args(argv)

    if args.items:
        with open(args.items, "r", encoding="utf-8") as fh:
            catalog = json.load(fh)
    else:
        catalog = _DEMO_CATALOG

    bridge = NlWebQueryBridge(strict_constraints=args.strict_constraints)
    resp = bridge.query(args.query, catalog, top_k=args.top_k)
    print(json.dumps({
        "searchAction": resp.search_action,
        "totalCandidates": resp.total_candidates,
        "topResults": [
            {
                "name": r.item.get("name"),
                "type": r.item.get("@type"),
                "score": round(r.score, 2),
                "matched": r.matched_constraints,
                "failed": r.failed_constraints,
            }
            for r in resp.results
        ],
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
