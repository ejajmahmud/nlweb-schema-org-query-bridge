"""Core NLWeb natural-language to Schema.org SearchAction bridge and ranker."""
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple


_TYPE_KEYWORDS: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    ("Recipe", ("recipe", "recipes", "cook", "bake", "pasta", "soup", "salad", "dessert", "meal")),
    ("Event", ("event", "events", "concert", "conference", "meetup", "workshop", "festival")),
    ("Restaurant", ("restaurant", "restaurants", "bistro", "cafe", "diner", "pizzeria")),
    ("Book", ("book", "books", "novel", "paperback", "hardcover", "ebook")),
    ("SoftwareApplication", ("app", "software", "cli", "plugin", "tool", "sdk")),
    ("Product", ("product", "laptop", "keyboard", "headphones", "camera", "chair", "monitor", "shoes", "buy")),
    ("Article", ("article", "blog", "tutorial", "guide", "post", "paper")),
)

_STOP_WORDS: Set[str] = {
    "a", "an", "the", "for", "with", "and", "or", "in", "on", "at", "to", "of",
    "under", "below", "over", "above", "between", "less", "than", "at", "least",
    "find", "search", "show", "me", "best", "good", "stars", "star", "rating",
    "rated", "minutes", "minute", "mins", "min", "dollars", "usd", "near", "price", "free",
}
_GENERIC_TYPE_NOUNS: Set[str] = {
    "event", "events", "recipe", "recipes", "product", "products",
    "book", "books", "restaurant", "restaurants", "article", "articles",
}

_BETWEEN_PRICE_RE = re.compile(r"\bbetween\s+\$?(\d+(?:\.\d+)?)\s+and\s+\$?(\d+(?:\.\d+)?)\b", re.IGNORECASE)
_MAX_PRICE_RE = re.compile(r"\b(?:under|below|less\s+than|max|up\s+to)\s+\$?(\d+(?:\.\d+)?)(?!\s*(?:min|minute|minutes|mins))\b", re.IGNORECASE)
_MIN_PRICE_RE = re.compile(r"\b(?:over|above|more\s+than|at\s+least)\s+\$(\d+(?:\.\d+)?)\b", re.IGNORECASE)
_DOLLAR_RE = re.compile(r"\$(\d+(?:\.\d+)?)")
_MIN_RATING_RE = re.compile(r"(?:(?:at\s+least|>=|above|over|min)\s*(\d(?:\.\d+)?)\s*stars?|rating\s*(?:>=|at\s+least|above|over)\s*(\d(?:\.\d+)?)|(\d(?:\.\d+)?)\+?\s*stars?)", re.IGNORECASE)
_MAX_DURATION_RE = re.compile(r"\b(?:under|below|within|less\s+than|max)\s+(\d+)\s*(?:minutes?|mins?)\b", re.IGNORECASE)
_LOCATION_RE = re.compile(r"\b(?:in|near)\s+([A-Z][a-zA-Z]+(?:\s+[A-Z][a-zA-Z]+)?)\b")
_ISO_DUR_RE = re.compile(r"^P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?$", re.IGNORECASE)


@dataclass
class SearchActionIntent:
    raw_query: str
    target_type: Optional[str] = None
    keywords: List[str] = field(default_factory=list)
    min_price: Optional[float] = None
    max_price: Optional[float] = None
    min_rating: Optional[float] = None
    max_duration_minutes: Optional[int] = None
    location: Optional[str] = None
    in_stock_only: bool = False
    free_only: bool = False

    def to_search_action(self) -> Dict[str, Any]:
        filters: Dict[str, Any] = {}
        if self.min_price is not None:
            filters["minPrice"] = self.min_price
        if self.max_price is not None:
            filters["maxPrice"] = self.max_price
        if self.min_rating is not None:
            filters["minRating"] = self.min_rating
        if self.max_duration_minutes is not None:
            filters["maxDurationMinutes"] = self.max_duration_minutes
        if self.location:
            filters["location"] = self.location
        if self.in_stock_only:
            filters["availability"] = "https://schema.org/InStock"
        if self.free_only:
            filters["isAccessibleForFree"] = True

        return {
            "@context": "https://schema.org",
            "@type": "SearchAction",
            "query": " ".join(self.keywords) or self.raw_query,
            "object": {"@type": self.target_type or "Thing"},
            "additionalProperty": [
                {"@type": "PropertyValue", "name": k, "value": v} for k, v in filters.items()
            ],
        }


@dataclass
class RankedItem:
    item: Dict[str, Any]
    score: float
    matched_constraints: List[str] = field(default_factory=list)
    failed_constraints: List[str] = field(default_factory=list)


@dataclass
class NlWebQueryResponse:
    intent: SearchActionIntent
    search_action: Dict[str, Any]
    total_candidates: int
    results: List[RankedItem] = field(default_factory=list)

    def to_jsonld(self) -> Dict[str, Any]:
        return {
            "@context": "https://schema.org",
            "@type": "ItemList",
            "potentialAction": self.search_action,
            "numberOfItems": len(self.results),
            "itemListElement": [
                {
                    "@type": "ListItem",
                    "position": idx,
                    "additionalType": "NLWebRankedResult",
                    "score": round(r.score, 4),
                    "item": r.item,
                }
                for idx, r in enumerate(self.results, start=1)
            ],
        }


