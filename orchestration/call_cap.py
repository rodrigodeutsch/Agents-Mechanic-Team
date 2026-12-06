"""Hard cap on subagent calls per run, enforced by a PreToolUse hook.

The orchestrator's task sizing (agents/orchestrator/CLAUDE.md) sets a call budget in
the prompt; `--max-agent-calls` makes it a limit the model cannot talk its way past.
Once the cap is reached, further Agent calls are denied with a reason the orchestrator
sees, so it can finish with what it has or ask the human.

`reserved` gives named agents their own quota outside the cap (unused by default).
"""
from __future__ import annotations

AGENT_TOOL_NAMES = {"Agent", "Task"}  # "Task" in older Claude Code versions


def _count(value, what: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise ValueError(f"{what} must be an integer >= 0")
    return value


class CallCap:
    def __init__(self, limit: int, reserved: dict[str, int] | None = None):
        self.limit = _count(limit, "max_agent_calls")
        self.reserved = {n: _count(v, f"reserved calls for {n}") for n, v in (reserved or {}).items()}
        self.calls = 0
        self.reserved_calls = {n: 0 for n in self.reserved}

    def check(self, tool_name: str, subagent: str | None = None) -> str | None:
        """Count one tool call. Return None to allow it, or the reason to deny it."""
        if tool_name not in AGENT_TOOL_NAMES:
            return None
        if subagent in self.reserved:
            if self.reserved_calls[subagent] >= self.reserved[subagent]:
                return (f"{subagent} has {self.reserved[subagent]} reserved call(s) per run and "
                        "they are used. Finish and report.")
            self.reserved_calls[subagent] += 1
            return None
        if self.calls >= self.limit:
            return (f"agent call cap reached ({self.limit} per run). Do the remaining work "
                    "yourself if it is within your tools, or finish and report what is left.")
        self.calls += 1
        return None

    def sdk_hook(self):
        """Agent SDK PreToolUse callback."""

        async def hook(input_data, tool_use_id, context):
            subagent = (input_data.get("tool_input") or {}).get("subagent_type")
            reason = self.check(input_data.get("tool_name", ""), subagent)
            if reason is None:
                return {}
            return {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "deny",
                    "permissionDecisionReason": reason,
                }
            }

        return hook
