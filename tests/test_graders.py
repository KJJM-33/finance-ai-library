"""Tests for the deterministic eval graders (spec 3.3 item 1: planted errors).

Method: take a CORRECT output, check it passes, then damage it by program and
check the graders catch every damage. The correct texts are written by hand for
these tests (several are the shipped example with its defect removed). They are
test inputs, never expected answers. No API calls.
"""
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from evals.grade_examples import KNOWN_SIX, build_case, grade_examples, summarise  # noqa: E402
from evals.graders import extract_numbers, tie_out, allowed_from_inputs            # noqa: E402
from evals.graders.deterministic import grade_case                                  # noqa: E402
from lib.loader import load_by_id                                                   # noqa: E402


def _shipped(pid):
    return load_by_id(pid)["example_output"]


OVERHEAD = """## Overhead Absorption Summary — July 2026

**What This Means:** Overhead is charged to products at a set rate per machine hour. When activity or spending differs from budget, the amount charged differs from the amount spent. In July the business under-absorbed overhead by £10,200.

**Position:** Total under-absorption of £10,200, made up of an expenditure variance of £1,200 (A) and a volume variance of £9,000 (A). Overhead absorbed was £111,000 against £121,200 incurred.

**Drivers:** Actual overhead of £121,200 exceeded the £120,000 budget by £1,200 (A). Machine hours of 1,850 fell 150 short of the budgeted 2,000, which at £60 per machine hour left £9,000 (A) unabsorbed.

**Recommendation:** Write off the £10,200 to the income statement as a period cost.
"""

COST_CENTRE = """## Cost Centre Analysis: Marketing — July 2026

**Executive Summary:** The Marketing cost centre recorded an adverse variance of £4,200 (14.0%) against budget in July 2026. Total actual spend was £34,200 against a budget of £30,000.

**Top Variance Drivers:**
- Digital advertising: £3,100 adverse
- Agency fees: £1,800 adverse
- Staff costs: £700 favourable

**Risk Flags:**
- Digital advertising: actual £8,100 vs budget £5,000, 62% over [ACTION REQUIRED]
- Agency fees: actual £6,300 vs budget £4,500, 40% over [ACTION REQUIRED]

**Recommended Actions for Sarah Johnson:**
- Confirm whether the digital advertising overspend is timing or permanent
- Agree a plan to bring agency fees back to budget
"""

VARIANCE = """## Headline
**EBITDA of £110,300 fell £9,200 (7.7%) short of budget (A)**, with a revenue miss and a contractor overspend only partly offset by a marketing underspend.

## Material Variances
**Revenue — £485,000 actual vs £510,000 budget: £25,000 adverse (A) (4.9%)**
Two contract signatures were delayed.

**Marketing — £22,000 actual vs £38,000 budget: £16,000 favourable (F) (42.1%)**
A campaign was deferred to November.

**EBITDA — £110,300 actual vs £119,500 budget: £9,200 adverse (A) (7.7%)**
Revenue and staff costs more than outweigh the marketing saving.

**Staff Costs — £180,000 actual vs £172,000 budget: £8,000 adverse (A) (4.7%)**
Two contractors were brought forward from November.

## Net Position
EBITDA is £9,200 adverse (A) to budget.

## Screened Out
0 lines were within the materiality thresholds of £8,000 and 3%.
"""

ROLLING = (
    "The revised forecast for August–December 2026 indicates EBITDA of £198,000, a downward revision of £12,000 "
    "from the prior forecast. Revenue is a headwind of £18,000, as the TechCo renewal now closes in October rather "
    "than August, delaying two months of contribution at approximately £9,000 per month. Deferring two planned "
    "hires is a cost tailwind of £15,000, at approximately £3,000 per month across the five months. These two "
    "drivers net to a £3,000 downward movement, leaving £9,000 of the £12,000 revision unexplained by the "
    "assumptions supplied. The principal downside risk is a further delay in the TechCo contract, an additional "
    "£9,000 adverse impact per month of slippage."
)

