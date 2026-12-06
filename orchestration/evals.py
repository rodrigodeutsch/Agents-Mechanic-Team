"""Runs the orchestrator triage cases in evals/cases.yaml and scores them.

For each case it records which subagents the orchestrator invoked (from Agent tool
calls), tokens and cost (from the SDK result message), and checks must_invoke,
must_not_invoke and max_calls (total subagent calls, repeats included). Each case runs in a
throwaway copy of the repo so runs do not write docs/runs/ into your checkout. 
Pass --profile more than once to run every case under each model profile
(config/models.yaml) and get a side-by-side table: pass rate, cost, and the subagents'
own reports (not done, failed checks). That is the data for choosing a cheaper profile.

Usage:
  python orchestration/evals.py --dry-run                    # validate cases.yaml only
  python orchestration/evals.py --case fipe-fair-price --max-budget-usd 2
  python orchestration/evals.py                              # all cases
  python orchestration/evals.py --profile economy --profile balanced   # compare profiles

Results go to evals/results/<timestamp>.json. Exit code is 1 if any case fails.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import yaml

from loader import AGENTS_DIR, BASE, profile_name
from runner import RunRecord, format_usage, run_request

CASES_FILE = BASE / "evals" / "cases.yaml"
RESULTS_DIR = BASE / "evals" / "results"
CHECKED_KEYS = {"must_invoke", "must_not_invoke"}
SIZES = {"answer", "small", "standard"}  # see agents/orchestrator/CLAUDE.md
GATES = {"INTAKE", "VERIFY", "SAFETY"}  # see workflows/automotive.md
KNOWN_KEYS = {"id", "request", "path", "gates", "notes", "size", "max_calls"} | CHECKED_KEYS
COPY_IGNORE = shutil.ignore_patterns(".git", ".venv", "__pycache__", ".claude", "results", "garage.yaml")


def load_cases(path: Path = CASES_FILE) -> list[dict]:
    cases = yaml.safe_load(path.read_text(encoding="utf-8")) or []
    agents = {p.name for p in AGENTS_DIR.iterdir() if p.is_dir()} - {"orchestrator"}
    errors, seen = [], set()
    for c in cases:
        cid = c.get("id", "<no id>")
        if "id" not in c or "request" not in c:
            errors.append(f"{cid}: needs id and request")
        if cid in seen:
            errors.append(f"{cid}: duplicate id")
        seen.add(cid)
        for key in CHECKED_KEYS:
            unknown = set(c.get(key, [])) - agents
            if unknown:
                errors.append(f"{cid}: {key} names unknown agents {sorted(unknown)}")
        overlap = set(c.get("must_invoke", [])) & set(c.get("must_not_invoke", []))
        if overlap:
            errors.append(f"{cid}: in both must_invoke and must_not_invoke: {sorted(overlap)}")
        max_calls = c.get("max_calls")
        if max_calls is not None and (not isinstance(max_calls, int) or isinstance(max_calls, bool)
                                      or max_calls < len(c.get("must_invoke", []))):
            errors.append(f"{cid}: max_calls must be an integer >= the number of must_invoke agents")
        if "size" in c and c["size"] not in SIZES:
            errors.append(f"{cid}: size must be one of {sorted(SIZES)}")
        if set(c.get("gates", [])) - GATES:
            errors.append(f"{cid}: gates must be among {sorted(GATES)}")
        extra = set(c) - KNOWN_KEYS
        if extra:
            errors.append(f"{cid}: unknown keys {sorted(extra)}")
    if errors:
        raise ValueError("invalid cases.yaml:\n  " + "\n  ".join(errors))
    return cases


def score(case: dict, invoked: list[str]) -> dict:
    """Compare the agents invoked with the case's expectations."""
    got = set(invoked)
    missing = sorted(set(case.get("must_invoke", [])) - got)
    forbidden = sorted(set(case.get("must_not_invoke", [])) & got)
    max_calls = case.get("max_calls")
    over_calls = max_calls is not None and len(invoked) > max_calls
    return {
        "passed": not missing and not forbidden and not over_calls,
        "missing": missing,
        "forbidden": forbidden,
        "calls": len(invoked),
        "max_calls": max_calls,
        # Not checked automatically yet: listed so nobody reads a pass as covering them.
        "unchecked": sorted(k for k in ("gates", "notes", "size") if k in case),
    }


async def run_case(case: dict, mode: str, max_turns: int | None,
                   max_budget_usd: float | None, keep_workdir: bool,
                   profile: str | None = None, models: list[str] | None = None) -> dict:
    workdir = Path(tempfile.mkdtemp(prefix=f"eval-{case['id']}-"))
    shutil.copytree(BASE, workdir, ignore=COPY_IGNORE, dirs_exist_ok=True)
    try:
        record = await run_request(case["request"], mode, cwd=workdir,
                                   max_turns=max_turns, max_budget_usd=max_budget_usd,
                                   profile=profile, models=models, no_car=True)
        error = None
    except Exception as e:  # keep going so one broken case does not lose the others
        record, error = RunRecord(), f"{type(e).__name__}: {e}"
    finally:
        if not keep_workdir:
            shutil.rmtree(workdir, ignore_errors=True)
    result = {"id": case["id"], "mode": mode, "profile": profile, **score(case, record.agents_invoked),
              "run": record.to_dict()}
    if error:
        result.update(passed=False, error=error)
    if keep_workdir:
        result["workdir"] = str(workdir)
    return result


