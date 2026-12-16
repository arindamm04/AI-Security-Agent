# Build log

One line per command that failed during the advanced build, and how it was fixed.

| Phase | What failed | Fix |
|---|---|---|
| 0 | `git cherry-pick 6b45dfe`: conflict in `app/guardrails.py` (import order) | Kept my sorted imports, added `import re` |
| 0 | Groq models `llama-3.3-70b-versatile` / `llama-3.1-8b-instant` not available to my key | Used `openai/gpt-oss-120b` (main) and `openai/gpt-oss-20b` (fallback): open-weight models hosted on Groq |
| 0 | `docker compose up`: `Bind for 0.0.0.0:6379 failed: port is already allocated` (another project's Redis/Postgres) | Made host ports configurable: `REDIS_HOST_PORT=6380`, `POSTGRES_HOST_PORT=5433` in `.env` |
| 0 | Report started with the model's hidden reasoning ("We need to produce...") | gpt-oss returns a `thought` block first; app reads `content[0]`. Set `extra_body` `include_reasoning=false`, `reasoning_effort=low` in `tensorzero.toml` |
| 0 | TensorZero log: `429 Too Many Requests ... TPM Limit 8000` | Normal on the free tier; routing falls back to the 20b model automatically |
