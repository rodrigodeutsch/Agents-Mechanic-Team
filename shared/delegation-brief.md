Every delegation is one JSON object and nothing else: it is the whole `prompt` of the Agent call. Schema: `shared/schemas/brief.schema.json`. A hook rejects a brief that does not validate.

```json
{"v":1,"run":"onix-misfire","task":"T1","to":"mechanic",
 "goal":"Rank the likely causes of P0301 with rough idle and give a test plan",
 "context":["garage/onix-2019/vehicle.md"],
 "outputs":[{"path":"garage/onix-2019/repairs/p0301-misfire.md","format":"diagnosis + test plan"}],
 "write":["garage/onix-2019/repairs/"],
 "limits":["no procedure for red-level work"],
 "done_when":["every claim tagged and sourced, or marked unknown"],
 "budget":25}
```

- `v`: always 1. `run`: a short slug for this request. `task`: id unique in the run (`T1`, `T2`...); the report echoes it.
- `to`: the subagent name, same as the Agent call's `subagent_type`.
- `goal`: one sentence on what must exist at the end. One goal per brief.
- `context`: paths to read first, always `garage/<car>/vehicle.md` when there is a car. Paths only, never pasted content.
- `inputs`: other files to read. `outputs`: files to produce, with the expected format.
- `write`: path prefixes the agent may edit, inside its ownership row; `[]` for the fact-checker.
- `limits`: what NOT to do. `sources` (optional): sources to prefer or avoid.
- `done_when`: verifiable checks. `budget`: maximum tool calls.
- `findings` (fix loop only): the fact-checker's finding objects copied verbatim.

Omit optional fields that would be empty. Paths are relative to the repository root.
