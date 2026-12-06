"""Offline tests for the data tools in tools/ (no network: the HTTP fetch is replaced).

Run: python -m unittest discover orchestration
"""
import importlib.util
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

TOOLS = Path(__file__).resolve().parent.parent / "tools"


def load(name):
    spec = importlib.util.spec_from_file_location(name, TOOLS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


fipe, nhtsa, dtc = load("fipe"), load("nhtsa"), load("dtc")


class FakeFetch:
    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def __call__(self, url, headers=None):
        self.calls.append((url, headers or {}))
        for suffix, data in self.routes.items():
            if url.split("?")[0].endswith(suffix):
                return data
        raise AssertionError(f"unexpected url {url}")


class DtcTest(unittest.TestCase):
    def test_generic_misfire(self):
        d = dtc.decode("p0301")
        self.assertEqual((d["code"], d["system"], d["defined_by"]), ("P0301", "powertrain", "generic (SAE/ISO)"))
        self.assertEqual(d["subsystem"], "ignition system or misfire")
        self.assertEqual(d["misfire_cylinder"], 1)
        self.assertNotIn("misfire_cylinder", dtc.decode("P0300"))  # random misfire, no cylinder

    def test_who_defines_the_code(self):
        self.assertEqual(dtc.decode("P1135")["defined_by"], "manufacturer")
        self.assertEqual(dtc.decode("P2096")["defined_by"], "generic (SAE/ISO)")
        self.assertEqual(dtc.decode("P3000")["defined_by"], "manufacturer")
        self.assertEqual(dtc.decode("P3400")["defined_by"], "generic (SAE/ISO)")
        self.assertEqual(dtc.decode("B2AAA")["defined_by"], "manufacturer")
        self.assertEqual(dtc.decode("U0100")["system"], "network and vehicle integration")
        self.assertIn("this make", dtc.decode("C1234")["note"])

    def test_never_invents_a_description(self):
        for code in ("P0420", "P1135"):
            self.assertNotIn("description", dtc.decode(code))

    def test_rejects_bad_codes(self):
        for bad in ("X0301", "P4301", "P03", "P0G01", ""):
            self.assertIn("error", dtc.decode(bad), bad)
        out = subprocess.run([sys.executable, str(TOOLS / "dtc.py"), "P0301", "nope"], capture_output=True, text=True)
        self.assertEqual(out.returncode, 1)


class FipeTest(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.dict("os.environ", {}, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_price_by_ids_keeps_source_and_numbers(self):
        price = {"brand": "GM - Chevrolet", "codeFipe": "004453-1", "price": "R$ 61.234,00",
                 "referenceMonth": "dezembro de 2026", "modelYear": 2019}
        fetch = FakeFetch({"/cars/brands/23/models/5585/years/2019-1": price})
        out = fipe.run(["price", "23", "5585", "2019-1"], fetch)
        self.assertEqual(out["data"], price)
        self.assertEqual(out["source"], "https://fipe.parallelum.com.br/api/v2/cars/brands/23/models/5585/years/2019-1")
        self.assertIn("retrieved_at", out)

    def test_code_history_reference_and_type(self):
        fetch = FakeFetch({"/motorcycles/811001-1/years/2020-1/history": [], "/cars/004453-1/years": [],
                           "/references": []})
        self.assertTrue(fipe.run(["history", "811001-1", "2020-1", "--type", "motorcycles"], fetch)["source"]
                        .endswith("/motorcycles/811001-1/years/2020-1/history"))
        fipe.run(["code", "004453-1"], fetch)
        self.assertTrue(fipe.run(["references"], fetch)["source"].endswith("/references"))
        out = fipe.run(["code", "004453-1", "--reference", "320"], FakeFetch({"/cars/004453-1/years": []}))
        self.assertTrue(out["source"].endswith("?reference=320"))

    def test_search_matches_without_accents(self):
        fetch = FakeFetch({
            "/cars/brands": [{"code": "23", "name": "GM - Chevrolet"}, {"code": "59", "name": "VW - VolksWagen"}],
            "/cars/brands/23/models": [{"code": "1", "name": "ONIX HATCH LT 1.0 12V Flex 5p Mec."},
                                       {"code": "2", "name": "ONIX SEDAN Premier 1.0 Turbo Aut."},
                                       {"code": "3", "name": "PRISMA LT 1.4"}]})
        out = fipe.run(["search", "chevrolet", "onix", "1.0", "mec"], fetch)
        self.assertEqual([m["code"] for m in out["data"]["models"]], ["1"])
        ambiguous = fipe.run(["search", "-", "onix"], fetch)["data"]
        self.assertEqual(ambiguous["candidates"], ["GM - Chevrolet", "VW - VolksWagen"])
        self.assertIn("matched 0", fipe.run(["search", "ferrari", "f40"], fetch)["data"]["error"])

    def test_token_and_base_from_env(self):
        fetch = FakeFetch({"/references": []})
        with mock.patch.dict("os.environ", {"FIPE_API_TOKEN": "t", "FIPE_API_BASE": "https://fipe.api.br/api/v2/"}):
            out = fipe.run(["references"], fetch)
        self.assertEqual(out["source"], "https://fipe.api.br/api/v2/references")
        self.assertEqual(fetch.calls[0][1], {"X-Subscription-Token": "t"})

    def test_rejects_bad_arguments(self):
        for argv in ([], ["price", "1"], ["brands", "--type", "boats"], ["code", "1", "--reference", "x;y"],
                     ["search", "gm"], ["delete", "1"]):
            with self.assertRaises(ValueError, msg=argv):
                fipe.run(argv, FakeFetch({}))

    def test_ids_are_url_encoded(self):
        fetch = FakeFetch({"/cars/brands/23%2F..%2Fx/models/1/years": []})
        fipe.run(["years", "23/../x", "1"], fetch)


class NhtsaTest(unittest.TestCase):
    def test_recalls_trimmed_and_labelled_us(self):
        fetch = FakeFetch({"/recalls/recallsByVehicle": {"results": [
            {"NHTSACampaignNumber": "19V123000", "Component": "AIR BAGS", "Summary": "s", "Remedy": "r",
             "Consequence": "c", "ReportReceivedDate": "01/02/2019", "Manufacturer": "x"}]}})
        out = nhtsa.run(["recalls", "Chevrolet", "Onix", "2019"], fetch)
        self.assertEqual(out["data"]["count"], 1)
        self.assertNotIn("Manufacturer", out["data"]["recalls"][0])
        self.assertIn("make=chevrolet&model=onix&modelYear=2019", out["source"])
        self.assertIn("US market", out["note"])

    def test_complaints_grouped(self):
        rows = [{"odiNumber": i, "components": c, "dateComplaintFiled": f"0{i}/01/2020"}
                for i, c in enumerate(["ENGINE", "ENGINE,POWER TRAIN", "AIR BAGS"], 1)]
        out = nhtsa.run(["complaints", "honda", "fit", "2016"], FakeFetch({"/complaints/complaintsByVehicle": {"results": rows}}))
        self.assertEqual(out["data"]["by_component"]["ENGINE"], 2)
        self.assertEqual(out["data"]["count"], 3)

    def test_vin(self):
        fetch = FakeFetch({"/DecodeVinValues/1HGCM82633A004352": {"Results": [
            {"Make": "HONDA", "ModelYear": "2003", "Trim": "", "EngineModel": "Not Applicable", "Other": "x"}]}})
        out = nhtsa.run(["vin", "1hgcm82633a004352"], fetch)
        self.assertEqual(out["data"], {"Make": "HONDA", "ModelYear": "2003"})
        for bad in (["vin", "123"], ["vin", "1HGCM82633A00435O"], ["recalls", "a", "b", "19"], ["recalls", "a"]):
            with self.assertRaises(ValueError, msg=bad):
                nhtsa.run(bad, FakeFetch({}))


if __name__ == "__main__":
    unittest.main()
