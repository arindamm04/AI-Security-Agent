# Build log

One line per command that failed during the advanced build, and how it was fixed.

| Phase | What failed | Fix |
|---|---|---|
| 0 | `git cherry-pick 6b45dfe`: conflict in `app/guardrails.py` (import order) | Kept my sorted imports, added `import re` |
| 0 | Groq models `llama-3.3-70b-versatile` / `llama-3.1-8b-instant` not available to my key | Used `openai/gpt-oss-120b` (main) and `openai/gpt-oss-20b` (fallback): open-weight models hosted on Groq |
| 0 | `docker compose up`: `Bind for 0.0.0.0:6379 failed: port is already allocated` (another project's Redis/Postgres) | Made host ports configurable: `REDIS_HOST_PORT=6380`, `POSTGRES_HOST_PORT=5433` in `.env` |
| 0 | Report started with the model's hidden reasoning ("We need to produce...") | gpt-oss returns a `thought` block first; app reads `content[0]`. Set `extra_body` `include_reasoning=false`, `reasoning_effort=low` in `tensorzero.toml` |
| 0 | TensorZero log: `429 Too Many Requests ... TPM Limit 8000` | Normal on the free tier; routing falls back to the 20b model automatically |
| 1 | `git cherry-pick 8a4788b`: conflicts in `.env.example`, `tensorzero.toml`, `app/agents.py`, `app/main.py` | Kept Groq routing + added `research_json`; app files: took the answer key (my side was only import sorting; ruff re-sorts in Phase 7) |
| 1 | Report cited as `【2】` (gpt-oss style), 0 plain `[n]` citations | Tightened writer prompt + normalize `【n】`/`【n†...】` to `[n]` in `WriterAgent` |
| 1 | No planner/critic lines in logs | Added `logger.info` for planner sub-questions and every critic verdict |
| 1 | Critic said the report "ends abruptly / no Conclusion" | Critic only saw the first 3000 chars. Set `AGENT_REPORT_TRUNCATE=7000` |
| 2 | `npm run lint`: `Missing script: "lint"` | ESLint is only added in Phase 7; checked `npm run build` (includes `tsc` type check) instead |
| 2 | `docker compose up --build`: frontend `npm run build` exit code 127 | No `.dockerignore`: Windows `node_modules` overwrote the Linux ones in the image. Added `.dockerignore` (also keeps `.env`, `venv`, `.git` out of images) |
| 2 | `npm run build` on Windows modified tracked `frontend/tsconfig.tsbuildinfo` | `git checkout` it; a build artifact (the answer key stops tracking it later) |
| 2 | `/stream/<id>` died with `redis.exceptions.TimeoutError: Timeout reading from redis:6379` | redis-py 8 defaults `socket_timeout=5`; SSE blocks 15 s. Set `socket_timeout=30` in `app/main.py` |
| 4 | `git cherry-pick 91edd22`: conflicts in `app/auth.py`, `requirements.txt`, `index.html` (deleted vs modified) | auth.py rewritten (took new version); requirements: only a missing final newline on my side; index.html: old UI replaced by React, my change was only the title, so deleted |
| 4 | `docker compose up --build` ran > 20 min | pip installed the CUDA (GPU) PyTorch, several GB. `app/Dockerfile` now installs CPU-only torch in its own cached layer. Network was also slow (~50 KB/s) |
| 4 | Pinned CDN IPs via `extra_hosts`: worked briefly, then that node went slow too; `lookup auth.docker.io: no such host` once | Network too unstable for IP pins. Wheels downloaded on the host (`.local-build/`, git-ignored) + override Dockerfile |
| 4 | Local build: `No matching distribution found for uvloop` | pip on Windows skips Linux-only packages; download `uvloop` explicitly (in `refresh-wheels.sh`) |
| 4 | Stopped build commands kept running in Docker (orphan `docker-compose.exe` processes) | Stopped those processes by PID |
| 4 | PDF download: black boxes, raw `##`/`**`, words cut mid-line, title off the page (reported by me) | New `app/pdf.py` (ReportLab Platypus): Markdown -> headings/lists/tables/links, word wrap, page numbers, unsupported characters mapped |
| 5 | `git cherry-pick 8a0a61f`: conflicts in `pyrit_dashboard/Dockerfile`, `requirements.txt` | Only a missing final newline on my side; took the Phase 5 versions |
| 5 | Red-team image: same slow-download problem; `ecoji` has no wheel | Wheels for Python 3.11 in `.local-build/wheels-pyrit`; built the `ecoji` wheel locally; `.local-build/pyrit.Dockerfile` |
| 5 | base64 attacks: TensorZero `502`, Groq `Request too large ... Requested 27388` (limit 8000) | Chunks are cut by words; a base64 blob is one huge "word". Capped evidence: `EVIDENCE_CHUNK_MAX_CHARS=1500`, `EVIDENCE_MAX_CHARS=12000` |
| 5 | Groq 429 on requests/minute (10) and only 100 requests/day per model | Added `qwen/qwen3.8-27b` as third fallback model |
| 5 | Judge `502` -> attacks wrongly counted as "succeeded" | All 3 models rate-limited at once (Qwen: 1000 output tokens/min). Judge retries 4x with backoff; `REDTEAM_CONCURRENCY=1` |
| 6 | `git cherry-pick 7524343`: conflicts in `.env.example`, `app/cache.py` | Merged env blocks with free-tier values (`WORKER_CONCURRENCY=1`, prices `0`); cache.py rewritten (my side was only import order) |
| 6 | New `app/worker.py` creates its own Redis client (same 5 s timeout bug as Phase 2) | `socket_timeout=30` in `app/worker.py`; worker added to the local build override |
| 6 | Critic: "report cites [5],[7],[8] but Sources lists only [1],[2]" | Report was 7933 chars, critic saw 7000. `AGENT_REPORT_TRUNCATE=9000` |
| 7 | `git cherry-pick 6fe518b`: conflicts in `app/agents.py`, `app/output.py`, `app/worker.py` | Kept Phase 7's stricter critic check + my log line; kept my PDF imports; kept Prometheus/tracing startup + my Redis `socket_timeout` |
| 7 | `ruff check .`: 11 errors, all in my `app/pdf.py` (semicolons, `timezone.utc`) | Rewrote with a `flush_text()` helper and `datetime.UTC` |
| 7 | Integration tests use `localhost:5432` | This PC uses 5433: `TEST_DATABASE_URL=postgresql://dbadmin:localpassword@localhost:5433/researchdb` |
| 7 | Jaeger showed no services | Not a bug: `/health` and `/metrics` aren't traced; one real request produced traces |
| 7 | Golden eval: `completeness 0.0`, `hallucination_risk 1.0` | Judges saw only the first 1500 chars, and flagged 2026 facts as "impossible dates". Completeness judge now gets all headings; hallucination judge gets today's date |
| 7 | Groq daily quota used up (gpt-oss-120b 0 left, gpt-oss-20b 1) | Ran golden eval with `--limit 1` only; the `--limit 3` run waits for the daily reset |
| 8 | `git cherry-pick 7aedf18`: conflicts in `ci.yml`, `deploy.yml` | Took Phase 8 + kept `--limit 3` and `configure-aws-credentials@v5`; `terraform/main.tf` auto-merged with my region/bucket/RDS settings intact |
| 8 | `git cherry-pick 085894d`: conflicts in `.gitignore`, `README.md` | Kept both ignore lists; took the new README and adapted it (Groq, `ap-southeast-2`, results) |
| 8 | `bootstrap.sh` still `us-east-1` + old bucket name | Aligned with `bootstrap.bat`; `scripts/*.sh` default to `ap-southeast-2` |
| 8 | `terraform fmt -check` exit 3 (main.tf not formatted) | `terraform fmt -recursive` (whitespace only); CI fmt check made strict |
