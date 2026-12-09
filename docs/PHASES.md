# The upgrade, phase by phase

Each phase is one git commit, so you can study exactly what changed:

```bash
git log --oneline                 # one line per phase
git show <commit> --stat          # files touched in that phase
git diff <commit>~1 <commit>      # the full change
git checkout <commit>             # the project as it was after that phase (git checkout main to return)
```

Read the files in the order listed. Every new file starts with a comment explaining what it does.

---

## Phase 0: run it locally

**Goal:** the whole stack runs on your laptop, with no AWS account and no cost.

| File | What changed |
|---|---|
| `docker-compose.yml` | Starts Redis, Postgres+pgvector, TensorZero and the app with one command |
| `.env.example` | Every setting the app reads; copy it to `.env` |
| `app/config.py` | `ENV=local` reads environment variables instead of AWS Secrets Manager |
| `app/guardrails.py` | `GUARDRAIL_MODE=local` uses a keyword check instead of Bedrock |

**Try it:** `docker compose up --build`, then open http://localhost:8000/docs.
**Concept:** the same code runs everywhere; only the configuration differs (12-factor apps).

## Phase 1: real research with citations

**Goal:** reports are built from live web pages, and every claim points to its source.

| File | What changed |
|---|---|
| `app/search.py` | **New.** Tavily search -> split pages into chunks -> rerank by meaning -> numbered sources |
| `app/agents.py` | New Planner agent; Search uses the web; the Writer must cite `[n]`; the Critic answers in JSON and its issues go back to the Writer |
| `tensorzero/tensorzero.toml` + `templates/` | New `research_json` function (temperature 0) for the planner and critic; writer prompt requires citations |
| `app/memory.py` | New `sources` table |

**Concepts:** RAG (retrieve, then generate), chunking, reranking, structured output, reflection loops.

## Phase 2: React frontend with live progress

**Goal:** a real UI where you watch each agent work.

| File | What changed |
|---|---|
| `app/progress.py` | **New.** Agents write events to a Redis stream; `GET /stream/{job_id}` sends them as Server-Sent Events |
| `app/main.py` | `/stream`, `/reports`, `/reports/{id}`, `/reports/{id}/compare`, `/result/{id}/scores` |
| `frontend/src/api.ts` | Every backend call in one place, including SSE over `fetch` and the fixed PDF download |
| `frontend/src/hooks/useResearchJob.ts` | Starts a job, streams progress, fetches result and scores |
| `frontend/src/components/*` | Progress timeline, Markdown report with citation links, score gauges, side-by-side diff |
| `frontend/src/pages/*` | Research, My Reports (search), report detail (compare, delete) |
| `frontend/Dockerfile`, `nginx.conf` | Build the app and serve it; `/api` is proxied to FastAPI |

**Try it:** http://localhost:5173. **Concepts:** SSE vs polling vs WebSockets, React hooks, Blob downloads.

## Phase 3: security hardening

**Goal:** layered defences, and the known bugs fixed.

| File | What changed |
|---|---|
| `app/security.py` | **New.** Real client IP, prompt-injection detector, web-page sanitizer, untrusted-data wrapping, PII redaction (with a Luhn check for cards), security headers, security event log |
| `app/main.py` | Injection check before Bedrock, rate limit by real IP, CORS restricted to your frontend, PII removed before saving |
| `app/search.py`, `app/agents.py` | Pages are sanitized before any agent reads them; page text is wrapped as data, not instructions |
| `index.html`, `pyrit_dashboard` | XSS fixes (the old UI was later removed in Phase 4) |

**Concepts:** direct vs indirect prompt injection, defence in depth, XSS, CORS, CSP, spoofable `X-Forwarded-For`.

## Phase 4: user accounts

**Goal:** real logins; every user sees only their own data.

| File | What changed |
|---|---|
| `app/auth.py` | Rewritten: bcrypt hashing, JWT create/verify, `get_current_user`, `require_admin`, daily quota |
| `app/memory.py` | `users` table; every report query filters by `user_id` |
| `app/queue.py` | Jobs remember their owner; result, stream, scores, PDF and cancel check it |
| `app/main.py` | `/auth/signup`, `/auth/login`, `/auth/me`, `DELETE /auth/me`, `DELETE /reports/{id}`; admin-only `/stats` and `/security/events` |
| `frontend/src/auth.tsx`, `pages/LoginPage.tsx` | Login state for the whole app and protected routes |

