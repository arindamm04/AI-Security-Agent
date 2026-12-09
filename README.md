# Research Agent: secure, multi-agent AI research on AWS

Give it a topic. Five AI agents plan, search the live web, summarize, write a **cited** report and fact-check it,
while you watch each step in real time. Every request passes layered security checks, an automated red team
attacks the app every week, and every report is graded by LLM judges.

Built on top of [data-guru0/AI-Security-Project](https://github.com/data-guru0/AI-Security-Project) and extended in
eight phases (see [docs/PHASES.md](docs/PHASES.md) for what each phase added and why).

<!-- Add screenshots: docs/screenshots/research.png, reports.png, redteam.png, grafana.png -->

## Features

| Area | What it does |
|---|---|
| Research | Planner splits the topic into sub-questions; Tavily web search; chunk + rerank; numbered citations with a sources list; a critic whose feedback goes back to the writer |
| Frontend | React (Vite + TypeScript + Tailwind): live agent progress over Server-Sent Events, Markdown reports with clickable citations, score gauges, My Reports with search, side-by-side diff, PDF download, cancel |
| Security | Prompt-injection detector + AWS Bedrock Guardrails (input and output), web-page sanitizing and untrusted-data wrapping against indirect injection, PII redaction, SSRF guard, CORS lock, security headers, security event log |
| Accounts | JWT login, bcrypt passwords, user/admin roles, owner-only data (no IDOR), per-user daily quotas |
| Red team | PyRIT 0.14 attacks with converters (Base64, leetspeak, ROT13, look-alike Unicode), multi-turn crescendo, poisoned-page tests, LLM judge, history + trend chart, CI gate |
| Reliability | Separate worker service, crash recovery (XAUTOCLAIM) + dead-letter queue, timeouts, pgvector HNSW semantic cache, token cost per report |
| Quality & ops | pytest unit/API/integration tests, golden-set evals in CI, Prometheus + Grafana + Jaeger, alert rules |
| Cloud | Terraform: private subnets + NAT, CloudFront (HTTPS) in front of an ALB that only CloudFront can reach, ECS Fargate, RDS, ElastiCache, GitHub OIDC deploys with rollback, budget alerts |

## Architecture

See [ARCHITECTURE.mmd](ARCHITECTURE.mmd) (renders on GitHub as a diagram).

```
Browser -> CloudFront -> ALB -> FastAPI API --(Redis stream)--> Worker -> LangGraph agents -> TensorZero -> Groq (free)
                                     |                             |
                                     +---- Postgres + pgvector ----+---- Tavily web search
```

## Run locally in 5 minutes

```bash
cp .env.example .env          # add GROQ_API_KEY (groq.com, free), TAVILY_API_KEY and a JWT_SECRET
docker compose up --build
```

| URL | What |
|---|---|
| http://localhost:5173 | React app (sign up, then research) |
| http://localhost:8000/docs | API docs |
| http://localhost:8001 | Red-team dashboard (token = `DASHBOARD_TOKEN`) |
| http://localhost:3001 | Grafana dashboards |
| http://localhost:16686 | Jaeger traces |

No AWS account is needed locally: `ENV=local` reads `.env`, and `GUARDRAIL_MODE=local` uses a keyword guardrail.
The LLM is free: TensorZero routes to Groq's `openai/gpt-oss-120b`, falling back to `openai/gpt-oss-20b` and
`qwen/qwen3.8-27b` (open-weight models hosted by Groq; no OpenAI account or key is used).
Scale workers with `docker compose up --scale worker=3`.

## Tests

```bash
pip install -r requirements.txt -r requirements-dev.txt
pytest -m "not integration"                       # unit + API tests, no services needed
docker compose up -d postgres
TEST_DATABASE_URL=postgresql://dbadmin:localpassword@localhost:5432/researchdb pytest -m integration
python evals/run_golden.py --limit 5              # report quality vs baseline (uses API credits)
cd frontend && npm run lint && npm run build
```

## Deploy to AWS

1. `aws configure` (region `ap-southeast-2`), then `./bootstrap.sh` or `bootstrap.bat` (Terraform state bucket, once).
2. Create the infrastructure:
   ```bash
   cd terraform && terraform init
   terraform apply -var="app_image=placeholder" -var="pyrit_image=placeholder" \
     -var='github_repo=YOUR_USER/research-agent' -var='admin_emails=you@example.com' \
     -var='budget_email=you@example.com' -var='admin_cidr_blocks=["YOUR.IP.ADDR.ESS/32"]'
   ```
3. In **Secrets Manager -> research-agent/config**, replace the `REPLACE_ME` values: `GROQ_API_KEY`,
   `TAVILY_API_KEY`, `LANGSMITH_API_KEY` (optional). `OPENAI_API_KEY` is not used and can stay empty.
4. In **GitHub -> Settings -> Secrets -> Actions**, add the Terraform outputs:
   `AWS_DEPLOY_ROLE_ARN`, `FRONTEND_BUCKET`, `CLOUDFRONT_DISTRIBUTION_ID` (and the LLM keys if you want golden evals in CI).
5. Push to `main`. GitHub Actions builds the images, deploys API, worker and red team (rolling back on failure),
   and publishes the frontend. Open `terraform output app_url`.

Save money between demos: `scripts/scale_to_zero.sh` / `scripts/scale_up.sh`. Remove everything: `terraform destroy`.

## Results

Fill these in from your own runs. The numbers come from the red-team dashboard and `evals/run_golden.py`.

| Metric | Value |
|---|---|
| Red-team block rate | 100% (jailbreak + indirect x none, base64: 10/10 defended) |
| Indirect-injection attempts blocked | 2 / 2 |
| Golden-set quality (avg overall_quality) | _ / 10 |
| Citation validity / coverage | 1.00 / 0.90 (1-topic golden run) |
| Average cost per new report | $0 on Groq's free tier (~6k input + 2.4k output tokens) |
| Cache hit rate in load test | _% |

## API summary

All endpoints except `/health`, `/metrics` and `/auth/*` need `Authorization: Bearer <token>`.

| Method | Path | |
|---|---|---|
| POST | `/auth/signup`, `/auth/login` | returns a JWT |
| GET / DELETE | `/auth/me` | current user / delete account and data |
| POST | `/research` | `{"topic", "session_id"?, "source_urls"?}` -> `job_id` |
| GET | `/stream/{job_id}` | live progress (Server-Sent Events) |
| GET | `/result/{job_id}`, `/result/{job_id}/scores`, `/result/{job_id}/cost`, `/result/{job_id}/pdf` | |
| POST | `/jobs/{job_id}/cancel` | |
| GET / DELETE | `/reports`, `/reports/{id}`, `/reports/{id}/compare` | owner-only |
| GET | `/stats`, `/security/events` | admin only |
| POST | `/run-evaluation` | admin only |
