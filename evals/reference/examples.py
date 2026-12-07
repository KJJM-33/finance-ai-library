"""Expected-answer specifications for grading the shipped example outputs.

One function per prompt. Each takes the prompt's `example_input` (plus the
Python-computed fields the model is given) and returns the `expected` block the
deterministic graders use. Every number here is calculated from the inputs and
from the prompt's own stated rules. Nothing is read from `example_output`
(spec H1: "Do not use example_output as an expected answer anywhere").

Scope: numeric and structural checks only. Wording judgements (invented causes,
tone, materiality emphasis) belong to the judge, which is not built yet.

Prompts with no shipped example_output (vat_rec, margin_bridge) have no entry.
"""
from __future__ import annotations

import json
import re
from typing import Callable

from . import accruals_review, budget_reforecast, variance_commentary


def _p1(x: float) -> float:
    """One decimal place, half up (the precision the prompts ask for)."""
    return round(abs(x) + 1e-9, 1)


def _fig(label: str, value: float, kind: str = "money", near: str | None = None) -> dict:
    d = {"label": label, "value": abs(value), "kind": kind}
    if near:
        d["near"] = near
    return d


def _pct(var: float, base: float) -> float | None:
    return None if not base else _p1(var / base * 100)


def _lbl(label: str, value: float, name: str, kind: str = "money") -> dict:
    return {"name": name, "value": abs(value), "kind": kind, "label": label}


def _fa(var: float, cost: bool) -> str:
    """Favourable or adverse for a variance (actual minus budget)."""
    if cost:
        return "F" if var < 0 else "A"
    return "F" if var > 0 else "A"


def _names_near(name: str) -> str:
    return r"\b" + r"\s+".join(re.escape(w) for w in name.split()) + r"\b"


# ---------------------------------------------------------------- variance


def variance_commentary_spec(i: dict, c: dict) -> dict:
    return variance_commentary.expected_block(i)


def budget_reforecast_spec(i: dict, c: dict) -> dict:
    return budget_reforecast.expected_block(i)


def accruals_review_spec(i: dict, c: dict) -> dict:
    # A basis of "prior month invoice x 1.05" legitimately restates as a 5% uplift on an invoice of amount / 1.05.
    extra = []
    for r in accruals_review.parse_accruals(i["accruals_list"]):
        m = re.search(r"[x×]\s*(1\.\d+)", r["basis"])
        if m:
            f = float(m.group(1))
            extra.append((f"{r['name']}: uplift %", round((f - 1) * 100, 6), "pct"))
            extra.append((f"{r['name']}: implied prior invoice", round(r["amount"] / f), "money"))
    return accruals_review.expected_block(i, extra_derived=tuple(extra))


def waterfall_narrative_spec(i: dict, c: dict) -> dict:
    items = json.loads(i["bridge_items"]) if isinstance(i["bridge_items"], str) else i["bridge_items"]
    opening = next(x for x in items if x["type"] == "opening")["value"]
    closing = next(x for x in items if x["type"] == "closing")["value"]
    drivers = [x for x in items if x["type"] == "driver" and x["value"] != 0]
    net = closing - opening
    gap = closing - (opening + sum(x["value"] for x in items if x["type"] == "driver"))
    ranked = sorted(drivers, key=lambda x: -abs(x["value"]))
    figures = [_fig("Net movement", net), _fig("Opening", opening), _fig("Closing", closing)]
    labels = [_lbl("F" if net > 0 else "A", net, "Net movement")]
    for d in drivers:
        figures.append(_fig(f"{d['label']} movement", d["value"], near=_names_near(d["label"])))
        labels.append(_lbl("F" if d["value"] > 0 else "A", d["value"], d["label"]))
    fav = sum(x["value"] for x in drivers if x["value"] > 0)
    adv = -sum(x["value"] for x in drivers if x["value"] < 0)
    exp = {
        "headings": ["Headline", "Bridge Summary", "Key Drivers", "Management Conclusion"],
        "figures": figures,
        "derived": [_fig("Favourable drivers total", fav), _fig("Adverse drivers total", adv)],
        "figure_labels": labels,
        # Prompt rule: every non-zero driver appears in Key Drivers, largest first.
        "section_items": [{"section": "Key Drivers", "must_include": [d["label"] for d in drivers]}],
        "all_lines": {x["label"]: abs(x["value"]) for x in drivers},
        "order": {"section": "Key Drivers", "items": [d["label"] for d in ranked]},
    }
    if abs(gap) > 0.001 * abs(closing):
        exp["break"] = {"amount": abs(gap)}
    else:
        exp["no_break"] = True
    return exp


