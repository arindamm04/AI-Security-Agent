"""
LangGraph multi-agent pipeline.

Phase 1 graph:  plan -> search -> summarize -> write -> verify +-(fail, with issues)--> write
                                                               +-(pass or max tries)--> END
- Planner   splits the topic into sub-questions
- Search    runs real web search (Tavily) and keeps the most relevant evidence
- Summarize turns evidence into cited notes
- Writer    writes the report with [n] citations; on a retry it also gets the critic's issues
- Critic    returns JSON {"pass": bool, "issues": [...]}
"""
import json
import logging
import re
from typing import TypedDict

import httpx
from langgraph.graph import END, START, StateGraph
from langsmith import traceable

from app.config import Config
from app.costs import record_usage
from app.retry import with_retry
from app.search import format_sources, gather_evidence
from app.security import UNTRUSTED_NOTE, wrap_untrusted

logger = logging.getLogger(__name__)


class ResearchState(TypedDict, total=False):
    topic: str
    session_id: str
    job_id: str
    session_history: list[dict]  # prior conversation turns
    ltm_context: str             # related previous report for the writer
    sub_questions: list[str]
    source_urls: list[str]       # Phase 5: pages the user asked us to read
    sources: list[dict]          # [{"id", "url", "title"}]
    evidence: list[dict]         # [{"source_id", "text"}]
    summaries: list[str]
    report: str
    verified: bool
    critique: list[str]          # critic issues fed back to the writer
    iterations: int
    error: str


def new_state(topic: str, session_id: str = "", job_id: str = "", session_history=None, ltm_context: str = "",
              source_urls: list[str] | None = None) -> ResearchState:
    return ResearchState(
        topic=topic, session_id=session_id, job_id=job_id, source_urls=source_urls or [],
        session_history=session_history or [], ltm_context=ltm_context,
        sub_questions=[], sources=[], evidence=[], summaries=[],
        report="", verified=False, critique=[], iterations=0, error="",
    )


# ─── LLM helpers ──────────────────────────────────────────────────────────────

async def _tz_call(config: Config, function_name: str, message: str) -> str:
    return await with_retry(
        lambda: _tz_call_once(config, function_name, message),
        max_retries=config.llm_max_retries,
        delay=config.llm_retry_delay,
    )


async def _tz_call_once(config: Config, function_name: str, message: str) -> str:
    async with httpx.AsyncClient(timeout=120) as client:
        response = await client.post(
            f"{config.tensorzero_url}/inference",
            json={"function_name": function_name, "input": {"messages": [{"role": "user", "content": message}]}},
        )
        response.raise_for_status()
        body = response.json()
    await record_usage(function_name, body.get("usage", {}))  # Phase 6: cost tracking
    return body["content"][0]["text"]


def parse_json(text: str, default):
    """LLMs sometimes wrap JSON in ``` fences or add a sentence. Pull out the first JSON value."""
    match = re.search(r"(\{.*\}|\[.*\])", text, re.DOTALL)
    if not match:
        return default
    try:
        return json.loads(match.group(1))
    except json.JSONDecodeError:
        return default


# ─── Agents ───────────────────────────────────────────────────────────────────

class PlannerAgent:
    def __init__(self, config: Config):
        self.config = config

    @traceable(run_type="tool", name="agent:planner")
    async def run(self, topic: str, session_history: list[dict]) -> list[str]:
        history = "\n".join(f"{m['role']}: {m['content']}" for m in session_history[-4:])
        reply = await _tz_call(
            self.config, "research_json",
            f"Break this research topic into 3 to 5 focused web-search questions.\n"
            f"Topic: {topic}\nRecent conversation (may be empty):\n{history}\n\n"
            f'Return JSON: {{"questions": ["...", "..."]}}',
        )
        parsed = parse_json(reply, {})
        questions = parsed.get("questions", []) if isinstance(parsed, dict) else []
        questions = [q for q in questions if isinstance(q, str) and q.strip()][:5]
        logger.info(f"Planner sub-questions: {questions or [topic]}")
        return questions or [topic]


