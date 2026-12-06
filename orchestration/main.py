"""Runs the orchestrator with the subagents defined in agents/.

Usage:
  python orchestration/main.py "My 2019 Onix 1.0 shows P0301 and shakes at idle"
  python orchestration/main.py "Is R$ 62,000 fair for a 2020 Corolla XEi?" --usage-out run.json
  python orchestration/main.py "How do I change the brake pads?" --max-agent-calls 3
  python orchestration/main.py "..." --profile economy          # config/models.yaml
  python orchestration/main.py "..." --model mechanic=opus      # one agent stronger
  python orchestration/main.py "..." --with buying-inspector    # force an on-demand agent
  python orchestration/main.py "Read the fault codes from my car" --allow-write   # e.g. clear codes after a repair
  python orchestration/main.py "Is my car's 60,000 km service due?" --car onix   # config/garage.yaml
  python orchestration/main.py -i "Quero adicionar meu carro"   # conversation: answer the team's questions
  python orchestration/main.py --dry-run     # only validates and lists the agents
"""
import argparse
import asyncio
import json
import sys
from pathlib import Path

import garage
from runner import format_usage, run_request, run_settings


def describe(name: str, a: dict) -> str:
    line = (
        f"{name:<18} model={a['model']:<7} max_turns={a['max_turns'] or '-':<3} "
        f"effort={a['effort'] or '-':<6} tools={a['tools']}  prompt={len(a['prompt'])} chars"
    )
    if a["bash_allow"]:
        line += f"\n{'':<18} bash_allow={a['bash_allow']}"
    if a.get("mcp_servers"):
        line += f"\n{'':<18} mcp_servers={a['mcp_servers']} mcp_write={a['mcp_write']}"
    return line


def dry_run(profile: str | None = None, models: list[str] | None = None,
            request: str | None = None, with_agents: list[str] | None = None,
            car: str | None = None, no_car: bool = False):
    s = run_settings("with-approval", profile=profile, models=models,
                     request=request, with_agents=with_agents)
    print(f"mode={s['mode']} profile={s['profile']} max_agent_calls={s['max_agent_calls'] or '-'} "
          f"max_budget_usd={s['max_budget_usd'] or '-'}")
    cars = garage.load_garage()
    slug = garage.pick_car(cars, car, no_car)
    if slug:
        gaps = garage.missing(cars["cars"][slug])
        print(f"car={slug}" + (f" missing={','.join(gaps)}" if gaps else ""))
    print(describe("orchestrator", s["orchestrator"]))
    for name, a in s["subagents"].items():
        print(describe(name, a))


async def run(request: str, mode: str, usage_out: Path | None,
              max_turns: int | None, max_budget_usd: float | None,
              max_agent_calls: int | None, profile: str | None, models: list[str] | None,
              with_agents: list[str] | None, allow_write: bool = False,
              car: str | None = None, no_car: bool = False, interactive: bool = False):
    resume, conversation = None, request
    while True:
        record = await run_request(request, mode, max_turns=max_turns, max_budget_usd=max_budget_usd,
                                   max_agent_calls=max_agent_calls, profile=profile, models=models,
                                   with_agents=with_agents, allow_write=allow_write, car=car,
                                   no_car=no_car, resume=resume, conversation=conversation)
        report(record, usage_out)
        if not interactive or not record.session_id:
            return
        request = next_answer()
        if not request:
            return
        resume, conversation = record.session_id, conversation + "\n" + request


def next_answer() -> str:
    """The human's next message in --interactive mode; empty (or EOF, 'sair', 'exit') ends it."""
    try:
        text = input("\n> ").strip()
    except EOFError:
        return ""
    return "" if text.lower() in {"sair", "exit", "quit"} else text


def report(record, usage_out: Path | None) -> None:
    print(record.result or "")
    # Usage goes to stderr so stdout stays just the orchestrator's answer.
    print(f"\n[agents] {', '.join(record.agents_invoked) or 'none'}", file=sys.stderr)
    print(f"[usage]  {format_usage(record)}", file=sys.stderr)
    if record.unverified:
        print("[verify] WARNING: this answer has specs, procedures, prices or legal claims that "
              "were not fact-checked. Treat them as unverified.", file=sys.stderr)
    if usage_out:
        usage_out.write_text(json.dumps(record.to_dict(), indent=2), encoding="utf-8")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("request", nargs="?", help="request in natural language")
    p.add_argument("--mode", choices=["with-approval", "autonomous"], default="with-approval")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--usage-out", type=Path, help="write agents, tokens and cost as JSON")
    p.add_argument("--max-turns", type=int, help="override the orchestrator's max_turns from config.yaml")
    p.add_argument("--max-budget-usd", type=float)
    p.add_argument("--max-agent-calls", type=int,
                   help="hard cap on subagent calls; further Agent calls are denied")
    p.add_argument("--profile", help="model profile from config/models.yaml: economy, balanced, "
                                     "max-quality (default: TEAM_PROFILE or the file's default)")
    p.add_argument("--model", action="append", metavar="AGENT=MODEL",
                   help="override one agent's model, e.g. mechanic=opus (repeatable; "
                        "wins over the profile and TEAM_MODEL_<AGENT>)")
    p.add_argument("--with", dest="with_agents", action="append", metavar="AGENT",
                   help="load an on-demand specialist (on_demand in its config.yaml) even if the "
                        "request does not mention its keywords (repeatable; also TEAM_WITH=a,b)")
    p.add_argument("--allow-write", action="store_true",
                   help="your explicit yes for this run: agents with mcp_write may call MCP tools "
                        "that change something, such as clearing fault codes (config/mcp.yaml); "
                        "default: reads only")
    p.add_argument("--car", metavar="SLUG",
                   help="one of your cars in config/garage.yaml (default: TEAM_CAR or the file's default)")
    p.add_argument("-i", "--interactive", action="store_true",
                   help="keep the conversation going: answer the team's questions in the same session "
                        "(adding a car, missing data); an empty line ends it")
    p.add_argument("--no-car", action="store_true",
                   help="do not attach your default car (a car you are buying, a general question)")
    args = p.parse_args()

    if args.dry_run:
        dry_run(args.profile, args.model, args.request, args.with_agents, args.car, args.no_car)
    elif args.request:
        asyncio.run(run(args.request, args.mode, args.usage_out,
                        args.max_turns, args.max_budget_usd, args.max_agent_calls,
                        args.profile, args.model, args.with_agents, args.allow_write,
                        args.car, args.no_car, args.interactive))
    else:
        p.error("provide a request or use --dry-run")


if __name__ == "__main__":
    main()
