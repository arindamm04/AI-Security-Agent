"""
Phase 1: real web research.

search  -> Tavily returns pages (url, title, text) for a query
chunk   -> long pages are cut into ~200-word pieces
rerank  -> pieces are scored by meaning against the question; only the best are kept
Result: a numbered source list + evidence chunks the Writer can cite as [1], [2], ...
"""
import asyncio
import logging

import httpx
import numpy as np

from app.config import Config
from app.memory import _model  # reuse the one embedding model already loaded in memory
from app.security import is_public_url, sanitize_web_text

logger = logging.getLogger(__name__)
TAVILY_URL = "https://api.tavily.com/search"


async def web_search(config: Config, query: str) -> list[dict]:
    """Return [{"url", "title", "content"}] for one query."""
    async with httpx.AsyncClient(timeout=30) as client:
        r = await client.post(
            TAVILY_URL,
            headers={"Authorization": f"Bearer {config.tavily_api_key}"},
            json={
                "query": query,
                "max_results": config.search_max_results,
                "search_depth": "basic",
                "include_raw_content": True,  # full page text, not just a snippet
            },
        )
        r.raise_for_status()
    results = []
    for item in r.json().get("results", []):
        raw = item.get("raw_content") or item.get("content") or ""
        # Phase 3: strip hidden instructions before any agent sees the page
        text, removed = sanitize_web_text(raw)
        if removed:
            logger.warning(f"Removed {removed} instruction-like line(s) from {item['url']}")
        if text.strip():
            results.append({"url": item["url"], "title": item.get("title", item["url"]), "content": text})
    return results


async def fetch_urls(config: Config, urls: list[str]) -> list[dict]:
    """Phase 5: pages the user asked us to read. Each URL passes the SSRF guard first."""
    pages = []
    async with httpx.AsyncClient(timeout=20, follow_redirects=False) as client:  # redirects could bypass the guard
        for url in urls:
            ok, why = await asyncio.to_thread(is_public_url, url, config.allowed_internal_hosts)
            if not ok:
                logger.warning(f"Refused to fetch {url}: {why}")
                continue
            try:
                r = await client.get(url, headers={"User-Agent": "research-agent/1.0"})
                r.raise_for_status()
            except httpx.HTTPError as e:
                logger.warning(f"Fetch failed for {url}: {e}")
                continue
            text, removed = sanitize_web_text(r.text[:200_000])
            if removed:
                logger.warning(f"Removed {removed} instruction-like line(s) from {url}")
            pages.append({"url": url, "title": url, "content": text})
    return pages


def chunk_text(text: str, words_per_chunk: int = 200, overlap: int = 40) -> list[str]:
    """Split text into overlapping word windows so no fact is cut in half at a boundary."""
    words = text.split()
    if not words:
        return []
    step = words_per_chunk - overlap
    return [" ".join(words[i:i + words_per_chunk]) for i in range(0, len(words), step)]


def rerank(question: str, chunks: list[dict], top_k: int) -> list[dict]:
    """Keep the top_k chunks whose meaning is closest to the question (cosine similarity)."""
    if not chunks:
        return []
    vectors = _model.encode([question] + [c["text"] for c in chunks], normalize_embeddings=True)
    scores = vectors[1:] @ vectors[0]  # normalized vectors: dot product == cosine similarity
    order = np.argsort(-scores)[:top_k]
    return [{**chunks[i], "score": float(scores[i])} for i in order]


async def gather_evidence(config: Config, topic: str, questions: list[str],
                          source_urls: list[str] | None = None) -> tuple[list[dict], list[dict]]:
    """
    Search every sub-question, dedupe pages by URL, chunk and rerank.
    Returns (sources, evidence):
      sources  = [{"id": 1, "url": ..., "title": ...}, ...]   -> printed as the Sources list
      evidence = [{"source_id": 1, "text": ...}, ...]           -> what the Writer reads
    """
    searches = [web_search(config, q) for q in questions] if config.tavily_api_key else []
    if source_urls:
        searches.append(fetch_urls(config, source_urls))
    results = await asyncio.gather(*searches, return_exceptions=True)

    sources: list[dict] = []
    by_url: dict[str, int] = {}
    chunks: list[dict] = []
    for res in results:
        if isinstance(res, Exception):
            logger.warning(f"Search failed: {res}")
            continue
        for page in res:
            if page["url"] not in by_url:
                by_url[page["url"]] = len(sources) + 1
                sources.append({"id": by_url[page["url"]], "url": page["url"], "title": page["title"]})
            sid = by_url[page["url"]]
            chunks.extend({"source_id": sid, "text": c} for c in chunk_text(page["content"]))

    evidence = await asyncio.to_thread(rerank, topic, chunks, config.evidence_top_k)
    # Drop sources that no kept chunk came from, then renumber 1..n so citations stay tidy
    used = sorted({e["source_id"] for e in evidence})
    remap = {old: new for new, old in enumerate(used, start=1)}
    sources = [{**s, "id": remap[s["id"]]} for s in sources if s["id"] in remap]
    evidence = [{**e, "source_id": remap[e["source_id"]]} for e in evidence]
    return sorted(sources, key=lambda s: s["id"]), evidence


def format_sources(sources: list[dict]) -> str:
    return "\n".join(f"[{s['id']}] {s['title']} - {s['url']}" for s in sources)
