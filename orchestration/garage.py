"""The human's own cars, from config/garage.yaml (git-ignored; template in
config/garage.example.yaml).

Each car is validated and written to garage/<slug>/vehicle.md, the file every agent reads
first (INTAKE gate in workflows/automotive.md). The YAML is the source of truth: a sync
overwrites vehicle.md for the cars it lists. Blank required fields are not an error: they
are reported, and the orchestrator asks the human for them.

CLI:
  python orchestration/garage.py            validate, sync and list missing fields
Env: TEAM_GARAGE (path to another garage.yaml), TEAM_CAR (car for the run).
"""
from __future__ import annotations

import datetime as dt
import os
import re
import sys
from pathlib import Path

import yaml

BASE = Path(__file__).resolve().parent.parent
GARAGE_CONFIG = BASE / "config" / "garage.yaml"
GARAGE_DIR = BASE / "garage"
SLUG = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
VIN = re.compile(r"^[A-HJ-NPR-Z0-9]{17}$")
REQUIRED = ("make", "model", "version", "model_year", "engine", "fuel", "transmission", "mileage_km")
OPTIONAL = ("generation", "manufacture_year", "mileage_date", "state", "vin", "plate", "fipe_code", "usage", "notes", "history")
FUELS = {"flex", "gasoline", "ethanol", "diesel", "hybrid", "plug-in hybrid", "electric", "cng"}
TRANSMISSIONS = {"manual", "automatic", "cvt", "automated-manual", "dct"}
USAGES = {"normal", "severe"}
STATES = set("AC AL AM AP BA CE DF ES GO MA MG MS MT PA PB PE PI PR RJ RN RO RR RS SC SE SP TO".split())
LABELS = {"make": "Make", "model": "Model", "version": "Version / trim", "generation": "Generation",
          "model_year": "Model year",
          "manufacture_year": "Manufacture year", "engine": "Engine", "fuel": "Fuel",
          "transmission": "Transmission", "mileage_km": "Mileage (km)", "mileage_date": "Mileage read on",
          "state": "State (UF)", "vin": "VIN / chassis", "plate": "Plate", "fipe_code": "FIPE code",
          "usage": "Usage", "notes": "Notes"}


def config_path(path: Path | None = None) -> Path:
    return path or Path(os.environ.get("TEAM_GARAGE") or GARAGE_CONFIG)


def blank(value) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def check_car(slug: str, car) -> list[str]:
    """Problems with one car's values. Blank values are allowed (reported as missing)."""
    where = f"garage.yaml {slug}"
    if not SLUG.match(slug):
        return [f"{where}: slug must be lowercase letters, digits and single hyphens"]
    if not isinstance(car, dict):
        return [f"{where}: must be a mapping of fields"]
    errors = [f"{where}: unknown field {k!r}" for k in car if k not in REQUIRED + OPTIONAL]
    def value(k):
        return None if blank(car.get(k)) else car[k]
    for k in ("model_year", "manufacture_year"):
        v = value(k)
        if v is not None and (not isinstance(v, int) or isinstance(v, bool) or not 1950 <= v <= 2100):
            errors.append(f"{where}: {k} must be a year like 2019")
    km = value("mileage_km")
    if km is not None and (not isinstance(km, int) or isinstance(km, bool) or km < 0):
        errors.append(f"{where}: mileage_km must be a whole number of km")
    for k, allowed in (("fuel", FUELS), ("transmission", TRANSMISSIONS), ("usage", USAGES), ("state", STATES)):
        v = value(k)
        if v is not None and str(v) not in allowed:
            errors.append(f"{where}: {k} must be one of {sorted(allowed)}")
    vin = value("vin")
    if vin is not None and not VIN.match(str(vin).upper()):
        errors.append(f"{where}: vin must be 17 characters without I, O or Q")
    d = value("mileage_date")
    if d is not None and not isinstance(d, dt.date):
        errors.append(f"{where}: mileage_date must be a date like 2026-12-01")
    history = car.get("history") or []
    if not isinstance(history, list) or not all(isinstance(h, dict) and h.get("item") for h in history):
        errors.append(f"{where}: history must be a list of {{date, km, item}}")
    return errors


