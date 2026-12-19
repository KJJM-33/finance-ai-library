"""Tests for the public demo's tie-out panel (lib/demo_tieout.py). No API calls."""
import copy

from lib import demo_tieout as dt


def _d():
    return dt.load_demo()


def test_correct_commentary_fully_ties_out():
    d = _d()
    rows = dt.tie_out_rows(d["output_ok"], d["input"])
    passed, total = dt.summarise(rows)
    assert total > 20
    assert passed == total, [r for r in rows if r["Result"] == "FAIL"]


def test_misstated_commentary_fails_exactly_the_planted_figures():
    d = _d()
    rows = dt.tie_out_rows(d["output_misstated"], d["input"])
    failed = [r["Figure"] for r in rows if r["Result"] == "FAIL"]
    assert failed == ["£8,300", "6.1%", "£8,300"]


def test_variances_foot_to_ebitda():
    f = dt.foot_check(_d()["input"])
    assert f.passed
    assert f.components == f.total == -16200


def test_foot_check_fails_when_a_line_is_wrong():
    inp = copy.deepcopy(_d()["input"])
    inp["line_items"][2]["actual"] += 100          # Staff Costs now 100 out
    assert not dt.foot_check(inp).passed


def test_figure_off_by_one_pound_fails():
    d = _d()
    text = d["output_ok"].replace("£27,600", "£27,601", 1)
    rows = dt.tie_out_rows(text, d["input"])
    assert [r["Figure"] for r in rows if r["Result"] == "FAIL"] == ["£27,601"]


def test_rounded_percentage_is_not_accepted_when_wrong():
    d = _d()
    text = d["output_ok"].replace("4.3%", "4.4%", 1)
    rows = dt.tie_out_rows(text, d["input"])
    assert "4.4%" in [r["Figure"] for r in rows if r["Result"] == "FAIL"]


def test_dates_and_years_are_not_treated_as_figures():
    d = _d()
    rows = dt.tie_out_rows("Results for October 2026, 31 October 2026.", d["input"])
    assert rows == []


def test_sample_data_is_marked_invented():
    inp = _d()["input"]
    assert "invented" in inp["reporting_entity"].lower()


def test_marked_html_marks_failures_red_and_passes_green():
    d = _d()
    h = dt.marked_html(d["output_misstated"], d["input"])
    assert h.count('class="fig bad"') == 3
    assert h.count('class="fig ok"') == 25
    assert "<h3>Headline</h3>" in h and "\n\n" not in h      # one block, so Streamlit will not split it


def test_marked_html_escapes_markup_in_commentary():
    d = _d()
    h = dt.marked_html("## Headline\n\nRevenue <script>x</script> £27,600.", d["input"])
    assert "<script>" not in h and "&lt;script&gt;" in h


def test_tables_render_every_line():
    inp = _d()["input"]
    t = dt.numbers_table_html(inp)
    assert all(it["name"] in t for it in inp["line_items"])
    assert "16,200" in t
