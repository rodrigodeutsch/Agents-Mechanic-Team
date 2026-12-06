"""Add or update one of the owner's cars in config/garage.yaml, safely.

Agents never edit the YAML by hand: this tool validates the fields with the same rules as
orchestration/garage.py, refuses to overwrite a car unless asked, and then syncs
garage/<slug>/vehicle.md. A new car is appended as a block, so the comments and the other
cars in the file stay as they are.

Usage:
  python3 tools/garage_add.py SLUG key=value [key=value ...] [--update] [--default]
  python3 tools/garage_add.py onix make=Chevrolet model=Onix "version=LT 1.0 12V Flex Mec." \
      model_year=2019 engine="1.0 12V SPE/4" fuel=flex transmission=manual mileage_km=72000 state=SP
Keys: the fields listed in config/garage.example.yaml (history excepted). Whole numbers are
stored as numbers, dates (YYYY-MM-DD) as dates.
Env: TEAM_GARAGE (path to another garage.yaml).
"""
from __future__ import annotations

import datetime as dt
import json
import re
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "orchestration"))
import garage  # noqa: E402

HEADER = ("# Your own cars (git-ignored). Written by tools/garage_add.py; you can also edit it by\n"
          "# hand. Field reference: config/garage.example.yaml.\n\n")
INT_FIELDS = {"model_year", "manufacture_year", "mileage_km"}


def parse_value(key: str, raw: str):
    if key in INT_FIELDS and re.fullmatch(r"\d+", raw.replace(".", "")):
        return int(raw.replace(".", ""))
    if key == "mileage_date" and re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw):
        return dt.date.fromisoformat(raw)
    if key == "vin":
        return raw.upper()
    return raw


def parse_args(argv: list[str]) -> tuple[str, dict, bool, bool]:
    flags = {a for a in argv if a.startswith("--")}
    if flags - {"--update", "--default"}:
        raise ValueError(f"unknown flags {sorted(flags - {'--update', '--default'})}")
    rest = [a for a in argv if not a.startswith("--")]
    if not rest:
        raise ValueError("missing SLUG")
    slug, pairs = rest[0], rest[1:]
    fields = {}
    for pair in pairs:
        key, sep, raw = pair.partition("=")
        if not sep or key not in garage.REQUIRED + garage.OPTIONAL or key == "history":
            raise ValueError(f"{pair!r}: use key=value with a field from config/garage.example.yaml")
        fields[key] = parse_value(key, raw.strip())
    return slug, fields, "--update" in flags, "--default" in flags


def block(slug: str, car: dict) -> str:
    """The car as YAML lines indented under `cars:`."""
    text = yaml.safe_dump({slug: car}, sort_keys=False, allow_unicode=True, width=1000)
    return "".join("  " + line if line.strip() else line for line in text.splitlines(True))


def add(argv: list[str], path: Path | None = None, out_dir: Path | None = None) -> dict:
    path = garage.config_path(path)
    slug, fields, update, make_default = parse_args(argv)
    current = garage.load_garage(path)
    exists = slug in current["cars"]
    if exists and not update:
        raise ValueError(f"{slug!r} is already in garage.yaml: pass --update to change it")
    if not exists and update:
        raise ValueError(f"{slug!r} is not in garage.yaml: drop --update to add it")
    car = {**current["cars"].get(slug, {}), **fields}
    errors = garage.check_car(slug, car)
    if errors:
        raise ValueError("\n".join(errors))
    if exists or not path.exists() or make_default:
        cfg = {"default": current["default"], "cars": {**current["cars"], slug: car}}
        if make_default or not cfg["default"]:
            cfg["default"] = slug
        text = yaml.safe_dump(cfg, sort_keys=False, allow_unicode=True, width=1000)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(HEADER + text, encoding="utf-8")
    else:
        text = path.read_text(encoding="utf-8")
        if not re.search(r"^cars:\s*$", text, re.M):
            raise ValueError(f"{path}: expected a top-level `cars:` mapping to append to")
        path.write_text(text.rstrip("\n") + "\n" + block(slug, car), encoding="utf-8")
    saved = garage.load_garage(path)  # re-validate what is on disk
    written = garage.sync(saved, out_dir or garage.GARAGE_DIR)
    return {"slug": slug, "action": "updated" if exists else "added", "default": saved["default"],
            "missing": garage.missing(saved["cars"][slug]),
            "vehicle_file": str(next(p for p in written if p.parent.name == slug))}


def main(argv: list[str]) -> int:
    try:
        print(json.dumps(add(argv), ensure_ascii=False, indent=1))
    except ValueError as e:
        print(f"{e}\n\n{__doc__}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