def load_garage(path: Path | None = None) -> dict:
    """{"default": slug or None, "cars": {slug: car}}, validated. No file: no cars."""
    path = config_path(path)
    if not path.exists():
        return {"default": None, "cars": {}}
    cfg = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if set(cfg) - {"default", "cars"}:
        raise ValueError("garage.yaml: set only default and cars")
    cars = cfg.get("cars") or {}
    if not isinstance(cars, dict):
        raise ValueError("garage.yaml: cars must be a mapping of slug -> fields")
    errors = [e for slug, car in cars.items() for e in check_car(str(slug), car)]
    default = cfg.get("default")
    if default is not None and default not in cars:
        errors.append(f"garage.yaml: default {default!r} is not one of the cars")
    if errors:
        raise ValueError("invalid garage.yaml:\n  " + "\n  ".join(errors))
    return {"default": default, "cars": {str(s): c for s, c in cars.items()}}


def missing(car: dict) -> list[str]:
    return [k for k in REQUIRED if blank(car.get(k))]


SPEC_SHEET = "spec-sheet.md"


def vehicle_md(slug: str, car: dict, has_sheet: bool = False) -> str:
    lines = [f"# Vehicle profile: {slug}", "",
             "Generated from config/garage.yaml; edit that file, not this one.", ""]
    if has_sheet:
        lines += [f"Technical sheet (specs, fluids, intervals, known issues, with sources): "
                  f"garage/{slug}/{SPEC_SHEET}", ""]
    for key, label in LABELS.items():
        v = car.get(key)
        if key == "vin" and not blank(v):
            v = str(v).upper()
        lines.append(f"- {label}: {'' if blank(v) else v}")
    gaps = missing(car)
    if gaps:
        lines += ["", f"Missing (ask the human before answering): {', '.join(gaps)}"]
    history = car.get("history") or []
    if history:
        lines += ["", "## History", ""]
        lines += [f"- {h.get('date', '')} | {h.get('km', '')} km | {h['item']}" for h in history]
    return "\n".join(lines) + "\n"


def sync(garage: dict, out_dir: Path = GARAGE_DIR) -> list[Path]:
    """Write garage/<slug>/vehicle.md for every car. Returns the files written."""
    written = []
    for slug, car in garage["cars"].items():
        path = out_dir / slug / "vehicle.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        has_sheet = (path.parent / SPEC_SHEET).exists()
        path.write_text(vehicle_md(slug, car, has_sheet), encoding="utf-8")
        written.append(path)
    return written


def pick_car(garage: dict, car: str | None = None, no_car: bool = False,
             env: dict | None = None) -> str | None:
    """The run's car: --car, else TEAM_CAR, else the file's default; None with --no-car."""
    if no_car:
        return None
    env = os.environ if env is None else env
    slug = car or env.get("TEAM_CAR") or garage["default"]
    if slug and slug not in garage["cars"]:
        raise ValueError(f"--car {slug!r}: not in garage.yaml; choose from {sorted(garage['cars'])}")
    return slug


def request_prefix(slug: str | None, garage: dict) -> str:
    """The line added to the orchestrator's prompt so it reads the right vehicle file."""
    if not slug:
        return ""
    gaps = missing(garage["cars"][slug])
    note = f" Missing: {', '.join(gaps)}." if gaps else ""
    return f"Car: garage/{slug}/vehicle.md (the human's own car, from config/garage.yaml).{note}\n\n"


def main() -> int:
    try:
        garage = load_garage()
    except ValueError as e:
        print(e, file=sys.stderr)
        return 1
    if not garage["cars"]:
        print(f"no cars: copy config/garage.example.yaml to {config_path()} and fill it in")
        return 0
    for path in sync(garage):
        slug = path.parent.name
        gaps = missing(garage["cars"][slug])
        mark = " (default)" if slug == garage["default"] else ""
        print(f"{slug}{mark}: {path.relative_to(BASE)}" + (f"  missing: {', '.join(gaps)}" if gaps else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