def parse_iso8601_duration_minutes(duration: Any) -> Optional[int]:
    """Parse an ISO-8601 duration such as PT30M or PT1H15M into total minutes."""
    if isinstance(duration, (int, float)) and not isinstance(duration, bool):
        return int(duration)
    if not isinstance(duration, str):
        return None
    m = _ISO_DUR_RE.match(duration.strip())
    if not m:
        return None
    days = int(m.group(1) or 0)
    hours = int(m.group(2) or 0)
    mins = int(m.group(3) or 0)
    secs = int(m.group(4) or 0)
    return days * 1440 + hours * 60 + mins + (1 if secs >= 30 else 0)


def extract_jsonld_items(payload: Any) -> List[Dict[str, Any]]:
    """Flatten single JSON-LD objects, lists, or @graph containers into item dicts."""
    items: List[Dict[str, Any]] = []
    if isinstance(payload, list):
        for entry in payload:
            items.extend(extract_jsonld_items(entry))
    elif isinstance(payload, dict):
        if isinstance(payload.get("@graph"), list):
            for node in payload["@graph"]:
                if isinstance(node, dict):
                    items.append(node)
        elif "@type" in payload or "name" in payload:
            items.append(payload)
    return items


def parse_nl_query(query: str) -> SearchActionIntent:
    """Parse a natural-language query into a structured Schema.org SearchActionIntent."""
    raw = (query or "").strip()
    lower = raw.lower()
    tokens = re.findall(r"[a-zA-Z0-9\-]+", lower)

    target_type: Optional[str] = None
    for schema_type, cues in _TYPE_KEYWORDS:
        if any(c in tokens for c in cues):
            target_type = schema_type
            break

    min_price: Optional[float] = None
    max_price: Optional[float] = None
    scrubbed = raw

    m_between = _BETWEEN_PRICE_RE.search(scrubbed)
    if m_between:
        p1, p2 = float(m_between.group(1)), float(m_between.group(2))
        min_price, max_price = min(p1, p2), max(p1, p2)
        scrubbed = scrubbed[: m_between.start()] + " " + scrubbed[m_between.end() :]
    else:
        m_max = _MAX_PRICE_RE.search(scrubbed)
        if m_max:
            max_price = float(m_max.group(1))
            scrubbed = scrubbed[: m_max.start()] + " " + scrubbed[m_max.end() :]
        m_min = _MIN_PRICE_RE.search(scrubbed)
        if m_min:
            min_price = float(m_min.group(1))
            scrubbed = scrubbed[: m_min.start()] + " " + scrubbed[m_min.end() :]

    min_rating: Optional[float] = None
    m_rat = _MIN_RATING_RE.search(scrubbed)
    if m_rat:
        val_str = next((g for g in m_rat.groups() if g is not None), None)
        if val_str is not None:
            min_rating = float(val_str)
        scrubbed = scrubbed[: m_rat.start()] + " " + scrubbed[m_rat.end() :]

    max_duration: Optional[int] = None
    m_dur = _MAX_DURATION_RE.search(scrubbed)
    if m_dur:
        max_duration = int(m_dur.group(1))
        scrubbed = scrubbed[: m_dur.start()] + " " + scrubbed[m_dur.end() :]

    location: Optional[str] = None
    m_loc = _LOCATION_RE.search(scrubbed)
    if m_loc:
        location = m_loc.group(1).strip()
        scrubbed = scrubbed[: m_loc.start()] + " " + scrubbed[m_loc.end() :]

    in_stock = bool(re.search(r"\bin\s+stock\b|\bavailable\b", lower))
    free_only = "free" in tokens

    rem_tokens = [
        t for t in re.findall(r"[a-zA-Z0-9]+", scrubbed.lower())
        if t not in _STOP_WORDS and not t.isdigit() and not (target_type and t in _GENERIC_TYPE_NOUNS)
    ]
    keywords = list(dict.fromkeys(rem_tokens))

    return SearchActionIntent(
        raw_query=raw,
        target_type=target_type,
        keywords=keywords,
        min_price=min_price,
        max_price=max_price,
        min_rating=min_rating,
        max_duration_minutes=max_duration,
        location=location,
        in_stock_only=in_stock,
        free_only=free_only,
    )


