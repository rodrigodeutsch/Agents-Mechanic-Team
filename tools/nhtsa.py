"""US NHTSA data: recalls, owner complaints and VIN decoding. Free, no key.

US market only: a Brazilian version of the same model can differ, so a result here is a
lead to confirm in Brazil (Senatran portal, the maker's recall page), never proof.

Usage:
  python3 tools/nhtsa.py recalls MAKE MODEL YEAR
  python3 tools/nhtsa.py complaints MAKE MODEL YEAR     # counts by component, latest 10
  python3 tools/nhtsa.py vin VIN                        # decode a 17-character VIN (vPIC)
"""
from __future__ import annotations

import re
import sys
import urllib.parse
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _http import emit, get_json, stamp  # noqa: E402

API = "https://api.nhtsa.gov"
VPIC = "https://vpic.nhtsa.dot.gov/api"
VIN = re.compile(r"^[A-HJ-NPR-Z0-9]{17}$")  # no I, O or Q
NOTE = "US market data (NHTSA). Confirm for the Brazilian version before relying on it."
VIN_FIELDS = ("Make", "Model", "ModelYear", "Trim", "Series", "BodyClass", "DisplacementL",
              "EngineCylinders", "EngineModel", "FuelTypePrimary", "TransmissionStyle",
              "DriveType", "PlantCountry", "Manufacturer", "ErrorCode", "ErrorText")


def vehicle_query(make: str, model: str, year: str) -> str:
    if not re.fullmatch(r"(19|20)\d\d", year):
        raise ValueError("YEAR must be a four-digit model year")
    return urllib.parse.urlencode({"make": make.lower(), "model": model.lower(), "modelYear": year})


def recalls(make, model, year, fetch=get_json) -> dict:
    url = f"{API}/recalls/recallsByVehicle?{vehicle_query(make, model, year)}"
    data = fetch(url)
    keep = ("NHTSACampaignNumber", "ReportReceivedDate", "Component", "Summary", "Consequence", "Remedy")
    items = [{k: r.get(k) for k in keep} for r in data.get("results", [])]
    return {**stamp(url, {"count": len(items), "recalls": items}), "note": NOTE}


def complaints(make, model, year, fetch=get_json) -> dict:
    url = f"{API}/complaints/complaintsByVehicle?{vehicle_query(make, model, year)}"
    results = fetch(url).get("results", [])
    by_component = Counter(c for r in results for c in (r.get("components") or "UNKNOWN").split(","))
    latest = sorted(results, key=lambda r: r.get("dateComplaintFiled") or "", reverse=True)[:10]
    keep = ("odiNumber", "dateComplaintFiled", "components", "summary", "crash", "fire")
    return {**stamp(url, {"count": len(results), "by_component": dict(by_component.most_common(15)),
                          "latest": [{k: r.get(k) for k in keep} for r in latest]}), "note": NOTE}


def vin(value: str, fetch=get_json) -> dict:
    value = value.strip().upper()
    if not VIN.match(value):
        raise ValueError("VIN must be 17 characters, letters and digits, without I, O or Q")
    url = f"{VPIC}/vehicles/DecodeVinValues/{value}?format=json"
    row = (fetch(url).get("Results") or [{}])[0]
    data = {k: row.get(k) for k in VIN_FIELDS if row.get(k) not in (None, "", "Not Applicable")}
    return {**stamp(url, data), "note": "vPIC decodes US-market VINs best; the CRLV wins for a Brazilian car."}


def run(argv: list[str], fetch=get_json) -> dict:
    if argv[:1] == ["recalls"] and len(argv) == 4:
        return recalls(*argv[1:], fetch=fetch)
    if argv[:1] == ["complaints"] and len(argv) == 4:
        return complaints(*argv[1:], fetch=fetch)
    if argv[:1] == ["vin"] and len(argv) == 2:
        return vin(argv[1], fetch=fetch)
    raise ValueError("bad arguments")


def main(argv: list[str]) -> int:
    try:
        emit(run(argv))
    except ValueError as e:
        print(f"{e}\n{__doc__}", file=sys.stderr)
        return 2
    except Exception as e:  # noqa: BLE001
        emit({"error": f"{type(e).__name__}: {e}"})
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