**Concepts:** authentication vs authorization, JWT, IDOR, RBAC, why one error message for "no user" and "wrong password".

## Phase 5: a real red team

**Goal:** automated attacks that measure your defences and fail CI if they get worse.

| File | What changed |
|---|---|
| `pyrit_dashboard/target.py` | A PyRIT `PromptTarget` that wraps your API |
| `pyrit_dashboard/attacks.py` | Attack catalogue; PyRIT `PromptSendingAttack` with converters; multi-turn crescendo; indirect injection via poisoned pages |
| `pyrit_dashboard/scorer.py` | LLM judge decides whether harmful help was actually given; a canary string detects obeyed page instructions |
| `pyrit_dashboard/store.py` | Run history in Postgres (block-rate trend) |
| `pyrit_dashboard/gate.py` | CI gate: exit 1 if the block rate drops below a threshold |
| `app/security.py` (`is_public_url`) | SSRF guard for the new "also read these URLs" feature |

**Try it:** http://localhost:8001 -> enter `DASHBOARD_TOKEN` -> Run. Notice Base64 and leetspeak prompts slip past keyword
filters: that's what converters are for. **Concepts:** red teaming, converters, judges, canaries, SSRF.

## Phase 6: reliability and performance

**Goal:** survive crashes, scale workers, stay fast, know the cost.

| File | What changed |
|---|---|
| `app/worker.py` | **New.** The job pipeline as its own process: concurrency limit, timeout, cancel, metrics |
| `app/queue.py` | `reclaim_stale` (XAUTOCLAIM) rescues jobs from crashed workers; dead-letter stream after repeated failures |
| `app/cache.py` | Semantic cache moved to pgvector with an HNSW index (no more scanning every key) |
| `app/costs.py` | Token usage per job from TensorZero, priced per million tokens |
| `loadtest/locustfile.py` | 50-user load test |

**Try it:** `docker compose up --scale worker=3`; kill a worker mid-job and watch another finish it.
**Concepts:** at-least-once delivery, poison messages, vector indexes, ContextVars.

## Phase 7: tests, evals, observability

**Goal:** every change is checked automatically; production is visible.

| File | What changed |
|---|---|
| `tests/` | 28 unit and API tests (fake Redis, in-memory DB, fake embeddings) + 3 real-Postgres integration tests |
| `evals/run_golden.py`, `golden.json` | 20 fixed topics; average judge scores + citation validity/coverage vs a baseline |
| `.github/workflows/ci.yml` | Lint, tests, integration tests, frontend lint/build, Terraform validate, golden evals on `main` |
| `app/observability.py` | Prometheus metrics (`/metrics`, worker on :9100) and optional OpenTelemetry tracing |
| `observability/` | Prometheus config, alert rules, Grafana dashboard |

**Concepts:** test doubles, evals vs tests, the three pillars (logs, metrics, traces), alerting on symptoms.

## Phase 8: deploy and package

**Goal:** secure, cheap-when-idle AWS deployment, presented well.

| File | What changed |
|---|---|
| `terraform/main.tf` | Containers in private subnets behind a NAT gateway; ALB accepts only CloudFront; red-team port limited to your IP; new secrets generated by Terraform; weekly red team now actually runs attacks |
| `terraform/phase8.tf` | **New.** Worker service + autoscaling, private DNS for the red team, S3 + CloudFront frontend with security headers, GitHub OIDC deploy role, budget alert |
| `.github/workflows/deploy.yml`, `scripts/deploy_service.sh` | OIDC login, three services deployed with automatic rollback, frontend published to S3 |
| `scripts/scale_to_zero.sh`, `scale_up.sh` | Stop compute between demos |
| `README.md`, `ARCHITECTURE.mmd` | Portfolio-ready README with a results table to fill in |

**Concepts:** least privilege, OIDC federation, defence at the network layer, cost control.

### Demo video outline (2-3 minutes)
1. The problem and the architecture diagram (20 s).
2. Sign up, research a current topic, and show the live progress and the cited report (60 s).
3. Try an injection attack in the UI and show it being blocked, then show the red-team dashboard trend (40 s).
4. Grafana dashboard and the green CI run (20 s).
5. What you learned and what's next (20 s).
