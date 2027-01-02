"""HTTP API of the bridge."""
import http.client
import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "bridge"))
import server  # noqa: E402

EXTENSION = {"Origin": "moz-extension://test-profile-id"}


class BridgeCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = server.Server(("127.0.0.1", 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, args=(0.05,), daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def setUp(self):
        self.hub = server.hub = server.Hub()

    def request(self, path, data=None, method=None, headers=None, raw=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=3)
        body = raw if raw is not None else None if data is None else json.dumps(data)
        connection.request(method or ("GET" if body is None else "POST"), path, body, headers or {})
        response = connection.getresponse()
        content = response.read()
        connection.close()
        return response.status, response.headers, json.loads(content) if content else {}

    def post(self, path, data, expected=200):
        status, _, body = self.request(path, data)
        self.assertEqual(status, expected, body)
        return body

    def register(self, aid, site, **extra):
        return self.post("/api/register", {"id": aid, "site": site, **extra})

    def poll(self, aid):
        return self.request(f"/api/poll?id={aid}")[2]["messages"]

    def status(self):
        return self.request("/api/status")[2]

    def state(self, turn_id, aid):
        return self.hub.turns[turn_id]["recipients"][aid]["state"]

    def reply(self, aid, site, text, turn_id):
        return self.post("/api/response", {"id": aid, "site": site, "role": "assistant", "text": text,
                                           "turn_id": turn_id})


class SendingTests(BridgeCase):
    def test_status_reports_the_version(self):
        body = self.status()
        self.assertEqual(body["version"], (ROOT / "VERSION").read_text().strip())
        self.assertEqual((body["agents"], body["history"], body["turns"]), ([], [], []))

    def test_unchanged_history_is_not_sent_again(self):
        rev = self.status()["rev"]
        self.assertNotIn("history", self.request(f"/api/status?since={rev}")[2])
        self.register("a", "Claude")
        self.post("/api/broadcast", {"text": "x"})
        self.assertIn("history", self.request(f"/api/status?since={rev}")[2])

    def test_targets_receive_the_text_unchanged(self):
        for aid, site in (("a", "ChatGPT"), ("b", "Claude"), ("c", "Gemini")):
            self.register(aid, site)
        result = self.post("/api/broadcast", {"text": "Karşılaştır", "targets": ["a", "b"]})
        self.assertEqual(result["recipients"], 2)
        self.assertEqual([m["text"] for m in self.poll("a")], ["Karşılaştır"])
        self.assertEqual(self.poll("c"), [])

    def test_disconnected_and_logged_out_tabs_are_not_targets(self):
        self.register("old", "ChatGPT")
        self.hub.agents["old"]["last_seen"] -= 60
        self.register("login", "Claude", ready=False, detail="oturum aç")
        result = self.post("/api/broadcast", {"text": "x"})
        self.assertEqual((result["ok"], result["recipients"]), (False, 0))
        agents = {a["id"]: a for a in self.status()["agents"]}
        self.assertEqual((agents["old"]["status"], agents["login"]["status"]), ("disconnected", "not_ready"))
        self.assertFalse(agents["old"]["online"] or agents["login"]["online"])
        self.assertEqual(self.status()["history"], [])

    def test_connector_is_visible_without_tabs(self):
        self.assertFalse(self.status()["extension"]["online"])
        self.post("/api/hello", {"version": "2.0.1"})
        extension = self.status()["extension"]
        self.assertEqual((extension["online"], extension["version"]), (True, "2.0.1"))
        self.hub.extension["last_seen"] -= 60
        self.assertFalse(self.status()["extension"]["online"])

    def test_page_structure_is_logged_once(self):
        with self.assertLogs("ai-hive.bridge", "INFO") as logs:
            for _ in range(3):
                self.register("a", "Gemini", ready=False, detail="yok", page="kutu: textarea")
        self.assertEqual(sum("textarea" in line for line in logs.output), 1)

    def test_closed_tab_is_disconnected_at_once(self):
        self.register("a", "Claude")
        self.post("/api/unregister", {"id": "a"})
        self.assertEqual(self.status()["agents"][0]["status"], "disconnected")

    def test_task_goes_through_its_states(self):
        self.register("a", "Claude")
        turn = self.post("/api/broadcast", {"text": "x"})["turn_id"]
        self.assertEqual(self.state(turn, "a"), "queued")
        self.poll("a")
        self.assertEqual(self.state(turn, "a"), "delivering")
        self.post("/api/delivery", {"id": "a", "turn_id": turn, "state": "submitted"})
        self.assertEqual(self.state(turn, "a"), "submitted")
        self.reply("a", "Claude", "yanıt", turn)
        self.assertEqual(self.state(turn, "a"), "answered")
        self.assertEqual(self.hub.turns[turn]["recipients"]["a"]["answers"], ["yanıt"])

    def test_silent_failures_become_visible(self):
        self.register("a", "Claude")
        self.register("b", "Gemini")
        turn = self.post("/api/broadcast", {"text": "x"})["turn_id"]
        self.poll("a")
        for entry in self.hub.turns[turn]["recipients"].values():
            entry["updated"] -= 200
        self.hub.agents["b"]["last_seen"] -= 200
        self.assertEqual(len([e for e in self.status()["events"] if e["level"] == "error"]), 2)
        self.assertEqual((self.state(turn, "a"), self.state(turn, "b")), ("failed", "failed"))
        self.register("b", "Gemini")
        self.assertEqual(self.poll("b"), [], "a message reported as failed must not be sent later")

    def test_reloaded_tab_fails_its_running_task(self):
        self.register("a", "Claude")
        turn = self.post("/api/broadcast", {"text": "x"})["turn_id"]
        self.poll("a")
        self.register("a", "Claude", fresh=True)
        self.assertEqual(self.state(turn, "a"), "failed")

    def test_queue_is_kept_while_sending_is_paused(self):
        self.register("a", "ChatGPT")
        self.post("/api/broadcast", {"text": "bekle"})
        self.post("/api/settings", {"enabled": False})
        self.assertEqual(self.poll("a"), [])
        self.post("/api/settings", {"enabled": True})
        self.assertEqual(len(self.poll("a")), 1)

    def test_cancel_clears_the_queue(self):
        self.register("a", "Claude")
        turn = self.post("/api/broadcast", {"text": "x"})["turn_id"]
        self.assertEqual(self.post("/api/cancel", {})["cancelled"], 1)
        self.assertEqual((self.poll("a"), self.state(turn, "a")), ([], "cancelled"))

    def test_connector_learns_which_turns_are_still_open(self):
        self.register("a", "Claude")
        turn = self.post("/api/broadcast", {"text": "x"})["turn_id"]
        self.poll("a")
        self.assertEqual(self.register("a", "Claude")["open"], [turn])
        self.post("/api/cancel", {})
        self.assertEqual(self.register("a", "Claude")["open"], [])

    def test_modes_without_explicit_targets(self):
        self.register("a", "ChatGPT")
        self.register("b", "Claude")
        self.post("/api/settings", {"mode": "selected", "selected": ["b"]})
        self.assertEqual(self.post("/api/broadcast", {"text": "x"})["recipients"], 1)
        self.assertEqual((len(self.poll("a")), len(self.poll("b"))), (0, 1))
        self.post("/api/settings", {"mode": "round_robin"})
        for _ in range(2):
            self.post("/api/broadcast", {"text": "x"})
        self.assertEqual((len(self.poll("a")), len(self.poll("b"))), (1, 1))
        self.post("/api/settings", {"mode": "manual"})
        self.assertEqual(self.post("/api/broadcast", {"text": "x"})["recipients"], 0)

    def test_mention_overrides_targets(self):
        for aid, site in (("a", "ChatGPT"), ("b", "Claude")):
            self.register(aid, site)
        self.post("/api/broadcast", {"text": "@claude İncele", "targets": ["a"]})
        self.assertEqual(self.poll("a"), [])
        self.assertEqual(self.poll("b")[0]["text"], "İncele")

    def test_every_site_can_be_mentioned(self):
        for number, (mention, site) in enumerate(server.MENTIONS.items()):
            self.register(str(number), site)
            self.post("/api/broadcast", {"text": f"@{mention} selam"})
            self.assertEqual(self.poll(str(number))[0]["text"], "selam")

    def test_email_address_is_not_a_mention(self):
        self.register("a", "ChatGPT")
        self.post("/api/broadcast", {"text": "ali@claude.ai adresine yaz"})
        self.assertEqual(self.poll("a")[0]["text"], "ali@claude.ai adresine yaz")

    def test_role_is_added_and_follows_the_provider(self):
        self.register("a", "Claude")
        self.post("/api/agent/profile", {"id": "a", "label": "Eleştirmen", "role": "Hata bul"})
        self.register("new-tab", "Claude")
        self.post("/api/broadcast", {"text": "x", "targets": ["new-tab"]})
        self.assertEqual(self.poll("new-tab")[0]["text"], "[Görevin: Hata bul]\n\nx")
        self.assertEqual({a["label"] for a in self.status()["agents"]}, {"Eleştirmen"})

    def test_evaluation_needs_two_answers(self):
        self.post("/api/settings", {"share_answers": False})
        for aid, site in (("a", "ChatGPT"), ("b", "Claude")):
            self.register(aid, site)
        turn = self.post("/api/broadcast", {"text": "2+2?"})["turn_id"]
        self.reply("a", "ChatGPT", "dört", turn)
        self.post("/api/evaluate", {"turn_id": turn, "agent_id": "b"}, 400)
        self.reply("b", "Claude", "beş", turn)
        self.poll("b")
        self.post("/api/evaluate", {"turn_id": turn, "agent_id": "b"})
        text = self.poll("b")[0]["text"]
        for part in ("2+2?", "dört", "beş"):
            self.assertIn(part, text)


class SharingTests(BridgeCase):
    """AIs read each other's answers."""

    def setUp(self):
        super().setUp()
        self.register("a", "ChatGPT")
        self.register("b", "Claude")

    def ask(self, *aids):
        turn = self.post("/api/broadcast", {"text": "soru", "targets": list(aids or ("a", "b"))})["turn_id"]
        for aid in aids or ("a", "b"):
            self.poll(aid)
        return turn

    def test_each_ai_gets_the_other_answer_once_all_have_answered(self):
        turn = self.ask()
        self.assertFalse(self.reply("a", "ChatGPT", "elma", turn)["forwarded"])
        self.assertEqual(self.poll("a") + self.poll("b"), [])
        self.assertTrue(self.reply("b", "Claude", "armut", turn)["forwarded"])
        first, second = self.poll("a")[0]["text"], self.poll("b")[0]["text"]
        self.assertIn("Claude YANITI:\narmut", first)
        self.assertNotIn("elma", first)
        self.assertIn("ChatGPT YANITI:\nelma", second)
        self.assertNotIn("armut", second)
        # One round by default: the revised answers are not passed on again.
        self.reply("a", "ChatGPT", "elma 2", turn)
        self.reply("b", "Claude", "armut 2", turn)
        self.assertEqual(self.poll("a") + self.poll("b"), [])
        self.assertEqual(self.hub.turns[turn]["recipients"]["a"]["answers"], ["elma", "elma 2"])
        self.assertEqual(self.hub.talks, {})

    def test_rounds_are_limited(self):
        self.post("/api/settings", {"share_rounds": 2})
        turn, sent = self.ask(), []
        for number in range(4):
            self.reply("a", "ChatGPT", f"a{number}", turn)
            sent.append(self.reply("b", "Claude", f"b{number}", turn)["forwarded"])
            self.poll("a"), self.poll("b")
        self.assertEqual(sent, [True, True, False, False])

    def test_a_failed_ai_does_not_block_the_others(self):
        self.register("c", "Gemini")
        turn = self.ask("a", "b", "c")
        self.reply("a", "ChatGPT", "elma", turn)
        self.reply("b", "Claude", "armut", turn)
        self.assertEqual(self.poll("a"), [])
        self.post("/api/delivery", {"id": "c", "turn_id": turn, "state": "failed", "reason": "yok"})
        self.assertEqual([len(self.poll(aid)) for aid in "abc"], [1, 1, 0])

    def test_a_timeout_does_not_block_the_others(self):
        self.register("c", "Gemini")
        turn = self.ask("a", "b", "c")
        self.reply("a", "ChatGPT", "elma", turn)
        self.reply("b", "Claude", "armut", turn)
        self.hub.turns[turn]["recipients"]["c"]["updated"] -= server.DELIVERY_TIMEOUT + 1
        self.status()
        self.assertEqual([len(self.poll(aid)) for aid in "abc"], [1, 1, 0])

    def test_nothing_is_shared_when_off_or_when_only_one_ai_was_asked(self):
        turn = self.ask("a")
        self.assertFalse(self.reply("a", "ChatGPT", "elma", turn)["forwarded"])
        self.post("/api/settings", {"share_answers": False})
        turn = self.ask()
        self.reply("a", "ChatGPT", "elma", turn)
        self.assertFalse(self.reply("b", "Claude", "armut", turn)["forwarded"])
        self.assertEqual(self.poll("a") + self.poll("b"), [])

    def test_stop_and_a_new_question_end_the_exchange(self):
        turn = self.ask()
        self.reply("a", "ChatGPT", "elma", turn)
        self.post("/api/cancel", {})
        self.assertFalse(self.reply("b", "Claude", "armut", turn)["forwarded"])
        old = self.ask()
        self.ask()
        self.reply("a", "ChatGPT", "elma", old)
        self.assertFalse(self.reply("b", "Claude", "armut", old)["forwarded"])

    def test_long_answers_are_shortened(self):
        turn = self.ask()
        self.reply("a", "ChatGPT", "x" * 50_000, turn)
        self.reply("b", "Claude", "armut", turn)
        text = self.poll("b")[0]["text"]
        self.assertLess(len(text), server.SHARED_TEXT + 1000)
        self.assertIn("kısaltıldı", text)

    def test_question_typed_on_a_site_is_mirrored_only_when_enabled(self):
        event = {"id": "a", "site": "ChatGPT", "role": "user", "text": "selam"}
        self.assertFalse(self.post("/api/response", {**event, "turn_id": "t1"})["forwarded"])
        self.post("/api/settings", {"auto_send": True})
        self.assertTrue(self.post("/api/response", {**event, "turn_id": "t2"})["forwarded"])
        self.assertEqual(self.poll("b")[0]["text"], "selam")
        self.reply("a", "ChatGPT", "elma", "t2")
        self.assertTrue(self.reply("b", "Claude", "armut", "t2")["forwarded"])

    def test_duplicate_event_is_ignored(self):
        event = {"id": "a", "site": "ChatGPT", "role": "user", "text": "selam", "event_id": "e"}
        self.post("/api/response", event)
        self.assertTrue(self.post("/api/response", event)["duplicate"])
        self.assertEqual(len(self.status()["history"]), 1)


class ProjectCase(BridgeCase):
    PLAN = "BÖLÜM 1: Arayüz\nBölüm 2 - Kayıt\n\nBÖLÜM 1: tekrar\nGörev: pencereyi yap"

    def setUp(self):
        super().setUp()
        self.register("a", "ChatGPT")
        self.register("b", "Claude")

    def start(self, **extra):
        self.post("/api/project/start", {"goal": "Not defteri", "planner": "a", "coder": "b", **extra})

    def control(self, action, expected=200):
        return self.post("/api/project/control", {"action": action}, expected)

    def answer(self, aid, text):
        """The AI takes its one waiting message and answers it; returns the message."""
        messages = self.poll(aid)
        self.assertEqual(len(messages), 1)
        self.reply(aid, aid, text, messages[0]["turn_id"])
        return messages[0]["text"]

    @property
    def project(self):
        return self.status()["project"]


class ProjectTests(ProjectCase):
    """One AI plans and reviews, another writes the code."""

    def test_idea_and_code_travel_back_and_forth_until_done(self):
        self.start()
        self.assertEqual(self.poll("b"), [])
        self.assertIn("Not defteri", self.answer("a", self.PLAN))
        self.assertEqual(self.project["sections"], ["Arayüz", "Kayıt"])
        self.assertIn("Görev: pencereyi yap", self.answer("b", "kod-1"))
        self.assertIn("kod-1", self.answer("a", "**KARAR: DÜZELT**\nbaşlık eksik"))
        self.assertIn("başlık eksik", self.answer("b", "kod-1b"))
        self.assertIn("kod-1b", self.answer("a", "Karar: Sonraki\nkaydetmeyi yaz"))
        self.assertEqual((self.project["section"], self.project["fixes"]), (2, 0))
        text = self.answer("b", "kod-2")
        self.assertIn("2. bölüm (Kayıt)", text)
        self.assertIn("kaydetmeyi yaz", text)
        self.answer("a", "KARAR: BİTTİ\nözet")
        self.assertEqual((self.project["state"], len(self.project["steps"])), ("done", 7))
        self.assertEqual(self.poll("a") + self.poll("b"), [])

    def test_endless_fixes_and_the_message_limit_pause(self):
        self.start(limit=100)
        self.answer("a", "plan")
        for _ in range(server.projects.MAX_FIXES + 1):
            self.answer("b", "kod")
            self.answer("a", "karar satırı yok")
        self.assertEqual(self.project["state"], "paused")
        self.assertEqual(self.poll("b"), [])
        self.control("continue")
        self.assertEqual(len(self.poll("b")), 1)
        self.control("stop")
        self.start(limit=4)
        for aid, text in (("a", "plan"), ("b", "kod"), ("a", "KARAR: SONRAKİ"), ("b", "kod")):
            self.answer(aid, text)
        self.assertIn("sınır", self.project["reason"])
        self.control("continue")
        self.answer("a", "KARAR: BİTTİ")
        self.assertEqual(self.project["state"], "done")

    def test_an_answer_during_a_pause_is_used_on_continue(self):
        self.start()
        self.control("pause")
        self.answer("a", "plan")
        self.assertEqual(self.poll("b"), [])
        self.control("continue")
        self.assertIn("plan", self.answer("b", "kod"))

    def test_a_failure_pauses_and_continue_sends_again(self):
        self.start()
        turn = self.poll("a")[0]["turn_id"]
        self.post("/api/delivery", {"id": "a", "turn_id": turn, "state": "failed", "reason": "kutu yok"})
        self.assertIn("kutu yok", self.project["reason"])
        self.control("continue")
        self.assertEqual(len(self.poll("a")), 1)
        self.post("/api/cancel", {})
        self.assertEqual(self.project["state"], "paused")

    def test_a_new_tab_takes_over_and_is_told_the_plan(self):
        self.start()
        self.post("/api/unregister", {"id": "b"})
        self.answer("a", self.PLAN)
        self.assertIn("bağlı değil", self.project["reason"])
        self.register("b2", "Claude")
        self.control("continue")
        text = self.answer("b2", "kod")
        self.assertIn("Görev: pencereyi yap", text)
        self.assertIn("Not defteri", text)

    def test_stop_drops_the_waiting_message(self):
        self.start()
        self.control("stop")
        self.assertEqual((self.poll("a"), self.project["state"]), ([], "stopped"))
        self.control("continue", 400)

    def test_bad_starts_are_refused(self):
        for bad in ({"goal": " "}, {"coder": "a"}, {"coder": "yok"}, {"limit": "x"}, {"coder": []}, {"designer": 3}):
            self.post("/api/project/start", {"goal": "x", "planner": "a", "coder": "b", **bad}, 400)
        self.start()
        self.post("/api/project/start", {"goal": "x", "planner": "a", "coder": "b"}, 400)


class TeamTests(ProjectCase):
    """Several idea AIs, designers and coders in one project."""

    def setUp(self):
        super().setUp()
        for aid, site in (("a2", "Gemini"), ("d", "Mistral"), ("b2", "Claude")):
            self.register(aid, site)

    def start_team(self):
        self.start(planner=["a", "a2"], designer=["d"], coder=["b", "b2"])

    def to_code(self):
        self.start_team()
        self.assertIn("fikirlerini", self.answer("a2", "fikir-x"))
        self.assertIn("fikir-x", self.answer("a", self.PLAN))
        self.assertIn("Görev: pencereyi yap", self.answer("d", "renk #123456"))

    def test_every_role_takes_part(self):
        self.to_code()
        self.assertIn("Kod: Claude, Claude 2", self.hub.project["people"] and server.projects._team(self.hub.project))
        text = self.answer("b", "kod-b")
        self.assertIn("#123456", text)
        self.assertEqual(self.poll("a") + self.poll("a2"), [], "the review waits for every coder")
        self.assertIn('"GÖREV Claude 2"', self.answer("b2", "kod-b2"))
        notes = self.answer("a2", "görüş-x")
        self.assertTrue("kod-b2" in notes and "kod-b\n" in notes)
        review = self.answer("a", "KARAR: DÜZELT\nhata var")
        self.assertTrue("görüş-x" in review and "kod-b2" in review)
        # A correction goes straight to the coders, who also see each other's code.
        self.assertEqual(self.poll("d"), [])
        text = self.answer("b", "kod-b v2")
        self.assertTrue("hata var" in text and "kod-b2" in text)
        self.answer("b2", "DEĞİŞİKLİK YOK")
        self.assertEqual(self.poll("a2"), [])
        review = self.answer("a", "KARAR: SONRAKİ\nkayıt")
        self.assertEqual(review.count("kod-b v2"), 1)
        self.assertNotIn("görüş-x", review)
        self.assertIn("kayıt", self.answer("d", "tasarım-2"))
        self.assertEqual(self.project["section"], 2)

    def test_a_silent_member_can_be_skipped_or_asked_again(self):
        self.to_code()
        self.answer("b", "kod-b")
        turn = self.poll("b2")[0]["turn_id"]
        self.post("/api/delivery", {"id": "b2", "turn_id": turn, "state": "failed", "reason": "sınır"})
        self.assertEqual((self.project["state"], self.project["skippable"]), ("paused", True))
        self.control("continue")
        self.assertEqual(self.poll("b"), [], "an AI that has answered is not asked again")
        turn = self.poll("b2")[0]["turn_id"]
        self.post("/api/delivery", {"id": "b2", "turn_id": turn, "state": "failed", "reason": "sınır"})
        self.control("skip")
        self.assertIn("kod-b", self.answer("a2", "görüş"))

    def test_the_only_answer_of_a_step_cannot_be_skipped(self):
        self.start()
        self.control("pause")
        self.control("skip", 400)

    def test_a_project_of_version_2_2_is_kept(self):
        old = {"planner": {"id": "a", "site": "ChatGPT", "label": "ChatGPT"},
               "coder": {"id": "b", "site": "Claude", "label": "Claude"}, "step": "review", "turn_id": None,
               "steps": [{"step": "plan", "text": "P"}, {"step": "code", "text": "K", "label": "Claude"}]}
        new = server.projects.upgrade(old)
        self.assertEqual((new["roles"]["coder"], new["waiting"], new["batch"]["task"]), ([1], {"0": None}, "P"))
        self.assertIsNone(server.projects.upgrade({"planner": 1}))


class InputTests(BridgeCase):
    def test_settings_are_limited_and_checked(self):
        body = self.post("/api/settings", {"share_rounds": 99})
        self.assertEqual(body["settings"]["share_rounds"], 5)
        for bad in ({"share_rounds": "x"}, {"share_answers": 1}, {"enabled": "no"}, {"mode": "?"},
                    {"selected": 3}):
            self.post("/api/settings", bad, 400)

    def test_malformed_requests(self):
        for raw in ("{", "[1]", "\xff"):
            self.assertEqual(self.request("/api/settings", raw=raw)[0], 400)
        self.assertEqual(self.request("/api/settings", method="POST",
                                      headers={"Content-Length": "99999999"})[0], 413)
        self.post("/api/broadcast", {"text": "  "}, 400)
        self.assertEqual(self.request("/api/none")[0], 404)
        self.post("/api/none", {}, 404)


class AccessTests(BridgeCase):
    def test_web_pages_are_rejected(self):
        for headers in ({"Origin": "https://evil.example"}, {"Origin": "null"}, {"Host": "evil.example"},
                        {"Sec-Fetch-Site": "cross-site"}, {"X-AI-HIVE-Token": "x" * 43}):
            self.assertEqual(self.request("/api/status", headers=headers)[0], 403, headers)
            self.assertEqual(self.request("/api/broadcast", {"text": "x"}, headers=headers)[0], 403, headers)

    def test_dashboard_can_post(self):
        origin = {"Origin": f"http://127.0.0.1:{self.port}"}
        self.assertEqual(self.request("/api/settings", {"share_rounds": 3}, headers=origin)[0], 200)

    def test_extension_needs_the_token_and_gets_few_rights(self):
        data = {"id": "a", "site": "Claude"}
        self.assertEqual(self.request("/api/register", data, headers=EXTENSION)[0], 403)
        trusted = {**EXTENSION, "X-AI-HIVE-Token": self.hub.token}
        self.assertEqual(self.request("/api/register", data, headers=trusted)[0], 200)
        self.assertEqual(self.request("/api/status", headers=trusted)[0], 404)
        self.assertEqual(self.request("/api/broadcast", {"text": "x"}, headers=trusted)[0], 404)

    def test_preflight(self):
        status, headers, _ = self.request("/api/register", method="OPTIONS", headers=EXTENSION)
        self.assertEqual((status, headers["Access-Control-Allow-Origin"]), (204, EXTENSION["Origin"]))
        self.assertIsNone(self.request("/api/register", method="OPTIONS",
                                       headers={"Origin": "https://evil.example"})[1]["Access-Control-Allow-Origin"])

    def test_pairing_needs_the_persons_consent(self):
        def pair():
            return self.request("/api/pair", {}, headers=EXTENSION)[2]
        self.assertEqual(pair(), {"status": "pending"})
        self.assertEqual(self.status()["pairing"], [EXTENSION["Origin"]])
        decision = {"origin": EXTENSION["Origin"], "allow": True}
        self.assertEqual(self.request("/api/pair/decide", decision, headers=EXTENSION)[0], 403)
        self.post("/api/pair/decide", {**decision, "allow": False})
        self.assertEqual(pair(), {"status": "denied"})
        self.hub.denied.clear()
        pair()
        self.post("/api/pair/decide", decision)
        self.assertEqual(pair()["token"], self.hub.token)


class StorageTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def filled(self):
        hub = server.Hub(self.folder)
        hub.register({"id": "a", "site": "Claude"})
        hub.update_settings({"share_rounds": 4})
        hub.broadcast({"text": "gizli soru"})
        hub.flush()
        return hub

    def test_data_survives_a_restart(self):
        old, new = self.filled(), server.Hub(self.folder)
        self.assertEqual((new.token, new.settings["share_rounds"]), (old.token, 4))
        self.assertEqual(new.history[0]["text"], "gizli soru")
        self.assertEqual(next(iter(new.turns.values()))["recipients"]["a"]["state"], "failed")
        for path in self.folder.iterdir():
            self.assertEqual(path.stat().st_mode & 0o777, 0o600, path)

    def test_a_project_survives_a_restart_paused(self):
        hub = server.Hub(self.folder)
        for aid, site in (("a", "Claude"), ("b", "Gemini")):
            hub.register({"id": aid, "site": site})
        hub.start_project({"goal": "x", "planner": "a", "coder": "b"})
        hub.flush()
        new = server.Hub(self.folder)
        self.assertEqual(new.project["state"], "paused")
        new.register({"id": "a", "site": "Claude"})
        new.control_project({"action": "continue"})
        self.assertEqual(len(new.poll("a")["messages"]), 1)

    def test_history_can_be_turned_off(self):
        hub = self.filled()
        hub.update_settings({"save_history": False})
        hub.flush()
        self.assertNotIn("gizli soru", (self.folder / "history.json").read_text())

    def test_damaged_files_do_not_stop_the_bridge(self):
        self.filled()
        for name in ("settings.json", "history.json", "bridge-secret.json"):
            (self.folder / name).write_text("{broken")
        with self.assertLogs("ai-hive.bridge", "WARNING"):
            hub = server.Hub(self.folder)
        self.assertEqual(hub.settings["share_rounds"], 1)
        self.assertTrue((self.folder / "settings.json.bad").exists())

    def test_logs_hold_no_text_or_token(self):
        with self.assertLogs("ai-hive.bridge", "INFO") as logs:
            hub = self.filled()
            hub.delivery({"id": "a", "turn_id": next(iter(hub.turns)), "state": "failed", "reason": "neden"})
        self.assertNotIn("gizli", "".join(logs.output))
        self.assertNotIn(hub.token, "".join(logs.output))


if __name__ == "__main__":
    unittest.main()
