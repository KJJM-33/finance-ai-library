"""Finance AI Library — unified Streamlit UI."""
import json
import os
import sys
from pathlib import Path

import streamlit as st

# Allow running from the project root
sys.path.insert(0, str(Path(__file__).parent.parent))

from lib.loader import load_all_prompts, list_categories
from lib.renderer import coerce_inputs, resolve_computed, render_template
from lib.runner import run_prompt_from_def
from lib.providers import create_provider
from lib import demo_tieout

# Public demo: no API key, no model call, stored output only.
DEMO_MODE = os.environ.get("DEMO_MODE", "").strip() == "1"
# Placeholders: set once the links exist.
README_RESULTS_URL = os.environ.get("DEMO_README_URL", "https://github.com/KJJM-33/finance-ai-library#readme")
LINKEDIN_URL = os.environ.get("DEMO_LINKEDIN_URL", "")  # TODO: add LinkedIn profile URL

# ── Page config ────────────────────────────────────────────────────────────────
st.set_page_config(
    page_title="Finance AI Library" if not DEMO_MODE else "AI variance commentary, checked",
    page_icon="📊",
    layout="centered" if DEMO_MODE else "wide",
    initial_sidebar_state="collapsed" if DEMO_MODE else "expanded",
)

CATEGORY_LABELS = {
    "variance": "Variance Analysis",
    "month_end": "Month-End Close",
    "reporting": "Management Reporting",
    "headcount": "Headcount & Spend",
    "costing": "Costing",
}

DIFFICULTY_COLOURS = {
    "beginner": "#2ea043",
    "intermediate": "#d29922",
    "advanced": "#cf222e",
}


# ── Sidebar: provider config ───────────────────────────────────────────────────
def sidebar_provider() -> dict | None:
    st.sidebar.header("LLM Provider")

    provider_choice = st.sidebar.selectbox(
        "Provider",
        ["anthropic", "openai", "openai_compatible"],
        format_func=lambda x: {
            "anthropic": "Anthropic (Claude)",
            "openai": "OpenAI",
            "openai_compatible": "OpenAI-Compatible (Ollama, Groq, etc.)",
        }[x],
    )

    default_models = {
        "anthropic": "claude-sonnet-4-6",
        "openai": "gpt-4o",
        "openai_compatible": "llama3",
    }

    # Try loading API key from env first
    env_key = os.environ.get("ANTHROPIC_API_KEY", "") if provider_choice == "anthropic" else os.environ.get("OPENAI_API_KEY", "")
    api_key = st.sidebar.text_input(
        "API Key",
        value=env_key,
        type="password",
        placeholder="sk-… or leave blank for dry-run mode",
    )

    base_url = None
    if provider_choice == "openai_compatible":
        base_url = st.sidebar.text_input("Base URL", placeholder="http://localhost:11434/v1")

    model = st.sidebar.text_input("Model", value=default_models[provider_choice])
    max_tokens = st.sidebar.slider("Max tokens", 256, 4096, 1024, 128)

    has_key = bool(api_key and api_key.strip())
    if has_key:
        st.sidebar.success("API key loaded — live mode")
    else:
        st.sidebar.info("No API key — dry-run mode (preview prompt only)")

    return {
        "provider": provider_choice,
        "api_key": api_key,
        "base_url": base_url,
        "model": model,
        "max_tokens": max_tokens,
        "has_key": has_key,
    }


# ── Sidebar: filter + search ───────────────────────────────────────────────────
def sidebar_filters(prompts: list[dict]) -> list[dict]:
    st.sidebar.markdown("---")
    st.sidebar.header("Browse Prompts")

    categories = ["All"] + [CATEGORY_LABELS.get(c, c.title()) for c in list_categories()]
    cat_choice = st.sidebar.selectbox("Category", categories)

    search = st.sidebar.text_input("Search", placeholder="e.g. variance, EBITDA, VAT…")

    filtered = prompts
    if cat_choice != "All":
        # Reverse-look up the key from label
        cat_key = next((k for k, v in CATEGORY_LABELS.items() if v == cat_choice), None)
        if cat_key:
            filtered = [p for p in filtered if p.get("category") == cat_key]

    if search:
        q = search.lower()
        filtered = [
            p for p in filtered
            if q in p.get("title", "").lower()
            or q in p.get("description", "").lower()
            or any(q in t.lower() for t in p.get("tags", []))
        ]

    return filtered


