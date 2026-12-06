Your final message is one JSON object and nothing else: no prose, no code fences. Schema: `shared/schemas/report.schema.json`. An invalid report is sent back to you to fix.

```json
{"v":1,"task":"T1","status":"done",
 "summary":"Misfire on cylinder 1: ignition coil most likely; swap test first.",
 "artifacts":["garage/onix-2019/repairs/p0301-misfire.md"],
 "checks":[{"cmd":"python3 tools/dtc.py P0301","ok":true,"out":"P0301: powertrain, generic (SAE), ignition system or misfire"}],
 "claims":[
  {"id":"C1","text":"P0301 means cylinder 1 misfire detected","kind":"diagnosis","src":"https://example.org/p0301","tier":2,"conf":"medium"},
  {"id":"C2","text":"Spark plug torque for this engine","kind":"spec","conf":"unknown"}],
 "safety":{"level":"green","hazards":["hot engine: let it cool"]},
 "next":"fact-checker: verify C1"}
```

- `v`: always 1. `task`: copied from the brief.
- `status`: `done`, `blocked` (say why in `summary`) or `needs_input` (requires `open_questions`). When information is missing, use `needs_input`; do not fill gaps with assumptions.
- `summary`: up to 5 lines. The orchestrator reads the artifacts, not your reasoning.
- `artifacts`: files you created or changed, all inside the brief's `write`.
- `checks`: commands you actually ran and their real result. Never list a check you did not run.
- `claims`: the facts your answer rests on, per `shared/evidence.md`. Each id matches the `[C1]` tag in your artifact.
- `safety`: required when a claim is a `procedure`; levels in `shared/safety.md`.
- `findings` (fact-checker): `{"severity":"blocker|major|minor|info","where":"file:line","note":"claim id, what and why","suggestion":"fix"}`.
- `open_questions`: questions that block or affect the result. `next`: suggested next step for the orchestrator.

Omit arrays that would be empty.
