#!/usr/bin/env python3
"""AI HIVE local bridge. Loopback-only; visible page text only."""
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
from collections import deque
import json, threading, time, uuid, secrets
from pathlib import Path

HOST, PORT = "127.0.0.1", 8765
APP_VERSION = (Path(__file__).resolve().parent.parent / "VERSION").read_text(encoding="utf-8").strip()
WEB_ROOT = Path(__file__).resolve().parent.parent / "web"
lock = threading.RLock()
agents, queues = {}, {}
history = deque(maxlen=500)
EXTENSION_ID = "aihive-connector@local.ai"
SESSION_TOKEN = secrets.token_urlsafe(32)
TOKEN_FILE = Path(__file__).resolve().parent.parent / "firefox" / "bridge-token.json"
try:
    TOKEN_FILE.write_text(json.dumps({"token": SESSION_TOKEN}), encoding="utf-8")
    TOKEN_FILE.chmod(0o600)
except OSError:
    pass
settings = {
    "enabled": True, "auto_send": True, "max_turns": 6,
    "cooldown_seconds": 4, "mode": "broadcast", "selected": [],
    "agent_profiles": {}
}
turn_counts, seen_events = {}, set()
rr_index = 0

def clean_text(value, limit=12000):
    return str(value or "").strip()[:limit]

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args): pass
    def origin_allowed(self):
        origin = self.headers.get('Origin', '')
        return not origin or origin.startswith('moz-extension://')
    def authorized(self, path):
        origin = self.headers.get('Origin', '')
        if not self.origin_allowed(): return False
        if origin.startswith('moz-extension://'):
            return secrets.compare_digest(self.headers.get('X-AI-HIVE-Token', ''), SESSION_TOKEN)
        return True
    def send(self, code, obj):
        raw = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        origin = self.headers.get("Origin", "")
        if origin.startswith('moz-extension://'):
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-AI-HIVE-Token, X-AI-HIVE-Extension-ID")
        self.send_header("Access-Control-Allow-Methods", "GET,POST,OPTIONS")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)
    def do_OPTIONS(self):
        origin = self.headers.get("Origin", "")
        self.send_response(204)
        # The preflight omits custom header values; authenticate the actual request.
        if origin.startswith('moz-extension://'):
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-AI-HIVE-Token, X-AI-HIVE-Extension-ID")
        self.send_header("Access-Control-Allow-Methods", "GET,POST,OPTIONS")
        self.send_header("Access-Control-Max-Age", "600")
        self.end_headers()
    def body(self):
        n = int(self.headers.get("Content-Length", "0"))
        if n < 0 or n > 200000: raise ValueError()
        try: return json.loads(self.rfile.read(n) or b"{}")
        except Exception: return {}
    def do_GET(self):
        p = urlparse(self.path)
        if not self.authorized(p.path): return self.send(403, {"error":"origin or token rejected"})
        if p.path in ("/", "/index.html"):
            try:
                raw = (WEB_ROOT / "index.html").read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
            except OSError:
                self.send(500, {"error": "web interface missing"})
            return
        if p.path == "/api/status":
            with lock:
                now = time.time()
                out = []
                for aid, a in agents.items():
                    age = now - a["last_seen"]
                    state = "connected" if age < 8 else "waiting" if age < 25 else "disconnected"
                    profile = settings["agent_profiles"].get(aid, {})
                    out.append({"id": aid, "site": a["site"], "online": age < 12,
                                "status": state, "last_seen": a["last_seen"],
                                "label": profile.get("label", a["site"]),
                                "role": profile.get("role", "Genel")})
                return self.send(200, {"version": APP_VERSION, "agents": out, "history": list(history),
                    "settings": settings, "active_turns": dict(turn_counts)})
        if p.path == "/api/poll":
            aid = parse_qs(p.query).get("id", [""])[0]
            with lock:
                if aid not in agents: return self.send(200, {"messages": [], "settings": settings})
                agents[aid]["last_seen"] = time.time()
                q = queues.setdefault(aid, deque())
                out = []
                # Preserve queued work while automation is paused. The user can
                # resume forwarding without losing messages that were waiting.
                if settings["enabled"] and settings["auto_send"]:
                    while q and len(out) < 8: out.append(q.popleft())
                return self.send(200, {"messages": out, "settings": settings})
        self.send(404, {"error": "not found"})
    def do_POST(self):
        global rr_index
        try: d = self.body()
        except ValueError: return self.send(413, {"error": "request too large"})
        p = urlparse(self.path).path
        if not self.authorized(p): return self.send(403, {"error":"origin or token rejected"})
        if p == "/api/handshake":
            if not self.headers.get('Origin', '').startswith('moz-extension://'):
                return self.send(403, {"error":"extension origin required"})
            return self.send(200, {"token": SESSION_TOKEN})
        if p == "/api/register":
            aid, site = clean_text(d.get("id"), 100) or str(uuid.uuid4()), clean_text(d.get("site"), 80) or "AI"
            with lock:
                agents.setdefault(aid, {"site": site, "last_seen": time.time(), "last_forward": 0})
                agents[aid]["site"], agents[aid]["last_seen"] = site, time.time()
                queues.setdefault(aid, deque())
            return self.send(200, {"id": aid})
        if p == "/api/response":
            aid, site = clean_text(d.get("id"),100), clean_text(d.get("site"),80) or "AI"
            role = clean_text(d.get("role"),20)
            if role not in ("user", "assistant", "activity"): role = "assistant"
            txt = clean_text(d.get("text"))
            if not txt: return self.send(400, {"error":"empty"})
            event_id = clean_text(d.get("event_id"),160) or str(uuid.uuid4())
            turn_id = clean_text(d.get("turn_id"),100) or "default"
            with lock:
                if event_id in seen_events: return self.send(200, {"ok":True,"duplicate":True})
                seen_events.add(event_id)
                if len(seen_events) > 5000: seen_events.clear(); seen_events.add(event_id)
                if aid in agents: agents[aid]["last_seen"] = time.time()
                if role == "user": turn_counts[turn_id] = 0
                item = {"event_id":event_id,"turn_id":turn_id,"agent_id":aid,
                        "site":site,"role":role,"text":txt,"time":time.time()}
                history.append(item)
                now = time.time()
                can_forward = settings["enabled"] and settings["auto_send"] and aid in agents
                if can_forward and now - agents[aid]["last_forward"] >= float(settings["cooldown_seconds"]):
                    if role == "assistant":
                        if turn_counts.get(turn_id,0) >= int(settings["max_turns"]): can_forward = False
                        else: turn_counts[turn_id] = turn_counts.get(turn_id,0) + 1
                    if can_forward:
                        agents[aid]["last_forward"] = now
                        recipients = [x for x in agents if x != aid]
                        mode = settings["mode"]
                        if mode == "selected":
                            recipients = [x for x in recipients if x in settings["selected"]]
                        elif mode == "round_robin":
                            recipients = [recipients[rr_index % len(recipients)]] if recipients else []
                            rr_index += 1
                        elif mode == "manual": recipients = []
                        packet = {"event_id":event_id,"turn_id":turn_id,"from":site,
                            "role":role,"text":f"[AI HIVE | {site} | {role.upper()}]\nOrtak konuşma bağlamı. Önceki mesajları dikkate al; kendi yanıtını üret.\n\n{txt}"}
                        for other in recipients:
                            q = queues.setdefault(other, deque())
                            if len(q) >= 40: q.popleft()
                            q.append(packet)
                return self.send(200, {"ok":True,"forwarded":can_forward})
        if p == "/api/broadcast":
            txt = clean_text(d.get("text"),6000)
            if not txt: return self.send(400, {"error":"empty"})
            with lock:
                recipients = list(agents)
                mentions = {name.lower() for name in __import__('re').findall(r'@(chatgpt|claude|gemini|perplexity)', txt, __import__('re').I)}
                if mentions:
                    recipients = [aid for aid in recipients if agents[aid]['site'].lower() in mentions]
                    txt = __import__('re').sub(r'@(chatgpt|claude|gemini|perplexity)', '', txt, flags=__import__('re').I).strip()
                mode = settings["mode"]
                if mode == "selected": recipients = [x for x in recipients if x in settings["selected"]]
                elif mode == "round_robin" and recipients:
                    recipients = [recipients[rr_index % len(recipients)]]; rr_index += 1
                elif mode == "manual": recipients = []
                turn_id = str(uuid.uuid4())
                for aid in recipients:
                    q = queues.setdefault(aid,deque())
                    if len(q)>=40:q.popleft()
                    q.append({"event_id":str(uuid.uuid4()),"turn_id":turn_id,"from":"HIVE CORE",
                              "role":"user","text":"[AI HIVE ortak görev]\n"+txt})
                history.append({"event_id":str(uuid.uuid4()),"turn_id":turn_id,"agent_id":"core",
                                "site":"HIVE CORE","role":"user","text":txt,"time":time.time()})
            return self.send(200,{"ok":True,"recipients":len(recipients)})
        if p == "/api/settings":
            with lock:
                if "enabled" in d: settings["enabled"] = bool(d["enabled"])
                if "auto_send" in d: settings["auto_send"] = bool(d["auto_send"])
                if "max_turns" in d: settings["max_turns"] = max(1,min(20,int(d["max_turns"])))
                if "cooldown_seconds" in d: settings["cooldown_seconds"] = max(2,min(10,float(d["cooldown_seconds"])))
                if d.get("mode") in ("broadcast","selected","round_robin","manual"): settings["mode"] = d["mode"]
                if "selected" in d and isinstance(d["selected"],list): settings["selected"] = [str(x) for x in d["selected"]]
            return self.send(200,{"settings":settings})
        if p == "/api/agent/profile":
            aid = clean_text(d.get("id"),100)
            if not aid: return self.send(400,{"error":"missing id"})
            with lock:
                settings["agent_profiles"][aid] = {"label":clean_text(d.get("label"),60) or "AI",
                                                    "role":clean_text(d.get("role"),60) or "Genel"}
            return self.send(200,{"ok":True})
        self.send(404, {"error":"not found"})

if __name__ == "__main__":
    print(f"AI HIVE bridge: http://{HOST}:{PORT}")
    ThreadingHTTPServer((HOST,PORT),Handler).serve_forever()
