"""MCP write gate: guards MCP tools that change something outside the run.

For this team that is mostly the car itself: clearing fault codes or running actuator
tests through an OBD-II server. A tool call `mcp__<server>__<tool>` on a server from
config/mcp.yaml is allowed when:
- the calling agent lists the server in its `mcp_servers`, and
- the tool matches one of the server's `read_tools` patterns (a read), or the agent has
  `mcp_write: true` AND the run was started with --allow-write (the human's explicit yes;
  TEAM_ALLOW_WRITE=1 for the native command hook).

Everything else is denied, so an unknown or new tool name fails closed. Tools from servers
not in config/mcp.yaml are left to Claude Code's own permissions.

- runner.build_options registers `sdk_hook` on the orchestrator session, which sees every
  subagent's tool calls with `agent_type` set.
- export_native.py adds `python3 orchestration/mcp_gate.py <agent>` as a command hook.
"""
from __future__ import annotations

import fnmatch
import json
import os
import sys


def split_tool(tool_name: str, servers: dict) -> tuple[str, str] | None:
    """(server, tool) when `tool_name` belongs to a server from config/mcp.yaml."""
    if not tool_name.startswith("mcp__"):
        return None
    server, sep, tool = tool_name[len("mcp__"):].partition("__")
    if not sep or server not in servers:
        return None
    return server, tool


def check(agent: str | None, tool_name: str, policy: dict | None, servers: dict,
          allow_write: bool) -> str | None:
    """None if allowed, otherwise the reason. `policy`: {"servers": [...], "write": bool}."""
    parts = split_tool(tool_name, servers)
    if parts is None:
        return None
    server, tool = parts
    if not policy or server not in policy.get("servers", []):
        return f"{agent or 'this session'} may not use the {server} MCP server"
    if any(fnmatch.fnmatchcase(tool, p) for p in servers[server]["read_tools"]):
        return None
    if not policy.get("write"):
        return f"{tool} on {server} is not a read, and this agent is read-only"
    if not allow_write:
        return (f"{tool} on {server} changes something outside the run: report needs_input naming "
                "the action; the human does it or reruns with --allow-write")
    return None


def sdk_hook(policies: dict[str, dict], servers: dict, allow_write: bool):
    """Agent SDK PreToolUse callback for {agent: {"servers": [...], "write": bool}}."""

    async def hook(input_data, tool_use_id, context):
        agent = input_data.get("agent_type")
        reason = check(agent, input_data.get("tool_name", ""), policies.get(agent), servers, allow_write)
        if reason is None:
            return {}
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": f"mcp gate: {reason}",
            }
        }

    return hook


def main(argv: list[str]) -> int:
    """Command-hook entry point for native Claude Code. Fails closed."""
    if len(argv) != 2:
        print("usage: mcp_gate.py <agent-name>", file=sys.stderr)
        return 2
    try:
        from loader import load_agent  # needs pyyaml
        from mcp_config import load_mcp

        a = load_agent(argv[1], with_root=False)
        policy = {"servers": a["mcp_servers"] or [], "write": a["mcp_write"]}
        servers = load_mcp()
        data = json.load(sys.stdin)
    except Exception as exc:  # noqa: BLE001 - any failure must block, not allow
        print(f"mcp_gate: could not load policy for {argv[1]}: {exc}", file=sys.stderr)
        return 2
    allow = os.environ.get("TEAM_ALLOW_WRITE") == "1"
    reason = check(argv[1], data.get("tool_name", ""), policy, servers, allow)
    if reason is None:
        return 0
    print(f"mcp gate: {reason}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
