# finance-ai-library

Vendor-agnostic library of 19 AI prompts for management accountants — variance commentary, month-end close, board reporting, headcount and costing narratives. Works with Anthropic Claude, OpenAI GPT, or any OpenAI-compatible endpoint (Ollama, Groq, Mistral), so it isn't locked to a single provider or a single AI vendor's pricing.

## Quick start

```bash
pip install -r requirements.txt
cp .env.example .env   # add your API key(s)

python cli.py list
```

`cli.py list` prints all 19 prompts with their category and difficulty. From there:

```bash
python cli.py info variance_commentary
python cli.py preview pl_deep_dive --input '{"period":"Oct 2025", ...}'
python cli.py run adverse_volume_variance --input input.json --provider anthropic
```

Or browse and run everything from the browser:

```bash
streamlit run app/streamlit_app.py --server.port 8513
```

### Public demo (no API key)

```bash
DEMO_MODE=1 streamlit run app/streamlit_app.py --server.port 8513
```

Opens on `variance_commentary` with invented budget-against-actual data, a stored commentary, and a tie-out panel that traces every figure in it to the table. One stored example misstates a figure so you can see the check fail. No model is called. Sample files are in `examples/`; the check is `lib/demo_tieout.py`.

## Prompt catalogue

| Category | Count | Key prompts |
|---|---|---|
| variance | 5 | variance_commentary, waterfall_narrative, budget_vs_actual_narrative, adverse_volume_variance, favourable_price_variance |
| month_end | 4 | vat_rec, close_checklist_generator, prepayments_schedule, accruals_review |
| reporting | 6 | pl_deep_dive, budget_reforecast, margin_bridge, board_pack_narrative, kpi_commentary, rolling_forecast_assumptions |
| headcount | 2 | headcount_forecast, departmental_spend_commentary |
| costing | 2 | overhead_absorption, cost_centre_deep_dive |

## Why vendor-agnostic?

Most "AI for accounting" tooling ships hard-wired to one model provider, which means a prompt library built on it dies the moment that vendor changes pricing, deprecates a model, or simply isn't the one your firm has approved. Every prompt here is defined once as a YAML spec — inputs, computed fields, system prompt, user prompt template — and rendered through a thin provider interface (`lib/providers/`) that swaps between Anthropic, OpenAI, and any OpenAI-compatible endpoint (Ollama for fully local/offline use, Groq, Mistral) with a single `--provider` flag. The prompt logic and the model call are decoupled, so the library stays useful regardless of which AI vendor a given firm standardises on.

## Architecture

```
finance-ai-library/
├── prompts/              # 19 YAML prompt definitions
│   ├── variance/
│   ├── month_end/
│   ├── reporting/
│   ├── headcount/
│   └── costing/
├── lib/
│   ├── loader.py         # Load/filter YAML prompt definitions
│   ├── renderer.py       # Input coercion, computed fields, template rendering
│   ├── runner.py         # Orchestrates: load → render → call → return
│   └── providers/
│       ├── base.py       # Abstract LLMProvider interface
│       ├── anthropic_provider.py
│       └── openai_provider.py  # Also covers Ollama, Groq, etc.
├── app/
│   └── streamlit_app.py  # Unified UI (port 8513)
└── cli.py                # Command-line runner
```

## Adding a new prompt

1. Create a YAML file in the appropriate `prompts/<category>/` directory
2. Follow the schema below (see any existing YAML for a full example)
3. Restart the Streamlit app

## YAML schema

Each YAML prompt file has these top-level fields:

- `id` — unique string identifier
- `title` — human-readable name
- `category` — one of: variance | month_end | reporting | headcount | costing
- `tags` — list of strings
- `difficulty` — beginner | intermediate | advanced
- `inputs` — list of input definitions (key, label, type, required, example)
- `computed_fields` — dict of {name: python_expression} evaluated before rendering
- `system_prompt` — the LLM system prompt (literal block scalar)
- `user_prompt_template` — template with {field_name} placeholders
- `output_spec` — output format description (optional)
- `error_handling` — dict of error cases (optional)
- `example_input` / `example_output` — for the UI "Load example" button

## Provider support

| Provider | Pass to `--provider` | Notes |
|---|---|---|
| Anthropic Claude | `anthropic` | ANTHROPIC_API_KEY |
| OpenAI GPT | `openai` | OPENAI_API_KEY |
| Ollama (local) | `openai_compatible` | base_url=http://localhost:11434/v1, api_key=ollama |
| Groq | `openai_compatible` | base_url=https://api.groq.com/openai/v1 |
| Mistral | `openai_compatible` | base_url=https://api.mistral.ai/v1 |

## Port

Streamlit: **8513**

## Superseded projects

This library supersedes two earlier, single-vendor projects — both now archived, content preserved and improved here:
- `finance-skills-library/` — 7 Claude Code skills (.md format, Anthropic-only)
- `accounting-prompt-library/` — 12 JSON prompts (Anthropic-only, no system prompts)