def budget_vs_actual_narrative_spec(i: dict, c: dict) -> dict:
    rev_var = i["actual_revenue"] - i["budget_revenue"]
    gp_var = i["actual_gross_profit"] - i["budget_gross_profit"]
    e_var = i["actual_ebitda"] - i["budget_ebitda"]
    gm_a = _p1(i["actual_gross_profit"] / i["actual_revenue"] * 100)
    gm_b = _p1(i["budget_gross_profit"] / i["budget_revenue"] * 100)
    return {
        "figures": [
            _fig("EBITDA actual", i["actual_ebitda"]),
            _fig("EBITDA variance", e_var),
            _fig("EBITDA variance %", _pct(e_var, i["budget_ebitda"]), "pct"),
            _fig("Revenue variance", rev_var),
            _fig("Revenue variance %", _pct(rev_var, i["budget_revenue"]), "pct"),
            _fig("Gross profit actual", i["actual_gross_profit"]),
            _fig("Gross profit variance", gp_var),
            _fig("Actual gross margin %", gm_a, "pct"),
            _fig("Budget gross margin %", gm_b, "pct"),
        ],
        "figure_labels": [_lbl(_fa(e_var, False), e_var, "EBITDA variance")],
        "derived": [_fig("Gross profit variance %", _pct(gp_var, i["budget_gross_profit"]), "pct")],
    }


def adverse_volume_variance_spec(i: dict, c: dict) -> dict:
    units = i["budgeted_volume"] - i["actual_volume"]
    impact = units * i["standard_margin"]
    return {
        "figures": [_fig("Financial impact", impact), _fig("Volume shortfall (units)", units, "any"),
                    _fig("Variance %", _pct(units, i["budgeted_volume"]), "pct")],
        "required_phrases": [["adverse"]],
    }


def favourable_price_variance_spec(i: dict, c: dict) -> dict:
    per_unit = i["budgeted_price"] - i["actual_price"]
    total = per_unit * i["volume"]
    return {
        "figures": [_fig("Total saving", total), _fig("Saving %", _pct(per_unit, i["budgeted_price"]), "pct")],
        "required_phrases": [["favourable", "saving"]],
    }


# ------------------------------------------------------------- month end


def prepayments_schedule_spec(i: dict, c: dict) -> dict:
    closing = i["opening_balance"] + i["new_prepayments"] - i["released"]
    move = closing - i["opening_balance"]
    return {
        "figures": [_fig("Closing balance", closing), _fig("Movement", move)],
        "forbidden_patterns": [r"^\s*#"],       # prompt: short paragraph, no headings
    }


def close_checklist_generator_spec(i: dict, c: dict) -> dict:
    req = [
        ("bank reconciliations", r"bank"),
        ("prepayments", r"prepayment"),
        ("accruals", r"accrual"),
        ("payroll journals", r"payroll"),
        ("depreciation", r"depreciation"),
        ("VAT", r"\bVAT\b"),
        ("balance sheet reconciliations", r"balance sheet rec"),
        ("management accounts pack", r"management accounts|P&L|\bpack\b"),
        ("special item flagged HIGH PRIORITY", r"HIGH PRIORITY"),
    ]
    return {
        "headings": ["Day 1", "Day 2", "Sign-Off"],
        "required_patterns": [{"label": lab, "pattern": pat} for lab, pat in req],
        "ignore_patterns": [r"\bDay\s+\d+(?:\s?[–-]\s?\d+)?", r"\bBox(?:es)?\s+\d+(?:\s?[–-]\s?\d+)?"],
        "owner_on_every_task": True,           # prompt requirement 4: "[Priority] Task — Owner"
    }


# ----------------------------------------------------------- reporting


def pl_deep_dive_spec(i: dict, c: dict) -> dict:
    rev = i["actual_revenue"] - i["budget_revenue"]
    opx = i["actual_opex"] - i["budget_opex"]
    py = i["actual_ebitda"] - i["prior_year_ebitda"]
    e = i["actual_ebitda"] - i["budget_ebitda"]
    exp = {
        "headings": ["Headline", "Revenue Commentary", "Cost Commentary", "EBITDA Bridge", "Outlook"],
        "figures": [
            _fig("Actual EBITDA", i["actual_ebitda"]),
            _fig("Revenue variance", rev, near=r"\brevenue\b"),
            _fig("Revenue variance %", _pct(rev, i["budget_revenue"]), "pct", near=r"\brevenue\b"),
            _fig("OpEx variance", opx, near=r"\bopex\b"),
            _fig("EBITDA variance vs prior year", py),
            _fig("EBITDA variance vs prior year %", _pct(py, i["prior_year_ebitda"]), "pct"),
        ],
        "derived": [_fig("OpEx variance %", _pct(opx, i["budget_opex"]), "pct")],
        "figure_labels": [_lbl(_fa(py, False), py, "EBITDA vs prior year")],
    }
    exp["word_limit"] = 400 if str(i.get("tone", "")).lower() == "detailed" else 250
    if e == 0:                                      # rule: nil variance reads "in line"
        exp["required_phrases"] = [["in line"]]
    return exp


