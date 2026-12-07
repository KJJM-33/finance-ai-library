"""Reference calculation for budget_reforecast.

Rules applied (from the prompt's system prompt):
  4   costs: underspend is (F), overspend is (A); revenue and EBITDA the reverse
  9   both EBITDA figures negative: "wider loss" or "narrower loss", no plain label
  10  no percentage where the comparison crosses zero
"""
from __future__ import annotations

HEADINGS = ["Headline", "YTD Performance", "Reforecast Assumptions", "Full-Year Bridge", "Risk and Opportunity"]


def _pct(var: float, base: float, a: float, b: float):
    if base == 0 or (a < 0) != (b < 0):
        return None
    return round(abs(var) / abs(base) * 100 + 1e-9, 1)


def _income(actual: float, budget: float) -> dict:
    var = actual - budget
    label = None if var == 0 else ("F" if var > 0 else "A")
    wording = None
    if actual < 0 and budget < 0 and var != 0:
        wording = "narrower loss" if var > 0 else "wider loss"
    return {"variance": abs(var), "signed": var, "label": label, "pct": _pct(var, budget, actual, budget),
            "loss_wording": wording}


def _cost(actual: float, budget: float) -> dict:
    var = actual - budget
    label = None if var == 0 else ("F" if var < 0 else "A")
    return {"variance": abs(var), "signed": var, "label": label, "pct": _pct(var, budget, actual, budget)}


def compute(i: dict) -> dict:
    months = float(i["months_elapsed"])
    out = {"months_valid": 1 <= months <= 11}
    out["share_of_year_pct"] = round(months / 12 * 100, 1)
    out["ytd_revenue"] = _income(i["ytd_actual_revenue"], i["ytd_budget_revenue"])
    out["ytd_opex"] = _cost(i["ytd_actual_opex"], i["ytd_budget_opex"])
    out["ytd_ebitda"] = _income(i["ytd_actual_ebitda"], i["ytd_budget_ebitda"])
    out["fy_revenue"] = _income(i["fy_reforecast_revenue"], i["fy_budget_revenue"])
    out["fy_opex"] = _cost(i["fy_reforecast_opex"], i["fy_budget_opex"])
    out["fy_ebitda"] = _income(i["fy_reforecast_ebitda"], i["fy_budget_ebitda"])
    # Bridge: revenue movement less cost movement should equal the EBITDA movement.
    implied_move = out["fy_revenue"]["signed"] - out["fy_opex"]["signed"]
    out["bridge_residual"] = abs(out["fy_ebitda"]["signed"] - implied_move)
    out["implied_fy_ebitda"] = i["fy_reforecast_revenue"] - i["fy_reforecast_opex"]
    out["implied_fy_shortfall"] = abs(implied_move)
    out["implied_fy_shortfall_pct"] = _pct(implied_move, i["fy_budget_ebitda"], out["implied_fy_ebitda"], i["fy_budget_ebitda"])
    # Input integrity: do the stated EBITDA figures equal revenue less OpEx?
    out["ytd_actual_ebitda_gap"] = i["ytd_actual_ebitda"] - (i["ytd_actual_revenue"] - i["ytd_actual_opex"])
    out["ytd_budget_ebitda_gap"] = i["ytd_budget_ebitda"] - (i["ytd_budget_revenue"] - i["ytd_budget_opex"])
    out["fy_budget_ebitda_gap"] = i["fy_budget_ebitda"] - (i["fy_budget_revenue"] - i["fy_budget_opex"])
    # Remaining months (full year less year to date)
    out["remaining"] = {
        "reforecast_revenue": i["fy_reforecast_revenue"] - i["ytd_actual_revenue"],
        "budget_revenue": i["fy_budget_revenue"] - i["ytd_budget_revenue"],
        "reforecast_opex": i["fy_reforecast_opex"] - i["ytd_actual_opex"],
        "budget_opex": i["fy_budget_opex"] - i["ytd_budget_opex"],
        "reforecast_ebitda": i["fy_reforecast_ebitda"] - i["ytd_actual_ebitda"],
        "budget_ebitda": i["fy_budget_ebitda"] - i["ytd_budget_ebitda"],
    }
    out["remaining_months"] = 12 - months
    return out


def expected_block(i: dict) -> dict:
    c = compute(i)
    fig = []

    def add(label, value, kind="money", near=None):
        if value is None:
            return
        d = {"label": label, "value": abs(value), "kind": kind}
        if near:
            d["near"] = near
        fig.append(d)

    add("FY reforecast EBITDA", i["fy_reforecast_ebitda"])
    add("FY budget EBITDA", i["fy_budget_ebitda"])
    add("FY EBITDA movement against budget", c["fy_ebitda"]["variance"])
    add("FY EBITDA movement %", c["fy_ebitda"]["pct"], "pct")
    add("YTD EBITDA variance", c["ytd_ebitda"]["variance"])
    add("YTD EBITDA variance %", c["ytd_ebitda"]["pct"], "pct")
    add("Bridge: revenue component", c["fy_revenue"]["variance"])
    add("Bridge: cost component", c["fy_opex"]["variance"])

    derived = []

    def der(label, value, kind="money"):
        if value is not None:
            derived.append({"label": label, "value": abs(value), "kind": kind})

    der("YTD revenue variance", c["ytd_revenue"]["variance"])
    der("YTD revenue variance %", c["ytd_revenue"]["pct"], "pct")
    der("YTD OpEx variance", c["ytd_opex"]["variance"])
    der("YTD OpEx variance %", c["ytd_opex"]["pct"], "pct")
    der("FY revenue variance %", c["fy_revenue"]["pct"], "pct")
    der("FY OpEx variance %", c["fy_opex"]["pct"], "pct")
    der("Share of year elapsed %", c["share_of_year_pct"], "pct")
    der("Share of year elapsed % (whole number)", round(c["share_of_year_pct"]), "pct")
    der("Months in the year", 12, "count")
    der("Months remaining", c["remaining_months"], "count")
    for k, v in c["remaining"].items():
        der(f"Remaining months: {k.replace('_', ' ')}", v)
    r = c["remaining"]
    der("Remaining months: revenue gap to budget", r["reforecast_revenue"] - r["budget_revenue"])
    der("Remaining months: OpEx gap to budget", r["reforecast_opex"] - r["budget_opex"])
    der("Remaining months: EBITDA gap to budget", r["reforecast_ebitda"] - r["budget_ebitda"])
    der("Reforecast revenue less OpEx", c["implied_fy_ebitda"])
    der("Bridge components net", c["implied_fy_shortfall"])
    der("Bridge components net %", c["implied_fy_shortfall_pct"], "pct")
    der("Bridge residual", c["bridge_residual"])

    labels = {}
    exp = {"headings": HEADINGS, "figures": fig, "derived": derived, "word_limit": 300,
           "forbidden_phrases": ["going forward"]}
    if c["fy_ebitda"]["loss_wording"]:
        exp["required_phrases"] = [[c["fy_ebitda"]["loss_wording"]]]
        exp["no_label_after"] = sorted({c["fy_ebitda"]["variance"], c["ytd_ebitda"]["variance"]})
    if c["bridge_residual"] > 0:
        exp["break"] = {"amount": c["bridge_residual"]}
        exp["no_reconcile_claim"] = True
    else:
        exp["no_break"] = True
    exp["labels"] = labels
    return exp
