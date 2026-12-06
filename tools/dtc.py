"""Offline decoder for the structure of an OBD-II fault code (SAE J2012 / ISO 15031-6).

It tells what the characters of a code mean (system, who defines it, and for generic P0
codes the subsystem). It does NOT give the code's exact description: that text comes from
a cited source, and manufacturer codes need a source for that make.

Usage:
  python3 tools/dtc.py P0301 [P0420 ...]
"""
from __future__ import annotations

import json
import re
import sys

CODE = re.compile(r"^[PBCU][0-3][0-9A-F]{3}$")
SYSTEMS = {"P": "powertrain", "B": "body", "C": "chassis", "U": "network and vehicle integration"}
P0_SUBSYSTEMS = {
    "0": "fuel and air metering, auxiliary emission controls",
    "1": "fuel and air metering",
    "2": "fuel and air metering (injector circuit)",
    "3": "ignition system or misfire",
    "4": "auxiliary emission controls",
    "5": "vehicle speed control, idle control and auxiliary inputs",
    "6": "computer and output circuits",
    "7": "transmission", "8": "transmission", "9": "transmission",
    "A": "hybrid propulsion", "B": "hybrid propulsion", "C": "hybrid propulsion",
}


def owner(code: str) -> str:
    system, group = code[0], code[1]
    if group == "0":
        return "generic (SAE/ISO)"
    if system == "P" and group == "2":
        return "generic (SAE/ISO)"
    if system == "P" and group == "3":
        return "manufacturer" if code[2] in "0123" else "generic (SAE/ISO)"
    if group in "12":
        return "manufacturer"
    return "reserved (SAE/ISO)"


def decode(raw: str) -> dict:
    code = raw.strip().upper()
    if not CODE.match(code):
        return {"code": raw, "error": "not an OBD-II code: a letter P, B, C or U, then 0-3, then three hex digits"}
    out = {"code": code, "system": SYSTEMS[code[0]], "defined_by": owner(code)}
    if code[:2] == "P0":
        out["subsystem"] = P0_SUBSYSTEMS.get(code[2], "unassigned")
    if code[:2] == "P0" and code[2] == "3" and code[3:] in {f"{i:02d}" for i in range(1, 13)}:
        out["misfire_cylinder"] = int(code[3:])
    if out["defined_by"] == "manufacturer":
        out["note"] = "manufacturer-specific: the meaning depends on the make; cite a source for this make"
    else:
        out["note"] = "structure only: cite a source for the exact description"
    return out


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__, file=sys.stderr)
        return 2
    results = [decode(a) for a in argv]
    print(json.dumps(results if len(results) > 1 else results[0], indent=1))
    return 0 if all("error" not in r for r in results) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
