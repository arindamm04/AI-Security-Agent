import json
import os
import socket
from functools import lru_cache

import boto3


@lru_cache(maxsize=1)
def _load_secret() -> dict:
    # Phase 0: ENV=local reads every setting from environment variables (.env via docker-compose),
    # so the app runs on a laptop with no AWS account. Production keeps using Secrets Manager.
    if os.environ.get("ENV", "production") == "local":
        return dict(os.environ)
    region = os.environ.get("AWS_REGION", "us-east-1")
    client = boto3.client("secretsmanager", region_name=region)
    response = client.get_secret_value(SecretId="research-agent/config")
    return json.loads(response["SecretString"])


class Config:
    def __init__(self):
        data = _load_secret()

        # AWS
        self.aws_region: str = data.get("AWS_REGION", "us-east-1")

        # Guardrails: "bedrock" (AWS) or "local" (keyword check, Phase 0)
        self.guardrail_mode: str = data.get("GUARDRAIL_MODE", "bedrock")
        self.bedrock_guardrail_id: str = data.get("BEDROCK_GUARDRAIL_ID", "")
        self.bedrock_guardrail_version: str = data.get("BEDROCK_GUARDRAIL_VERSION", "")

        # Storage
        self.redis_url: str = data["REDIS_URL"]
        self.database_url: str = data["DATABASE_URL"]
        self.tensorzero_url: str = data["TENSORZERO_URL"]

        # Auth (Phase 4): JWT user accounts replace the single shared API key
        self.jwt_secret: str = data.get("JWT_SECRET", "")
        if len(self.jwt_secret) < 32:
            raise RuntimeError("JWT_SECRET must be set to a random string of at least 32 characters")
        self.jwt_hours: int = int(data.get("JWT_HOURS", 24))
        self.admin_emails: list[str] = [e.strip().lower() for e in data.get("ADMIN_EMAILS", "").split(",") if e.strip()]
        self.daily_report_quota: int = int(data.get("DAILY_REPORT_QUOTA", 20))

        # LangSmith tracing
        self.langsmith_api_key: str = data.get("LANGSMITH_API_KEY", "")
        self.langchain_project: str = data.get("LANGCHAIN_PROJECT", "research-agent")
        self.langsmith_dataset: str = data.get("LANGSMITH_DATASET", "research-agent-reports")

        # Semantic cache
        self.cache_ttl: int = int(data.get("CACHE_TTL", 3600))
        self.cache_similarity_threshold: float = float(data.get("CACHE_SIMILARITY_THRESHOLD", 0.85))

        # Session memory
        self.session_ttl: int = int(data.get("SESSION_TTL", 1800))
        self.session_max_messages: int = int(data.get("SESSION_MAX_MESSAGES", 5))
        self.session_content_truncate: int = int(data.get("SESSION_CONTENT_TRUNCATE", 500))

        # Long-term memory
        self.ltm_days: int = int(data.get("LTM_DAYS", 7))
        self.ltm_threshold: float = float(data.get("LTM_THRESHOLD", 0.88))
        self.ltm_diff_threshold: float = float(data.get("LTM_DIFF_THRESHOLD", 0.7))
        self.ltm_diff_limit: int = int(data.get("LTM_DIFF_LIMIT", 5))
        self.ivfflat_lists: int = int(data.get("IVFFLAT_LISTS", 100))

        # Job queue
        self.stream_key: str = data.get("STREAM_KEY", "research:jobs")
        self.consumer_group: str = data.get("CONSUMER_GROUP", "workers")
        # hostname = unique per ECS task = safe for horizontal scaling
        self.consumer_name: str = data.get("CONSUMER_NAME", socket.gethostname())
        self.result_ttl: int = int(data.get("RESULT_TTL", 3600))

        # Web search (Phase 1)
        self.tavily_api_key: str = data.get("TAVILY_API_KEY", "")
        self.search_max_results: int = int(data.get("SEARCH_MAX_RESULTS", 5))
        self.evidence_top_k: int = int(data.get("EVIDENCE_TOP_K", 12))
        # Caps on what the summarizer receives (keeps each LLM request under free-tier token limits)
        self.evidence_chunk_max_chars: int = int(data.get("EVIDENCE_CHUNK_MAX_CHARS", 1500))
        self.evidence_max_chars: int = int(data.get("EVIDENCE_MAX_CHARS", 12000))

        # Agent tuning
        self.agent_report_truncate: int = int(data.get("AGENT_REPORT_TRUNCATE", 9000))  # critic must see the whole report
        self.agent_max_iterations: int = int(data.get("AGENT_MAX_ITERATIONS", 2))

        # Eval tuning
        self.eval_report_truncate: int = int(data.get("EVAL_REPORT_TRUNCATE", 1500))
        self.eval_comment_truncate: int = int(data.get("EVAL_COMMENT_TRUNCATE", 300))

        # LLM retry
        self.llm_max_retries: int = int(data.get("LLM_MAX_RETRIES", 3))
        self.llm_retry_delay: float = float(data.get("LLM_RETRY_DELAY", 1.0))

        # Rate limiting (per IP, per window)
        self.rate_limit_requests: int = int(data.get("RATE_LIMIT_REQUESTS", 10))
        self.rate_limit_window: int = int(data.get("RATE_LIMIT_WINDOW", 60))

        # Security (Phase 3)
        self.allowed_origins: list[str] = [o.strip() for o in data.get(
            "ALLOWED_ORIGINS", "http://localhost:5173").split(",") if o.strip()]
        self.trusted_proxies: int = int(data.get("TRUSTED_PROXIES", 1))
        self.injection_model: str = data.get("INJECTION_MODEL", "")  # e.g. protectai/deberta-v3-base-prompt-injection-v2

        # Phase 5: hosts the SSRF guard may still fetch (only for local red-team testing)
        self.allowed_internal_hosts: list[str] = [h.strip() for h in data.get("ALLOWED_INTERNAL_HOSTS", "").split(",") if h.strip()]

        # Phase 6: worker, reliability and cost
        self.run_worker: bool = data.get("RUN_WORKER", "true").lower() == "true"
        self.worker_concurrency: int = int(data.get("WORKER_CONCURRENCY", 4))
        self.job_timeout_s: int = int(data.get("JOB_TIMEOUT_S", 300))
        self.claim_idle_ms: int = int(data.get("CLAIM_IDLE_MS", 600000))   # 10 min without an ACK = stuck
        self.max_deliveries: int = int(data.get("MAX_DELIVERIES", 3))
        self.usd_per_m_input: float = float(data.get("USD_PER_M_INPUT", 2.50))   # check your provider's price list
        self.usd_per_m_output: float = float(data.get("USD_PER_M_OUTPUT", 10.00))

        # DB connection pool
        self.db_pool_min: int = int(data.get("DB_POOL_MIN", 2))
        self.db_pool_max: int = int(data.get("DB_POOL_MAX", 10))

        if self.langsmith_api_key:
            os.environ["LANGCHAIN_TRACING_V2"] = "true"
            os.environ["LANGCHAIN_API_KEY"] = self.langsmith_api_key
            os.environ["LANGCHAIN_PROJECT"] = self.langchain_project
            os.environ["LANGCHAIN_ENDPOINT"] = "https://api.smith.langchain.com"
