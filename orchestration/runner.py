"""Runs one orchestrator request through the Agent SDK and keeps what it cost.

Shared by main.py (one request) and evals.py (the cases in evals/cases.yaml).
The SDK is imported inside the functions so the rest of the package works without it.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable

from call_cap import CallCap
from loader import (BASE, active_agents, apply_profile, load_orchestrator, load_subagents, model_overrides,
                    profile_name, with_from_env)
from mcp_config import load_mcp, resolve
from protocol import sdk_hooks
from verify_gate import VerifyGate

# The subagent tool was called "Task" in older Claude Code versions.
AGENT_TOOL_NAMES = {"Agent", "Task"}


@dataclass
class RunRecord:
    """What one run did and cost. Every field is JSON-serializable."""

    agents_invoked: list[str] = field(default_factory=list)  # in call order, may repeat
    result: str | None = None
    subtype: str | None = None  # "success", "error_max_turns", "error_max_budget_usd", ...
    is_error: bool = False
    num_turns: int = 0
    duration_ms: int = 0
    total_cost_usd: float | None = None
    usage: dict[str, Any] = field(default_factory=dict)  # orchestrator tokens, API shape
    model_usage: dict[str, Any] = field(default_factory=dict)  # per model, includes subagents
    permission_denials: int = 0
    session_id: str | None = None
    # One entry per subagent report: {"agent", "status", "failed_checks"}; status "invalid"
    # when the report is not valid JSON. A quality signal for comparing model profiles.
    reports: list[dict[str, Any]] = field(default_factory=list)
    agent_call_ids: dict[str, str] = field(default_factory=dict)  # tool_use id -> agent
    # True when the run ended with checkable claims no fact-checker saw (verify_gate.py).
    unverified: bool = False

    @property
    def unique_agents(self) -> list[str]:
        return sorted(set(self.agents_invoked))

    def total_tokens(self) -> dict[str, int]:
        """Token totals across all models, so subagent usage is included."""
        keys = ("inputTokens", "outputTokens", "cacheReadInputTokens", "cacheCreationInputTokens")
        totals = {k: 0 for k in keys}
        for m in self.model_usage.values():
            for k in keys:
                totals[k] += int(m.get(k) or 0)
        return totals

    def report_stats(self) -> dict[str, int]:
        return {
            "reports": len(self.reports),
            "not_done": sum(r["status"] != "done" for r in self.reports),
            "failed_checks": sum(r["failed_checks"] for r in self.reports),
        }

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d.pop("agent_call_ids")
        d["report_stats"] = self.report_stats()
        d["unique_agents"] = self.unique_agents
        d["total_tokens"] = self.total_tokens()
        return d


def agent_calls(content: list[Any]) -> list[str]:
    """Return the subagent_type of every Agent tool call in a list of content blocks."""
    names = []
    for block in content or []:
        if getattr(block, "name", None) in AGENT_TOOL_NAMES:
            names.append((getattr(block, "input", None) or {}).get("subagent_type", "general-purpose"))
    return names


def tool_texts(content: Any) -> list[str]:
    """Text parts of a tool result, given as a string or a list of content blocks."""
    if isinstance(content, str):
        return [content]
    texts = []
    for block in content or []:
        text = block.get("text") if isinstance(block, dict) else getattr(block, "text", None)
        if text:
            texts.append(text)
    return texts


def summarize_report(agent: str, content: Any) -> dict[str, Any]:
    """Status and failed checks of a subagent's JSON report. The CLI may add its own text
    block (usage, agent id) to the Agent tool result, so each block is tried on its own."""
    from protocol import ProtocolError, parse_report
    for text in tool_texts(content):
        try:
            report = parse_report(text)
        except ProtocolError:
            continue
        failed = sum(not c.get("ok") for c in report.get("checks", []))
        return {"agent": agent, "status": report["status"], "failed_checks": failed}
    return {"agent": agent, "status": "invalid", "failed_checks": 0}


def optional(**fields) -> dict:
    """Drop unset fields so the SDK/CLI defaults apply."""
    return {k: v for k, v in fields.items() if v is not None}


MODES = ("with-approval", "autonomous")


def run_settings(mode: str, max_turns: int | None = None, max_budget_usd: float | None = None,
                 max_agent_calls: int | None = None, profile: str | None = None,
                 models: list[str] | None = None, request: str | None = None,
                 with_agents: list[str] | None = None, allow_write: bool = False) -> dict:
    """Plain settings for one run, without the SDK, so they can be tested offline.

    Every run starts at the orchestrator: it is the system prompt and the only agent with
    the Agent tool. Models come from agents/*/config.yaml, then the model profile
    (config/models.yaml), then the per-agent overrides (TEAM_MODEL_<AGENT> env vars,
    `models` as AGENT=MODEL). On-demand specialists (`on_demand` in config.yaml) join only
    when the request needs them or `with_agents`/TEAM_WITH names them
    (loader.active_agents). `allow_write` is the human's --allow-write: only then may agents
    with `mcp_write` call MCP tools that change something, such as clearing fault codes
    (orchestration/mcp_gate.py).
    """
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}")
    profile = profile_name(profile)
    with_agents = [*with_from_env(), *(with_agents or [])]
    subs = active_agents(load_subagents(), request, with_agents)
    team = apply_profile({"orchestrator": load_orchestrator(), **subs}, profile)
    orch = team.pop("orchestrator")
    subagents = team
    for name, model in model_overrides(models).items():
        if name == "orchestrator":
            orch = {**orch, "model": model}
        elif name in subagents:
            subagents[name] = {**subagents[name], "model": model}
    return {
        "mode": mode,
        "profile": profile,
        "orchestrator": orch,
        "subagents": subagents,
        "max_turns": max_turns if max_turns is not None else orch["max_turns"],
        "max_budget_usd": max_budget_usd,
        "max_agent_calls": max_agent_calls,
        "allow_write": allow_write,
    }


def build_options(cwd: Path = BASE, mode: str = "with-approval", max_turns: int | None = None,
                  max_budget_usd: float | None = None, max_agent_calls: int | None = None,
                  profile: str | None = None, models: list[str] | None = None,
                  request: str | None = None, with_agents: list[str] | None = None,
                  allow_write: bool = False, gate: VerifyGate | None = None,
                  resume: str | None = None):
    """The only place a run's SDK options are built: always the orchestrator, with its
    subagents, the protocol hooks, the VERIFY gate (`gate`, a new one if not given) and the
    optional limits."""
    from claude_agent_sdk import AgentDefinition, ClaudeAgentOptions, HookMatcher
    from bash_policy import sdk_hook
    import mcp_gate

    s = run_settings(mode, max_turns, max_budget_usd, max_agent_calls, profile, models,
                     request, with_agents, allow_write)
    orch, subagents = s["orchestrator"], s["subagents"]
    mcp = agent_mcp(subagents)
    agents = {
        name: AgentDefinition(
            description=a["description"],
            prompt=a["prompt"],
            tools=a["tools"] + [f"mcp__{n}__*" for n in mcp[name]],
            model=a["model"],
            **optional(maxTurns=a["max_turns"], effort=a["effort"],
                       mcpServers=[{n: c} for n, c in mcp[name].items()] or None),
        )
        for name, a in subagents.items()
    }
    # `tools` cannot hold patterns like Bash(git diff *), so the Bash deny-list
    # (every agent with Bash) and the per-agent allow-lists are enforced by a
    # session hook that also sees subagent calls.
    policies = {n: a["bash_allow"] for n, a in subagents.items() if "Bash" in a["tools"]}
    # JSON brief/report protocol (docs/protocol.md), then the optional limits.
    hooks = sdk_hooks()
    for event, matchers in (gate or VerifyGate()).sdk_hooks().items():
        hooks.setdefault(event, []).extend(matchers)
    pre_tool = hooks["PreToolUse"]
    if policies:
        pre_tool.append(HookMatcher(matcher="Bash", hooks=[sdk_hook(policies)]))
    # MCP tools that change something outside the run (config/mcp.yaml, mcp_gate.py).
    servers = load_mcp()
    if servers:
        gate = {n: {"servers": a["mcp_servers"] or [], "write": a["mcp_write"]} for n, a in subagents.items()}
        pre_tool.append(HookMatcher(matcher="mcp__.*", hooks=[mcp_gate.sdk_hook(gate, servers, s["allow_write"])]))
    if s["max_agent_calls"] is not None:
        pre_tool.append(HookMatcher(matcher="Agent|Task", hooks=[CallCap(s["max_agent_calls"]).sdk_hook()]))
    return ClaudeAgentOptions(
        system_prompt=orch["prompt"],
        agents=agents,
        allowed_tools=orch["tools"],
        model=orch["model"],
        cwd=str(cwd),
        **optional(
            max_turns=s["max_turns"],
            max_budget_usd=s["max_budget_usd"],
            effort=orch["effort"],
            resume=resume,
        ),
        hooks=hooks,
    )


def agent_mcp(subagents: dict[str, dict], env: dict | None = None) -> dict[str, dict]:
    """{agent: {server: expanded config}}. A server whose ${VAR}s are unset is left out with
    a warning on stderr, so a run without the device or account still answers from files and the web."""
    import sys
    out = {}
    for name, a in subagents.items():
        ready, missing = resolve(a.get("mcp_servers") or [], env)
        for server, unset in missing.items():
            print(f"[mcp] {name}: {server} left out, set {', '.join(unset)}", file=sys.stderr)
        out[name] = ready
    return out


def apply_message(record: RunRecord, message: Any) -> None:
    """Fold one SDK message into the record. Kept separate so it can be tested without the SDK."""
    kind = type(message).__name__
    if kind == "AssistantMessage":
        # Includes messages from inside subagents (parent_tool_use_id set), so nested
        # delegation is captured too.
        record.agents_invoked.extend(agent_calls(message.content))
        for block in message.content or []:
            if getattr(block, "name", None) in AGENT_TOOL_NAMES and getattr(block, "id", None):
                record.agent_call_ids[block.id] = (block.input or {}).get("subagent_type", "general-purpose")
    elif kind == "UserMessage":
        for block in message.content if isinstance(message.content, list) else []:
            agent = record.agent_call_ids.pop(getattr(block, "tool_use_id", None) or "", None)
            if agent:
                record.reports.append(summarize_report(agent, getattr(block, "content", None)))
    elif kind == "ResultMessage":
        record.result = message.result
        record.subtype = message.subtype
        record.is_error = bool(message.is_error)
        record.num_turns = message.num_turns
        record.duration_ms = message.duration_ms
        record.total_cost_usd = message.total_cost_usd
        record.usage = message.usage or {}
        record.model_usage = dict(message.model_usage or {})
        record.permission_denials = len(message.permission_denials or [])
        record.session_id = message.session_id


async def run_request(request: str, mode: str, cwd: Path = BASE,
                      max_turns: int | None = None, max_budget_usd: float | None = None,
                      on_message: Callable[[Any], None] | None = None,
                      max_agent_calls: int | None = None, profile: str | None = None,
                      models: list[str] | None = None,
                      with_agents: list[str] | None = None, allow_write: bool = False,
                      car: str | None = None, no_car: bool = False,
                      resume: str | None = None, conversation: str | None = None) -> RunRecord:
    """Run one request through the orchestrator. `mode` is with-approval or autonomous;
    the orchestrator receives it in the prompt. Cars in config/garage.yaml are synced to
    garage/<slug>/vehicle.md first, and the run's car (`car`, TEAM_CAR or the file's
    default; none with `no_car`) is named in the prompt (orchestration/garage.py).
    `resume` continues an earlier run's session (main.py --interactive): `request` is then
    the human's answer to that run's questions, and `conversation` (every message so far)
    picks the on-demand agents, so a specialist loaded by the first message stays loaded."""
    from claude_agent_sdk import query
    import garage as garage_config

    cars = garage_config.load_garage()
    slug = garage_config.pick_car(cars, car, no_car)
    garage_config.sync(cars, Path(cwd) / "garage")

    gate = VerifyGate()
    options = build_options(cwd, mode, max_turns, max_budget_usd, max_agent_calls, profile, models,
                            conversation or request, with_agents, allow_write, gate, resume)
    if resume:
        prompt = f"The human answers:\n{request}"
    else:
        prompt = f"Mode: {mode}\n\n{garage_config.request_prefix(slug, cars)}Request:\n{request}"
    record = RunRecord()
    async for message in query(prompt=prompt, options=options):
        apply_message(record, message)
        if on_message:
            on_message(message)
    record.unverified = gate.unverified
    return record


def format_usage(record: RunRecord) -> str:
    t = record.total_tokens()
    cost = "n/a" if record.total_cost_usd is None else f"${record.total_cost_usd:.4f}"
    return (
        f"cost={cost} turns={record.num_turns} time={record.duration_ms / 1000:.1f}s "
        f"in={t['inputTokens']} out={t['outputTokens']} "
        f"cache_read={t['cacheReadInputTokens']} cache_write={t['cacheCreationInputTokens']}"
    )