class NlWebQueryBridge:
    """Executes NLWeb natural-language queries against Schema.org JSON-LD catalogs."""

    def __init__(self, strict_constraints: bool = False) -> None:
        self.strict_constraints = strict_constraints

    def _extract_price(self, item: Dict[str, Any]) -> Optional[float]:
        offers = item.get("offers")
        if isinstance(offers, list) and offers:
            offers = offers[0]
        if isinstance(offers, dict) and offers.get("price") is not None:
            try:
                return float(offers["price"])
            except (TypeError, ValueError):
                return None
        if item.get("price") is not None:
            try:
                return float(item["price"])
            except (TypeError, ValueError):
                return None
        return None

    def _extract_rating(self, item: Dict[str, Any]) -> Optional[float]:
        agg = item.get("aggregateRating")
        if isinstance(agg, dict) and agg.get("ratingValue") is not None:
            try:
                return float(agg["ratingValue"])
            except (TypeError, ValueError):
                return None
        return None

    def _extract_availability(self, item: Dict[str, Any]) -> str:
        offers = item.get("offers")
        if isinstance(offers, list) and offers:
            offers = offers[0]
        if isinstance(offers, dict):
            return str(offers.get("availability", ""))
        return str(item.get("availability", ""))

    def _extract_duration_minutes(self, item: Dict[str, Any]) -> Optional[int]:
        for key in ("totalTime", "cookTime", "prepTime", "duration"):
            if key in item:
                mins = parse_iso8601_duration_minutes(item[key])
                if mins is not None:
                    return mins
        return None

    def _extract_location_text(self, item: Dict[str, Any]) -> str:
        loc = item.get("location") or item.get("address") or {}
        if isinstance(loc, str):
            return loc.lower()
        if isinstance(loc, dict):
            parts = [str(loc.get("name", ""))]
            addr = loc.get("address") if isinstance(loc.get("address"), dict) else loc
            for field_name in ("addressLocality", "addressRegion", "streetAddress", "addressCountry"):
                if addr.get(field_name):
                    parts.append(str(addr[field_name]))
            return " ".join(parts).lower()
        return ""

    def _score_item(self, intent: SearchActionIntent, item: Dict[str, Any]) -> Optional[RankedItem]:
        matched: List[str] = []
        failed: List[str] = []
        score = 0.0

        item_type = item.get("@type")
        item_types = set(item_type) if isinstance(item_type, list) else ({str(item_type)} if item_type else set())
        if intent.target_type:
            if intent.target_type in item_types:
                score += 25.0
                matched.append(f"@type={intent.target_type}")
            elif item_types:
                failed.append(f"@type={','.join(sorted(item_types))}!= {intent.target_type}")
                score -= 20.0

        text_blob = " ".join([
            str(item.get("name", "")),
            str(item.get("description", "")),
            str(item.get("category", "")),
            " ".join(item.get("keywords", [])) if isinstance(item.get("keywords"), list) else str(item.get("keywords", "")),
        ]).lower()
        blob_tokens = set(re.findall(r"[a-zA-Z0-9]+", text_blob))

        if intent.keywords:
            hits = sum(1 for kw in intent.keywords if kw in blob_tokens or kw in text_blob)
            overlap = hits / len(intent.keywords)
            score += overlap * 40.0
            if hits > 0:
                matched.append(f"keywords({hits}/{len(intent.keywords)})")
            else:
                failed.append("keywords(0)")

        price = self._extract_price(item)
        if intent.max_price is not None or intent.min_price is not None:
            if price is None:
                failed.append("missing_price")
                score -= 10.0
            else:
                ok_min = intent.min_price is None or price >= intent.min_price
                ok_max = intent.max_price is None or price <= intent.max_price
                if ok_min and ok_max:
                    score += 20.0
                    matched.append(f"price={price}")
                else:
                    failed.append(f"price={price}")
                    score -= 35.0

        if intent.min_rating is not None:
            rating = self._extract_rating(item)
            if rating is not None and rating >= intent.min_rating:
                score += 15.0 + rating
                matched.append(f"rating={rating}")
            else:
                failed.append(f"rating={rating}")
                score -= 30.0

        if intent.max_duration_minutes is not None:
            dur = self._extract_duration_minutes(item)
            if dur is not None and dur <= intent.max_duration_minutes:
                score += 15.0
                matched.append(f"duration={dur}m")
            else:
                failed.append(f"duration={dur}")
                score -= 30.0

        if intent.in_stock_only:
            avail = self._extract_availability(item).lower()
            if "instock" in avail:
                score += 10.0
                matched.append("InStock")
            else:
                failed.append("not_in_stock")
                score -= 25.0

        if intent.free_only:
            is_free = item.get("isAccessibleForFree") is True or price == 0.0
            if is_free:
                score += 15.0
                matched.append("free")
            else:
                failed.append("not_free")
                score -= 30.0

        if intent.location:
            loc_text = self._extract_location_text(item)
            if intent.location.lower() in loc_text:
                score += 15.0
                matched.append(f"location={intent.location}")
            else:
                failed.append(f"location!={intent.location}")
                score -= 25.0

        if self.strict_constraints and failed:
            return None
        return RankedItem(item=item, score=score, matched_constraints=matched, failed_constraints=failed)

    def query(
        self,
        nl_query: str,
        candidates: Any,
        top_k: int = 10,
    ) -> NlWebQueryResponse:
        intent = parse_nl_query(nl_query)
        items = extract_jsonld_items(candidates)
        ranked: List[RankedItem] = []
        for item in items:
            res = self._score_item(intent, item)
            if res is not None:
                ranked.append(res)
        ranked.sort(key=lambda r: r.score, reverse=True)
        return NlWebQueryResponse(
            intent=intent,
            search_action=intent.to_search_action(),
            total_candidates=len(items),
            results=ranked[:top_k],
        )