CORRECT = {
    "overhead_absorption": OVERHEAD,
    "cost_centre_deep_dive": COST_CENTRE,
    "variance_commentary": VARIANCE,
    "rolling_forecast_assumptions": ROLLING,
    "budget_reforecast": lambda: _shipped("budget_reforecast")
        .replace("original plan of £11,000,000", "original plan of £8,700,000")
        .replace(", the year-end EBITDA shortfall could widen by a further £400,000–£600,000", ", the year-end EBITDA shortfall would widen"),
    "board_pack_narrative": lambda: _shipped("board_pack_narrative")
        .replace(" The full-year EBITDA forecast is maintained at £380,000, approximately 3% ahead of budget.", ""),
    "waterfall_narrative": lambda: _shipped("waterfall_narrative").replace(
        "## Management Conclusion",
        "**Mix — −£340,000 (A)**\nShift toward lower-margin SME contracts diluted average revenue per client.\n\n## Management Conclusion"),
}


def correct_text(pid):
    t = CORRECT[pid]
    return t() if callable(t) else t


def grade(pid, text):
    p = load_by_id(pid)
    case, resolved, rendered = build_case(p)
    return grade_case(case, text, rendered_prompt=None, computed=resolved)


def failed_ids(res):
    return {c.id for c in res.hard_failures}


@pytest.mark.parametrize("pid", sorted(CORRECT))
def test_undamaged_correct_text_passes(pid):
    res = grade(pid, correct_text(pid))
    assert res.passed, [(c.id, c.details) for c in res.hard_failures]


# ---- planted errors: (prompt, damage description, damage function, check that must fire)

def _rep(old, new):
    def f(t):
        assert old in t, f"damage target {old!r} not in text"
        return t.replace(old, new, 1)
    return f


def _drop_line_containing(s):
    def f(t):
        lines = t.split("\n")
        kept = [l for l in lines if s not in l]
        assert len(kept) < len(lines), f"no line contains {s!r}"
        return "\n".join(kept)
    return f


def _append(s):
    return lambda t: t.rstrip() + " " + s + "\n"


def _swap_lines(a, b):
    def f(t):
        lines = t.split("\n")
        ia = next(i for i, l in enumerate(lines) if a in l)
        ib = next(i for i, l in enumerate(lines) if b in l)
        lines[ia], lines[ib] = lines[ib], lines[ia]
        return "\n".join(lines)
    return f


DAMAGE = [
    # figure changed by 10%
    ("overhead_absorption", "figure +10%", _rep("£9,000 (A) unabsorbed", "£9,900 (A) unabsorbed"), {"D3"}),
    ("variance_commentary", "figure +10%", _rep("£25,000 adverse", "£27,500 adverse"), {"D3", "D2"}),
    ("budget_reforecast", "figure +10%", _rep("£8,700,000", "£9,570,000"), {"D3"}),
    # favourable flipped to adverse and back
    ("variance_commentary", "F flipped to A", _rep("£16,000 favourable (F)", "£16,000 adverse (A)"), {"D4"}),
    ("overhead_absorption", "A flipped to F", _rep("£1,200 (A). Machine", "£1,200 (F). Machine"), {"D4"}),
    ("cost_centre_deep_dive", "favourable flipped", _rep("£700 favourable", "£700 adverse"), {"D4"}),
    # material line deleted
    ("variance_commentary", "material line deleted", _drop_line_containing("**Marketing —"), {"D5", "D2"}),
    ("cost_centre_deep_dive", "flag deleted", _drop_line_containing("Agency fees: actual"), {"D5"}),
    ("waterfall_narrative", "driver deleted from Key Drivers", _drop_line_containing("**Mix —"), {"D5"}),
    # a number from nowhere
    ("board_pack_narrative", "invented forecast", _append("The full-year EBITDA forecast is £380,000."), {"D3"}),
    ("rolling_forecast_assumptions", "invented figure", _rep("£15,000", "£6,000"), {"D3"}),
    ("cost_centre_deep_dive", "invented threshold", _append("Approval is needed above £1,000."), {"D3"}),
    # items swapped
    ("variance_commentary", "order swapped", _swap_lines("**Revenue —", "**Marketing —"), {"D6"}),
    # break not reported
    ("rolling_forecast_assumptions", "gap not stated", _rep(", leaving £9,000 of the £12,000 revision unexplained by the assumptions supplied", ""), {"D7"}),
    # banned filler
    ("overhead_absorption", "filler phrase", _rep("In July", "It is worth noting that in July"), {"D8"}),
]


