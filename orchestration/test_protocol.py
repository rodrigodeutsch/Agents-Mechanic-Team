"""Offline tests for the agent message protocol (no SDK calls, no API key).

Run: python -m unittest discover orchestration
"""
import io
import json
import re
import unittest

from protocol import (BASE, ProtocolError, check_delegation, check_report,
                      check_round_trip, in_scope, parse_brief, parse_report, run_command_hook)

BRIEF = {"v": 1, "run": "onix-misfire", "task": "T3", "to": "mechanic",
         "goal": "Rank the causes of P0301", "outputs": [{"path": "garage/onix/repairs/p0301.md"}],
         "write": ["garage/onix/repairs/"], "done_when": ["claims sourced"], "budget": 25}
REPORT = {"v": 1, "task": "T3", "status": "done", "summary": "Done.",
          "artifacts": ["garage/onix/repairs/p0301.md"], "next": "fact-checker"}
CLAIM = {"id": "C1", "text": "Wheel bolt torque 120 Nm", "kind": "spec",
         "src": "https://oem.example/manual", "tier": 1, "conf": "high"}


def dumps(obj, **changes):
    return json.dumps({**obj, **changes})


def doc_example(name):
    text = (BASE / "shared" / name).read_text(encoding="utf-8")
    return re.search(r"```json\n(.*?)```", text, re.S).group(1)


class ParseTests(unittest.TestCase):
    def test_doc_examples_are_valid(self):
        parse_brief(doc_example("delegation-brief.md"), "mechanic")
        parse_report(doc_example("output-formats.md"))

    def test_minimal_messages(self):
        self.assertEqual(parse_brief(dumps(BRIEF))["task"], "T3")
        self.assertEqual(parse_report(dumps(REPORT))["status"], "done")

    def test_rejects_prose_and_fences(self):
        for text in ["Here is my report: " + dumps(REPORT), "```json\n" + dumps(REPORT) + "\n```", "[]"]:
            with self.assertRaises(ProtocolError):
                parse_report(text)

    def test_rejects_unknown_and_missing_fields(self):
        with self.assertRaises(ProtocolError) as cm:
            parse_report(dumps({k: v for k, v in REPORT.items() if k != "next"}, extra=1))
        self.assertEqual(len(cm.exception.errors), 2)

    def test_needs_input_requires_questions(self):
        with self.assertRaises(ProtocolError):
            parse_report(dumps(REPORT, status="needs_input"))
        parse_report(dumps(REPORT, status="needs_input", open_questions=["Which engine?"]))

    def test_finding_needs_file_line(self):
        finding = {"severity": "major", "where": "garage/onix/repairs/p0301.md", "note": "x"}
        with self.assertRaises(ProtocolError):
            parse_report(dumps(REPORT, findings=[finding]))
        parse_report(dumps(REPORT, findings=[{**finding, "where": "garage/onix/repairs/p0301.md:12-14"}]))

    def test_brief_findings_reuse_report_definition(self):
        parse_brief(dumps(BRIEF, findings=[{"severity": "minor", "where": "a.py:1", "note": "n"}]))
        with self.assertRaises(ProtocolError):
            parse_brief(dumps(BRIEF, findings=[{"severity": "huge", "where": "a.py:1", "note": "n"}]))

    def test_brief_rejects_absolute_and_parent_paths(self):
        for bad in ["/etc", "../x"]:
            with self.assertRaises(ProtocolError):
                parse_brief(dumps(BRIEF, write=[bad]))

    def test_brief_target_must_match_subagent(self):
        with self.assertRaises(ProtocolError):
            parse_brief(dumps(BRIEF), "price-analyst")


