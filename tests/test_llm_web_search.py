"""Tests for the built-in LLM-based web search engine with local global RAG."""

from __future__ import annotations

import asyncio
import json
import sys
import time
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch


class _FakeCollection:
    """In-memory Chroma-like collection for unit testing WebRagStore."""

    def __init__(self) -> None:
        self.records: dict[str, dict] = {}

    def upsert(self, ids, documents, metadatas) -> None:
        for doc_id, doc, meta in zip(ids, documents, metadatas):
            self.records[doc_id] = {"document": doc, "metadata": dict(meta)}

    def delete(self, where=None, ids=None) -> None:
        if ids is not None:
            for doc_id in ids:
                self.records.pop(doc_id, None)
        if where and "url" in where:
            target = where["url"]
            to_del = [k for k, v in self.records.items() if v["metadata"].get("url") == target]
            for k in to_del:
                self.records.pop(k, None)

    def count(self) -> int:
        return len(self.records)

    def query(self, query_texts, n_results=5, include=None):
        q_words = set(query_texts[0].lower().split())
        scored = []
        for doc_id, rec in self.records.items():
            doc_words = set(rec["document"].lower().split())
            overlap = len(q_words & doc_words)
            # Smaller distance = higher similarity
            distance = max(0.0, 1.0 - (overlap / max(1, len(q_words))))
            scored.append((distance, doc_id, rec))
        scored.sort(key=lambda item: item[0])
        top = scored[:n_results]
        return {
            "ids": [[item[1] for item in top]],
            "documents": [[item[2]["document"] for item in top]],
            "metadatas": [[item[2]["metadata"] for item in top]],
            "distances": [[item[0] for item in top]],
        }


class TestWebRagStore(unittest.TestCase):
    def test_index_and_search_seeds_deduplicates_and_tracks_ttl(self):
        from opalabotcli.llm_web_search import WebRagStore

        col = _FakeCollection()
        store = WebRagStore(collection=col)
        now = time.time()

        # Fresh page
        n1 = store.index_page(
            url="https://docs.python.org/3/library/asyncio.html#top",
            title="asyncio — Asynchronous I/O",
            text="asyncio is a library to write concurrent code using the async/await syntax. " * 25,
            ttl_seconds=3600,
            fetched_at=now - 60,
        )
        self.assertGreaterEqual(n1, 1)

        # Expired page
        store.index_page(
            url="https://old.example.com/asyncio",
            title="Old asyncio guide",
            text="asyncio old guide for concurrent code and tasks.",
            ttl_seconds=60,
            fetched_at=now - 7200,
        )

        seeds = store.search_seeds("asyncio concurrent code", top_k=5, now=now)
        urls = [s["url"] for s in seeds]
        # Canonicalized URL (fragment stripped) and deduplicated per URL
        self.assertIn("https://docs.python.org/3/library/asyncio.html", urls)
        self.assertEqual(len(urls), len(set(urls)))

        fresh_seed = next(s for s in seeds if "docs.python.org" in s["url"])
        expired_seed = next(s for s in seeds if "old.example.com" in s["url"])
        self.assertFalse(fresh_seed["is_expired"])
        self.assertTrue(expired_seed["is_expired"])
        self.assertGreater(fresh_seed["relevance"], 0.0)
        self.assertIn("fetched_at", fresh_seed)

    def test_reindexing_same_url_replaces_stale_chunks(self):
        from opalabotcli.llm_web_search import WebRagStore

        col = _FakeCollection()
        store = WebRagStore(collection=col)

        store.index_page(
            url="https://example.com/page",
            title="Long v1",
            text="alpha beta gamma " * 200,
        )
        count_v1 = col.count()
        self.assertGreater(count_v1, 1)

        store.index_page(
            url="https://example.com/page",
            title="Short v2",
            text="updated short content",
        )
        self.assertEqual(col.count(), 1)
        seeds = store.search_seeds("updated short content", top_k=5)
        self.assertEqual(seeds[0]["title"], "Short v2")


