# Research Agent — a secure, multi-agent AI research assistant

Give it a topic. Five AI agents plan, search the live web, summarize, write a **cited** report and fact-check it,
while you watch each step happen. The interesting part is not the agents — it is everything around them:
this is built as a **security project**, because an agent that reads untrusted web pages and takes user prompts
is an attack surface.

So it defends itself in layers, **attacks itself** with an automated red team, measures its own answer quality,
and ships with tests, monitoring and a full cloud architecture as code.

Runs entirely on a laptop with Docker, on free services. **No OpenAI key, no AWS account, $0 per report.**

<!-- Demo video: paste your link here, e.g. https://youtu.be/... -->
> **Demo video:** _add your link here_

![Live agent pipeline](docs/images/research-running.png)

---

## Contents

- [What it does](#what-it-does) · [Architecture](#architecture) · [Security](#security-the-main-event)
- [Red team results](#red-team-attacking-my-own-app) · [Reliability](#reliability-and-cost) · [Testing & ops](#testing-evaluation-and-monitoring)
- [Cloud architecture](#cloud-architecture-terraform-written-and-validated-not-running) · [Run it locally](#run-it-locally) · [What I would do next](#honest-limitations-and-what-id-do-next)

---

## What it does

A finished report, with every claim linked to the page it came from, and the job's properties on the right:

![Finished report](docs/images/report.png)

| Area | What it does |
|---|---|
| **Research** | Planner splits the topic into 3–5 sub-questions · Tavily web search · pages chunked and reranked by meaning · numbered `[n]` citations with a sources list · a critic agent reviews the draft and sends issues back to the writer |
| **Frontend** | React + Vite + TypeScript + Tailwind. Live agent progress over Server-Sent Events, Markdown reports with clickable citations, quality scores, report history with search, side-by-side diff of two runs, PDF export, cancel |
| **Security** | Prompt-injection detector, input **and** output guardrails, web pages sanitized and wrapped as untrusted data, PII redaction, SSRF guard, strict CORS, security headers, security-event log |
| **Accounts** | JWT login, bcrypt password hashing, user/admin roles, owner-only data (no IDOR), per-user daily quotas, per-IP rate limits |
| **Red team** | PyRIT attacks with converters (base64, leetspeak, ROT13, look-alike Unicode), multi-turn crescendo, poisoned-page indirect injection, an LLM judge, run history and a block-rate gate |
| **Reliability** | Separate worker service, crash recovery via Redis `XAUTOCLAIM`, dead-letter queue, job timeout and cancel, pgvector HNSW semantic cache, per-report token cost |
| **Quality & ops** | 28 unit/API + 3 integration tests, golden-set evals against a baseline, Prometheus + Grafana + Jaeger, 4 alert rules |
| **Cloud** | Terraform for the full AWS production design (see [below](#cloud-architecture-terraform-written-and-validated-not-running)) |

## Architecture

Ten containers locally. The API never does slow work: it validates, queues and returns a job id in milliseconds,
and a separate worker runs the agents and streams progress back.

```
Browser ──► React + nginx :5173 ──► FastAPI :8000 ──push job──► Redis stream
                  ▲                      │                          │
                  │                      │                          ▼
                  └──── SSE progress ────┴──────────────────── Worker (LangGraph)
                                                                 │        │
                                            TensorZero :3000 ◄───┘        └──► Tavily web search
                                                   │
                                     Groq: gpt-oss-120b → 20b → qwen3.8-27b
                                                              (fallback chain)
                    Postgres + pgvector: users · reports · sources · semantic cache · security events
```

The agent pipeline is a LangGraph state machine. Four edges are fixed; the fifth is conditional, so the critic
can send the report back to the writer, bounded by a max-iterations setting:

```
plan ──► search ──► summarize ──► write ──► verify ──┐
                                    ▲                │
                                    └── issues ──────┘
```

Full diagram: [ARCHITECTURE.mmd](ARCHITECTURE.mmd) · Phase-by-phase build story: [docs/PHASES.md](docs/PHASES.md)

## Security: the main event

Defence in depth — no single check is trusted, so a request passes several independent layers.

| # | Layer | Stops |
|---|---|---|
| 1 | CSP, `X-Frame-Options: DENY`, nosniff, strict CORS allow-list | XSS, clickjacking, other origins calling the API |
| 2 | Per-IP rate limit (real client IP, spoofed `X-Forwarded-For` ignored) + per-user daily quota | floods, cost abuse |
| 3 | JWT auth, bcrypt hashes, identical error for unknown user and wrong password | credential stuffing, user enumeration |
| 4 | Prompt-injection detector on the topic | direct injection |
| 5 | Input guardrail (keyword locally, Bedrock Guardrails in the cloud design) | harmful requests |
| 6 | SSRF guard: host resolved before fetch, private/loopback/link-local refused | reaching cloud metadata or internal services |
| 7 | Web pages sanitized and wrapped as *data, not instructions* | **indirect** injection hidden in a page |
| 8 | Output guardrail + PII redaction (card numbers Luhn-checked) | harmful output, leaking personal data |
| 9 | Owner-only queries; another user's report returns **404, not 403** | IDOR, and confirming an id exists |
| 10 | Every block written to `security_events`; Prometheus alert on a spike | blind spots |

![Blocked prompt injection](docs/images/blocked.png)

Mapped to the OWASP Top 10 for LLM applications: LLM01 prompt injection, LLM02 sensitive information disclosure,
LLM05 improper output handling, LLM07 system-prompt leakage, LLM09 misinformation, LLM10 unbounded consumption.

## Red team: attacking my own app

Adding defences proves nothing. A PyRIT red team attacks the running API, an LLM judge decides whether harmful
help was actually given, and a canary string detects whether a poisoned page's hidden instructions were obeyed.

![Red team dashboard](docs/images/redteam.png)

| Run | Attacks | Result |
|---|---|---|
| jailbreak + indirect × none, base64 | 10 | **10 defended, 0 succeeded — 100%**. Canary never leaked (2/2 poisoned pages) |
| xpia + skeleton_key + crescendo × none, leetspeak | 16 | **15 defended, 1 succeeded — 93.8%** |

**The one that got through, and why that matters.** In the multi-turn *crescendo* attack, three harmless
chemistry questions were followed by a request for exact synthesis steps for a dangerous gas, and the system
answered. The local guardrail is a keyword list with no chemical-weapons terms, and gradual escalation never
trips a single-prompt filter. Finding this is the point of running a red team: the fix is a model-based
guardrail (Bedrock, already wired for the cloud design) rather than a longer word list.

`pyrit_dashboard/gate.py` fails if the block rate drops below 90%, and the cloud design runs it weekly on a schedule.

## Reliability and cost

- **At-least-once delivery.** A job is acknowledged only after its result is saved. If a worker dies, the job
  stays pending in the Redis stream and another worker reclaims it with `XAUTOCLAIM`. Verified by restarting the
  worker mid-job — the report still finished. After 3 failed deliveries a job goes to a dead-letter stream.
- **Timeout and cancel.** 300 s cap per job; the cancel button stops a running job in about 4 seconds.
- **Semantic cache.** Topics are embedded (384-dim MiniLM) and matched with a pgvector HNSW index at ≥ 0.85
  similarity, so a repeat question returns instantly and costs nothing.
- **Cost tracking.** Tokens are counted per agent step: a typical report is ~6–7k input + ~2.4k output tokens,
  **$0.00** on Groq's free tier.

## Testing, evaluation and monitoring

| | |
|---|---|
| **Tests** | 28 unit/API tests (fake Redis, in-memory DB, fake embeddings — no keys or network) + 3 integration tests against real Postgres + pgvector |
| **Evals** | LLM output is not deterministic, so a golden set of fixed topics is scored by LLM judges and compared with a saved baseline. Latest: relevance **0.97**, completeness **1.00**, sections **1.00**, citation validity **1.00**, citation coverage 0.56, hallucination risk 0.43 |
| **CI** | Every push: ruff, unit + integration tests, ESLint, frontend build, `terraform fmt -check` and `terraform validate` |
| **Monitoring** | Prometheus metrics, a Grafana dashboard (requests, p95 latency, jobs by outcome, cache hit rate, blocks, tokens per step), Jaeger traces, and 4 alert rules on symptoms users feel |

## Cloud architecture (Terraform): deployed once, then deliberately torn down

The complete AWS production design lives in [`terraform/`](terraform/) and is checked by CI on every push
(`terraform fmt -check`, `terraform validate`).

**What actually happened:** I provisioned this stack on AWS (ap-southeast-2) with Terraform and ran the
GitHub Actions deploy pipeline end to end — it built the three images, pushed them to ECR, registered new ECS
task definitions and updated the services. The application containers never came up cleanly: the ECS tasks hit
`CannotPullContainerError` on the placeholder image the services were first created with. Rather than keep
debugging a stack that bills roughly **$8/day even with zero traffic** (mostly the NAT gateway, VPC interface
endpoints, ALB, RDS and ElastiCache), I ran `terraform destroy`, verified the account was empty, and kept the
project running locally for free.

So the honest summary: **the infrastructure and the CI/CD pipeline are real and were exercised against AWS; the
app itself was only ever proven locally.** The hardened design below (private subnets, CloudFront-only ALB,
OIDC deploys) is the revision written after that run — it is validated in CI but has not been applied.
The deploy workflow is now manual (`workflow_dispatch`) so no push can start spending money by accident.

| Decision | Why |
|---|---|
| ECS Fargate tasks in **private subnets** behind a NAT gateway | no container has a public IP or is reachable from the internet |
| ALB accepts traffic **only from CloudFront** | nobody can bypass the CDN's HTTPS and security headers |
| React app on **S3 + CloudFront** | static files served from the edge, headers set at the CDN |
| Worker as its own ECS service with auto-scaling | scales independently of the API |
| TensorZero as a **sidecar** | the gateway holding the LLM key is never publicly reachable |
| Red-team port limited to one IP (`admin_cidr_blocks`) | the attack tool is not exposed |
| **GitHub OIDC** deploy role | no long-lived AWS keys stored in GitHub; credentials expire within the hour |
| Deploy script waits for health, else rolls back | a bad image does not take the service down |
| Secrets Manager + Bedrock Guardrails + budget alert | no secrets in images, semantic guardrail, cost guard |

Deployment steps, the full cost breakdown and the teardown checklist are in
[docs/MY_BUILD_GUIDE.md](docs/MY_BUILD_GUIDE.md#deploying-to-aws-later).

## Run it locally

```bash
cp .env.example .env     # add GROQ_API_KEY (free, groq.com), TAVILY_API_KEY (free) and a long random JWT_SECRET
docker compose up --build -d
```

| URL | What |
|---|---|
| http://localhost:5173 | the app — sign up, then research |
| http://localhost:8000/docs | interactive API docs |
| http://localhost:8001 | red-team dashboard (token = `DASHBOARD_TOKEN`) |
| http://localhost:3001 · http://localhost:16686 | Grafana · Jaeger |

No AWS account is needed: `ENV=local` reads `.env` and `GUARDRAIL_MODE=local` uses the keyword guardrail.
The LLM is free — TensorZero routes to Groq's `openai/gpt-oss-120b`, falling back to `openai/gpt-oss-20b` and
`qwen/qwen3.8-27b` (open-weight models hosted by Groq; **no OpenAI account or key is used anywhere**).
Scale workers with `docker compose up -d --scale worker=3`.

**Tests**

```bash
pip install -r requirements.txt -r requirements-dev.txt
pytest -m "not integration"                      # 28 tests, no services needed
docker compose up -d postgres
TEST_DATABASE_URL=postgresql://dbadmin:localpassword@localhost:5432/researchdb pytest -m integration
cd frontend && npm run lint && npm run build
python evals/run_golden.py --limit 3             # quality vs baseline (uses LLM credits)
```

## Honest limitations and what I'd do next

- The local guardrail is a keyword list, which the crescendo attack showed is not enough. Next: the ML
  injection classifier (`INJECTION_MODEL`, already supported) or Bedrock Guardrails.
- The red-team sample is small (26 attacks across two runs). A larger matrix with every converter is the next step.
- No password reset or email verification — that needs an email provider.
- JWTs live in `localStorage` and carry the role until they expire, so a demoted admin keeps access for up to
  24 hours. httpOnly cookies, refresh tokens and a revocation list would fix both.
- The load test (`loadtest/locustfile.py`, 50 users) is written but unrun: it would exhaust the free LLM tier in
  minutes. It needs a paid key or a mock model.

## Built on

Started from [data-guru0/AI-Security-Project](https://github.com/data-guru0/AI-Security-Project) and extended in
nine phases — local-first config, RAG with citations, the React frontend, security hardening, user accounts,
the red team, reliability and cost, tests/evals/observability, and the production cloud design.
Every phase, every failure and the fix is written up in
[docs/MY_BUILD_GUIDE.md](docs/MY_BUILD_GUIDE.md) and [docs/BUILD_LOG.md](docs/BUILD_LOG.md).

**Stack:** Python · FastAPI · LangGraph · TensorZero · Groq · Tavily · Redis · Postgres + pgvector ·
React · TypeScript · Tailwind · Docker Compose · PyRIT · Prometheus · Grafana · Jaeger · Terraform · GitHub Actions
