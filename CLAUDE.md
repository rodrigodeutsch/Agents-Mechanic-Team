# Automotive agent team

Rules shared by all agents. Each agent also has its own `agents/<name>/CLAUDE.md`.

## Conventions
- Everything in the repository is in English, whatever language the request uses: code, comments, docs, commits (Conventional Commits), branch names, PR titles and descriptions, agent artifacts, and JSON briefs and reports. Two exceptions follow the owner's language, Portuguese: `README.md` (the project is for Brazil) and the final answer to the human, which follows the human's language.
- No secrets in the repository. Plates, VINs and owner data stay in `config/garage.yaml` and `garage/`, which git ignores (except the example and the template).
- No agent edits files outside its scope (table below).
- Report only real results. Never cite a source you did not open, and never state a number you did not read in a source or tool output.

## Communication through artifacts
Agents do not share context. The source of truth is the files:

| Artifact | Owner | Path |
|---|---|---|
| The human's own cars | the human, or vehicle-registrar through `tools/garage_add.py` | `config/garage.yaml` (git-ignored; example in `config/garage.example.yaml`), synced to `garage/<car>/vehicle.md` on every run |
| Technical sheet of an owned car | vehicle-registrar | `garage/<car>/spec-sheet.md` |
| Vehicle profile of any other car (one being bought) | orchestrator | `garage/<car>/vehicle.md` |
| Diagnoses and repair guides | mechanic | `garage/<car>/repairs/` |
| Price checks (car and parts) | price-analyst | `garage/<car>/prices/` |
| Maintenance plan and service history | maintenance-planner | `garage/<car>/maintenance/` |
| Used-car purchase checks | buying-inspector | `garage/<car>/purchase/` |
| Taxes, documents, fines, recalls | paperwork-advisor | `garage/<car>/paperwork/` |

`<car>` is a short slug such as `onix-2019`. A car being considered for purchase gets its own slug.

## File ownership

| Agent | May edit |
|---|---|
| orchestrator | `garage/*/vehicle.md` |
| mechanic | `garage/*/repairs/` |
| price-analyst | `garage/*/prices/` |
| maintenance-planner | `garage/*/maintenance/` |
| buying-inspector | `garage/*/purchase/` |
| paperwork-advisor | `garage/*/paperwork/` |
| vehicle-registrar | `garage/*/spec-sheet.md`; `config/garage.yaml` only through `tools/garage_add.py` |
| fact-checker | nothing (read-only) |

## Subagent response format
@shared/output-formats.md
