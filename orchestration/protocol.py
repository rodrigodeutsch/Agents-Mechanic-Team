"""JSON protocol for agent-to-agent messages.

Two message types, both strict JSON objects with no text around them:
  brief  - orchestrator -> subagent, the whole `prompt` of an Agent call
  report - subagent -> orchestrator, the subagent's final message

Schemas live in shared/schemas/; the prompts describe them in shared/delegation-brief.md
and shared/output-formats.md. This module validates messages and provides Agent SDK
hooks that enforce the protocol at runtime:
  PreToolUse(Agent)  denies a delegation whose prompt is not a valid brief
  SubagentStop       sends an invalid report back to the subagent once to fix

Reports also pass the evidence rules in `check_evidence` (shared/evidence.md): every
claim names a source unless it is "unknown", high confidence needs a tier 1 source,
specs need tier 1, and a red safety level carries no procedure.

CLI:
  python orchestration/protocol.py brief FILE|-     validate a brief
  python orchestration/protocol.py report FILE|-    validate a report
  python orchestration/protocol.py hook             Claude Code command hook (stdin -> stdout)
"""
from __future__ import annotations

import json
import sys
from functools import lru_cache
from pathlib import Path
from typing import Any

BASE = Path(__file__).resolve().parent.parent
SCHEMAS = BASE / "shared" / "schemas"
AGENT_TOOL_NAMES = {"Agent", "Task"}  # "Task" in older Claude Code versions
KINDS = ("brief", "report")


class ProtocolError(ValueError):
    """A message that does not follow the protocol. `errors` lists every problem."""

    def __init__(self, kind: str, errors: list[str]):
        self.kind = kind
        self.errors = errors
        super().__init__(f"invalid {kind}: " + "; ".join(errors))


@lru_cache(maxsize=None)
def _validator(kind: str):
    from jsonschema import Draft202012Validator
    from referencing import Registry, Resource

    schemas = {k: json.loads((SCHEMAS / f"{k}.schema.json").read_text(encoding="utf-8")) for k in KINDS}
    registry = Registry().with_resources(
        (s["$id"], Resource.from_contents(s)) for s in schemas.values()
    )
    return Draft202012Validator(schemas[kind], registry=registry)


def parse(text: str, kind: str) -> dict[str, Any]:
    """Parse and validate one message. Strict: the text must be a single JSON object."""
    if kind not in KINDS:
        raise ValueError(f"unknown kind {kind!r}")
    stripped = (text or "").strip()
    if stripped.startswith("```"):
        raise ProtocolError(kind, ["send raw JSON without code fences"])
    try:
        msg = json.loads(stripped)
    except json.JSONDecodeError as e:
        raise ProtocolError(kind, [f"not a single JSON object ({e.msg} at line {e.lineno} col {e.colno})"]) from None
    if not isinstance(msg, dict):
        raise ProtocolError(kind, ["top level must be a JSON object"])
    errors = [
        f"{'/'.join(map(str, e.absolute_path)) or '(root)'}: {e.message}"
        for e in sorted(_validator(kind).iter_errors(msg), key=lambda e: list(map(str, e.absolute_path)))
    ]
    if errors:
        raise ProtocolError(kind, errors)
    return msg


def parse_brief(text: str, subagent_type: str | None = None) -> dict[str, Any]:
    brief = parse(text, "brief")
    if subagent_type and brief["to"] != subagent_type:
        raise ProtocolError("brief", [f"to: {brief['to']!r} does not match subagent_type {subagent_type!r}"])
    return brief


def parse_report(text: str) -> dict[str, Any]:
    report = parse(text, "report")
    errors = check_evidence(report)
    if errors:
        raise ProtocolError("report", errors)
    return report


def check_evidence(report: dict[str, Any]) -> list[str]:
    """Evidence rules the schema cannot express (shared/evidence.md, shared/safety.md)."""
    errors, seen = [], set()
    claims = report.get("claims", [])
    for c in claims:
        cid, conf, tier, kind = c["id"], c["conf"], c.get("tier"), c["kind"]
        if cid in seen:
            errors.append(f"claims/{cid}: duplicate id")
        seen.add(cid)
        if conf == "unknown":
            continue
        if not c.get("src") or tier is None:
            errors.append(f"claims/{cid}: a {conf}-confidence claim needs src and tier; "
                          "without a source say conf unknown")
            continue
        if conf == "high" and tier != 1:
            errors.append(f"claims/{cid}: high confidence needs a tier 1 source")
        if kind == "spec" and tier != 1:
            errors.append(f"claims/{cid}: a spec needs a tier 1 source (OEM or official); "
                          "otherwise conf unknown")
        if tier == 3 and conf != "low":
            errors.append(f"claims/{cid}: a tier 3 source supports low confidence at most")
    procedures = [c["id"] for c in claims if c["kind"] == "procedure"]
    safety = report.get("safety")
    if procedures and not safety:
        errors.append("safety: required when claims include a procedure")
    if safety and safety["level"] == "red" and procedures:
        errors.append(f"safety: red level gives no procedure steps ({', '.join(procedures)}); "
                      "explain the risk and refer to a professional")
    return errors