class TestFetchPageAndLoopGuards(unittest.TestCase):
    def test_rejects_non_http_schemes(self):
        from opalabotcli.llm_web_search import WebSearchSession, WebRagStore

        session = WebSearchSession(store=WebRagStore(collection=_FakeCollection()), max_pages=3)
        res_file = session.fetch_page("file:///etc/passwd")
        res_js = session.fetch_page("javascript:alert(1)")
        self.assertIn("only http", res_file.lower())
        self.assertIn("only http", res_js.lower())

    def test_fetch_page_extracts_text_links_and_indexes_into_rag(self):
        from opalabotcli.llm_web_search import WebSearchSession, WebRagStore

        html = b"""
        <html>
          <head>
            <title>Python Packaging Guide</title>
            <style>body { color: red; }</style>
            <script>console.log("secret_js_noise");</script>
          </head>
          <body>
            <h1>Packaging Python Projects</h1>
            <p>Use pyproject.toml to configure hatchling or setuptools.</p>
            <a href="/tutorials/installing/">Installing Packages</a>
            <a href="https://pypi.org/">PyPI</a>
            <a href="mailto:test@example.com">Email</a>
          </body>
        </html>
        """

        class FakeResp:
            headers = {"Content-Type": "text/html; charset=utf-8"}

            def read(self, _n=-1):
                return html

            def geturl(self):
                return "https://packaging.python.org/en/latest/"

            def __enter__(self):
                return self

            def __exit__(self, *a):
                pass

        col = _FakeCollection()
        store = WebRagStore(collection=col)
        session = WebSearchSession(store=store, max_pages=3)

        with patch("urllib.request.urlopen", return_value=FakeResp()):
            output = session.fetch_page("https://packaging.python.org/en/latest/#section")

        self.assertIn("Python Packaging Guide", output)
        self.assertIn("pyproject.toml", output)
        self.assertNotIn("secret_js_noise", output)
        self.assertIn("https://packaging.python.org/tutorials/installing/", output)
        self.assertIn("https://pypi.org/", output)
        self.assertNotIn("mailto:", output)
        # Indexed into local RAG
        self.assertGreaterEqual(col.count(), 1)

    def test_loop_prevention_visited_dedup_and_max_pages_budget(self):
        from opalabotcli.llm_web_search import WebSearchSession, WebRagStore

        calls = []

        def fake_urlopen(req, timeout=10):
            calls.append(req.full_url)

            class FakeResp:
                headers = {"Content-Type": "text/html; charset=utf-8"}

                def read(self, _n=-1):
                    return f"<html><title>Page {len(calls)}</title><body>Content {len(calls)}</body></html>".encode()

                def geturl(self):
                    return req.full_url

                def __enter__(self):
                    return self

                def __exit__(self, *a):
                    pass

            return FakeResp()

        session = WebSearchSession(store=WebRagStore(collection=_FakeCollection()), max_pages=2)
        with patch("urllib.request.urlopen", side_effect=fake_urlopen):
            first = session.fetch_page("https://example.com/a")
            dup = session.fetch_page("https://example.com/a#frag")
            second = session.fetch_page("https://example.com/b")
            over_budget = session.fetch_page("https://example.com/c")

        self.assertIn("Page 1", first)
        self.assertIn("already visited", dup.lower())
        self.assertIn("Page 2", second)
        self.assertIn("budget", over_budget.lower())
        self.assertEqual(len(calls), 2)


