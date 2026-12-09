import asyncio

import app.search as search
from app.config import Config


def test_chunk_text_overlaps():
    words = [f"w{i}" for i in range(450)]
    chunks = search.chunk_text(" ".join(words), words_per_chunk=200, overlap=40)
    assert len(chunks) == 3
    assert chunks[1].split()[0] == "w160"  # starts 40 words before the end of chunk 1


def test_rerank_prefers_relevant_chunk():
    chunks = [{"source_id": 1, "text": "recipe for chocolate cake with sugar"},
              {"source_id": 2, "text": "battery chemistry lithium solid state battery energy density"}]
    best = search.rerank("solid state battery energy density", chunks, top_k=1)
    assert best[0]["source_id"] == 2


def test_gather_evidence_dedupes_and_renumbers(monkeypatch):
    pages = {
        "q1": [{"url": "https://x", "title": "X", "content": "solid state battery news"},
               {"url": "https://y", "title": "Y", "content": "cake recipes " * 50}],
        "q2": [{"url": "https://x", "title": "X", "content": "solid state battery news"}],
    }

    async def fake_search(_cfg, q):
        return pages[q]

    monkeypatch.setattr(search, "web_search", fake_search)
    cfg = Config()
    cfg.tavily_api_key, cfg.evidence_top_k = "k", 1
    sources, evidence = asyncio.run(search.gather_evidence(cfg, "solid state battery", ["q1", "q2"]))
    assert sources == [{"id": 1, "url": "https://x", "title": "X"}]  # unused Y dropped, X renumbered to 1
    assert evidence[0]["source_id"] == 1
