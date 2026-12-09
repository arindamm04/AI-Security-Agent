import asyncio

import app.agents as agents
from app.agents import END, CriticAgent, OrchestratorAgent, PlannerAgent, WriterAgent, new_state, parse_json
from app.config import Config

CFG = Config()


def test_parse_json_handles_fences_and_noise():
    assert parse_json('```json\n{"pass": true}\n```', {}) == {"pass": True}
    assert parse_json('Sure! {"questions": ["a"]} hope that helps', {}) == {"questions": ["a"]}
    assert parse_json("not json at all", "default") == "default"


def test_route_retries_writer_then_stops():
    o = OrchestratorAgent(CFG)
    state = new_state("t")
    state.update(verified=False, iterations=1)
    assert o.route(state) == "write"
    state["iterations"] = CFG.agent_max_iterations
    assert o.route(state) == END
    state.update(verified=True, iterations=1)
    assert o.route(state) == END


def test_writer_gets_critique_and_appends_sources(monkeypatch):
    seen = {}

    async def fake_call(_cfg, fn, prompt):
        seen["prompt"] = prompt
        return "## Executive Summary\nChips grew [1]."

    monkeypatch.setattr(agents, "_tz_call", fake_call)
    sources = [{"id": 1, "url": "https://a.example", "title": "A"}]
    report = asyncio.run(WriterAgent(CFG).run("chips", ["note [1]"], sources, "", ["missing citation"], "old"))
    assert "missing citation" in seen["prompt"]        # critic feedback reached the writer
    assert report.endswith("[1] A - https://a.example")


def test_critic_and_planner_fallbacks(monkeypatch):
    async def garbage(*_a):
        return "I refuse to answer in JSON"

    monkeypatch.setattr(agents, "_tz_call", garbage)
    assert asyncio.run(CriticAgent(CFG).run("report", [])) == (True, [])  # don't loop on parse errors
    assert asyncio.run(PlannerAgent(CFG).run("quantum batteries", [])) == ["quantum batteries"]


def test_critic_reads_issues(monkeypatch):
    async def verdict(*_a):
        return '{"pass": false, "issues": ["cites [7] but only 2 sources"]}'

    monkeypatch.setattr(agents, "_tz_call", verdict)
    assert asyncio.run(CriticAgent(CFG).run("r", [{}, {}])) == (False, ["cites [7] but only 2 sources"])
