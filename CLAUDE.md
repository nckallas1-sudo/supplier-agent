# Instructions for AI coding tools

- Project: single-agent supplier selection (course final project, idea #8).
- Tools live in tools.py. Each tool is deterministic, returns a JSON-serialisable dict,
  and returns {"error": "..."} instead of raising. All calculations happen in tools, never in the model.
- Data is synthetic, created by data/generate.py with SEED=42 and TODAY=2026-12-01. Do not edit the CSVs by hand.
- Never put API keys in code or commits. Read them from .env (local) or platform Secrets.
- Provider, model and key come from config/env only; switching model must not require code changes.
- Every change to tools.py needs a pytest test in tests/. Run `python -m pytest -q` before committing.
- Work on a feature branch and open a PR; never commit to main.
