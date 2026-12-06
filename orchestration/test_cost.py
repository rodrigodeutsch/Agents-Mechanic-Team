"""Offline tests for cost control and routing: the agent call cap and the orchestrator
as the only entry point (no API calls).

Run: python -m unittest discover orchestration
"""
import asyncio
import tempfile
import unittest
from pathlib import Path

from call_cap import CallCap
from evals import load_cases
from loader import load_all, load_orchestrator
from runner import MODES, run_settings


class CallCapTest(unittest.TestCase):
    def test_denies_after_limit_and_ignores_other_tools(self):
        cap = CallCap(2)
        self.assertIsNone(cap.check("Agent"))
        self.assertIsNone(cap.check("Read"))
        self.assertIsNone(cap.check("Task"))
        self.assertIn("cap reached", cap.check("Agent"))
        self.assertEqual(cap.calls, 2)

    def test_reserved_call_is_outside_the_cap_and_used_once(self):
        cap = CallCap(1, {"fact-checker": 1})
        self.assertIsNone(cap.check("Agent", "mechanic"))
        self.assertIn("cap reached", cap.check("Agent", "price-analyst"))
        self.assertIsNone(cap.check("Agent", "fact-checker"))
        self.assertIn("reserved", cap.check("Agent", "fact-checker"))
        # The writer first does not take the specialist's slot either.
        cap = CallCap(1, {"fact-checker": 1})
        self.assertIsNone(cap.check("Agent", "fact-checker"))
        self.assertIsNone(cap.check("Agent", "mechanic"))
        with self.assertRaises(ValueError):
            CallCap(1, {"fact-checker": -1})

    def test_zero_denies_every_agent_call(self):
        self.assertIsNotNone(CallCap(0).check("Agent"))

    def test_invalid_limit(self):
        for bad in (-1, True, 1.5):
            with self.assertRaises(ValueError):
                CallCap(bad)

    def test_sdk_hook_output(self):
        hook = CallCap(0).sdk_hook()
        out = asyncio.run(hook({"tool_name": "Agent"}, "t1", None))
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertEqual(asyncio.run(hook({"tool_name": "Bash"}, "t2", None)), {})
        hook = CallCap(0, {"fact-checker": 1}).sdk_hook()
        writer = {"tool_name": "Agent", "tool_input": {"subagent_type": "fact-checker"}}
        self.assertEqual(asyncio.run(hook(writer, "t3", None)), {})
        self.assertEqual(asyncio.run(hook(writer, "t4", None))["hookSpecificOutput"]["permissionDecision"], "deny")


class OrchestratorOnlyTest(unittest.TestCase):
    """No flow may bypass the orchestrator: every run starts at it and only it delegates."""

    def test_every_mode_starts_at_the_orchestrator(self):
        orch_prompt = load_orchestrator()["prompt"]
        for mode in MODES:
            s = run_settings(mode)
            self.assertEqual(s["orchestrator"]["prompt"], orch_prompt, mode)
            self.assertIn("Agent", s["orchestrator"]["tools"], mode)
            self.assertNotIn("orchestrator", s["subagents"], mode)
            for name, a in s["subagents"].items():
                self.assertNotIn("Agent", a["tools"], f"{mode}: {name} could delegate")
                self.assertNotIn("Task", a["tools"], f"{mode}: {name} could delegate")
        with self.assertRaises(ValueError):
            run_settings("single-agent")

    def test_single_place_builds_sdk_options(self):
        sources = {p.name: p.read_text(encoding="utf-8")
                   for p in Path(__file__).parent.glob("*.py") if not p.name.startswith("test_")}
        builders = [n for n, src in sources.items() if "return ClaudeAgentOptions(" in src]
        callers = [n for n, src in sources.items() if "query(prompt" in src]
        self.assertEqual(builders, ["runner.py"])
        self.assertEqual(sources["runner.py"].count("ClaudeAgentOptions("), 1)
        self.assertEqual(callers, ["runner.py"])

    def test_sdk_options_use_the_orchestrator(self):
        try:
            from runner import build_options
            import claude_agent_sdk  # noqa: F401
        except ImportError:
            self.skipTest("claude_agent_sdk not installed")
        for mode in MODES:
            opts = build_options(mode=mode)
            self.assertEqual(opts.system_prompt, load_orchestrator()["prompt"])
            self.assertIn("Agent", opts.allowed_tools)
        self.assertIn("fact-checker", build_options(mode="autonomous").agents)


class CostCasesTest(unittest.TestCase):
    def _load(self, text: str):
        f = tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False)
        f.write(text)
        f.close()
        return load_cases(Path(f.name))

    def test_size_validation(self):
        with self.assertRaisesRegex(ValueError, "size"):
            self._load("- {id: a, request: r, size: huge}\n")
        self.assertEqual(len(self._load("- {id: a, request: r, size: small, must_invoke: [mechanic], max_calls: 1}\n")), 1)

    def test_repo_cases_cover_sizes_and_gates(self):
        cases = load_cases()
        self.assertEqual({"answer", "small", "standard"}, {c.get("size") for c in cases})
        self.assertEqual({"INTAKE", "VERIFY", "SAFETY"}, {g for c in cases for g in c.get("gates", [])})
        # Every price, spec or legal path ends at the fact-checker.
        for c in cases:
            if "VERIFY" in c.get("gates", []):
                self.assertIn("fact-checker", c.get("must_invoke", []), c["id"])


class LeanPromptsTest(unittest.TestCase):
    def test_specialists_are_short_and_cheap(self):
        for name, a in load_all(with_root=False).items():
            if name == "orchestrator":
                continue
            own = (Path(__file__).parent.parent / "agents" / name / "CLAUDE.md").read_text(encoding="utf-8")
            self.assertLess(len(own.split()), 300, name)
            self.assertIn(a["model"], {"haiku", "sonnet"}, name)


if __name__ == "__main__":
    unittest.main()
