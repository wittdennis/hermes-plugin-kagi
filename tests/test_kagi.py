import importlib.util
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import httpx

PLUGIN = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("kagi", PLUGIN / "__init__.py", submodule_search_locations=[str(PLUGIN)])
kagi = importlib.util.module_from_spec(spec)
sys.modules["kagi"] = kagi
spec.loader.exec_module(kagi)

A, B, C = "https://example.com/a", "https://example.com/b", "https://example.com/c"


def page(url, markdown):
    return {"url": url, "markdown": markdown}


class KagiTest(unittest.TestCase):
    def setUp(self):
        self.requests = []
        self.replies = []
        patcher = mock.patch("httpx.post", self.post)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.settings = {}
        self.secrets = {"KAGI_API_KEY": "key\n"}
        self.provider = kagi.KagiWebSearchProvider(SimpleNamespace(secrets=self.secrets, settings=self.settings))

    def post(self, url, *, json, headers, timeout):
        self.requests.append((url, json, headers))
        status, body = self.replies.pop(0)
        if isinstance(body, str):
            return httpx.Response(status, text=body)
        return httpx.Response(status, json=body)

    def extract(self, urls, *replies):
        self.replies = list(replies)
        return [
            (p["url"], p["metadata"]["sourceURL"], p["content"], p.get("error")) for p in self.provider.extract(urls)
        ]

    def test_search_returns_plain_text_up_to_the_limit(self):
        hit = {"url": A, "title": "Q &amp; A", "snippet": "<strong>1 &lt; 2</strong>\n yes"}
        self.replies = [(200, {"data": {"search": [hit, hit, hit], "news": [hit]}})]
        result = self.provider.search("q", 2)
        self.assertEqual(
            result["data"]["web"],
            [{"title": "Q & A", "url": A, "description": "1 < 2 yes", "position": n} for n in (1, 2)],
        )

    def test_search_without_results(self):
        self.replies = [(200, {"data": {}})]
        self.assertEqual(self.provider.search("q"), {"success": True, "data": {"web": []}})

    def test_request_uses_base_url_and_trimmed_key(self):
        self.settings["base_url"] = "https://gateway.test/api/v1/"
        self.replies = [(200, {"data": {}})]
        self.provider.search("q")
        url, _, headers = self.requests[0]
        self.assertEqual(url, "https://gateway.test/api/v1/search")
        self.assertEqual(headers["Authorization"], "Bearer key")

    def test_missing_key(self):
        self.secrets.clear()
        self.assertFalse(self.provider.is_available())
        self.assertEqual(self.provider.search("q")["error"], "KAGI_API_KEY is not set")

    def test_errors_carry_the_reason(self):
        for field in ("errors", "error"):
            self.replies = [(429, {"data": None, field: [{"code": "c", "message": "limit reached"}]})]
            self.assertEqual(self.provider.search("q")["error"], "Kagi search returned HTTP 429: limit reached")
        self.replies = [(502, "<html>")]
        self.assertEqual(self.provider.search("q")["error"], "Kagi search returned HTTP 502")

    def test_extract_keeps_request_order(self):
        reply = (200, {"data": [page(B, "b"), {"url": C, "error": "blocked"}, page(A, "a")]})
        self.assertEqual(
            self.extract([A, B, C], reply), [(A, A, "a", None), (B, B, "b", None), (C, C, "", "blocked")]
        )

    def test_extract_reports_the_final_url(self):
        self.assertEqual(self.extract([A], (200, {"data": [page(C, "c")]})), [(C, A, "c", None)])

    def test_extract_does_not_guess_between_moved_pages(self):
        reply = (200, {"data": [page(B + "/", "b"), page(A + "/", "a")]})
        self.assertEqual(
            self.extract([A, B], reply), [(B + "/", B + "/", "b", None), (A + "/", A + "/", "a", None)]
        )

    def test_extract_without_a_page(self):
        reply = (200, {"data": [page(A, "a")]})
        self.assertEqual(
            self.extract([A, B], reply), [(A, A, "a", None), (B, B, "", "Kagi returned no page for this URL")]
        )

    def test_extract_reports_errors_of_a_successful_reply(self):
        reply = (200, {"data": [], "errors": [{"message": "quota"}]})
        self.assertEqual(self.extract([A], reply), [(A, A, "", "quota")])
        reply = (200, {"data": [page(A, "a")], "errors": [{"location": "pages[1].url", "message": "timeout"}]})
        self.assertEqual(self.extract([A, B], reply), [(A, A, "a", None), (B, B, "", "timeout")])

    def test_extract_retries_without_invalid_urls(self):
        refused = (400, {"errors": [{"location": "pages[1].url", "message": "invalid URL"}]})
        result = self.extract([A, B, C], refused, (200, {"data": [page(A, "a"), page(C, "c")]}))
        self.assertEqual(result, [(A, A, "a", None), (B, B, "", "invalid URL"), (C, C, "c", None)])
        self.assertEqual(self.requests[1][1], {"pages": [{"url": A}, {"url": C}]})

    def test_extract_does_not_retry_other_failures(self):
        failure = "Kagi extract returned HTTP 500"
        self.assertEqual(self.extract([A, B], (500, "")), [(A, A, "", failure), (B, B, "", failure)])
        self.assertEqual(len(self.requests), 1)


unittest.main()
