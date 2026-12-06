"""Offline tests for the human's car config (orchestration/garage.py).

Run: python -m unittest discover orchestration
"""
import tempfile
import unittest
from pathlib import Path

import yaml

from garage import (BASE, check_car, load_garage, missing, pick_car, request_prefix, sync, vehicle_md)

EXAMPLE = BASE / "config" / "garage.example.yaml"


def write(cfg) -> Path:
    f = tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False)
    f.write(cfg if isinstance(cfg, str) else yaml.safe_dump(cfg))
    f.close()
    return Path(f.name)


class ExampleTest(unittest.TestCase):
    def test_example_is_valid_and_complete(self):
        g = load_garage(EXAMPLE)
        self.assertEqual(g["default"], "onix")
        self.assertEqual(missing(g["cars"]["onix"]), [])

    def test_personal_file_is_git_ignored(self):
        ignore = (BASE / ".gitignore").read_text(encoding="utf-8").splitlines()
        self.assertIn("config/garage.yaml", ignore)
        self.assertIn("garage/*", ignore)

    def test_no_file_means_no_cars(self):
        self.assertEqual(load_garage(Path(tempfile.mkdtemp()) / "none.yaml"), {"default": None, "cars": {}})


class ValidationTest(unittest.TestCase):
    def test_bad_values(self):
        cases = {
            "slug": ("Onix 2019", {}),
            "unknown field": ("a", {"colour": "red"}),
            "model_year": ("a", {"model_year": "2019"}),
            "mileage_km": ("a", {"mileage_km": -1}),
            "fuel": ("a", {"fuel": "petrol"}),
            "transmission": ("a", {"transmission": "auto"}),
            "state": ("a", {"state": "XX"}),
            "vin": ("a", {"vin": "9BGKS48U0KG12345O"}),
            "history": ("a", {"history": ["oil"]}),
            "mileage_date": ("a", {"mileage_date": "yesterday"}),
        }
        for msg, (slug, car) in cases.items():
            with self.subTest(msg):
                self.assertTrue(any(msg in e for e in check_car(slug, car)), check_car(slug, car))

    def test_blank_required_fields_are_reported_not_rejected(self):
        g = load_garage(write({"cars": {"gol": {"make": "VW", "model": "Gol", "vin": ""}}}))
        self.assertEqual(missing(g["cars"]["gol"]),
                         ["version", "model_year", "engine", "fuel", "transmission", "mileage_km"])

    def test_file_level_errors(self):
        with self.assertRaisesRegex(ValueError, "default"):
            load_garage(write({"default": "nope", "cars": {"gol": {}}}))
        with self.assertRaisesRegex(ValueError, "set only"):
            load_garage(write({"car": {}}))


class UseTest(unittest.TestCase):
    garage = {"default": "onix", "cars": {"onix": {"make": "Chevrolet", "vin": "9bgks48u0kg123456"},
                                          "hilux": {}}}

    def test_pick_car(self):
        self.assertEqual(pick_car(self.garage, env={}), "onix")
        self.assertEqual(pick_car(self.garage, "hilux", env={}), "hilux")
        self.assertEqual(pick_car(self.garage, env={"TEAM_CAR": "hilux"}), "hilux")
        self.assertIsNone(pick_car(self.garage, "hilux", no_car=True, env={}))
        self.assertIsNone(pick_car({"default": None, "cars": {}}, env={}))
        with self.assertRaisesRegex(ValueError, "not in garage.yaml"):
            pick_car(self.garage, "gol", env={})

    def test_prompt_line_names_file_and_gaps(self):
        line = request_prefix("onix", self.garage)
        self.assertIn("garage/onix/vehicle.md", line)
        self.assertIn("Missing: model", line)
        self.assertEqual(request_prefix(None, self.garage), "")

    def test_sync_writes_vehicle_files(self):
        out = Path(tempfile.mkdtemp())
        written = sync(self.garage, out)
        self.assertEqual(sorted(p.parent.name for p in written), ["hilux", "onix"])
        text = (out / "onix" / "vehicle.md").read_text(encoding="utf-8")
        self.assertIn("- Make: Chevrolet", text)
        self.assertIn("9BGKS48U0KG123456", text)
        self.assertIn("edit that file, not this one", text)
        self.assertIn("Missing (ask the human", text)

    def test_example_renders_history(self):
        g = load_garage(EXAMPLE)
        self.assertIn("## History", vehicle_md("onix", g["cars"]["onix"]))


if __name__ == "__main__":
    unittest.main()
