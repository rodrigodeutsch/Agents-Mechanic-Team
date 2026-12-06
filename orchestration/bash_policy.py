"""Guards every subagent's Bash tool.

Two layers:
- A deny-list that applies to every agent with Bash, implementers included:
  git commands that skip hooks or destroy history and work (`--no-verify`,
  `push --force`, `reset --hard`, `clean -f`, hook path overrides). It searches
  the whole command, so chaining does not get around it.
- An optional allow-list, `bash_allow` in the agent's config.yaml, that restricts
  the agent to the listed commands (the reviewers and the debugger use it).

Neither the SDK's `tools` list nor a subagent's `tools` frontmatter accepts
patterns like `Bash(git diff *)`: listing Bash grants all of Bash. So the
allow-list is enforced with a PreToolUse hook:

- main.py registers `sdk_hook` on the orchestrator session; it sees every
  subagent's tool calls with `agent_type` set to the subagent's name.
- export_native.py puts this file as a command hook in the subagent's
  frontmatter: `python3 orchestration/bash_policy.py <agent>`. It reads the
  hook JSON on stdin and exits with code 2 to block the command.

Allow-list pattern syntax follows Claude Code permission rules: `*` matches any text, and
a trailing " *" also matches the bare command (`git diff *` matches `git diff`).
Commands that chain, pipe, redirect or substitute are always refused, because a
prefix match cannot vouch for the second half of `git diff; rm -rf .`.
"""
from __future__ import annotations

import json
import re
import sys

# Characters that let one Bash call run more than the matched command.
SHELL_META = re.compile(r"[;&|<>`$\n\r]|\(|\)")
# Commands no agent may run, with or without an allow-list: they skip the
# repository's hooks or throw away history and uncommitted work.
DENY = [
    (re.compile(r"\bgit\b[^;&|\n]*\s--no-verify\b"), "--no-verify skips the repository's git hooks"),
    (re.compile(r"\bgit\b[^;&|\n]*\scommit\b[^;&|\n]*\s-[a-zA-Z]*n[a-zA-Z]*(\s|$)"), "git commit -n skips the repository's git hooks"),
    (re.compile(r"\bgit\b[^;&|\n]*\spush\b[^;&|\n]*\s(--force(-with-lease)?(=\S*)?|-[a-zA-Z]*f[a-zA-Z]*|\+\S+)(\s|$)"),
     "force push rewrites shared history"),
    (re.compile(r"\bgit\b[^;&|\n]*\sreset\b[^;&|\n]*\s--hard\b"), "git reset --hard discards uncommitted work"),
    (re.compile(r"\bgit\b[^;&|\n]*\sclean\b[^;&|\n]*\s-[a-zA-Z]*f"), "git clean -f deletes untracked files"),
    (re.compile(r"core\.hooksPath"), "overriding core.hooksPath skips the repository's git hooks"),
    (re.compile(r"(^|\s)HUSKY=0\b"), "HUSKY=0 skips the repository's git hooks"),
]
# Flags that turn an allowed read-only tool into one that writes files.
WRITE_FLAGS = re.compile(r"(^|\s)--(output|fix|fix-dry-run|write|autofix)(=|\s|$)")


def _to_regex(pattern: str) -> re.Pattern:
    body = re.escape(pattern.strip()).replace(r"\*", ".*")
    if pattern.strip().endswith(" *"):
        # "git diff *" also matches plain "git diff".
        body = body[: -len(r"\ .*")] + r"(\s.*)?"
    return re.compile(rf"^{body}$", re.DOTALL)


def check(command: str, allow: list[str] | None) -> str | None:
    """Return None if the command is allowed, otherwise the reason it is not.

    `allow` None or empty: only the deny-list applies (agents without bash_allow).
    """
    cmd = command.strip()
    for pattern, reason in DENY:
        if pattern.search(cmd):
            return f"{reason}; not allowed for any agent"
    if not allow:
        return None
    if SHELL_META.search(cmd):
        return "chaining, pipes, redirects and substitutions are not allowed; run one command at a time"
    if WRITE_FLAGS.search(cmd):
        return "flags that write files (--output, --fix, --write) are not allowed for this agent"
    if any(_to_regex(p).match(cmd) for p in allow):
        return None
    return f"command not in this agent's bash_allow: {', '.join(allow)}"


def sdk_hook(policies: dict[str, list[str] | None]):
    """Build an Agent SDK PreToolUse callback for {agent_name: bash_allow or None}.

    List every subagent that has Bash: None means deny-list only."""

    async def hook(input_data, tool_use_id, context):
        agent = input_data.get("agent_type")
        if input_data.get("tool_name") != "Bash" or agent not in policies:
            return {}
        reason = check(input_data.get("tool_input", {}).get("command", ""), policies[agent])
        if reason is None:
            return {}
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": f"{agent}: {reason}",
            }
        }

    return hook


def main(argv: list[str]) -> int:
    """Command-hook entry point for native Claude Code. Fails closed."""
    if len(argv) != 2:
        print("usage: bash_policy.py <agent-name>", file=sys.stderr)
        return 2
    try:
        from loader import load_agent  # needs pyyaml

        allow = load_agent(argv[1], with_root=False)["bash_allow"]
        data = json.load(sys.stdin)
    except Exception as exc:  # noqa: BLE001 - any failure must block, not allow
        print(f"bash_policy: could not load policy for {argv[1]}: {exc}", file=sys.stderr)
        return 2
    if data.get("tool_name") != "Bash":
        return 0
    reason = check(data.get("tool_input", {}).get("command", ""), allow)
    if reason is None:
        return 0
    print(f"{argv[1]}: {reason}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