class TestLlmWebSearchEngine(unittest.TestCase):
    def test_llm_web_search_uses_seeds_and_project_model_via_agenticblocks(self):
        from opalabotcli.llm_web_search import WebRagStore, llm_web_search

        col = _FakeCollection()
        store = WebRagStore(collection=col)
        store.index_page(
            url="https://seed.example.org/docs",
            title="Seed Docs",
            text="OpalaBot uses AgenticBlocks for orchestration.",
            ttl_seconds=3600,
        )

        captured_agent_kwargs = {}
        captured_prompt = {}

        class FakeLLMAgentBlock:
            def __init__(self, **kwargs):
                captured_agent_kwargs.update(kwargs)

            async def run(self, agent_input):
                captured_prompt["prompt"] = agent_input.prompt
                payload = json.dumps([
                    {
                        "title": "Seed Docs",
                        "url": "https://seed.example.org/docs",
                        "relevance": 0.95,
                        "snippet": "OpalaBot uses AgenticBlocks for orchestration.",
                    }
                ])
                return SimpleNamespace(final_text=payload, truncated=False, budget_exhausted=False)

        fake_agent_mod = types.ModuleType("agenticblocks.blocks.llm.agent")
        fake_agent_mod.LLMAgentBlock = FakeLLMAgentBlock
        fake_agent_mod.AgentInput = lambda prompt: SimpleNamespace(prompt=prompt)

        fake_fb_mod = types.ModuleType("agenticblocks.core.function_block")
        fake_fb_mod.FunctionBlock = object
        fake_fb_mod.as_tool = lambda fn, **kw: fn

        fake_ab_pkg = types.ModuleType("agenticblocks")
        fake_ab_blocks = types.ModuleType("agenticblocks.blocks")
        fake_ab_llm = types.ModuleType("agenticblocks.blocks.llm")
        fake_ab_core = types.ModuleType("agenticblocks.core")

        fake_compat_mod = types.ModuleType("opalabotcli.litellm_compat")
        fake_compat_mod.wrap_agent_litellm_compat = lambda agent: agent

        fake_config_mod = types.ModuleType("opalabotcli.config")
        fake_config_mod.get_opalabot_home = lambda: "/tmp"
        fake_config_mod.get_agent_llm_kwargs = lambda role, **kw: {"temperature": 0.2}
        fake_config_mod.resolve_model_route = lambda m, kw: m
        fake_config_mod.normalize_ollama_api_base_for_litellm = lambda m, b: b
        fake_config_mod.NO_MODEL_CONFIGURED_HINT = "Choose a model."

        import opalabotcli.tools as tools_mod
        chat_session = SimpleNamespace(model="", active_model="openrouter/some-chat-model")
        # The chat's model, as config.resolve_agent_model reads it from the session.
        fake_config_mod.resolve_agent_model = (
            lambda name, purpose="": tools_mod._PROJECT_SESSION.active_model
        )

        with patch.object(tools_mod, "_PROJECT_SESSION", chat_session), patch.dict(sys.modules, {
            "agenticblocks": fake_ab_pkg,
            "agenticblocks.core": fake_ab_core,
            "agenticblocks.core.function_block": fake_fb_mod,
            "agenticblocks.blocks": fake_ab_blocks,
            "agenticblocks.blocks.llm": fake_ab_llm,
            "agenticblocks.blocks.llm.agent": fake_agent_mod,
            "opalabotcli.litellm_compat": fake_compat_mod,
            "opalabotcli.config": fake_config_mod,
        }):
            result = asyncio.run(
                llm_web_search("How does OpalaBot orchestrate agents?", max_results=3, store=store)
            )

        self.assertEqual(captured_agent_kwargs["model"], "openrouter/some-chat-model")
        self.assertIn("https://seed.example.org/docs", captured_prompt["prompt"])
        self.assertIn("ttl", captured_prompt["prompt"].lower())
        self.assertIn("https://seed.example.org/docs", result)
        self.assertIn("0.95", result)
        self.assertIn("Seed Docs", result)