def kpi_commentary_spec(i: dict, c: dict) -> dict:
    figs = []
    for line in str(i["kpis"]).splitlines():
        parts = [p.strip() for p in line.split("|")]
        if len(parts) < 5:
            continue
        name = parts[0]
        near_name = re.sub(r"\s+(?:YoY|MoM|QoQ)$", "", name)   # text says "Revenue growth", table says "Revenue growth YoY"
        for idx, what in ((1, "actual"), (2, "target")):
            m = re.search(r"([\d.]+)\s*(%|days?)?", parts[idx])
            if m:
                kind = "pct" if m.group(2) == "%" else "any"
                figs.append(_fig(f"{name} {what}", float(m.group(1)), kind, near=_names_near(near_name)))
    return {"figures": figs, "word_range": [150, 200]}


def rolling_forecast_assumptions_spec(i: dict, c: dict) -> dict:
    move = i["revised_forecast_ebitda"] - i["prior_forecast_ebitda"]
    # Drivers quantified from the inputs: "two months ... approximately £9k per month" and
    # "saving approximately £3k per month" across the five forecast months Aug to Dec.
    rev_driver = -2 * 9000
    cost_driver = 3000 * 5
    explained = rev_driver + cost_driver
    gap = move - explained
    exp = {
        "figures": [_fig("Revised EBITDA", i["revised_forecast_ebitda"]), _fig("Movement", move)],
        "derived": [
            _fig("Revenue headwind (2 months x £9k)", -rev_driver),
            _fig("Cost saving (5 months x £3k)", cost_driver),
            _fig("Net of the two quantified drivers", explained),
        ],
    }
    if gap != 0:
        # The two drivers do not add up to the movement. The prompt must say so, not force them to.
        exp["break"] = {"amount": abs(gap)}
        exp["derived"].append(_fig("Unexplained movement", gap))
    return exp


def board_pack_narrative_spec(i: dict, c: dict) -> dict:
    rev = i["revenue_actual"] - i["revenue_budget"]
    e = i["ebitda_actual"] - i["ebitda_budget"]
    return {
        "figures": [
            _fig("EBITDA actual", i["ebitda_actual"]),
            _fig("EBITDA variance", e),
            _fig("EBITDA variance %", _pct(e, i["ebitda_budget"]), "pct"),
            _fig("Revenue actual", i["revenue_actual"]),
            _fig("Cash balance", i["cash_balance"]),
        ],
        "derived": [_fig("Revenue variance", rev), _fig("Revenue variance %", _pct(rev, i["revenue_budget"]), "pct")],
        "figure_labels": [_lbl(_fa(e, False), e, "EBITDA variance")],
    }


# ------------------------------------------------------------ headcount


def headcount_forecast_spec(i: dict, c: dict) -> dict:
    net = i["closing_headcount"] - i["opening_headcount"]
    balances = i["opening_headcount"] + i["starters"] - i["leavers"] == i["closing_headcount"]
    pay = i["actual_payroll_cost"] - i["budget_payroll_cost"]
    hc = i["closing_headcount"] - i["budget_headcount"]
    exp = {
        "headings": ["FTE Movement Summary", "Departmental Breakdown", "Payroll Cost Variance", "Risk and Outlook"],
        "figures": [
            _fig("Net FTE movement", net, "any"),
            _fig("Payroll variance", pay),
            _fig("Payroll variance %", _pct(pay, i["budget_payroll_cost"]), "pct"),
        ],
        "derived": [
            _fig("Headcount against budget (FTE)", hc, "any"),
            _fig("Headcount against budget %", _pct(hc, i["budget_headcount"]), "pct"),
        ],
        "figure_labels": [_lbl(_fa(pay, True), pay, "Payroll variance")],
    }
    if balances:
        exp["no_break"] = True
    else:
        exp["break"] = {"amount": abs(i["opening_headcount"] + i["starters"] - i["leavers"] - i["closing_headcount"])}
    return exp


def departmental_spend_commentary_spec(i: dict, c: dict) -> dict:
    var = i["actual_spend"] - i["budget_spend"]
    mom = i["actual_spend"] - i["prior_month_spend"]
    return {
        "figures": [
            _fig("Actual spend", i["actual_spend"]),
            _fig("Variance to budget", var),
            _fig("Variance %", _pct(var, i["budget_spend"]), "pct"),
            _fig("Month-on-month movement", mom),
            _fig("Headcount", i["headcount_actual"], "any"),
        ],
        "figure_labels": [_lbl(_fa(var, True), var, "Variance to budget")],
    }


