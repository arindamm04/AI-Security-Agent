"""
Shared test setup.

- A tiny fake embedding model replaces sentence-transformers: tests stay fast (no 90 MB model,
  no PyTorch) and results are deterministic. Similar words -> similar vectors, like the real thing.
- Environment variables make Config() load local settings instead of AWS Secrets Manager.
"""
import hashlib
import os
import sys
import types

import numpy as np

os.environ.update({
    "ENV": "local",
    "JWT_SECRET": "test-secret-" + "x" * 40,
    "GUARDRAIL_MODE": "local",
    "REDIS_URL": "redis://localhost:6379",
    "DATABASE_URL": os.environ.get("TEST_DATABASE_URL", "postgresql://test:test@localhost:5432/test"),
    "TENSORZERO_URL": "http://tensorzero.invalid",
    "RUN_WORKER": "false",
    "ADMIN_EMAILS": "admin@example.com",
    "DAILY_REPORT_QUOTA": "2",
    "RATE_LIMIT_REQUESTS": "1000",
    "ALLOWED_ORIGINS": "http://localhost:5173",
})


class FakeSentenceTransformer:
    """Bag-of-words hashing into 384 dimensions."""
    DIM = 384

    def __init__(self, *_args, **_kwargs):
        pass

    def _one(self, text: str) -> np.ndarray:
        v = np.zeros(self.DIM)
        for word in text.lower().split():
            v[int(hashlib.md5(word.encode()).hexdigest(), 16) % self.DIM] += 1.0
        return v

    def encode(self, texts, normalize_embeddings: bool = False, **_kwargs):
        single = isinstance(texts, str)
        arr = np.array([self._one(t) for t in ([texts] if single else texts)])
        if normalize_embeddings:
            arr = arr / np.maximum(np.linalg.norm(arr, axis=1, keepdims=True), 1e-9)
        return arr[0] if single else arr


sys.modules["sentence_transformers"] = types.SimpleNamespace(SentenceTransformer=FakeSentenceTransformer)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