def in_scope(path: str, prefixes: list[str]) -> bool:
    p = path[2:] if path.startswith("./") else path
    if p.startswith("/") or ".." in p.split("/"):
        return False
    return any(p == pre.rstrip("/") or p.startswith(pre.rstrip("/") + "/") for pre in prefixes)


def check_round_trip(brief: dict[str, Any], report: dict[str, Any]) -> list[str]:
    """Problems between a brief and the report that answers it (empty list = consistent)."""
    problems = []
    if report["task"] != brief["task"]:
        problems.append(f"report task {report['task']!r} does not answer brief task {brief['task']!r}")
    outside = [a for a in report.get("artifacts", []) if not in_scope(a, brief["write"])]
    if outside:
        problems.append(f"artifacts outside the brief's write scope {brief['write']}: {outside}")
    return problems


# --- Agent SDK hooks -------------------------------------------------------

def _deny(reason: str) -> dict[str, Any]:
    return {"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "deny",
        "permissionDecisionReason": reason,
    }}


def check_delegation(hook_input: dict[str, Any]) -> dict[str, Any]:
    """PreToolUse on the Agent tool: the prompt must be a valid brief for that subagent."""
    if hook_input.get("tool_name") not in AGENT_TOOL_NAMES:
        return {}
    tool_input = hook_input.get("tool_input") or {}
    try:
        parse_brief(tool_input.get("prompt", ""), tool_input.get("subagent_type"))
    except ProtocolError as e:
        return _deny(f"{e}. Resend the delegation as a brief per shared/delegation-brief.md.")
    return {}


def check_report(hook_input: dict[str, Any]) -> dict[str, Any]:
    """SubagentStop: the final message must be a valid report. Blocks once, then lets it through."""
    if hook_input.get("stop_hook_active"):
        return {}  # already sent back once; avoid a loop, the orchestrator sees the bad report
    text = hook_input.get("last_assistant_message")
    if text is None:
        return {}  # older CLI without the field: nothing to check
    try:
        parse_report(text)
    except ProtocolError as e:
        return {"decision": "block",
                "reason": f"{e}. Reply with only the JSON report per shared/output-formats.md."}
    return {}


def sdk_hooks() -> dict[str, list]:
    """Hooks for ClaudeAgentOptions(hooks=...)."""
    from claude_agent_sdk import HookMatcher

    async def pre(hook_input, _tool_use_id, _context):
        return check_delegation(hook_input)

    async def sub_stop(hook_input, _tool_use_id, _context):
        return check_report(hook_input)

    return {
        "PreToolUse": [HookMatcher(matcher="|".join(sorted(AGENT_TOOL_NAMES)), hooks=[pre])],
        "SubagentStop": [HookMatcher(hooks=[sub_stop])],
    }


def run_command_hook(stdin=sys.stdin, stdout=sys.stdout) -> int:
    """Claude Code command hook: reads the hook event on stdin, prints the decision JSON."""
    event = json.load(stdin)
    name = event.get("hook_event_name")
    out = check_delegation(event) if name == "PreToolUse" else check_report(event) if name == "SubagentStop" else {}
    if out:
        json.dump(out, stdout)
    return 0


def main(argv: list[str]) -> int:
    if argv[:1] == ["hook"]:
        return run_command_hook()
    if len(argv) != 2 or argv[0] not in KINDS:
        print(__doc__, file=sys.stderr)
        return 2
    text = sys.stdin.read() if argv[1] == "-" else Path(argv[1]).read_text(encoding="utf-8")
    try:
        parse_report(text) if argv[0] == "report" else parse(text, argv[0])
    except ProtocolError as e:
        print("\n".join(e.errors), file=sys.stderr)
        return 1
    print(f"valid {argv[0]}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