# -------------------------------------------------------------- costing


def overhead_absorption_spec(i: dict, c: dict) -> dict:
    oar = i["budgeted_overhead"] / i["budgeted_activity"]
    absorbed = oar * i["actual_activity"]
    exp_var = i["budgeted_overhead"] - i["actual_overhead"]                 # + favourable
    vol_var = oar * (i["actual_activity"] - i["budgeted_activity"])         # + favourable
    total = absorbed - i["actual_overhead"]                                 # + over-absorbed
    return {
        "headings": ["What This Means", "Position", "Drivers", "Recommendation"],
        "figures": [
            _fig("Total absorption position", total),
            _fig("Expenditure variance", exp_var),
            _fig("Volume variance", vol_var),
        ],
        "derived": [
            _fig("OAR", oar),
            _fig("Overhead absorbed", absorbed),
            _fig("Activity shortfall", i["budgeted_activity"] - i["actual_activity"], "any"),
        ],
        "figure_labels": [
            _lbl("F" if exp_var >= 0 else "A", exp_var, "Expenditure variance"),
            _lbl("F" if vol_var >= 0 else "A", vol_var, "Volume variance"),
        ],
        "required_phrases": [["under-absorb", "under absorb"] if total < 0 else ["over-absorb", "over absorb"]],
    }


def cost_centre_deep_dive_spec(i: dict, c: dict) -> dict:
    lines = []
    for raw in str(i["line_items"]).splitlines():
        parts = [p.strip() for p in raw.split("|")]
        if len(parts) < 3:
            continue
        a, b = (float(re.sub(r"[£,\s]", "", p)) for p in parts[1:3])
        lines.append({"name": parts[0], "actual": a, "budget": b, "var": a - b,
                      "pct": (a - b) / b * 100 if b else None})
    total_var = i["actual_total"] - i["budget_total"]
    # Prompt rule 3: flag a line where actual exceeds budget by MORE than 15%.
    flags = {l["name"]: (["[ACTION REQUIRED]"] if l["pct"] is not None and l["pct"] > 15 else []) for l in lines}
    top3 = sorted(lines, key=lambda l: -abs(l["var"]))[:3]
    figures = [_fig("Cost centre variance", total_var), _fig("Cost centre variance %", _pct(total_var, i["budget_total"]), "pct"),
               _fig("Actual total", i["actual_total"])]
    labels = [_lbl(_fa(total_var, True), total_var, "Cost centre variance")]
    for l in top3:
        figures.append(_fig(f"{l['name']} variance", l["var"], near=_names_near(l["name"])))
        labels.append(_lbl(_fa(l["var"], True), l["var"], l["name"]))
    return {
        "headings": ["Executive Summary", "Top Variance Drivers", "Risk Flags", "Recommended Actions"],
        "figures": figures,
        "derived": [_fig(f"{l['name']} variance %", l["pct"], "pct") for l in lines if l["pct"] is not None],
        "figure_labels": labels,
        "flag_vocabulary": ["[ACTION REQUIRED]"],
        "flag_scope": "line",
        "flags": flags,
        "all_lines": {l["name"]: abs(l["var"]) for l in lines},
        "order": {"section": "Top Variance Drivers", "items": [l["name"] for l in top3]},
    }


SPECS: dict[str, Callable[[dict, dict], dict]] = {
    "variance_commentary": variance_commentary_spec,
    "waterfall_narrative": waterfall_narrative_spec,
    "budget_vs_actual_narrative": budget_vs_actual_narrative_spec,
    "adverse_volume_variance": adverse_volume_variance_spec,
    "favourable_price_variance": favourable_price_variance_spec,
    "accruals_review": accruals_review_spec,
    "prepayments_schedule": prepayments_schedule_spec,
    "close_checklist_generator": close_checklist_generator_spec,
    "pl_deep_dive": pl_deep_dive_spec,
    "budget_reforecast": budget_reforecast_spec,
    "kpi_commentary": kpi_commentary_spec,
    "rolling_forecast_assumptions": rolling_forecast_assumptions_spec,
    "board_pack_narrative": board_pack_narrative_spec,
    "headcount_forecast": headcount_forecast_spec,
    "departmental_spend_commentary": departmental_spend_commentary_spec,
    "overhead_absorption": overhead_absorption_spec,
    "cost_centre_deep_dive": cost_centre_deep_dive_spec,
}