class SearchAgent:
    def __init__(self, config: Config):
        self.config = config

    @traceable(run_type="tool", name="agent:search")
    async def run(self, topic: str, questions: list[str], source_urls: list[str]) -> tuple[list[dict], list[dict]]:
        if not self.config.tavily_api_key and not source_urls:
            # No search key configured: fall back to the model's own knowledge (original behaviour)
            logger.warning("TAVILY_API_KEY not set - using model knowledge, reports will have no sources")
            text = await _tz_call(self.config, "research_summarize",
                                  f"List 5 key facts and recent developments about: {topic}")
            return [], [{"source_id": 0, "text": text}]
        return await gather_evidence(self.config, topic, questions, source_urls)


class SummarizeAgent:
    def __init__(self, config: Config):
        self.config = config

    @traceable(run_type="tool", name="agent:summarize")
    async def run(self, topic: str, evidence: list[dict]) -> str:
        # Phase 3: page text is wrapped as untrusted data so hidden instructions are not obeyed.
        # Size caps: one request must stay under the provider's tokens-per-minute limit (Groq free
        # tier: 8000), and a single "word" (e.g. a base64 blob) can be thousands of characters.
        parts, total = [], 0
        for e in evidence:
            block = wrap_untrusted(e["source_id"], e["text"][:self.config.evidence_chunk_max_chars])
            if parts and total + len(block) > self.config.evidence_max_chars:
                break
            parts.append(block)
            total += len(block)
        blocks = "\n\n".join(parts)
        return await _tz_call(
            self.config, "research_summarize",
            f"{UNTRUSTED_NOTE}\n\nTopic: {topic}\n\nEvidence excerpts (the id attribute is the source number):\n{blocks}\n\n"
            f"Write concise bullet-point notes of the important facts. End every bullet with the "
            f"source number(s) it came from, like [2] or [1][3]. Only use facts present in the excerpts.",
        )


class WriterAgent:
    def __init__(self, config: Config):
        self.config = config

    @traceable(run_type="tool", name="agent:writer")
    async def run(self, topic: str, summaries: list[str], sources: list[dict], ltm_context: str,
                   critique: list[str], previous_draft: str) -> str:
        notes = "\n\n".join(summaries)
        prompt = (
            f"Write a well-structured research report on: '{topic}'\n\n"
            f"Research notes (with source numbers):\n{notes}\n\n"
            f"Available sources:\n{format_sources(sources) or '(none)'}\n\n"
            f"Rules: sections Executive Summary, Key Findings, Analysis, Conclusion. "
            f"Every factual claim must carry its citation like [1]. Do NOT write a Sources list; "
            f"it is added automatically."
        )
        if ltm_context:
            prompt += f"\n\nPrevious research on a related topic (build on it, flag what changed):\n{ltm_context[:2000]}"
        if critique:
            # Phase 1: the critic's reasons reach the writer, so the retry fixes real problems
            issues = "\n".join(f"- {i}" for i in critique)
            prompt += f"\n\nYour previous draft was rejected for these issues. Fix all of them:\n{issues}"
            prompt += f"\n\nPrevious draft:\n{previous_draft[:self.config.agent_report_truncate]}"
        report = await _tz_call(self.config, "report_write", prompt)
        # Groq's gpt-oss models like to cite as 【2】 or 【2†L4-L9】; the UI links plain [2]
        report = re.sub(r"【(\d+)(?:†[^】]*)?】", r"[\1]", report)
        if sources:
            report = report.rstrip() + "\n\n## Sources\n" + format_sources(sources)
        return report


