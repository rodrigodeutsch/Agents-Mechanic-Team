"""Offline tests for adding cars by conversation: tools/garage_add.py, the vehicle-registrar
agent and main.py --interactive. No API calls.

Run: python -m unittest discover orchestration
"""
import asyncio
import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import garage
from runner import RunRecord, run_settings

TOOL = Path(__file__).resolve().parent.parent / "tools" / "garage_add.py"
spec = importlib.util.spec_from_file_location("garage_add", TOOL)
garage_add = importlib.util.module_from_spec(spec)
spec.loader.exec_module(garage_add)

HB20 = ["hb20-2019", "make=Hyundai", "model=HB20", "version=Comfort 1.0 Flex 12V Mec.", "model_year=2019",
        "engine=1.0 12V", "fuel=flex", "transmission=manual", "mileage_km=65.000", "state=SP"]


class GarageAddTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.path = self.dir / "garage.yaml"
        self.out = self.dir / "garage"

    def add(self, argv):
        return garage_add.add(argv, self.path, self.out)

    def test_first_car_creates_file_and_becomes_default(self):
        out = self.add(HB20)
        self.assertEqual((out["action"], out["default"], out["missing"]), ("added", "hb20-2019", []))
        car = garage.load_garage(self.path)["cars"]["hb20-2019"]
        self.assertEqual(car["mileage_km"], 65000)  # "65.000" read as a number
        self.assertTrue((self.out / "hb20-2019" / "vehicle.md").exists())

    def test_append_keeps_comments_and_other_cars(self):
        self.path.write_text("# mine\ndefault: onix\ncars:\n  onix:\n    make: Chevrolet  # keep\n", encoding="utf-8")
        self.add(HB20)
        text = self.path.read_text(encoding="utf-8")
        self.assertIn("# mine", text)
        self.assertIn("# keep", text)
        g = garage.load_garage(self.path)
        self.assertEqual((g["default"], sorted(g["cars"])), ("onix", ["hb20-2019", "onix"]))

    def test_no_silent_overwrite(self):
        self.add(HB20)
        with self.assertRaisesRegex(ValueError, "--update"):
            self.add(HB20)
        self.add(["hb20-2019", "mileage_km=70000", "--update"])
        car = garage.load_garage(self.path)["cars"]["hb20-2019"]
        self.assertEqual((car["mileage_km"], car["make"]), (70000, "Hyundai"))
        with self.assertRaisesRegex(ValueError, "drop --update"):
            self.add(["gol", "make=VW", "--update"])

    def test_invalid_values_write_nothing(self):
        for argv in (["gol", "fuel=petrol"], ["gol", "colour=red"], ["gol", "make"], ["Gol 2019", "make=VW"],
                     ["gol", "--force"], ["gol", "history=x"]):
            with self.subTest(argv), self.assertRaises(ValueError):
                self.add(argv)
        self.assertFalse(self.path.exists())

    def test_partial_car_reports_missing(self):
        out = self.add(["gol", "make=VW", "model=Gol"])
        self.assertIn("version", out["missing"])

    def test_vehicle_file_points_to_the_spec_sheet(self):
        self.add(HB20)
        (self.out / "hb20-2019" / "spec-sheet.md").write_text("# sheet\n", encoding="utf-8")
        self.add(["hb20-2019", "mileage_km=66000", "--update"])
        text = (self.out / "hb20-2019" / "vehicle.md").read_text(encoding="utf-8")
        self.assertIn("garage/hb20-2019/spec-sheet.md", text)


class RegistrarTest(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.dict("os.environ", {}, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def names(self, request):
        return set(run_settings("autonomous", request=request)["subagents"])

    def test_loaded_by_add_car_requests(self):
        for request in ("Quero adicionar meu carro", "Comprei um Onix 2020", "Add my car to the garage",
                        "Complete a ficha técnica do meu HB20"):
            self.assertIn("vehicle-registrar", self.names(request), request)
        self.assertNotIn("vehicle-registrar", self.names("Meu carro faz barulho ao frear"))

    def test_saves_only_through_the_tool(self):
        from loader import load_agent
        a = load_agent("vehicle-registrar", with_root=False)
        self.assertIn("python3 tools/garage_add.py *", a["bash_allow"])
        self.assertIn("Never edit `config/garage.yaml` directly", a["prompt"])
        self.assertIn("needs_input", a["prompt"])


class InteractiveTest(unittest.TestCase):
    def test_answers_resume_the_session_and_keep_agents(self):
        import main
        calls = []

        async def fake_run_request(request, mode, **kw):
            calls.append((request, kw["resume"], kw["conversation"]))
            return RunRecord(result="Qual motor?", session_id="s1")

        answers = iter(["1.0 turbo automático", ""])
        with mock.patch.object(main, "run_request", fake_run_request), \
                mock.patch("builtins.input", lambda _: next(answers)), \
                mock.patch("sys.stderr"), mock.patch("builtins.print"):
            asyncio.run(main.run("Quero adicionar meu carro", "with-approval", None, None, None, None,
                                 None, None, None, interactive=True))
        self.assertEqual(calls[0], ("Quero adicionar meu carro", None, "Quero adicionar meu carro"))
        self.assertEqual(calls[1][:2], ("1.0 turbo automático", "s1"))
        # The on-demand registrar stays loaded although the answer has none of its keywords.
        self.assertIn("vehicle-registrar", set(run_settings("autonomous", request=calls[1][2])["subagents"]))
        self.assertEqual(len(calls), 2)

    def test_one_shot_by_default(self):
        import main
        calls = []

        async def fake_run_request(request, mode, **kw):
            calls.append(request)
            return RunRecord(result="ok", session_id="s1")

        with mock.patch.object(main, "run_request", fake_run_request), mock.patch("sys.stderr"), \
                mock.patch("builtins.print"):
            asyncio.run(main.run("x", "with-approval", None, None, None, None, None, None, None))
        self.assertEqual(calls, ["x"])


if __name__ == "__main__":
    unittest.main()
