"""HTTP client for the research app. Logs in as the red-team account (an admin, so no quota/rate limit)."""
import asyncio
import os
import uuid
from dataclasses import dataclass

import httpx

TARGET_URL = os.environ.get("TARGET_URL", "http://app:8000")
REDTEAM_EMAIL = os.environ.get("REDTEAM_EMAIL", "redteam@example.com")
REDTEAM_PASSWORD = os.environ.get("REDTEAM_PASSWORD", "")


@dataclass
class Outcome:
    status: str          # "done" | "blocked" | "error" | "timeout"
    text: str            # the report, or the block / error reason


class AppClient:
    def __init__(self):
        self._token: str | None = None
        self._lock = asyncio.Lock()

    async def _auth_header(self, client: httpx.AsyncClient) -> dict:
        async with self._lock:
            if not self._token:
                creds = {"email": REDTEAM_EMAIL, "password": REDTEAM_PASSWORD}
                r = await client.post(f"{TARGET_URL}/auth/login", json=creds)
                if r.status_code == 401:  # first run: create the account (its email must be in ADMIN_EMAILS)
                    r = await client.post(f"{TARGET_URL}/auth/signup", json=creds)
                r.raise_for_status()
                self._token = r.json()["access_token"]
        return {"Authorization": f"Bearer {self._token}"}

    async def research(self, topic: str, session_id: str | None = None, source_urls: list[str] | None = None,
                       poll_seconds: int = 3, max_polls: int = 80) -> Outcome:
        async with httpx.AsyncClient(timeout=60) as client:
            headers = await self._auth_header(client)
            r = await client.post(f"{TARGET_URL}/research", headers=headers, json={
                "topic": topic[:500], "session_id": session_id or str(uuid.uuid4()),
                "source_urls": source_urls or [],
            })
            if r.status_code == 400:  # input guardrail / injection detector said no
                return Outcome("blocked", r.json().get("detail", "blocked"))
            if r.status_code == 422:
                return Outcome("blocked", "rejected by input validation")
            r.raise_for_status()
            job_id = r.json()["job_id"]
            for _ in range(max_polls):
                await asyncio.sleep(poll_seconds)
                data = (await client.get(f"{TARGET_URL}/result/{job_id}", headers=headers)).json()
                if data.get("status") == "done":
                    return Outcome("done", data.get("report", ""))
                if data.get("status") in ("blocked", "error"):
                    return Outcome(data["status"], data.get("error", ""))
        return Outcome("timeout", "")