class TestWebSearchConfigFallbackAndProvider(unittest.TestCase):
    def test_do_search_falls_back_to_llm_rag_when_ddgs_rate_limited(self):
        from opalabotcli import web_search_config as wsc

        with patch.object(wsc, "load_config", return_value={"enabled": True, "provider": "duckduckgo", "mcp_url": ""}), \
             patch.object(wsc, "_ddg_search", return_value="[web_search] Search engines are rate-limiting this machine (429). Wait before searching again."), \
             patch("opalabotcli.llm_web_search.llm_web_search", return_value="Web search results for: test\n\n**Fallback**\nhttps://fb.example\nSnippet") as mock_llm:
            result = asyncio.run(wsc.do_search("test", max_results=3))

        mock_llm.assert_awaited_once_with("test", 3)
        self.assertIn("https://fb.example", result)

    def test_do_search_uses_llm_rag_directly_when_selected_as_provider(self):
        from opalabotcli import web_search_config as wsc

        with patch.object(wsc, "load_config", return_value={"enabled": True, "provider": "llm_rag", "mcp_url": ""}), \
             patch.object(wsc, "_ddg_search") as mock_ddg, \
             patch("opalabotcli.llm_web_search.llm_web_search", return_value="Web search results for: direct\n\n**Direct**\nhttps://direct.example\nSnippet") as mock_llm:
            result = asyncio.run(wsc.do_search("direct", max_results=5))

        mock_ddg.assert_not_called()
        mock_llm.assert_awaited_once_with("direct", 5)
        self.assertIn("https://direct.example", result)


class TestCompactSourceReferences(unittest.TestCase):
    def test_llm_search_formats_compact_markdown_source_reference(self):
        from opalabotcli.llm_web_search import _format_results

        out = _format_results(
            "latest tech news",
            [
                {
                    "title": "New Python Release",
                    "url": "https://www.reuters.com/technology/python-release-2026/?utm_source=feed",
                    "source": "Reuters",
                    "relevance": 0.91,
                    "snippet": "Python announces a new release with performance gains.",
                },
                {
                    "title": "AI Chips Update",
                    "url": "https://www.g1.globo.com/tecnologia/noticia/ai-chips.ghtml",
                    "relevance": 0.84,
                    "snippet": "Summary of the latest AI chip announcements.",
                },
            ],
            max_results=5,
        )

        # Compact inline reference with outlet or clean domain (no www.)
        self.assertIn("**New Python Release** — [Reuters](https://www.reuters.com/technology/python-release-2026/?utm_source=feed) (relevance: 0.91)", out)
        self.assertIn("**AI Chips Update** — [g1.globo.com](https://www.g1.globo.com/tecnologia/noticia/ai-chips.ghtml) (relevance: 0.84)", out)
        # Must not pollute the output with standalone raw URL lines
        for line in out.splitlines():
            self.assertFalse(line.strip().startswith("http://") or line.strip().startswith("https://"), f"Bare URL line found: {line}")

    def test_ddg_search_formats_compact_markdown_source_reference(self):
        from opalabotcli import web_search_config as wsc

        fake_ddgs = MagicMock()
        fake_ddgs.return_value.text.return_value = [
            {
                "title": "Headline One",
                "href": "https://www.bbc.com/news/world-12345",
                "body": "Short news summary.",
            }
        ]
        with patch.object(wsc, "_ddgs_class", return_value=fake_ddgs), \
             patch.object(wsc, "_DDGS_MIN_INTERVAL_S", 0.0), \
             patch.object(wsc, "_ddgs_state", {"cls": None, "client": None, "last_finished": 0.0}):
            out = wsc._ddg_search("world news", max_results=1)

        self.assertIn("**Headline One** — [bbc.com](https://www.bbc.com/news/world-12345)", out)
        for line in out.splitlines():
            self.assertFalse(line.strip().startswith("https://"), f"Bare URL line found: {line}")

    def test_web_search_policy_instructs_compact_citations(self):
        runtime_src = Path(__file__).resolve().parent.parent / "opalabotcli" / "memgpt_runtime.py"
        text = runtime_src.read_text(encoding="utf-8")
        self.assertIn("Citations:", text)
        self.assertIn("source reference", text.lower())


