"""Grade the shipped example_output of every prompt. No API calls.

    python cli.py eval --grade-examples [--verbose] [--json]

For each prompt that ships an example_output, build a case from its
example_input, calculate the expected answer in code (evals/reference/examples.py),
and run the deterministic graders D0 to D9 over the shipped text.

D0 is run on the RENDERED PROMPT (a template defect), the rest on the OUTPUT
TEXT. They are reported separately so a render defect is not confused with a
defect in the example text.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from lib.loader import load_all_prompts                                   # noqa: E402
from lib.renderer import coerce_inputs, render_template, resolve_computed  # noqa: E402

from evals.graders.deterministic import CaseResult, grade_case             # noqa: E402
from evals.reference.examples import SPECS                                 # noqa: E402

# The six defects named in spec section 6, H1 done-test (from F1). This list is the
# yardstick, never an input to the graders.
KNOWN_SIX = [
    "overhead_absorption",
    "budget_reforecast",
    "cost_centre_deep_dive",
    "variance_commentary",
    "rolling_forecast_assumptions",
    "board_pack_narrative",
]


def build_case(prompt: dict) -> tuple[dict, dict, str]:
    """(case, resolved computed fields, rendered prompt) for one prompt's example."""
    raw = prompt["example_input"]
    typed = coerce_inputs(prompt, raw)
    resolved = resolve_computed(prompt, typed)
    rendered = render_template(prompt, resolved)
    expected = SPECS[prompt["id"]](dict(raw), resolved)
    case = {"id": f"EX-{prompt['id']}", "prompt": prompt["id"], "tier": "standard",
            "inputs": dict(raw), "expected": expected}
    return case, resolved, rendered


def grade_examples() -> dict:
    results: dict[str, dict] = {}
    skipped = []
    for p in load_all_prompts(use_cache=False):
        pid = p["id"]
        if not p.get("example_output"):
            skipped.append((pid, "no example_output shipped"))
            continue
        if pid not in SPECS:
            skipped.append((pid, "no reference calculation written"))
            continue
        case, resolved, rendered = build_case(p)
        out: CaseResult = grade_case(case, p["example_output"], rendered_prompt=rendered, computed=resolved)
        results[pid] = {"result": out, "render": [c for c in out.checks if c.id == "D0"][0]}
    return {"results": results, "skipped": skipped}


def summarise(graded: dict) -> dict:
    flagged, clean, soft_only = [], [], []
    render_fail = []
    for pid, r in graded["results"].items():
        res: CaseResult = r["result"]
        output_fail = [c for c in res.hard_failures if c.id != "D0"]
        if not r["render"].passed:
            render_fail.append(pid)
        if output_fail:
            flagged.append(pid)
        elif res.soft_flags:
            soft_only.append(pid)
            clean.append(pid)
        else:
            clean.append(pid)
    return {
        "flagged": sorted(flagged), "clean": sorted(clean), "render_failures": sorted(render_fail),
        "known_found": sorted(set(KNOWN_SIX) & set(flagged)),
        "known_missed": sorted(set(KNOWN_SIX) - set(flagged)),
        "extra_flagged": sorted(set(flagged) - set(KNOWN_SIX)),
    }


def _print(graded: dict, verbose: bool) -> None:
    s = summarise(graded)
    print("\nGRADING THE SHIPPED EXAMPLE OUTPUTS (deterministic checks, no API calls)\n")
    for pid in sorted(graded["results"]):
        r = graded["results"][pid]
        res: CaseResult = r["result"]
        fails = [c for c in res.hard_failures if c.id != "D0"]
        tag = "FAIL" if fails else "ok  "
        ids = ",".join(sorted({c.id for c in fails})) or "-"
        soft = ",".join(sorted({c.id for c in res.soft_flags})) or "-"
        known = "  [known]" if pid in KNOWN_SIX else ""
        print(f"  {tag} {pid:<32} hard: {ids:<14} soft: {soft}{known}")
        if verbose or fails:
            for c in fails:
                for d in c.details:
                    print(f"        {c.id} ({c.severity}): {d}")
        if verbose:
            for c in res.soft_flags:
                for d in c.details:
                    print(f"        {c.id} (soft): {d}")
    for pid, why in graded["skipped"]:
        print(f"  skip {pid:<32} {why}")
    if s["render_failures"]:
        print("\nRENDER DEFECTS (D0 on the rendered prompt, not the example text):")
        for pid in s["render_failures"]:
            for d in graded["results"][pid]["render"].details:
                print(f"  {pid}: {d}")
    print(f"\nExamples graded: {len(graded['results'])}   flagged: {len(s['flagged'])}   clean: {len(s['clean'])}")
    print(f"Known six found: {len(s['known_found'])}/6" + (f"   MISSED: {', '.join(s['known_missed'])}" if s["known_missed"] else ""))
    if s["extra_flagged"]:
        print(f"Flagged beyond the known six ({len(s['extra_flagged'])}): {', '.join(s['extra_flagged'])}")
    if len(s["flagged"]) == 6 and not s["known_missed"]:
        print("RESULT: exactly the six known defects.")
    else:
        print("RESULT: does NOT match the six known defects. Review the evidence above; do not change a grader to force the count.")


def main(verbose: bool = False, as_json: bool = False) -> int:
    graded = grade_examples()
    if as_json:
        s = summarise(graded)
        print(json.dumps({"summary": s, "cases": {k: v["result"].to_dict() for k, v in graded["results"].items()}},
                         indent=2, default=str))
    else:
        _print(graded, verbose)
    s = summarise(graded)
    return 1 if s["flagged"] else 0