def summarize(results: list[dict]) -> dict:
    costs = [r["run"]["total_cost_usd"] or 0 for r in results]
    tokens = {}
    for r in results:
        for k, v in r["run"]["total_tokens"].items():
            tokens[k] = tokens.get(k, 0) + v
    stats = {"reports": 0, "not_done": 0, "failed_checks": 0}
    for r in results:
        for k, v in (r["run"].get("report_stats") or {}).items():
            stats[k] = stats.get(k, 0) + v
    return {
        "passed": sum(r["passed"] for r in results),
        "total": len(results),
        "total_cost_usd": round(sum(costs), 6),
        "total_tokens": tokens,
        "report_stats": stats,
    }


def compare_table(summaries: dict[str, dict]) -> str:
    """One line per profile, to read the quality/cost trade-off at a glance."""
    lines = [f"{'profile':<12} {'passed':>7} {'cost_usd':>9} {'reports':>8} {'not_done':>9} {'failed_checks':>14}"]
    for name, s in summaries.items():
        st = s["report_stats"]
        lines.append(f"{name:<12} {s['passed']:>3}/{s['total']:<3} {s['total_cost_usd']:>9.4f} "
                     f"{st['reports']:>8} {st['not_done']:>9} {st['failed_checks']:>14}")
    return "\n".join(lines)


async def main_async(args) -> int:
    cases = load_cases()
    if args.case:
        unknown = set(args.case) - {c["id"] for c in cases}
        if unknown:
            print(f"unknown case ids: {sorted(unknown)}", file=sys.stderr)
            return 2
        cases = [c for c in cases if c["id"] in args.case]

    if args.dry_run:
        for c in cases:
            print(f"{c['id']:<20} must_invoke={len(c.get('must_invoke', []))} "
                  f"must_not_invoke={len(c.get('must_not_invoke', []))} "
                  f"max_calls={c.get('max_calls', '-')} "
                  f"size={c.get('size', '-')}")
        print(f"{len(cases)} cases valid")
        return 0

    profiles = args.profile or [None]
    results, summaries = [], {}
    for profile in profiles:
        profile = profile_name(profile)
        print(f"== profile {profile}", flush=True)
        batch = []
        for c in cases:
            print(f"-> {c['id']}", flush=True)
            r = await run_case(c, args.mode, args.max_turns, args.max_budget_usd, args.keep_workdir,
                               profile, args.model)
            print_case(r)
            batch.append(r)
        summaries[profile] = summarize(batch)
        results.extend(batch)

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    out = RESULTS_DIR / f"{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.json"
    out.write_text(json.dumps({"mode": args.mode, "models": args.model, "summaries": summaries,
                               "cases": results}, indent=2), encoding="utf-8")
    print()
    print(compare_table(summaries))
    print(f"Saved {out.relative_to(BASE)}")
    return 0 if all(s["passed"] == s["total"] for s in summaries.values()) else 1


def print_case(r: dict) -> None:
    rec = RunRecord(**{k: v for k, v in r["run"].items() if k in RunRecord.__dataclass_fields__})
    status = "PASS" if r["passed"] else "FAIL"
    print(f"   {status} {format_usage(rec)} stop={rec.subtype}")
    print(f"   agents: {', '.join(rec.agents_invoked) or 'none'}")
    if r["missing"]:
        print(f"   missing: {', '.join(r['missing'])}")
    if r["forbidden"]:
        print(f"   should not invoke: {', '.join(r['forbidden'])}")
    if r["max_calls"] is not None and r["calls"] > r["max_calls"]:
        print(f"   too many calls: {r['calls']} > max_calls {r['max_calls']}")
    st = r["run"].get("report_stats") or {}
    if st.get("not_done") or st.get("failed_checks"):
        print(f"   reports: {st['not_done']} not done, {st['failed_checks']} failed checks")
    if r.get("error"):
        print(f"   error: {r['error']}")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--case", action="append", help="case id to run (repeatable); default all")
    # Autonomous by default: with approval, the orchestrator stops at G1 and later agents never run.
    p.add_argument("--mode", choices=["with-approval", "autonomous"], default="autonomous")
    p.add_argument("--max-turns", type=int, help="orchestrator turn cap per case")
    p.add_argument("--max-budget-usd", type=float, help="spend cap per case")
    p.add_argument("--keep-workdir", action="store_true", help="keep each case's repo copy")
    p.add_argument("--dry-run", action="store_true", help="validate cases.yaml without running")
    p.add_argument("--profile", action="append",
                   help="model profile (config/models.yaml); repeat to compare profiles")
    p.add_argument("--model", action="append", metavar="AGENT=MODEL",
                   help="override one agent's model in every run, e.g. orchestrator=opus")
    sys.exit(asyncio.run(main_async(p.parse_args())))


if __name__ == "__main__":
    main()