class CriticAgent:
    def __init__(self, config: Config):
        self.config = config

    @traceable(run_type="tool", name="agent:critic")
    async def run(self, report: str, sources: list[dict]) -> tuple[bool, list[str]]:
        reply = await _tz_call(
            self.config, "research_json",
            f"Review this research report. Check: factual consistency, logical coherence, all four "
            f"sections present, and that factual claims carry [n] citations "
            f"({len(sources)} sources exist; citation numbers above {len(sources)} are invalid).\n\n"
            f"Report:\n{report[:self.config.agent_report_truncate]}\n\n"
            f'Return JSON: {{"pass": true or false, "issues": ["short, specific problem", ...]}}',
        )
        verdict = parse_json(reply, None)
        if not isinstance(verdict, dict) or "pass" not in verdict:
            logger.warning(f"Critic verdict was not JSON, treating as pass: {reply[:200]!r}")
            return True, []  # unreadable verdict: don't loop forever on a parsing problem
        issues = [str(i) for i in verdict.get("issues", [])][:8]
        logger.info(f"Critic verdict: pass={bool(verdict.get('pass', False))} issues={issues}")
        return bool(verdict.get("pass", False)), issues


# ─── Orchestrator / graph ─────────────────────────────────────────────────────

class OrchestratorAgent:
    def __init__(self, config: Config, emit=None):
        self.config = config
        self.emit = emit  # Phase 2: async callback(job_id, stage, status, detail) for live progress
        self.planner = PlannerAgent(config)
        self.search_agent = SearchAgent(config)
        self.summarize_agent = SummarizeAgent(config)
        self.writer_agent = WriterAgent(config)
        self.critic_agent = CriticAgent(config)

    async def _progress(self, state: ResearchState, stage: str, status: str, detail: str = "") -> None:
        if self.emit:
            await self.emit(state.get("job_id", ""), stage, status, detail)

    async def plan_node(self, state: ResearchState) -> dict:
        await self._progress(state, "plan", "start")
        questions = await self.planner.run(state["topic"], state.get("session_history", []))
        await self._progress(state, "plan", "done", f"{len(questions)} sub-questions")
        return {"sub_questions": questions}

    async def search_node(self, state: ResearchState) -> dict:
        await self._progress(state, "search", "start")
        sources, evidence = await self.search_agent.run(state["topic"], state["sub_questions"],
                                                        state.get("source_urls", []))
        await self._progress(state, "search", "done", f"{len(sources)} sources")
        return {"sources": sources, "evidence": evidence}

    async def summarize_node(self, state: ResearchState) -> dict:
        await self._progress(state, "summarize", "start")
        summary = await self.summarize_agent.run(state["topic"], state["evidence"])
        await self._progress(state, "summarize", "done")
        return {"summaries": [summary]}

    async def write_node(self, state: ResearchState) -> dict:
        attempt = state.get("iterations", 0) + 1
        await self._progress(state, "write", "start", f"draft {attempt}")
        report = await self.writer_agent.run(
            state["topic"], state["summaries"], state["sources"], state.get("ltm_context", ""),
            state.get("critique", []), state.get("report", ""),
        )
        await self._progress(state, "write", "done", f"draft {attempt}")
        return {"report": report, "iterations": attempt}

    async def verify_node(self, state: ResearchState) -> dict:
        await self._progress(state, "verify", "start")
        passed, issues = await self.critic_agent.run(state["report"], state["sources"])
        await self._progress(state, "verify", "done", "passed" if passed else f"{len(issues)} issues found")
        return {"verified": passed, "critique": issues}

    def route(self, state: ResearchState) -> str:
        if not state["verified"] and state.get("iterations", 0) < self.config.agent_max_iterations:
            logger.info(f"Critic rejected report: {state.get('critique')}")
            return "write"  # rewrite with the critic's issues; no need to search again
        return END


def build_graph(config: Config, emit=None):
    o = OrchestratorAgent(config, emit)
    g = StateGraph(ResearchState)
    g.add_node("plan", o.plan_node)
    g.add_node("search", o.search_node)
    g.add_node("summarize", o.summarize_node)
    g.add_node("write", o.write_node)
    g.add_node("verify", o.verify_node)
    g.add_edge(START, "plan")
    g.add_edge("plan", "search")
    g.add_edge("search", "summarize")
    g.add_edge("summarize", "write")
    g.add_edge("write", "verify")
    g.add_conditional_edges("verify", o.route, {"write": "write", END: END})
    return g.compile()
