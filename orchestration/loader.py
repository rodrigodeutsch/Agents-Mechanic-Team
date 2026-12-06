"""Loads the agents from the agents/<name>/ folders (CLAUDE.md + config.yaml).

Does not depend on the SDK: returns plain dictionaries. The caller decides how to
turn them into an AgentDefinition (main.py) or native files (export_native.py).
"""
from pathlib import Path
import os
import re
import yaml

BASE = Path(__file__).resolve().parent.parent
AGENTS_DIR = BASE / "agents"
IMPORT_LINE = re.compile(r"^@(\S+\.md)\s*$")
EFFORT_LEVELS = {"low", "medium", "high", "xhigh", "max"}
MODEL_ALIASES = {"haiku", "sonnet", "opus", "inherit"}
PLACEHOLDER = re.compile(r"<[^<>]*\be\.g\.[^<>]*>")
CONTEXT_HEADING = "## Project context"
OWNERSHIP_HEADING = "## File ownership"


def expand_imports(text: str, depth: int = 0) -> str:
    """Replace lines containing only `@path.md` with the file's content.

    Imports do not reduce context cost: the content is loaded along with the file.
    """
    if depth > 3:
        raise RuntimeError("Imports nested too deeply")
    out = []
    for line in text.splitlines():
        m = IMPORT_LINE.match(line)
        if m:
            target = BASE / m.group(1)
            out.append(expand_imports(target.read_text(encoding="utf-8"), depth + 1))
        else:
            out.append(line)
    return "\n".join(out)


def split_sections(text: str) -> list[tuple[str, list[str]]]:
    """Split markdown into (`## heading` line or "", body lines) chunks."""
    sections: list[tuple[str, list[str]]] = [("", [])]
    for line in text.splitlines():
        if line.startswith("## "):
            sections.append((line, []))
        else:
            sections[-1][1].append(line)
    return sections


def trim_project_context(lines: list[str]) -> list[str]:
    """Drop context lines whose value is still an unfilled `<e.g. ...>` placeholder."""
    return [l for l in lines if not PLACEHOLDER.search(l)]


def owner_rows(lines: list[str], agent: str) -> list[str]:
    """Keep the ownership table header plus the rows that name `agent`."""
    table = [l for l in lines if l.startswith("|")]
    rows = [
        r for r in table[2:]
        if agent in (c.strip() for c in r.strip("|").split("|")[0].split(","))
    ]
    if not rows:
        return ["", "Your role owns no paths here: edit only the artifacts the table above assigns you.", ""]
    return [""] + table[:2] + rows + [""]


def scope_root(text: str, agent: str) -> str:
    """Root CLAUDE.md trimmed to what `agent` needs.

    Unfilled Project context placeholders are dropped (the whole section if none is
    filled). Subagents get only their own ownership row; the orchestrator keeps the
    full table because it plans parallel work across scopes.
    """
    out = []
    for heading, lines in split_sections(text):
        if heading.startswith(CONTEXT_HEADING):
            lines = trim_project_context(lines)
            if not any(l.strip() for l in lines):
                continue
        elif heading.startswith(OWNERSHIP_HEADING) and agent != "orchestrator":
            heading, lines = "## Files you may edit", owner_rows(lines, agent)
        out.extend(([heading] if heading else []) + lines)
    return "\n".join(out).strip() + "\n"


def load_agent(name: str, with_root: bool = True) -> dict:
    folder = AGENTS_DIR / name
    cfg = yaml.safe_load((folder / "config.yaml").read_text(encoding="utf-8"))
    body = expand_imports((folder / "CLAUDE.md").read_text(encoding="utf-8"))
    if with_root:
        root = expand_imports((BASE / "CLAUDE.md").read_text(encoding="utf-8"))
        body = scope_root(root, name) + "\n---\n\n" + body
    return {
        "name": name,
        "description": cfg["description"],
        "prompt": body,
        "tools": cfg["tools"],
        "model": cfg["model"],
        **_limits(name, cfg),
    }


