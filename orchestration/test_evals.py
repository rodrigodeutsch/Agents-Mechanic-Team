"""Offline tests for the eval runner (no SDK calls, no API key).

Run: python -m unittest discover orchestration
"""
import unittest
from pathlib import Path
from dataclasses import dataclass, field
from typing import Any

from evals import load_cases, score, summarize
from runner import RunRecord, apply_message


@dataclass
class ToolUseBlock:
    name: str
    input: dict
    id: str = "t1"


@dataclass
class TextBlock:
    text: str


@dataclass
class AssistantMessage:
    content: list
    parent_tool_use_id: Any = None


@dataclass
class ResultMessage:
    subtype: str = "success"
    is_error: bool = False
    num_turns: int = 4
    duration_ms: int = 1500
    session_id: str = "s"
    total_cost_usd: float = 0.12
    result: str = "done"
    usage: dict = field(default_factory=lambda: {"input_tokens": 10, "output_tokens": 5})
    model_usage: dict = field(default_factory=lambda: {
        "opus": {"inputTokens": 10, "outputTokens": 5, "cacheReadInputTokens": 100, "cacheCreationInputTokens": 0},
        "sonnet": {"inputTokens": 20, "outputTokens": 7, "cacheReadInputTokens": 0, "cacheCreationInputTokens": 50},
    })
    permission_denials: list = field(default_factory=lambda: [{"tool_name": "Bash"}])


class RunnerTest(unittest.TestCase):
    def test_collects_agents_and_usage(self):
        rec = RunRecord()
        apply_message(rec, AssistantMessage([TextBlock("hi"), ToolUseBlock("Agent", {"subagent_type": "fact-checker"})]))
        apply_message(rec, AssistantMessage([ToolUseBlock("Task", {"subagent_type": "mechanic"}),
                                             ToolUseBlock("Read", {"file_path": "x"})]))
        apply_message(rec, AssistantMessage([ToolUseBlock("Agent", {"subagent_type": "fact-checker"})], "t1"))
        apply_message(rec, ResultMessage())
        self.assertEqual(rec.agents_invoked, ["fact-checker", "mechanic", "fact-checker"])
        self.assertEqual(rec.unique_agents, ["fact-checker", "mechanic"])
        self.assertEqual(rec.total_cost_usd, 0.12)
        self.assertEqual(rec.total_tokens(), {"inputTokens": 30, "outputTokens": 12,
                                              "cacheReadInputTokens": 100, "cacheCreationInputTokens": 50})
        self.assertEqual(rec.permission_denials, 1)
        self.assertEqual(rec.to_dict()["unique_agents"], ["fact-checker", "mechanic"])


class ScoreTest(unittest.TestCase):
    case = {"id": "x", "request": "r", "must_invoke": ["fact-checker", "mechanic"],
            "must_not_invoke": ["paperwork-advisor"], "gates": ["VERIFY"]}

    def test_pass(self):
        r = score(self.case, ["fact-checker", "mechanic", "price-analyst"])
        self.assertTrue(r["passed"])
        self.assertEqual(r["unchecked"], ["gates"])

    def test_missing_and_forbidden(self):
        r = score(self.case, ["fact-checker", "paperwork-advisor"])
        self.assertFalse(r["passed"])
        self.assertEqual(r["missing"], ["mechanic"])
        self.assertEqual(r["forbidden"], ["paperwork-advisor"])

    def test_max_calls(self):
        case = {**self.case, "max_calls": 3}
        self.assertTrue(score(case, ["fact-checker", "mechanic", "price-analyst"])["passed"])
        r = score(case, ["fact-checker", "mechanic", "fact-checker", "price-analyst"])
        self.assertFalse(r["passed"])
        self.assertEqual((r["calls"], r["max_calls"]), (4, 3))

    def test_summarize(self):
        rec = RunRecord(total_cost_usd=0.5, model_usage={"m": {"inputTokens": 3}})
        s = summarize([{"passed": True, "run": rec.to_dict()}, {"passed": False, "run": RunRecord().to_dict()}])
        self.assertEqual((s["passed"], s["total"], s["total_cost_usd"]), (1, 2, 0.5))
        self.assertEqual(s["total_tokens"]["inputTokens"], 3)


class CasesFileTest(unittest.TestCase):
    def test_repo_cases_are_valid(self):
        self.assertGreater(len(load_cases()), 0)

    def test_invalid_gate_and_max_calls(self):
        import tempfile
        bad = "- {id: a, request: r, gates: [G9], max_calls: 1, must_invoke: [mechanic, fact-checker]}\n"
        with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False) as f:
            f.write(bad)
        with self.assertRaises(ValueError) as ctx:
            load_cases(Path(f.name))
        self.assertIn("gates", str(ctx.exception))
        self.assertIn("max_calls", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