class EvidenceTests(unittest.TestCase):
    """shared/evidence.md and shared/safety.md rules, enforced on every report."""

    def errors(self, *claims, **extra):
        with self.assertRaises(ProtocolError) as cm:
            parse_report(dumps(REPORT, claims=list(claims), **extra))
        return " ".join(cm.exception.errors)

    def test_sourced_and_unknown_claims_pass(self):
        unknown = {"id": "C2", "text": "Caliper bolt torque", "kind": "spec", "conf": "unknown"}
        parse_report(dumps(REPORT, claims=[CLAIM, unknown]))

    def test_claim_without_source_must_be_unknown(self):
        self.assertIn("needs src and tier", self.errors({k: v for k, v in CLAIM.items() if k != "src"}))

    def test_high_confidence_needs_tier_1(self):
        fact = {**CLAIM, "kind": "fact", "tier": 2}
        self.assertIn("high confidence needs a tier 1", self.errors(fact))
        parse_report(dumps(REPORT, claims=[{**fact, "conf": "medium"}]))

    def test_spec_needs_tier_1_even_at_low_confidence(self):
        self.assertIn("spec needs a tier 1", self.errors({**CLAIM, "tier": 2, "conf": "low"}))

    def test_tier_3_is_low_at_most(self):
        claim = {**CLAIM, "kind": "diagnosis", "tier": 3, "conf": "medium"}
        self.assertIn("tier 3", self.errors(claim))
        parse_report(dumps(REPORT, claims=[{**claim, "conf": "low"}]))

    def test_duplicate_ids(self):
        self.assertIn("duplicate", self.errors(CLAIM, CLAIM))

    def test_procedure_needs_safety_and_red_has_no_steps(self):
        step = {**CLAIM, "kind": "procedure", "text": "Support the car on jack stands"}
        self.assertIn("safety: required", self.errors(step))
        parse_report(dumps(REPORT, claims=[step], safety={"level": "amber", "hazards": ["car falling"]}))
        self.assertIn("red level", self.errors(step, safety={"level": "red"}))
        parse_report(dumps(REPORT, claims=[{**CLAIM, "kind": "fact"}], safety={"level": "red"}))

    def test_schema_rejects_bad_values(self):
        for bad in ({**CLAIM, "tier": 4}, {**CLAIM, "conf": "sure"}, {**CLAIM, "id": "X1"}):
            with self.assertRaises(ProtocolError):
                parse_report(dumps(REPORT, claims=[bad]))


class RoundTripTests(unittest.TestCase):
    def test_scope(self):
        self.assertTrue(in_scope("garage/onix/repairs/x.md", ["garage/onix/repairs/"]))
        self.assertTrue(in_scope("./garage/onix/prices/a.md", ["garage/onix/prices/"]))
        self.assertFalse(in_scope("garage/onix/repairsx/x.md", ["garage/onix/repairs"]))
        self.assertFalse(in_scope("garage/onix/repairs/../prices/x.md", ["garage/onix/repairs/"]))

    def test_consistent(self):
        self.assertEqual(check_round_trip(BRIEF, REPORT), [])

    def test_wrong_task_and_out_of_scope(self):
        problems = check_round_trip(BRIEF, {**REPORT, "task": "T4", "artifacts": ["garage/onix/prices/a.md"]})
        self.assertEqual(len(problems), 2)

    def test_read_only_agent_writes_nothing(self):
        self.assertTrue(check_round_trip({**BRIEF, "write": []}, REPORT))


class HookTests(unittest.TestCase):
    def pre(self, prompt, tool="Agent", agent="mechanic"):
        return check_delegation({"hook_event_name": "PreToolUse", "tool_name": tool,
                                 "tool_input": {"prompt": prompt, "subagent_type": agent}})

    def test_valid_brief_allowed(self):
        self.assertEqual(self.pre(dumps(BRIEF)), {})
        self.assertEqual(self.pre(dumps(BRIEF), tool="Task"), {})

    def test_free_text_brief_denied(self):
        out = self.pre("GOAL: diagnose the misfire")["hookSpecificOutput"]
        self.assertEqual(out["permissionDecision"], "deny")
        self.assertIn("delegation-brief.md", out["permissionDecisionReason"])

    def test_other_tools_ignored(self):
        self.assertEqual(self.pre("anything", tool="Read"), {})

    def test_invalid_report_blocked_once(self):
        event = {"hook_event_name": "SubagentStop", "stop_hook_active": False,
                 "last_assistant_message": "All done!"}
        self.assertEqual(check_report(event)["decision"], "block")
        self.assertEqual(check_report({**event, "stop_hook_active": True}), {})
        self.assertEqual(check_report({**event, "last_assistant_message": dumps(REPORT)}), {})

    def test_command_hook(self):
        out = io.StringIO()
        event = {"hook_event_name": "PreToolUse", "tool_name": "Agent",
                 "tool_input": {"prompt": "do it", "subagent_type": "price-analyst"}}
        run_command_hook(io.StringIO(json.dumps(event)), out)
        self.assertEqual(json.loads(out.getvalue())["hookSpecificOutput"]["permissionDecision"], "deny")


if __name__ == "__main__":
    unittest.main()