# ── Form builder ───────────────────────────────────────────────────────────────
def build_form(prompt_def: dict, defaults: dict | None = None) -> dict:
    """Render Streamlit input widgets for each prompt input field."""
    values = {}
    for inp in prompt_def.get("inputs", []):
        key = inp["key"]
        label = inp["label"]
        inp_type = inp.get("type", "text")
        required = inp.get("required", True)
        example = inp.get("example", "")
        default = (defaults or {}).get(key, "")

        full_label = f"{label} {'*' if required else '(optional)'}"
        widget_key = f"form_{prompt_def['id']}_{key}"

        if inp_type == "number":
            num_default = float(default) if default not in ("", None) else 0.0
            val = st.number_input(full_label, value=num_default, key=widget_key)
        elif inp_type == "textarea":
            ta_default = str(default) if default not in ("", None) else ""
            ph = str(example) if example else ""
            val = st.text_area(full_label, value=ta_default, height=120, key=widget_key, placeholder=ph)
        else:
            str_default = str(default) if default not in ("", None) else ""
            ph = str(example) if example else ""
            val = st.text_input(full_label, value=str_default, key=widget_key, placeholder=ph)

        values[key] = val

    return values


# ── Prompt card ────────────────────────────────────────────────────────────────
def render_prompt_card(p: dict, selected_id: str | None) -> bool:
    cat_label = CATEGORY_LABELS.get(p.get("category", ""), p.get("category", "").title())
    diff = p.get("difficulty", "")
    diff_colour = DIFFICULTY_COLOURS.get(diff, "#888")
    tags = " · ".join(p.get("tags", [])[:4])

    is_selected = p["id"] == selected_id
    border = "2px solid #1f77b4" if is_selected else "1px solid #333"

    st.markdown(
        f"""
        <div style="border:{border};border-radius:8px;padding:12px 16px;margin-bottom:8px;background:#1a1a1a">
          <div style="display:flex;justify-content:space-between;align-items:center">
            <strong style="font-size:1rem">{p.get('title','')}</strong>
            <span style="color:{diff_colour};font-size:0.75rem;font-weight:600">{diff.upper()}</span>
          </div>
          <div style="color:#aaa;font-size:0.8rem;margin-top:2px">{cat_label}</div>
          <div style="color:#ccc;font-size:0.85rem;margin-top:6px">{p.get('description','')}</div>
          <div style="color:#777;font-size:0.75rem;margin-top:6px">{tags}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )
    return st.button("Open →", key=f"open_{p['id']}", use_container_width=True)


# ── Main run panel ─────────────────────────────────────────────────────────────
def render_run_panel(prompt_def: dict, provider_cfg: dict) -> None:
    st.subheader(prompt_def.get("title", ""))

    cat_label = CATEGORY_LABELS.get(prompt_def.get("category", ""), "")
    diff = prompt_def.get("difficulty", "")
    diff_colour = DIFFICULTY_COLOURS.get(diff, "#888")

    col_meta1, col_meta2, col_meta3 = st.columns(3)
    col_meta1.markdown(f"**Category:** {cat_label}")
    col_meta2.markdown(f"**Difficulty:** <span style='color:{diff_colour}'>{diff}</span>", unsafe_allow_html=True)
    col_meta3.markdown(f"**Version:** {prompt_def.get('version','—')}")

    tags = prompt_def.get("tags", [])
    if tags:
        st.markdown(" · ".join(f"`{t}`" for t in tags))

    st.markdown(prompt_def.get("purpose", prompt_def.get("description", "")))

    # Expandable: system prompt
    with st.expander("System prompt", expanded=False):
        st.code(prompt_def.get("system_prompt", "(none)"), language="text")

    # Expandable: output spec
    output_spec = prompt_def.get("output_spec")
    if output_spec:
        with st.expander("Output specification", expanded=False):
            st.json(output_spec)

    st.markdown("---")

    # Form
    col_form, col_output = st.columns([1, 1])

    with col_form:
        st.markdown("**Inputs**")

        # Load example button
        example_input = prompt_def.get("example_input")
        if example_input and st.button("Load example data", key=f"load_example_{prompt_def['id']}"):
            for k, v in example_input.items():
                widget_key = f"form_{prompt_def['id']}_{k}"
                if widget_key in st.session_state:
                    st.session_state[widget_key] = v

        raw_values = build_form(prompt_def)

        run_col, preview_col = st.columns(2)
        run_clicked = run_col.button(
            "Run" if provider_cfg["has_key"] else "Run (no key — dry-run)",
            key=f"run_{prompt_def['id']}",
            type="primary",
        )
        preview_clicked = preview_col.button("Preview prompt", key=f"preview_{prompt_def['id']}")

    with col_output:
        st.markdown("**Output**")

        if run_clicked or preview_clicked:
            typed = coerce_inputs(prompt_def, raw_values)
            resolved = resolve_computed(prompt_def, typed)
            user_prompt = render_template(prompt_def, resolved)
            system_prompt = prompt_def.get("system_prompt", "")

            if preview_clicked or not provider_cfg["has_key"]:
                st.markdown("**Rendered prompt (preview)**")
                st.text_area("", value=user_prompt, height=400, key=f"preview_out_{prompt_def['id']}", disabled=True)
            else:
                with st.spinner("Calling LLM…"):
                    try:
                        provider = create_provider(
                            provider=provider_cfg["provider"],
                            api_key=provider_cfg["api_key"],
                            base_url=provider_cfg.get("base_url"),
                        )
                        _, _, response = run_prompt_from_def(
                            prompt_def=prompt_def,
                            raw_inputs=raw_values,
                            provider=provider,
                            model=provider_cfg["model"],
                            max_tokens=provider_cfg["max_tokens"],
                        )
                        st.session_state[f"response_{prompt_def['id']}"] = response
                    except Exception as e:
                        st.error(f"Error: {e}")

        # Show cached response
        response_key = f"response_{prompt_def['id']}"
        if response_key in st.session_state:
            response = st.session_state[response_key]
            st.markdown(response)
            st.download_button(
                "Download response",
                data=response,
                file_name=f"{prompt_def['id']}_response.md",
                mime="text/markdown",
                key=f"dl_{prompt_def['id']}",
            )

        # Show example output
        elif prompt_def.get("example_output"):
            with st.expander("Example output", expanded=False):
                st.markdown(prompt_def["example_output"])



# ── Public demo page ───────────────────────────────────────────────────────────
DEMO_CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Source+Sans+3:wght@400;600;700&family=Source+Serif+4:opsz,wght@8..60,400;8..60,600&display=swap');
:root{--bg:#F6F7F9;--ink:#17212B;--muted:#5B6773;--rule:#D8DDE3;--ok:#1E7B4F;--ok-bg:#DDEFE4;--bad:#B42318;--bad-bg:#F9D9D5;}
html,body,.stApp,[data-testid="stAppViewContainer"]{background:var(--bg)!important;color:var(--ink)!important;}
header[data-testid="stHeader"],[data-testid="stToolbar"],[data-testid="stDecoration"],footer,#MainMenu,[data-testid="stSidebar"],[data-testid="collapsedControl"]{display:none!important;}
.block-container{max-width:720px!important;padding:2.5rem 1.25rem 4rem!important;}
.stApp *{font-family:'Source Sans 3',system-ui,sans-serif;}
.stApp h1.d-title,.d-title{font:700 2rem/1.15 'Source Sans 3',sans-serif!important;letter-spacing:-.01em!important;margin:0 0 .8rem!important;padding:0!important;color:var(--ink);}
.d-lede{font-size:1.08rem;line-height:1.55;color:var(--ink);margin:0 0 .4rem;max-width:60ch;}
.d-note{font-size:.9rem;color:var(--muted);margin:0 0 2.2rem;max-width:60ch;}
.stApp h2.d-h,.d-h{font:600 1.3rem/1.3 'Source Sans 3',sans-serif!important;letter-spacing:0!important;margin:2.4rem 0 .35rem!important;padding:1.1rem 0 0!important;border-top:1px solid var(--rule);color:var(--ink);}
.d-sub{font-size:.92rem;color:var(--muted);margin:0 0 .9rem;max-width:62ch;line-height:1.5;}
table.ledger{width:100%;border-collapse:collapse;font-size:.95rem;font-variant-numeric:tabular-nums;}
table.ledger,table.ledger th,table.ledger td{border-left:0!important;border-right:0!important;}
table.ledger th{font-weight:600;color:var(--muted);text-align:right;padding:.45rem .5rem;border-bottom:1.5px solid var(--ink);font-size:.85rem;}
table.ledger td{text-align:right;padding:.5rem .5rem;border-bottom:1px solid var(--rule);}
table.ledger th:first-child,table.ledger td:first-child{text-align:left;padding-left:0;}
table.ledger tr.total td{font-weight:700;border-top:1.5px solid var(--ink);border-bottom:1.5px solid var(--ink);}
table.ledger .fa{display:inline-block;min-width:1.1em;text-align:center;font-size:.78rem;font-weight:700;border-radius:3px;padding:0 .2em;}
table.ledger .fa.f{color:var(--ok);background:var(--ok-bg);} table.ledger .fa.a{color:var(--bad);background:var(--bad-bg);}
table.src td:nth-child(2){text-align:left;color:var(--muted);} table.src th:nth-child(2){text-align:left;}
table.src td.m{text-align:center;font-weight:700;width:2rem;} td.m.ok{color:var(--ok);} td.m.bad{color:var(--bad);}
.paper{font-family:'Source Serif 4',Georgia,serif;font-size:1.05rem;line-height:1.7;background:#fff;border:1px solid var(--rule);border-radius:4px;padding:.9rem 1.25rem .5rem;}
.paper *{font-family:'Source Serif 4',Georgia,serif!important;}
.paper h3{font:600 .85rem/1.3 'Source Sans 3',sans-serif!important;color:var(--muted);margin:1.1rem 0 .15rem!important;padding:0!important;}
.paper h3:first-child{margin-top:0!important;}
.paper h3{font-family:'Source Sans 3',sans-serif!important;}
.paper p{margin:0 0 .6rem!important;max-width:62ch;}
mark.fig{color:inherit;padding:.02em .18em;border-radius:3px;font-variant-numeric:tabular-nums;}
mark.fig.ok{background:var(--ok-bg);} mark.fig.bad{background:var(--bad-bg);box-shadow:inset 0 -2px 0 var(--bad);font-weight:600;}
.key{font-size:.88rem;color:var(--muted);margin:.2rem 0 .8rem;}
.key mark{font-family:'Source Sans 3',sans-serif;}
.status{margin:.7rem 0 0;font-size:1rem;line-height:1.5;}
.status b{font-weight:700;} .status.ok b{color:var(--ok);} .status.bad b{color:var(--bad);}
.d-foot{margin-top:3rem;padding-top:1rem;border-top:1px solid var(--rule);font-size:.92rem;color:var(--muted);line-height:1.6;}
.d-foot a{color:var(--ink);text-decoration-thickness:1px;text-underline-offset:3px;}
details,[data-testid="stExpander"]{border-color:var(--rule)!important;background:transparent!important;}
[data-testid="stExpander"] summary,[data-testid="stExpander"] summary p{font-size:.95rem;color:var(--ink)!important;}
@media (max-width:480px){.d-title{font-size:1.6rem;} .paper{padding:.2rem .9rem .8rem;font-size:1rem;} table.ledger{font-size:.88rem;} table.ledger th,table.ledger td{padding:.45rem .3rem;}}
</style>
"""


def _status(rows: list[dict], inputs: dict) -> str:
    passed, total = demo_tieout.summarise(rows)
    foot = demo_tieout.foot_check(inputs)
    cls = "ok" if passed == total else "bad"
    line1 = (f'<div class="status {cls}"><b>{passed} of {total} figures traced.</b> '
             f'<span>{"Every figure is in the table or computed from it." if passed == total else f"{total - passed} are not in the table."}</span></div>')
    side = "adverse" if foot.total < 0 else "favourable"
    line2 = (f'<div class="status {"ok" if foot.passed else "bad"}"><b>The table foots.</b> '
             f'<span>{"The lines sum to £" + format(abs(foot.components), ",.0f") + " " + side + ", matching the EBITDA variance." if foot.passed else "The lines do not sum to the EBITDA variance."}</span></div>')
    return line1 + line2


def render_demo() -> None:
    d = demo_tieout.load_demo()
    inputs = d["input"]
    ok_rows = demo_tieout.tie_out_rows(d["output_ok"], inputs)
    bad_rows = demo_tieout.tie_out_rows(d["output_misstated"], inputs)

    st.markdown(DEMO_CSS, unsafe_allow_html=True)
    st.markdown(
        '<h1 class="d-title">AI wrote the commentary. Code checked every number.</h1>'
        '<p class="d-lede">Variance commentary drafted by a prompt from the Finance AI Library, '
        'then every figure in it traced back to the budget and actuals.</p>'
        '<p class="d-note">The company and all figures are invented. The commentary is a stored sample, '
        'so nothing is sent to a model when you open this page.</p>',
        unsafe_allow_html=True,
    )

    st.markdown(
        f'<h2 class="d-h">The numbers</h2>'
        f'<p class="d-sub">{inputs["reporting_entity"]}, {inputs["period"]}, in £. '
        f'Material above £{inputs["materiality_threshold_abs"]:,.0f} or {inputs["materiality_threshold_pct"]:g}%. '
        f'F is favourable, A is adverse.</p>' + demo_tieout.numbers_table_html(inputs),
        unsafe_allow_html=True,
    )

    st.markdown(
        '<h2 class="d-h">The commentary, checked</h2>'
        '<p class="key">Each figure is highlighted: <mark class="fig ok">green</mark> traced to the table, '
        '<mark class="fig bad">red</mark> did not. Tap a figure to see its source.</p>'
        + demo_tieout.marked_html(d["output_ok"], inputs) + _status(ok_rows, inputs),
        unsafe_allow_html=True,
    )
    with st.expander(f"Where each of the {len(ok_rows)} figures came from"):
        st.markdown(demo_tieout.ledger_html(ok_rows), unsafe_allow_html=True)

    st.markdown(
        '<h2 class="d-h">When a figure is wrong</h2>'
        '<p class="d-sub">Same commentary with one slip: the staff cost overspend is written as £8,300 (6.1%). '
        'The table gives £7,300 (5.4%). It reads as plausible, which is why the check exists.</p>'
        + demo_tieout.marked_html(d["output_misstated"], inputs) + _status(bad_rows, inputs),
        unsafe_allow_html=True,
    )
    with st.expander("The figures that failed"):
        st.markdown(demo_tieout.ledger_html(bad_rows, only_failures=True), unsafe_allow_html=True)

    links = [f'<a href="{README_RESULTS_URL}">How the library is tested</a>']
    if LINKEDIN_URL:
        links.append(f'<a href="{LINKEDIN_URL}">Keyaan Martin on LinkedIn</a>')
    st.markdown(
        '<div class="d-foot">The check is plain code, not another model. It finds each figure in the text, '
        'compares it with the table to the precision it was written at, and reports anything it cannot trace. '
        'It does not judge whether the explanation is right, only whether the numbers are.<br><br>'
        + " &nbsp;·&nbsp; ".join(links) + "</div>",
        unsafe_allow_html=True,
    )


# ── Main ────────────────────────────────────────────────────────────────────────
def main() -> None:
    if DEMO_MODE:
        render_demo()
        return

    st.title("Finance AI Library")
    st.caption("19 AI prompts for management accountants · Anthropic · OpenAI · Any compatible LLM")

    provider_cfg = sidebar_provider()

    prompts = load_all_prompts()
    filtered = sidebar_filters(prompts)

    # State: which prompt is open
    if "selected_prompt_id" not in st.session_state:
        st.session_state.selected_prompt_id = None

    # Layout: card grid on left, run panel on right (or full width when narrow)
    if st.session_state.selected_prompt_id is None:
        # Browse mode: card grid
        st.markdown(f"**{len(filtered)} prompt{'s' if len(filtered) != 1 else ''} found**")
        cols = st.columns(2)
        for i, p in enumerate(filtered):
            with cols[i % 2]:
                clicked = render_prompt_card(p, st.session_state.selected_prompt_id)
                if clicked:
                    st.session_state.selected_prompt_id = p["id"]
                    st.rerun()
    else:
        # Run mode
        if st.button("← Back to library"):
            st.session_state.selected_prompt_id = None
            # Clear cached response for this prompt
            for key in list(st.session_state.keys()):
                if key.startswith("response_"):
                    del st.session_state[key]
            st.rerun()

        prompt_def = next((p for p in prompts if p["id"] == st.session_state.selected_prompt_id), None)
        if prompt_def is None:
            st.error("Prompt not found.")
            st.session_state.selected_prompt_id = None
        else:
            render_run_panel(prompt_def, provider_cfg)


if __name__ == "__main__":
    main()
