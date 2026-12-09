"""
Phase 6 load test.

    pip install locust
    locust -f loadtest/locustfile.py --host http://localhost:8000 --users 50 --spawn-rate 5

Then open http://localhost:8089. Each simulated user signs up, browses reports and starts research
jobs. Watch the p95 response times and failures, and `docker compose stats` for CPU and memory.
Tip: most topics repeat, so you also measure how much the semantic cache saves.
"""
import random
import uuid

from locust import HttpUser, between, task

TOPICS = ["AI chip market 2026", "solid state batteries", "India EV adoption", "quantum computing startups",
          "LLM security best practices", "green hydrogen costs", "5G vs Wi-Fi 7", "space debris regulation"]


class ResearchUser(HttpUser):
    wait_time = between(2, 6)

    def on_start(self):
        creds = {"email": f"load-{uuid.uuid4().hex[:10]}@example.com", "password": "loadtest-password"}
        token = self.client.post("/auth/signup", json=creds).json()["access_token"]
        self.client.headers["Authorization"] = f"Bearer {token}"

    @task(3)
    def browse_reports(self):
        self.client.get("/reports")

    @task(1)
    def research(self):
        r = self.client.post("/research", json={"topic": random.choice(TOPICS)}, name="/research")
        if r.ok:
            job_id = r.json()["job_id"]
            self.client.get(f"/result/{job_id}", name="/result/[id]")

    @task(1)
    def health(self):
        self.client.get("/health")
