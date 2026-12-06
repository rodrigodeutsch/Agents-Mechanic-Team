"""Offline tests for model profiles and overrides (config/models.yaml), and for the
subagent report stats used to compare profiles. No API calls.

Run: python -m unittest discover orchestration
"""
import tempfile
import unittest
from dataclasses import dataclass, field
from pathlib import Path
from unittest import mock

from evals import compare_table, summarize
from loader import apply_profile, load_profiles, model_overrides, profile_name
from runner import RunRecord, apply_message, run_settings


def write(text: str) -> Path:
    f = tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False)
    f.write(text)
    f.close()
    return Path(f.name)


class ProfilesFileTest(unittest.TestCase):
    def test_repo_profiles(self):
        cfg = load_profiles()
        self.assertEqual(cfg["default"], "balanced")
        self.assertTrue({"economy", "balanced", "max-quality"} <= set(cfg["profiles"]))

    def test_rejects_bad_values(self):
        cases = {
            "default": "default: nope\nprofiles: {a: {}}\n",
            "unknown agent": "default: a\nprofiles: {a: {nobody: {model: haiku}}}\n",
            "set only": "default: a\nprofiles: {a: {mechanic: {max_turns: 3}}}\n",
            "model must": "default: a\nprofiles: {a: {mechanic: {model: gpt}}}\n",
            "effort": "default: a\nprofiles: {a: {mechanic: {effort: tiny}}}\n",
        }
        for msg, text in cases.items():
            with self.subTest(msg), self.assertRaisesRegex(ValueError, msg):
                load_profiles(write(text))

    def test_star_then_agent_entry(self):
        path = write("default: a\nprofiles:\n  a:\n    '*': {model: haiku, effort: null}\n"
                     "    mechanic: {model: claude-opus-5-5}\n")
        out = apply_profile({"mechanic": {"model": "opus", "effort": "high"},
                             "price-analyst": {"model": "sonnet", "effort": "medium"}}, "a", path)
        self.assertEqual(out["mechanic"], {"model": "claude-opus-5-5", "effort": None})
        self.assertEqual(out["price-analyst"], {"model": "haiku", "effort": None})


class SelectionTest(unittest.TestCase):
    def test_profile_precedence(self):
        with mock.patch.dict("os.environ", {"TEAM_PROFILE": "economy"}):
            self.assertEqual(profile_name(), "economy")
            self.assertEqual(profile_name("max-quality"), "max-quality")
        with mock.patch.dict("os.environ", {}, clear=True):
            self.assertEqual(profile_name(), "balanced")
        with self.assertRaisesRegex(ValueError, "unknown profile"):
            profile_name("cheapest")

    def test_model_overrides(self):
        env = {"TEAM_MODEL_FACT_CHECKER": "opus", "TEAM_MODEL_MECHANIC": "sonnet"}
        out = model_overrides(["mechanic=haiku"], env)
        self.assertEqual(out, {"fact-checker": "opus", "mechanic": "haiku"})
        for bad in (["mechanic"], ["nobody=opus"], ["mechanic=gpt-4"]):
            with self.subTest(bad), self.assertRaises(ValueError):
                model_overrides(bad, {})