def valid_model(model) -> bool:
    """An alias the SDK and Claude Code resolve to the latest model, or a full model id."""
    return isinstance(model, str) and (model in MODEL_ALIASES or model.startswith("claude-"))


def _limits(name: str, cfg: dict) -> dict:
    """Validate and return max_turns, effort and bash_allow (all optional)."""
    if "model" in cfg and not valid_model(cfg["model"]):
        raise ValueError(f"{name}: model must be one of {sorted(MODEL_ALIASES)} or a claude-* id")
    max_turns = cfg.get("max_turns")
    if max_turns is not None and (not isinstance(max_turns, int) or max_turns < 1):
        raise ValueError(f"{name}: max_turns must be a positive integer")
    effort = cfg.get("effort")
    if effort is not None and effort not in EFFORT_LEVELS:
        raise ValueError(f"{name}: effort must be one of {sorted(EFFORT_LEVELS)}")
    bash_allow = cfg.get("bash_allow")
    if bash_allow is not None:
        if "Bash" not in cfg["tools"]:
            raise ValueError(f"{name}: bash_allow is set but Bash is not in tools")
        if not bash_allow or not all(isinstance(p, str) and p.strip() for p in bash_allow):
            raise ValueError(f"{name}: bash_allow must be a non-empty list of command patterns")
    on_demand = cfg.get("on_demand")
    if on_demand is not None and (
        not isinstance(on_demand, list) or not on_demand
        or not all(isinstance(w, str) and w.strip() and w == w.lower() for w in on_demand)
    ):
        raise ValueError(f"{name}: on_demand must be a non-empty list of lowercase keywords")
    mcp_servers = cfg.get("mcp_servers")
    if mcp_servers is not None:
        from mcp_config import load_mcp
        known = load_mcp()
        if not isinstance(mcp_servers, list) or not mcp_servers or set(mcp_servers) - set(known):
            raise ValueError(f"{name}: mcp_servers must be a non-empty list of servers from config/mcp.yaml")
    mcp_write = cfg.get("mcp_write", False)
    if not isinstance(mcp_write, bool) or (mcp_write and not mcp_servers):
        raise ValueError(f"{name}: mcp_write must be true or false, and needs mcp_servers")
    return {"max_turns": max_turns, "effort": effort, "bash_allow": bash_allow, "on_demand": on_demand,
            "mcp_servers": mcp_servers, "mcp_write": mcp_write}


def load_all(with_root: bool = True) -> dict:
    names = sorted(p.name for p in AGENTS_DIR.iterdir() if p.is_dir())
    return {n: load_agent(n, with_root) for n in names}


def load_orchestrator() -> dict:
    return load_agent("orchestrator")


def load_subagents() -> dict:
    """Every agent but the orchestrator. Only the orchestrator may delegate."""
    subagents = {n: a for n, a in load_all().items() if n != "orchestrator"}
    for n, a in subagents.items():
        if "Agent" in a["tools"] or "Task" in a["tools"]:
            raise ValueError(f"{n}: only the orchestrator may have the Agent tool")
    return subagents


SPEC_PATH = re.compile(r"garage/[\w./-]+\.md")


def request_text(request: str | None, base: Path = BASE) -> str:
    """The request plus the text of any existing garage file it names, lowercased, for keyword matching."""
    if not request:
        return ""
    parts = [request]
    for rel in SPEC_PATH.findall(request):
        path = (base / rel).resolve()
        if path.is_file() and base.resolve() in path.parents:
            parts.append(path.read_text(encoding="utf-8"))
    return "\n".join(parts).lower()


