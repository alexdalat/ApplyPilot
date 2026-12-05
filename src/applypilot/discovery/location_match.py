"""Letter-bounded matching of job locations against the owner's accept patterns."""

from __future__ import annotations

import re
from functools import lru_cache

US_STATES: dict[str, tuple[str, ...]] = {
    "al": ("alabama",), "ak": ("alaska",), "az": ("arizona",), "ar": ("arkansas",),
    "ca": ("california", "san francisco", "sf", "bay area", "silicon valley", "mountain view",
           "palo alto", "san jose", "los angeles", "san diego"), "co": ("colorado", "denver"), "ct": ("connecticut",), "de": ("delaware",),
    "fl": ("florida",), "ga": ("georgia", "atlanta"), "hi": ("hawaii",), "id": ("idaho",),
    "il": ("illinois", "chicago"), "in": ("indiana",), "ia": ("iowa",), "ks": ("kansas",),
    "ky": ("kentucky",), "la": ("louisiana",), "me": ("maine",), "md": ("maryland",),
    "ma": ("massachusetts", "boston"), "mi": ("michigan",), "mn": ("minnesota",),
    "ms": ("mississippi",), "mo": ("missouri",), "mt": ("montana",), "ne": ("nebraska",),
    "nv": ("nevada",), "nh": ("new hampshire",), "nj": ("new jersey",),
    "nm": ("new mexico",), "ny": ("new york", "nyc"), "nc": ("north carolina",),
    "nd": ("north dakota",), "oh": ("ohio",), "ok": ("oklahoma",), "or": ("oregon",),
    "pa": ("pennsylvania",), "ri": ("rhode island",), "sc": ("south carolina",),
    "sd": ("south dakota",), "tn": ("tennessee",), "tx": ("texas", "austin", "dallas", "houston"), "ut": ("utah",),
    "vt": ("vermont",), "va": ("virginia",), "wa": ("washington", "seattle"),
    "wv": ("west virginia",), "wi": ("wisconsin",), "wy": ("wyoming",),
    "dc": ("district of columbia",), "pr": ("puerto rico",),
}

CA_PROVINCES: dict[str, tuple[str, ...]] = {
    "on": ("ontario", "toronto"), "bc": ("british columbia", "vancouver"), "qc": ("quebec", "montreal"),
    "ab": ("alberta",), "mb": ("manitoba",), "sk": ("saskatchewan",),
    "ns": ("nova scotia",), "nb": ("new brunswick",),
    "nl": ("newfoundland and labrador",), "pe": ("prince edward island",),
    "yt": ("yukon",), "nt": ("northwest territories",), "nu": ("nunavut",),
}

# ISO 3166-2 subdivision prefixes, as in Workday's "US-CA-Santa Clara".
_SUBDIVISION_PREFIX = {**dict.fromkeys(US_STATES, "us"), **dict.fromkeys(CA_PROVINCES, "ca")}
_REGION_NAMES = {**US_STATES, **CA_PROVINCES}

COUNTRY_ALIASES: dict[str, tuple[str, ...]] = {
    "united states": ("north america",),
    "canada": ("north america",),
    "united kingdom": ("uk", "london", "manchester", "edinburgh"),
    "england": ("london", "manchester", "lancashire", "wiltshire"),
    "scotland": ("edinburgh", "glasgow"),
    "ireland": ("dublin",),
    "germany": ("berlin", "munich", "hamburg"),
    "netherlands": ("amsterdam",),
    "switzerland": ("zurich", "geneva", "lausanne"),
    "france": ("paris",),
    "spain": ("madrid", "barcelona"),
    "portugal": ("lisbon",),
    "sweden": ("stockholm",),
    "czech": ("czechia", "prague"),
    "europe": ("eu", "european"),
}

_REGION_SUFFIX = re.compile(r"^[^a-z]*(?P<code>[a-z]{2})$")


def _bounded(text: str) -> str:
    """Regex for `text` whose ends may not run into another letter; a space also matches a hyphen."""
    before = r"(?<![a-z])" if text[:1].isalpha() else ""
    after = r"(?![a-z])" if text[-1:].isalpha() else ""
    return before + r"[\s-]+".join(re.escape(word) for word in text.split(" ")) + after


def _alternatives(pattern: str) -> list[str]:
    suffix = _REGION_SUFFIX.match(pattern)
    if suffix and suffix["code"] in _REGION_NAMES:
        code = suffix["code"]
        return [pattern, *_REGION_NAMES[code], f"{_SUBDIVISION_PREFIX[code]}-{code}"]
    return [pattern, *COUNTRY_ALIASES.get(pattern, ())]


@lru_cache(maxsize=None)
def _compile(pattern: str) -> re.Pattern[str]:
    return re.compile("|".join(_bounded(alt) for alt in _alternatives(pattern.lower())))


def matching_pattern(text: str, patterns: list[str]) -> str | None:
    """First pattern that matches `text` on letter boundaries, or None.

    A two-letter state or province suffix such as ", wa" also matches the full
    name ("Washington"), its main tech-hub cities ("Seattle") and the ISO
    subdivision form ("US-WA"); a country pattern also matches the aliases in
    COUNTRY_ALIASES. A config that lists only the codes thus keeps the postings
    that spell the region out or name only a city.
    """
    lowered = text.lower()
    for pattern in patterns:
        if _compile(pattern).search(lowered):
            return pattern
    return None


def matches_any(text: str, patterns: list[str]) -> bool:
    return matching_pattern(text, patterns) is not None
