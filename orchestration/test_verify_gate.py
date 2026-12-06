"""Offline tests for the VERIFY gate (orchestration/verify_gate.py). No API calls.

Run: python -m unittest discover orchestration
"""
import asyncio
import json
import unittest

from verify_gate import VerifyGate, needs_check, texts

BASE = {"v": 1, "task": "T1", "status": "done", "summary": "x", "next": "fact-checker"}
PRICE = {**BASE, "claims": [{"id": "C1", "text": "FIPE R$ 61.234,00", "kind": "price",
                             "src": "https://fipe.parallelum.com.br/api/v2/cars/x", "tier": 1, "conf": "high"}]}
DIAGNOSIS = {**BASE, "claims": [{"id": "C1", "text": "Coil is a likely cause", "kind": "diagnosis",
                                 "src": "https://example.org", "tier": 2, "conf": "medium"}]}
CHECK = {**BASE, "task": "T2", "summary": "3 claims checked, 3 confirmed", "next": "answer"}


def blocks(report):
    return [{"type": "text", "text": json.dumps(report)}, {"type": "text", "text": "agentId: a1"}]


class NeedsCheckTest(unittest.TestCase):
    def test_kinds_and_safety(self):
        self.assertTrue(needs_check(PRICE))
        self.assertFalse(needs_check(DIAGNOSIS))
        self.assertTrue(needs_check({**DIAGNOSIS, "safety": {"level": "green"}}))
        self.assertFalse(needs_check({**PRICE, "status": "needs_input", "open_questions": ["km?"]}))

    def test_texts_shapes(self):
        self.assertEqual(texts("a"), ["a"])
        self.assertEqual(texts({"content": [{"type": "text", "text": "b"}]}), ["b"])
        self.assertEqual(texts({"result": "c"}), ["c"])
        self.assertEqual(texts(None), [])


class GateTest(unittest.TestCase):
    def test_blocks_until_fact_checked(self):
        gate = VerifyGate()
        self.assertIsNone(gate.on_stop(False))  # nothing to check
        gate.record("price-analyst", blocks(PRICE))
        reason = gate.on_stop(False)
        self.assertIn("price-analyst:T1", reason)
        self.assertIn("fact-checker", reason)
        gate.record("fact-checker", blocks(CHECK))
        self.assertIsNone(gate.on_stop(False))
        self.assertFalse(gate.unverified)

    def test_check_must_come_after_the_report(self):
        gate = VerifyGate()
        gate.record("fact-checker", blocks(CHECK))
        gate.record("mechanic", {"content": blocks({**DIAGNOSIS, "safety": {"level": "amber"}})})
        self.assertIsNotNone(gate.on_stop(False))

    def test_second_stop_passes_but_marks_unverified(self):
        gate = VerifyGate()
        gate.record("price-analyst", blocks(PRICE))
        self.assertIsNotNone(gate.on_stop(False))
        self.assertIsNone(gate.on_stop(True))
        self.assertTrue(gate.unverified)

    def test_invalid_and_unchecked_reports_ignored(self):
        gate = VerifyGate()
        gate.record("mechanic", "not json")
        gate.record("mechanic", blocks(DIAGNOSIS))
        self.assertIsNone(gate.on_stop(False))

    def test_sdk_hooks(self):
        try:
            import claude_agent_sdk  # noqa: F401
        except ImportError:
            self.skipTest("claude_agent_sdk not installed")
        gate = VerifyGate()
        hooks = gate.sdk_hooks()
        post, stop = hooks["PostToolUse"][0].hooks[0], hooks["Stop"][0].hooks[0]
        event = {"tool_name": "Agent", "tool_input": {"subagent_type": "price-analyst"},
                 "tool_response": {"content": blocks(PRICE)}}
        self.assertEqual(asyncio.run(post(event, "t1", None)), {})
        self.assertEqual(asyncio.run(stop({"stop_hook_active": False}, None, None))["decision"], "block")


class WiringTest(unittest.TestCase):
    def test_build_options_registers_the_gate(self):
        try:
            import claude_agent_sdk  # noqa: F401
            from runner import build_options
        except ImportError:
            self.skipTest("claude_agent_sdk not installed")
        hooks = build_options(mode="autonomous").hooks
        self.assertIn("Stop", hooks)
        self.assertTrue(any(m.matcher == "Agent|Task" for m in hooks["PostToolUse"]))


if __name__ == "__main__":
    unittest.main()
