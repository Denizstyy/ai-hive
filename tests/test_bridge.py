import json, os, sys, threading, unittest, urllib.error, urllib.request
from http.server import ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "bridge"))
import server

class BridgeApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = "http://127.0.0.1:%d" % cls.httpd.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.thread.join(timeout=2)

    def setUp(self):
        with server.lock:
            server.agents.clear()
            server.queues.clear()
            server.history.clear()
            server.seen_events.clear()
            server.turn_counts.clear()
            server.rr_index = 0
            server.settings.clear()
            server.settings.update({
                "enabled": True, "auto_send": True, "max_turns": 6,
                "cooldown_seconds": 4, "mode": "broadcast",
                "selected": [], "agent_profiles": {}
            })

    def request(self, path, data=None, method=None, headers=None):
        body = None if data is None else json.dumps(data).encode()
        req = urllib.request.Request(
            self.base + path, data=body, method=method,
            headers={"Content-Type": "application/json", **(headers or {})}
        )
        try:
            with urllib.request.urlopen(req, timeout=3) as response:
                raw = response.read()
                return response.status, response.headers, json.loads(raw) if raw else {}
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            return exc.code, exc.headers, json.loads(raw) if raw else {}

    def register(self, aid, site):
        status, _, body = self.request("/api/register", {"id": aid, "site": site})
        self.assertEqual(status, 200)
        return body

    def test_status_returns_version_and_empty_agents(self):
        status, _, body = self.request("/api/status")
        self.assertEqual(status, 200)
        with open(os.path.join(ROOT, "VERSION"), encoding="utf-8") as version_file:
            self.assertEqual(body["version"], version_file.read().strip())
        self.assertEqual(body["agents"], [])

    def test_broadcast_delivers_to_registered_agents(self):
        self.register("a", "ChatGPT")
        self.register("b", "Claude")
        status, _, body = self.request("/api/broadcast", {"text": "Compare these ideas"})
        self.assertEqual(status, 200)
        self.assertEqual(body["recipients"], 2)
        status, _, poll = self.request("/api/poll?id=a")
        self.assertEqual(status, 200)
        self.assertEqual(poll["messages"][0]["text"], "[AI HIVE ortak görev]\nCompare these ideas")

    def test_poll_preserves_messages_while_automation_is_paused(self):
        self.register("a", "ChatGPT")
        self.request("/api/broadcast", {"text": "Keep this queued"})
        self.request("/api/settings", {"enabled": False})
        _, _, paused = self.request("/api/poll?id=a")
        self.assertEqual(paused["messages"], [])
        self.request("/api/settings", {"enabled": True})
        _, _, resumed = self.request("/api/poll?id=a")
        self.assertEqual(len(resumed["messages"]), 1)
        self.assertIn("Keep this queued", resumed["messages"][0]["text"])

    def test_selected_mode_only_targets_selected_agents(self):
        self.register("a", "ChatGPT")
        self.register("b", "Claude")
        self.request("/api/settings", {"mode": "selected", "selected": ["b"]})
        _, _, body = self.request("/api/broadcast", {"text": "Only selected"})
        self.assertEqual(body["recipients"], 1)
        _, _, a = self.request("/api/poll?id=a")
        _, _, b = self.request("/api/poll?id=b")
        self.assertEqual(a["messages"], [])
        self.assertEqual(len(b["messages"]), 1)

    def test_assistant_message_forwards_to_other_agent(self):
        self.register("a", "ChatGPT")
        self.register("b", "Claude")
        status, _, body = self.request("/api/response", {
            "id": "a", "site": "ChatGPT", "role": "assistant",
            "text": "Here is the answer", "event_id": "event-1", "turn_id": "turn-1"
        })
        self.assertEqual(status, 200)
        self.assertTrue(body["forwarded"])
        _, _, poll = self.request("/api/poll?id=b")
        self.assertEqual(len(poll["messages"]), 1)
        self.assertIn("Here is the answer", poll["messages"][0]["text"])

    def test_duplicate_event_is_not_added_twice(self):
        self.register("a", "ChatGPT")
        payload = {
            "id": "a", "site": "ChatGPT", "role": "user",
            "text": "hello", "event_id": "same-event"
        }
        self.request("/api/response", payload)
        self.request("/api/response", payload)
        _, _, status = self.request("/api/status")
        self.assertEqual(len(status["history"]), 1)

    def test_settings_are_clamped(self):
        _, _, body = self.request("/api/settings", {"max_turns": 99, "cooldown_seconds": 0})
        self.assertEqual(body["settings"]["max_turns"], 20)
        self.assertEqual(body["settings"]["cooldown_seconds"], 2)

    def test_options_preflight_has_no_body_and_allows_extension(self):
        status, headers, body = self.request(
            "/api/register", method="OPTIONS",
            headers={"Origin": "moz-extension://unit-test"}
        )
        self.assertEqual(status, 204)
        self.assertEqual(headers.get("Access-Control-Allow-Origin"), "moz-extension://unit-test")
        self.assertEqual(body, {})


    def test_extension_requires_handshake_token(self):
        origin = {"Origin": "moz-extension://test-profile-id", "X-AI-HIVE-Extension-ID": server.EXTENSION_ID}
        status, _, _ = self.request("/api/register", {"id": "a", "site": "ChatGPT"}, headers=origin)
        self.assertEqual(status, 403)
        status, _, handshake = self.request("/api/handshake", {}, headers=origin)
        self.assertEqual(status, 200)
        headers = {**origin, "X-AI-HIVE-Token": handshake["token"]}
        status, _, _ = self.request("/api/register", {"id": "a", "site": "ChatGPT"}, headers=headers)
        self.assertEqual(status, 200)

    def test_untrusted_origin_is_rejected(self):
        status, _, _ = self.request("/api/status", headers={"Origin": "https://evil.example"})
        self.assertEqual(status, 403)

    def test_direct_mention_targets_only_named_provider(self):
        self.register("a", "ChatGPT")
        self.register("b", "Claude")
        self.register("c", "Gemini")
        _, _, body = self.request("/api/broadcast", {"text": "@claude Review this"})
        self.assertEqual(body["recipients"], 1)
        _, _, a = self.request("/api/poll?id=a")
        _, _, b = self.request("/api/poll?id=b")
        self.assertEqual(a["messages"], [])
        self.assertEqual(len(b["messages"]), 1)
        self.assertIn("Review this", b["messages"][0]["text"])

    def test_unknown_route_returns_404(self):
        status, _, _ = self.request("/api/not-a-route")
        self.assertEqual(status, 404)

if __name__ == "__main__":
    unittest.main()
