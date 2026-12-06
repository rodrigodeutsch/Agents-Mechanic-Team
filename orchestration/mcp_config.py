"""MCP servers from config/mcp.yaml: validation, ${VAR} expansion and per-agent lookup.

No SDK dependency. runner.build_options gives each agent only the servers its
config.yaml lists (`mcp_servers`), and mcp_gate.py decides which tools are reads.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

import yaml

BASE = Path(__file__).resolve().parent.parent
MCP_CONFIG = BASE / "config" / "mcp.yaml"
VAR = re.compile(r"\$\{([A-Z0-9_]+)\}")
NAME = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")


def load_mcp(path: Path = MCP_CONFIG) -> dict[str, dict]:
    """{server name: {"read_tools": [...], "config": {...}}}, validated. Missing file: {}."""
    if not path.exists():
        return {}
    servers = (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("servers") or {}
    for name, s in servers.items():
        where = f"mcp.yaml {name}"
        if not NAME.match(name):
            # Hyphenated lowercase only: a double underscore would break mcp__<server>__<tool>.
            raise ValueError(f"{where}: name must be lowercase words joined by single hyphens")
        if not isinstance(s, dict) or set(s) - {"read_tools", "config"}:
            raise ValueError(f"{where}: set only read_tools and config")
        reads = s.get("read_tools")
        if not isinstance(reads, list) or not reads or not all(isinstance(p, str) and p for p in reads):
            raise ValueError(f"{where}: read_tools must be a non-empty list of patterns")
        cfg = s.get("config")
        if not isinstance(cfg, dict) or cfg.get("type") not in {"stdio", "http", "sse"}:
            raise ValueError(f"{where}: config.type must be stdio, http or sse")
        if cfg["type"] == "stdio" and not cfg.get("command"):
            raise ValueError(f"{where}: a stdio server needs a command")
        if cfg["type"] != "stdio" and not cfg.get("url"):
            raise ValueError(f"{where}: an http or sse server needs a url")
    return servers


def variables(value) -> set[str]:
    """Every ${VAR} named anywhere in a config value."""
    if isinstance(value, str):
        return set(VAR.findall(value))
    if isinstance(value, dict):
        return set().union(*(variables(v) for v in value.values())) if value else set()
    if isinstance(value, list):
        return set().union(*(variables(v) for v in value)) if value else set()
    return set()


def expand(value, env: dict):
    if isinstance(value, str):
        return VAR.sub(lambda m: env[m.group(1)], value)
    if isinstance(value, dict):
        return {k: expand(v, env) for k, v in value.items()}
    if isinstance(value, list):
        return [expand(v, env) for v in value]
    return value


def resolve(names: list[str], env: dict | None = None,
            servers: dict | None = None) -> tuple[dict[str, dict], dict[str, list[str]]]:
    """({name: expanded config} for servers whose variables are set, {name: missing vars})."""
    env = os.environ if env is None else env
    servers = load_mcp() if servers is None else servers
    ready, missing = {}, {}
    for name in names:
        cfg = servers[name]["config"]
        unset = sorted(v for v in variables(cfg) if not env.get(v))
        if unset:
            missing[name] = unset
        else:
            ready[name] = expand(cfg, env)
    return ready, missing