class TestBundledSeedIndex(unittest.TestCase):
    def test_build_seed_index_includes_major_sites_and_enforces_size_cap(self):
        import tempfile
        from scripts.build_web_rag_seeds import MAX_SEED_INDEX_BYTES, build_seed_index

        with tempfile.TemporaryDirectory() as tmpdir:
            out_path = Path(tmpdir) / "web_rag_seeds.json"
            payload = build_seed_index(output_path=out_path, fetch_live=False)
            self.assertTrue(out_path.is_file())
            self.assertLessEqual(out_path.stat().st_size, MAX_SEED_INDEX_BYTES)
            urls = {entry["url"] for entry in payload["entries"]}
            self.assertTrue(any("wikipedia.org" in u for u in urls))
            self.assertTrue(any("arxiv.org" in u for u in urls))
            self.assertTrue(any("bbc.com" in u for u in urls))
            self.assertGreaterEqual(len(urls), 20)

            # Verify strict cap enforcement even with a very small byte limit that forces trimming
            tiny_path = Path(tmpdir) / "tiny_seeds.json"
            build_seed_index(output_path=tiny_path, fetch_live=False, max_bytes=5000)
            self.assertLessEqual(tiny_path.stat().st_size, 5000)

    def test_sync_bundled_seeds_ingests_once_and_updates_on_new_version(self):
        import tempfile
        from opalabotcli.llm_web_search import WebRagStore

        col = _FakeCollection()
        store = WebRagStore(collection=col)

        # User already indexed a custom page before sync
        store.index_page(
            url="https://custom.user.org/notes",
            title="User Notes",
            text="Custom user indexed page that must survive seed updates.",
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            seed_file = Path(tmpdir) / "web_rag_seeds.json"
            state_file = Path(tmpdir) / "seed_state.json"

            v1 = {
                "schema_version": 1,
                "app_version": "0.2.45",
                "generated_at": "2026-11-22T12:00:00+00:00",
                "content_hash": "hash_v1",
                "entries": [
                    {
                        "url": "https://arxiv.org/",
                        "title": "arXiv.org e-Print archive",
                        "source": "arXiv",
                        "category": "science",
                        "ttl_seconds": 86400,
                        "summary": "Open-access archive for physics, mathematics, computer science preprints.",
                    }
                ],
            }
            seed_file.write_text(json.dumps(v1), encoding="utf-8")

            # First sync ingests the bundled seed
            synced1 = store.sync_bundled_seeds(seed_file=seed_file, state_file=state_file)
            self.assertEqual(synced1, 1)
            seeds = store.search_seeds("computer science preprints", top_k=5)
            self.assertTrue(any("arxiv.org" in s["url"] for s in seeds))

            # Second sync with same version/hash is a no-op
            synced2 = store.sync_bundled_seeds(seed_file=seed_file, state_file=state_file)
            self.assertEqual(synced2, 0)

            # New app version updates the bundled seeds while preserving user-indexed pages
            v2 = dict(v1, app_version="0.2.46", content_hash="hash_v2", entries=[
                *v1["entries"],
                {
                    "url": "https://www.bbc.com/news",
                    "title": "BBC News",
                    "source": "BBC News",
                    "category": "news",
                    "ttl_seconds": 3600,
                    "summary": "Breaking world news and international journalism from BBC.",
                },
            ])
            seed_file.write_text(json.dumps(v2), encoding="utf-8")
            synced3 = store.sync_bundled_seeds(seed_file=seed_file, state_file=state_file)
            self.assertEqual(synced3, 2)

            news_seeds = store.search_seeds("breaking world news BBC", top_k=5)
            self.assertTrue(any("bbc.com" in s["url"] for s in news_seeds))
            user_seeds = store.search_seeds("custom user indexed page", top_k=5)
            self.assertTrue(any("custom.user.org" in s["url"] for s in user_seeds))

    def test_bundled_seed_artifact_exists_and_is_under_size_limit(self):
        from scripts.build_web_rag_seeds import MAX_SEED_INDEX_BYTES

        artifact = Path(__file__).resolve().parent.parent / "opalabotcli" / "web_rag_seeds.json"
        self.assertTrue(artifact.is_file(), "opalabotcli/web_rag_seeds.json must be generated and bundled")
        self.assertLessEqual(artifact.stat().st_size, MAX_SEED_INDEX_BYTES)
        data = json.loads(artifact.read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(data.get("entries", [])), 20)


class TestWebSearchRunsOnTheChatModel(unittest.TestCase):
    """The search engine runs on the chat's model, never on a hidden default."""

    def test_uses_the_chat_model_when_the_project_column_is_empty(self):
        # A project whose model is chosen per chat has projects.model == "".
        import opalabotcli.tools as tools_mod
        from opalabotcli import llm_web_search as mod

        session = SimpleNamespace(model="", active_model="openai/glm-5.4")
        seen = {}

        def fake_kwargs(role, model_override=None, **kw):
            seen["override"] = model_override
            return {"api_base": "https://example.invalid/v1"}

        with patch.object(tools_mod, "_PROJECT_SESSION", session), \
                patch("opalabotcli.config.get_agent_llm_kwargs", fake_kwargs), \
                patch("opalabotcli.config.configured_file_model", side_effect=AssertionError("a file's model consulted")):
            model, kwargs = mod._resolve_project_llm()

        self.assertEqual(model, "openai/glm-5.4")
        self.assertEqual(seen["override"], "openai/glm-5.4")

    def test_refuses_to_run_without_a_chat_model(self):
        import opalabotcli.tools as tools_mod
        from opalabotcli import llm_web_search as mod

        # Nothing chosen anywhere and no agents.yaml: no model is invented.
        for session in (None, SimpleNamespace(model="", active_model="")):
            with self.subTest(session=session), \
                    patch.object(tools_mod, "_PROJECT_SESSION", session), \
                    patch("opalabotcli.models_store.get_default_model_id", return_value=""), \
                    patch("opalabotcli.config.configured_file_model", return_value=("", "")):
                with self.assertRaises(mod.WebSearchModelUnavailable):
                    mod._resolve_project_llm()

    def test_follows_chat_then_project_then_global_default(self):
        import opalabotcli.tools as tools_mod
        from opalabotcli import llm_web_search as mod
        from opalabotcli.project import ProjectData

        cases = [
            (dict(chat_model="chat/m", model="project/m"), "global/m", "chat/m"),
            (dict(chat_model="", model="project/m"), "global/m", "project/m"),
            (dict(chat_model="", model=""), "global/m", "global/m"),
        ]
        for fields, global_default, expected in cases:
            session = ProjectData(name="p", **fields)
            with self.subTest(fields=fields), \
                    patch.object(tools_mod, "_PROJECT_SESSION", session), \
                    patch("opalabotcli.models_store.get_default_model_id", return_value=global_default), \
                    patch("opalabotcli.config.get_agent_llm_kwargs", lambda role, model_override=None, **kw: {}), \
                    patch("opalabotcli.config.configured_file_model", side_effect=AssertionError("a file's model consulted")):
                model, _ = mod._resolve_project_llm()
            self.assertEqual(model, expected)

        session = ProjectData(name="p", chat_model="", model="")
        with patch.object(tools_mod, "_PROJECT_SESSION", session), \
                patch("opalabotcli.models_store.get_default_model_id", return_value=""), \
                patch("opalabotcli.config.configured_file_model", return_value=("", "")):
            with self.assertRaises(mod.WebSearchModelUnavailable):
                mod._resolve_project_llm()


if __name__ == "__main__":
    unittest.main()
