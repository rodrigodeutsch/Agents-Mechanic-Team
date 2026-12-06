# Agents Mechanic Team

A multi-agent automotive team on Claude, for owners who want factual answers and to repair their own car with confidence: Brazilian prices (FIPE, listings, parts), diagnosis from symptoms and fault codes, DIY repair guides with safety levels, maintenance plans, used-car checks and paperwork (IPVA, licensing, recalls).

The runtime (orchestrator, JSON protocol, model profiles, on-demand agents, offline tests) comes from [claude-agents-dev-team](https://github.com/rodrigodeutsch/claude-agents-dev-team). Design and source choices: `research/automotive-team-survey.md`.

## How it avoids made-up answers

- **Vehicle first.** No diagnosis, price or procedure until make, model, year, version, engine, fuel, transmission and mileage are known. Your own cars live in `config/garage.yaml` (git-ignored), validated and synced to `garage/<car>/vehicle.md` on every run; for any other car the team asks instead of guessing.
- **Every fact is a claim with a source.** Reports list each claim with its kind, source, source tier (1 official or OEM, 2 reputable, 3 forum) and confidence. `orchestration/protocol.py` rejects a sourced claim without a tier, high confidence without a tier 1 source, any spec (torque, capacity, fluid standard) without a tier 1 source, and tier 3 above low confidence. "Unknown" is a valid answer.
- **An independent fact-checker** re-opens the sources of every spec, procedure, price and legal claim before the answer reaches you. `orchestration/verify_gate.py` blocks the run from finishing until it has; if the orchestrator ends anyway, `main.py` warns that the answer is unverified.
- **Safety levels.** Green, amber (tools, jack stands, tier 1 specs) or red (airbags, high voltage, fuel lines, AC refrigerant, spring compression): red work gets the risk and a referral, never steps, and the protocol rejects a red report that carries steps.

## Who talks to whom

```mermaid
flowchart LR
    H([You]) <--> O[orchestrator]
    O -->|brief| M[mechanic]
    O -->|brief| P[price-analyst]
    O -.->|on demand| MP[maintenance-planner]
    O -.->|on demand| B[buying-inspector]
    O -.->|on demand| PA[paperwork-advisor]
    M & P & MP & B & PA -->|report with claims| O
    O -->|artifacts + claim ids| F[fact-checker]
    F -->|findings| O
    M & P & F -.-> T[(tools: FIPE, NHTSA, DTC)]
    M -.->|optional, read-only| OBD[(OBD-II adapter)]
```

Everything goes through the orchestrator: agents never call each other or you. Briefs and reports are strict JSON (`docs/protocol.md`).

## Agents

| Agent | Does | Model | Loaded | Writes |
|---|---|---|---|---|
| orchestrator | Intake, routing, gates, final answer in your language | sonnet | always | `garage/*/vehicle.md` |
| mechanic | Diagnosis, test plan, DIY repair guides | sonnet | always | `garage/*/repairs/` |
| price-analyst | FIPE, comparable listings, fair range, parts prices | haiku | always | `garage/*/prices/` |
| fact-checker | Re-checks every claim against its source | sonnet | always | nothing |
| maintenance-planner | Schedule and fluids from the owner's manual | haiku | on demand | `garage/*/maintenance/` |
| buying-inspector | Used-car checks and deal breakers | haiku | on demand | `garage/*/purchase/` |
| paperwork-advisor | IPVA, licensing, transfer, fines, recalls | haiku | on demand | `garage/*/paperwork/` |

On-demand agents load only when the request has one of their keywords, in Portuguese or English (`on_demand` in `agents/<name>/config.yaml`), or with `--with <agent>`. Paths and gates: `workflows/automotive.md`.

## Data tools

Numbers come from tools, not from model memory. Each prints the source's JSON with its URL and retrieval time, so a claim can cite it. Standard library only; agents may run only these (`bash_allow`).

| Tool | Source | Use |
|---|---|---|
| `python3 tools/fipe.py search chevrolet onix 1.0`, `price`, `code`, `history` | FIPE API v2 (free; 500 requests a day, 1,000 with a free `FIPE_API_TOKEN`) | Reference price of a car |
| `python3 tools/nhtsa.py recalls\|complaints MAKE MODEL YEAR`, `vin VIN` | NHTSA (free, no key) | US-market recalls and complaints as leads, VIN decoding |
| `python3 tools/dtc.py P0301` | Offline, SAE J2012 structure | What a fault code's characters mean; never the description |

**Optional live OBD-II.** With an ELM327 adapter and [petrpatek/obd2-mcp-server](https://github.com/petrpatek/obd2-mcp-server), set `OBD2_MCP_BIN` and `OBD2_MCP_MODE` (`--mock` or `--ble`) and the mechanic reads codes, freeze frame and live data. Clearing codes is a write: `orchestration/mcp_gate.py` denies it unless you run with `--allow-write`. Without the variables the server is left out.

Brazilian recalls, fines and restrictions need a gov.br login (Senatran portal or the Carteira Digital de Trânsito app), so the team gives you the steps instead.

## Usage

```bash
pip install -r orchestration/requirements.txt
cp config/garage.example.yaml config/garage.yaml   # your cars (git-ignored), then fill it in
python orchestration/garage.py                      # validate, sync to garage/<car>/vehicle.md, list missing fields
python orchestration/main.py "Meu carro mostra P0301 e treme em marcha lenta"   # uses the default car
python orchestration/main.py "Quanto vale?" --car hilux                         # another of your cars
python orchestration/main.py "Vale a pena este HB20 2019 por R$ 58 mil?" --no-car   # not one of yours
python orchestration/main.py --dry-run                      # agents and models, no API call
python orchestration/main.py "..." --profile economy        # cheapest models
python orchestration/main.py "..." --model mechanic=opus    # one agent stronger
python -m unittest discover orchestration                   # offline tests, no API key
python orchestration/evals.py --dry-run                     # routing cases
```

## Structure

```
agents/<name>/      CLAUDE.md (prompt) + config.yaml (model, tools, limits, on_demand)
workflows/          automotive.md: paths, call budgets, INTAKE / SAFETY / VERIFY gates
shared/             evidence and safety rules, brief and report formats, JSON schemas
tools/              fipe.py, nhtsa.py, dtc.py
config/             models.yaml (profiles), mcp.yaml (optional OBD-II), garage.yaml (your cars, git-ignored)
orchestration/      runner, protocol, gates, evals, offline tests
garage/             your cars (git-ignored except _template/)
research/           source survey and design choices
```

## Cost

Cost matters more than speed: Sonnet only where judgment matters (orchestrator, mechanic, fact-checker), Haiku for lookups, Opus never by default. Profiles in `config/models.yaml`: `economy` (Haiku everywhere except the fact-checker), `balanced` (default), `max-quality` (Opus for the orchestrator, mechanic and fact-checker). Compare them with `python orchestration/evals.py --profile economy --profile balanced`.
