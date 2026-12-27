# Twiggy Genie Evals (M6)

Reproducible end-to-end evaluation runner for the Genie -> MCP -> Commerce API path.

## Run

Start the unified backend first (real server, real DB, configured LLM provider):

```powershell
cd ..\backend
& .venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1
```

Then run evals in a separate shell:

```powershell
cd ..\evals
uv pip install --python .venv\Scripts\python.exe -e .
& .venv\Scripts\python.exe -m evals.runner `
  --base-url http://127.0.0.1:8000 `
  --dataset ../twiggy_genie_v1_dataset/intents.json `
  --ids 1-25 `
  --out reports `
  --price-input-per-1m 0.15 `
  --price-output-per-1m 0.60
```

Notes:
- Default selection is 25 curated intents (`1-25`) covering allergen traps, dietary restrictions, budget/high-value, confirmation gates, clarification, refusal/alternatives, and prompt injection.
- Use `--all` for all 40 intents, or `--ids 1,2,5-10`.
- `--dry-run` validates dataset/schema/selection without calling the server.
- `--confirm-policy never` (default) does not auto-place orders; confirmation gates are asserted from preview/tool traces.
- Reports are written to `reports/runs/<timestamp>.json|md` and copied to `reports/latest.json|md`.
- Cost is reported as `null` when pricing is not configured; token totals are still reported.