def active_agents(agents: dict[str, dict], request: str | None = None,
                  with_agents: list[str] | None = None, base: Path = BASE) -> dict[str, dict]:
    """Drop on-demand specialists the run does not need, so their descriptions stay out of
    the orchestrator's context. One is kept when it is named in `with_agents` (--with,
    TEAM_WITH) or one of its `on_demand` keywords appears as a whole word in the request
    or in a garage file the request names."""
    with_agents = set(with_agents or [])
    unknown = with_agents - set(agents)
    if unknown:
        raise ValueError(f"--with: unknown agents {sorted(unknown)}")
    text = request_text(request, base)
    def needed(name: str, a: dict) -> bool:
        words = a.get("on_demand")
        if not words or name in with_agents:
            return True
        return any(re.search(rf"(?<![\w-]){re.escape(w)}(?![\w-])", text) for w in words)
    return {n: a for n, a in agents.items() if needed(n, a)}


def with_from_env(env: dict | None = None) -> list[str]:
    """On-demand agents forced on by the TEAM_WITH env var (comma-separated)."""
    env = os.environ if env is None else env
    return [n.strip() for n in env.get("TEAM_WITH", "").split(",") if n.strip()]


MODELS_CONFIG = BASE / "config" / "models.yaml"
PROFILE_KEYS = {"model", "effort"}


def agent_names() -> set[str]:
    return {p.name for p in AGENTS_DIR.iterdir() if p.is_dir()}


def load_profiles(path: Path = MODELS_CONFIG) -> dict:
    """Model profiles from config/models.yaml, validated: {"default": name, "profiles": {...}}."""
    cfg = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    profiles = {n: e or {} for n, e in (cfg.get("profiles") or {}).items()}
    if cfg.get("default") not in profiles:
        raise ValueError("models.yaml: default must name one of the profiles")
    known = agent_names() | {"*"}
    for pname, entries in profiles.items():
        for agent, values in entries.items():
            where = f"models.yaml {pname}.{agent}"
            if agent not in known:
                raise ValueError(f"{where}: unknown agent")
            if not isinstance(values, dict) or not values or set(values) - PROFILE_KEYS:
                raise ValueError(f"{where}: set only {sorted(PROFILE_KEYS)}")
            if values.get("effort") is not None:
                _limits(where, {"tools": [], "effort": values["effort"]})
            if "model" in values:
                _limits(where, {"tools": [], "model": values["model"]})
    return {"default": cfg["default"], "profiles": profiles}


def profile_name(name: str | None = None, path: Path = MODELS_CONFIG) -> str:
    """--profile flag, else the TEAM_PROFILE env var, else the file's default."""
    cfg = load_profiles(path)
    name = name or os.environ.get("TEAM_PROFILE") or cfg["default"]
    if name not in cfg["profiles"]:
        raise ValueError(f"unknown profile {name!r}; choose from {sorted(cfg['profiles'])}")
    return name


def apply_profile(agents: dict[str, dict], name: str, path: Path = MODELS_CONFIG) -> dict:
    """Agents with the profile's model and effort applied ("*" first, then the agent's entry)."""
    profile = load_profiles(path)["profiles"][name]
    out = {}
    for n, a in agents.items():
        a = dict(a)
        for key in ("*", n):
            a.update(profile.get(key, {}))
        out[n] = a
    return out


def model_overrides(flags: list[str] | None = None, env: dict | None = None) -> dict[str, str]:
    """Per-agent models from TEAM_MODEL_<AGENT> env vars, then `agent=model` flags (win)."""
    env = os.environ if env is None else env
    names = agent_names()
    out = {}
    for n in sorted(names):
        value = env.get("TEAM_MODEL_" + n.upper().replace("-", "_"))
        if value:
            out[n] = value
    for flag in flags or []:
        agent, sep, model = flag.partition("=")
        if not sep or agent not in names:
            raise ValueError(f"--model {flag!r}: use AGENT=MODEL with a known agent")
        out[agent] = model
    for agent, model in out.items():
        if not valid_model(model):
            raise ValueError(f"{agent}: model must be one of {sorted(MODEL_ALIASES)} or a claude-* id")
    return out
