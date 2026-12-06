# Agents Mechanic Team

A multi-agent automotive team on Claude, for owners who want factual answers and to repair their own car with confidence: Brazilian prices (FIPE, listings, parts), diagnosis from symptoms and fault codes, DIY repair guides with safety levels, maintenance plans, used-car checks and paperwork (IPVA, licensing, recalls).

The runtime (orchestrator, JSON protocol, model profiles, on-demand agents, offline tests) comes from [claude-agents-dev-team](https://github.com/rodrigodeutsch/claude-agents-dev-team). Design and source choices: `research/automotive-team-survey.md`.

## How it avoids made-up answers

- **Vehicle first.** No diagnosis, price or procedure until make, model, year, version, engine, fuel, transmission and mileage are known (`garage/<car>/vehicle.md`). The team asks instead of guessing.
- **Every fact is a claim with a source.** Reports list each claim with its kind, source, source tier (1 official or OEM, 2 reputable, 3 forum) and confidence. `orchestration/protocol.py` rejects a sourced claim without a tier, high confidence without a tier 1 source, any spec (torque, capacity, fluid standard) without a tier 1 source, and tier 3 above low confidence. "Unknown" is a valid answer.
- **An independent fact-checker** re-opens the sources of every spec, procedure, price and legal claim before the answer reaches you.
- **Safety levels.** Green, amber (tools, jack stands, tier 1 specs) or red (airbags, high voltage, fuel lines, AC refrigerant, spring compression): red work gets the risk and a referral, never steps, and the protocol rejects a red report that carries steps.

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

Brazilian recalls, fines and restrictions need a gov.br login (Senatran portal or the Carteira Digital de Trânsito app), so the team gives you the steps instead.

## Usage

```bash
pip install -r orchestration/requirements.txt
cp -r garage/_template garage/onix-2019   # fill in vehicle.md (garage/ is git-ignored)
python orchestration/main.py "Meu Onix (garage/onix-2019/vehicle.md) mostra P0301 e treme em marcha lenta"
python orchestration/main.py --dry-run                      # agents and models, no API call
python orchestration/main.py "..." --profile economy        # cheapest models
python orchestration/main.py "..." --model mechanic=opus    # one agent stronger
python -m unittest discover orchestration                   # offline tests, no API key
python orchestration/evals.py --dry-run                     # routing cases
```

## Cost

Cost matters more than speed: Sonnet only where judgment matters (orchestrator, mechanic, fact-checker), Haiku for lookups, Opus never by default. Profiles in `config/models.yaml`: `economy` (Haiku everywhere except the fact-checker), `balanced` (default), `max-quality` (Opus for the orchestrator, mechanic and fact-checker). Compare them with `python orchestration/evals.py --profile economy --profile balanced`.
