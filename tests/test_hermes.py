import asyncio
import json
import os
import shutil
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
PAGE = "https://1.1.1.1/"
REPLIES = {
    "/api/v1/search": {"data": {"search": [{"url": PAGE, "title": "Title", "snippet": "Snippet"}]}},
    "/api/v1/extract": {"data": [{"url": PAGE, "markdown": "Content"}]},
}


class FakeKagi(BaseHTTPRequestHandler):
    requests = []

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.requests.append((self.path, self.headers["Authorization"], body))
        reply = json.dumps(REPLIES[self.path]).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(reply)))
        self.end_headers()
        self.wfile.write(reply)

    def log_message(self, *args):
        pass


class HermesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        server = HTTPServer(("127.0.0.1", 0), FakeKagi)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        cls.addClassCleanup(server.server_close)
        cls.addClassCleanup(server.shutdown)

        home = Path(tempfile.mkdtemp())
        cls.addClassCleanup(shutil.rmtree, home, ignore_errors=True)
        shutil.copytree(PLUGIN, home / "plugins" / "kagi", ignore=shutil.ignore_patterns(".git", "tests"))
        config = {
            "plugins": {
                "enabled": ["kagi"],
                "entries": {"kagi": {"settings": {"base_url": f"http://127.0.0.1:{server.server_port}/api/v1"}}},
            },
            # The rescue would hide a broken plugin behind another provider.
            "web": {"backend": "kagi", "keyless_rescue": False},
        }
        (home / "config.yaml").write_text(json.dumps(config))
        os.environ.update(HERMES_HOME=str(home), KAGI_API_KEY="key")

        from tools import web_tools
        from tools.registry import registry

        cls.web_tools = web_tools
        cls.registry = registry

    def setUp(self):
        FakeKagi.requests.clear()

    def call(self, tool, args):
        result = self.registry.get_entry(tool).handler(args)
        return json.loads(asyncio.run(result) if asyncio.iscoroutine(result) else result)

    def test_kagi_is_available(self):
        self.web_tools._ensure_web_plugins_loaded()
        self.assertTrue(self.web_tools._is_backend_available("kagi"))

    def test_web_search(self):
        result = self.call("web_search", {"query": "q", "limit": 1})
        self.assertEqual(
            result.get("data"),
            {"web": [{"title": "Title", "url": PAGE, "description": "Snippet", "position": 1}]},
            result,
        )
        [(path, authorization, body)] = FakeKagi.requests
        self.assertEqual((path, authorization, body["query"]), ("/api/v1/search", "Bearer key", "q"))

    def test_web_extract(self):
        result = self.call("web_extract", {"urls": [PAGE]})
        self.assertIn("results", result)
        [page] = result["results"]
        self.assertEqual((page["url"], page["content"]), (PAGE, "Content"), page)
        self.assertEqual(FakeKagi.requests, [("/api/v1/extract", "Bearer key", {"pages": [{"url": PAGE}]})])