class RunSettingsTest(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.dict("os.environ", {}, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_default_orchestrator_is_not_opus(self):
        self.assertEqual(run_settings("autonomous")["orchestrator"]["model"], "sonnet")

    def test_profiles_change_models(self):
        bal = run_settings("autonomous")
        self.assertEqual(bal["subagents"]["mechanic"]["model"], "sonnet")
        self.assertEqual(bal["subagents"]["price-analyst"]["model"], "haiku")
        eco = run_settings("autonomous", profile="economy")
        self.assertEqual(eco["orchestrator"]["model"], "haiku")
        self.assertEqual(eco["subagents"]["mechanic"]["model"], "haiku")
        self.assertEqual(eco["subagents"]["fact-checker"]["model"], "sonnet")  # the guard stays
        top = run_settings("autonomous", profile="max-quality")
        self.assertEqual(top["orchestrator"]["model"], "opus")
        self.assertEqual(top["subagents"]["fact-checker"]["model"], "opus")

    def test_no_opus_by_default(self):
        s = run_settings("autonomous", with_agents=["maintenance-planner", "buying-inspector", "paperwork-advisor"])
        self.assertFalse([n for n, a in s["subagents"].items() if a["model"] == "opus"])

    def test_overrides_win_over_profile(self):
        s = run_settings("autonomous", profile="max-quality", models=["orchestrator=sonnet", "mechanic=haiku"])
        self.assertEqual(s["orchestrator"]["model"], "sonnet")
        self.assertEqual(s["subagents"]["mechanic"]["model"], "haiku")
        # An override for an agent the run did not load is ignored, not added.
        self.assertNotIn("paperwork-advisor", run_settings("autonomous", models=["paperwork-advisor=opus"])["subagents"])


@dataclass
class ToolUseBlock:
    name: str
    input: dict
    id: str


@dataclass
class ToolResultBlock:
    tool_use_id: str
    content: list = field(default_factory=list)


@dataclass
class AssistantMessage:
    content: list


@dataclass
class UserMessage:
    content: list


class ReportStatsTest(unittest.TestCase):
    def test_reads_status_and_failed_checks(self):
        ok = '{"v":1,"task":"T1","status":"done","summary":"x","next":"done","checks":[{"cmd":"python3 tools/dtc.py P0301","ok":false,"out":"error"}]}'
        rec = RunRecord()
        apply_message(rec, AssistantMessage([ToolUseBlock("Agent", {"subagent_type": "mechanic"}, "a"),
                                             ToolUseBlock("Agent", {"subagent_type": "fact-checker"}, "b")]))
        apply_message(rec, UserMessage([ToolResultBlock("a", [{"type": "text", "text": ok},
                                                              {"type": "text", "text": "agentId: 1"}]),
                                         ToolResultBlock("b", [{"type": "text", "text": "prose"}]),
                                         ToolResultBlock("zz", [{"type": "text", "text": ok}])]))
        self.assertEqual(rec.reports, [
            {"agent": "mechanic", "status": "done", "failed_checks": 1},
            {"agent": "fact-checker", "status": "invalid", "failed_checks": 0},
        ])
        d = rec.to_dict()
        self.assertEqual(d["report_stats"], {"reports": 2, "not_done": 1, "failed_checks": 1})
        self.assertNotIn("agent_call_ids", d)

    def test_compare_table(self):
        run = {"total_cost_usd": 0.5, "total_tokens": {},
               "report_stats": {"reports": 2, "not_done": 1, "failed_checks": 0}}
        s = summarize([{"passed": True, "run": run}])
        self.assertEqual(s["report_stats"]["not_done"], 1)
        table = compare_table({"economy": s})
        self.assertIn("economy", table)
        self.assertIn("1/1", table)


if __name__ == "__main__":
    unittest.main()


class OnDemandTest(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.dict("os.environ", {}, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def names(self, request=None, **kw):
        return set(run_settings("autonomous", request=request, **kw)["subagents"])

    def test_core_always_loaded(self):
        core = self.names("Meu Onix 2019 está falhando")
        self.assertTrue({"mechanic", "price-analyst", "fact-checker"} <= core)
        self.assertFalse({"maintenance-planner", "buying-inspector", "paperwork-advisor"} & core)

    def test_on_demand_by_portuguese_and_english_keywords(self):
        self.assertIn("maintenance-planner", self.names("O que está vencido na minha revisão?"))
        self.assertIn("maintenance-planner", self.names("When is the next oil change due?"))
        self.assertIn("buying-inspector", self.names("Vou comprar um HB20 usado"))
        self.assertIn("paperwork-advisor", self.names("Quanto pago de IPVA em SP?"))
        self.assertIn("paperwork-advisor", self.names("Tem recall pendente no meu carro?"))

    def test_whole_words_only(self):
        # "compras" (shopping) is not "compra"; "filtros" is not "filtro".
        self.assertNotIn("buying-inspector", self.names("Paguei as compras no cartão"))

    def test_with_flag_and_env(self):
        self.assertIn("buying-inspector", self.names("Check this car", with_agents=["buying-inspector"]))
        with mock.patch.dict("os.environ", {"TEAM_WITH": "paperwork-advisor"}):
            self.assertIn("paperwork-advisor", self.names("Check this car"))
        with self.assertRaises(ValueError):
            self.names("x", with_agents=["nobody"])

    def test_garage_file_named_in_request_counts(self):
        from loader import active_agents
        with tempfile.TemporaryDirectory() as d:
            note = Path(d) / "garage" / "hb20" / "notes.md"
            note.parent.mkdir(parents=True)
            note.write_text("Thinking about buying it, needs a vistoria.\n", encoding="utf-8")
            agents = {"a": {}, "buying-inspector": {"on_demand": ["vistoria"]}}
            out = active_agents(agents, "Read garage/hb20/notes.md", base=Path(d))
            self.assertIn("buying-inspector", out)
            self.assertNotIn("buying-inspector", active_agents(agents, "Read it", base=Path(d)))


