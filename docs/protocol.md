# Agent message protocol

All agent-to-agent messages are strict JSON: one object, no prose, no code fences.

| Message | Direction | Prompt doc (loaded into agents) | Schema |
|---|---|---|---|
| Brief | orchestrator -> subagent, the whole `prompt` of the Agent call | `shared/delegation-brief.md` | `shared/schemas/brief.schema.json` |
| Report | subagent -> orchestrator, its final message | `shared/output-formats.md` | `shared/schemas/report.schema.json` |

Why JSON: briefs and reports are parsed by a program before a model reads them, fields can't be silently dropped, keys cost fewer tokens than labelled prose,, and the same `findings` object travels from the fact-checker's report into the fix-loop brief unchanged.

## Rules enforced

- Both messages validate against their schema (`additionalProperties: false`, `v: 1`).
- A brief's `to` matches the Agent call's `subagent_type`.
- A report's `task` echoes the brief's `task`; `needs_input` requires `open_questions`.
- Findings use `file:line` (or `file:start-end`).
- Evidence (`check_evidence()`, rules in `shared/evidence.md` and `shared/safety.md`): a claim that is not `unknown` names its source and tier; `high` confidence needs tier 1; a `spec` needs tier 1 at any confidence; tier 3 supports `low` at most; claim ids are unique; a `procedure` claim needs a `safety` level; a `red` level carries no `procedure` claims.
- `check_round_trip()` in `orchestration/protocol.py`: every report artifact is inside the brief's `write` prefixes. Read-only agents (`write: []`) produce no artifacts.

## Where it is enforced

- **VERIFY gate** (`orchestration/verify_gate.py`, Agent SDK only): a `PostToolUse` hook on the Agent tool reads each report; a `done` report with a `safety` level or a `spec`, `procedure`, `price` or `legal` claim must be followed by a `fact-checker` report, or the orchestrator's `Stop` is blocked once. A second stop ends the run marked `unverified`.

- **Agent SDK** (`orchestration/runner.py`, used by `main.py` and `evals.py`): `protocol.sdk_hooks()` adds a `PreToolUse` hook on the Agent tool that denies a delegation whose prompt is not a valid brief, with the errors, so the orchestrator resends it; and a `SubagentStop` hook that sends an invalid report back to the subagent once to fix.
- **Native Claude Code**: add the same checks as command hooks in `.claude/settings.json`:

  ```json
  {"hooks": {
    "PreToolUse": [{"matcher": "Agent|Task", "hooks": [{"type": "command", "command": "python3 orchestration/protocol.py hook"}]}],
    "SubagentStop": [{"hooks": [{"type": "command", "command": "python3 orchestration/protocol.py hook"}]}]
  }}
  ```
- **By hand**: `python orchestration/protocol.py brief|report FILE` (use `-` for stdin).
- **Tests**: `python -m unittest discover orchestration` also checks that the examples in the two prompt docs validate, so docs and schemas can't drift apart.

## Changing the protocol

Change the schema, the prompt doc example and the tests together. Bump `v` only for a breaking change.
