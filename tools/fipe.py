"""FIPE reference prices (Brazil) from the free FIPE API v2 (parallelum, MIT).

The output is the API's JSON with its source URL and retrieval time: copy numbers from it,
never retype them. FIPE is the monthly average of prices paid for the factory version; it
ignores condition, mileage and options (see shared/evidence.md).

Usage:
  python3 tools/fipe.py brands [--type cars|motorcycles|trucks]
  python3 tools/fipe.py search BRAND WORDS...           # models of BRAND whose name has all WORDS
  python3 tools/fipe.py years BRAND_ID MODEL_ID
  python3 tools/fipe.py price BRAND_ID MODEL_ID YEAR_ID [--reference CODE]
  python3 tools/fipe.py code FIPE_CODE [YEAR_ID]        # years of a FIPE code, or its price
  python3 tools/fipe.py history FIPE_CODE YEAR_ID       # monthly price history
  python3 tools/fipe.py references                      # available reference months

Env: FIPE_API_BASE (default https://fipe.parallelum.com.br/api/v2), FIPE_API_TOKEN
(optional free token: 1,000 requests a day instead of 500).
"""
from __future__ import annotations

import os
import sys
import unicodedata
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _http import emit, get_json, stamp  # noqa: E402

DEFAULT_BASE = "https://fipe.parallelum.com.br/api/v2"
TYPES = ("cars", "motorcycles", "trucks")


def base() -> str:
    return os.environ.get("FIPE_API_BASE", DEFAULT_BASE).rstrip("/")


def headers() -> dict:
    token = os.environ.get("FIPE_API_TOKEN")
    return {"X-Subscription-Token": token} if token else {}


def fold(text: str) -> str:
    """Lowercase without accents, for matching names typed in Portuguese."""
    return "".join(c for c in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(c))


def path_for(args: list[str], vtype: str) -> str:
    q = lambda s: urllib.parse.quote(s, safe="")  # noqa: E731
    cmd, rest = args[0], args[1:]
    if cmd == "brands" and not rest:
        return f"/{vtype}/brands"
    if cmd == "years" and len(rest) == 2:
        return f"/{vtype}/brands/{q(rest[0])}/models/{q(rest[1])}/years"
    if cmd == "price" and len(rest) == 3:
        return f"/{vtype}/brands/{q(rest[0])}/models/{q(rest[1])}/years/{q(rest[2])}"
    if cmd == "code" and len(rest) == 1:
        return f"/{vtype}/{q(rest[0])}/years"
    if cmd == "code" and len(rest) == 2:
        return f"/{vtype}/{q(rest[0])}/years/{q(rest[1])}"
    if cmd == "history" and len(rest) == 2:
        return f"/{vtype}/{q(rest[0])}/years/{q(rest[1])}/history"
    if cmd == "references" and not rest:
        return "/references"
    raise ValueError(f"bad arguments for {cmd!r}")


def search(brand: str, words: list[str], vtype: str, fetch=get_json) -> dict:
    """Find the brand by name, then its models whose name contains every word."""
    url = f"{base()}/{vtype}/brands"
    brands = fetch(url, headers())
    matches = [b for b in brands if fold(brand) in fold(b["name"])]
    if len(matches) != 1:
        return stamp(url, {"error": f"brand {brand!r} matched {len(matches)} brands",
                           "candidates": [b["name"] for b in matches][:20]})
    b = matches[0]
    url = f"{base()}/{vtype}/brands/{b['code']}/models"
    models = fetch(url, headers())
    found = [m for m in models if all(fold(w) in fold(m["name"]) for w in words)]
    return stamp(url, {"brand": b, "models": found[:40], "more": max(0, len(found) - 40)})


def run(argv: list[str], fetch=get_json) -> dict:
    vtype = "cars"
    if "--type" in argv:
        i = argv.index("--type")
        vtype = argv[i + 1] if i + 1 < len(argv) else ""
        argv = argv[:i] + argv[i + 2:]
        if vtype not in TYPES:
            raise ValueError(f"--type must be one of {TYPES}")
    reference = None
    if "--reference" in argv:
        i = argv.index("--reference")
        reference = argv[i + 1] if i + 1 < len(argv) else ""
        argv = argv[:i] + argv[i + 2:]
        if not reference.isdigit():
            raise ValueError("--reference must be a reference code from `references`")
    if not argv:
        raise ValueError("missing command")
    if argv[0] == "search":
        if len(argv) < 3:
            raise ValueError("search needs BRAND and at least one model word")
        return search(argv[1], argv[2:], vtype, fetch)
    url = base() + path_for(argv, vtype)
    if reference:
        url += f"?reference={reference}"
    return stamp(url, fetch(url, headers()))


def main(argv: list[str]) -> int:
    try:
        emit(run(argv))
    except ValueError as e:
        print(f"{e}\n{__doc__}", file=sys.stderr)
        return 2
    except Exception as e:  # noqa: BLE001 - report network errors as data, never as a price
        emit({"error": f"{type(e).__name__}: {e}"})
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