@pytest.mark.parametrize("pid,what,damage,expect", DAMAGE, ids=[f"{d[0]}:{d[1]}" for d in DAMAGE])
def test_planted_error_is_caught(pid, what, damage, expect):
    damaged = damage(correct_text(pid))
    assert damaged != correct_text(pid)
    got = failed_ids(grade(pid, damaged))
    assert got & expect, f"{what}: expected one of {expect} to fire, got {got}"


def test_empty_and_truncated_output_fail_d0():
    from evals.graders.deterministic import check_d0
    assert not check_d0("", "ok", None).passed
    assert not check_d0("text", "ok", "max_tokens").passed
    assert not check_d0("text", "left over {field}", None).passed
    assert check_d0("text", "fine", "end_turn").passed


# ---- number extraction ------------------------------------------------------

def vals(text):
    return [(n.value, n.kind) for n in extract_numbers(text)]


def test_extract_money_pct_and_scales():
    assert (1250000.0, "money") in vals("revenue of £1.25m")
    assert (950000.0, "money") in vals("a £950k increase")
    assert (18.7, "pct") in vals("18.7% favourable")
    assert (5440.0, "money") in vals("(£5,440) adverse")


def test_dates_years_codes_and_list_numbers_are_not_figures():
    text = "1. Q4 FY2026 results for 12 April 2026, ref CN-0412 and 2A under FRS 102, due 31 July."
    assert vals(text) == []


def test_tie_out_matches_to_shown_precision_not_neighbours():
    allowed = allowed_from_inputs({"x": 18489.5, "y": "£1,200"})
    ok = tie_out("£18,490 and £1,200", allowed)
    assert all(t.traced for t in ok)
    bad = tie_out("£1,201", allowed)
    assert not bad[0].traced


# ---- the examples grader ----------------------------------------------------

@pytest.fixture(scope="module")
def graded():
    return grade_examples()


def test_all_17_shipped_examples_are_graded(graded):
    assert len(graded["results"]) == 17
    assert {p for p, _ in graded["skipped"]} == {"vat_rec", "margin_bridge"}


def test_known_six_defects_are_all_found(graded):
    s = summarise(graded)
    assert s["known_missed"] == [], s


@pytest.mark.parametrize("pid,check", [
    ("overhead_absorption", "D3"),            # £9,300 and £8,100
    ("budget_reforecast", "D3"),              # £11,000,000
    ("cost_centre_deep_dive", "D5"),          # missing Agency fees flag
    ("variance_commentary", "D5"),            # material set
    ("rolling_forecast_assumptions", "D3"),   # £6,000
    ("board_pack_narrative", "D3"),           # £380,000
])
def test_each_known_defect_is_caught_by_the_expected_check(graded, pid, check):
    assert check in failed_ids(graded["results"][pid]["result"])


def test_overhead_render_defect_is_reported_separately(graded):
    assert not graded["results"]["overhead_absorption"]["render"].passed


def test_cli_eval_grade_examples_runs_and_exits_1():
    r = subprocess.run([sys.executable, "cli.py", "eval", "--grade-examples"], cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 1
    assert "Known six found: 6/6" in r.stdout
