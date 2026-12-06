"""VERIFY gate in code: the orchestrator cannot finish while a report with checkable
claims has not been followed by a fact-checker report (workflows/automotive.md).

A report needs a check when its status is `done` and it has a `safety` level or a claim
of kind spec, procedure, price or legal. A later fact-checker report clears it; what the
orchestrator does with the findings is its fix loop. The orchestrator's Stop is blocked
once with the reason; if it stops again anyway, the run is marked `unverified` so main.py
can warn the human.

- runner.build_options registers `post_agent` (PostToolUse on the Agent tool, which carries
  the subagent type and its report) and `stop` (Stop) on the orchestrator session.
- Native Claude Code: not wired; the main session follows the workflow's rule.
"""
from __future__ import annotations

from typing import Any

from protocol import ProtocolError, parse_report

CHECKER = "fact-checker"
CHECKED_KINDS = {"spec", "procedure", "price", "legal"}
AGENT_TOOL_NAMES = {"Agent", "Task"}


def texts(response: Any) -> list[str]:
    """Text parts of an Agent tool response: a string, a list of blocks or {"content": [...]}."""
    if isinstance(response, str):
        return [response]
    if isinstance(response, dict):
        if isinstance(response.get("result"), str):
            return [response["result"]]
        return texts(response.get("content"))
    out = []
    for block in response or []:
        text = block.get("text") if isinstance(block, dict) else getattr(block, "text", None)
        if isinstance(text, str):
            out.append(text)
    return out


def needs_check(report: dict) -> bool:
    if report["status"] != "done":
        return False
    return "safety" in report or any(c["kind"] in CHECKED_KINDS for c in report.get("claims", []))


class VerifyGate:
    def __init__(self):
        self.pending: list[str] = []  # "agent:task" of reports waiting for a check
        self.unverified = False

    def record(self, agent: str | None, response: Any) -> None:
        for text in texts(response):
            try:
                report = parse_report(text)
            except ProtocolError:
                continue
            if agent == CHECKER:
                self.pending.clear()
            elif needs_check(report):
                self.pending.append(f"{agent}:{report['task']}")
            return

    def on_stop(self, stop_hook_active: bool) -> str | None:
        """None to let the run end, otherwise the reason to keep it going."""
        if not self.pending:
            return None
        if stop_hook_active:
            self.unverified = True
            return None
        return (f"VERIFY gate: {', '.join(self.pending)} carry specs, procedures, prices, legal "
                f"claims or a safety level and were not fact-checked. Call {CHECKER} with those "
                "artifacts and claim ids before the final answer (workflows/automotive.md).")

    def sdk_hooks(self) -> dict[str, list]:
        from claude_agent_sdk import HookMatcher

        async def post_agent(input_data, tool_use_id, context):
            if input_data.get("tool_name") in AGENT_TOOL_NAMES:
                agent = (input_data.get("tool_input") or {}).get("subagent_type")
                self.record(agent, input_data.get("tool_response"))
            return {}

        async def stop(input_data, tool_use_id, context):
            reason = self.on_stop(bool(input_data.get("stop_hook_active")))
            return {"decision": "block", "reason": reason} if reason else {}

        return {
            "PostToolUse": [HookMatcher(matcher="Agent|Task", hooks=[post_agent])],
            "Stop": [HookMatcher(hooks=[stop])],
        }
