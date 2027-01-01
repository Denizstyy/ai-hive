const BRIDGE = "http://127.0.0.1:8765";
const ALLOWED = new Set(["/api/register", "/api/response", "/api/poll", "/api/agent/profile"]);
let sessionToken = null;
let tokenPromise = null;
let retryDelay = 500;

async function handshake() {
  if (sessionToken) return sessionToken;
  if (!tokenPromise) {
    tokenPromise = fetch(BRIDGE + "/api/handshake", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-AI-HIVE-Extension-ID": browser.runtime.id },
      body: "{}",
      cache: "no-store"
    }).then(async response => {
      if (!response.ok) throw new Error("AI HIVE handshake HTTP " + response.status);
      const data = await response.json();
      if (typeof data.token !== "string" || data.token.length < 32) {
        throw new Error("Invalid AI HIVE session token");
      }
      sessionToken = data.token;
      retryDelay = 500;
      return sessionToken;
    }).finally(() => { tokenPromise = null; });
  }
  return tokenPromise;
}

browser.runtime.onMessage.addListener(async message => {
  if (!message || message.type !== "AI_HIVE_REQUEST" ||
      typeof message.path !== "string" || !ALLOWED.has(message.path)) return;

  const method = message.path === "/api/poll" ? "GET" : "POST";
  const query = method === "GET" && message.query
    ? "?" + new URLSearchParams(message.query) : "";

  for (let attempt = 0; attempt < 4; attempt++) {
    try {
      const token = await handshake();
      const response = await fetch(BRIDGE + message.path + query, {
        method,
        headers: {
          ...(method === "POST" ? { "Content-Type": "application/json" } : {}),
          "X-AI-HIVE-Token": token,
          "X-AI-HIVE-Extension-ID": browser.runtime.id
        },
        body: method === "POST" ? JSON.stringify(message.data || {}) : undefined,
        cache: "no-store"
      });
      const raw = await response.text();
      if (response.status === 403) {
        sessionToken = null;
        throw new Error("AI HIVE session expired or rejected");
      }
      if (!response.ok) throw new Error("Bridge HTTP " + response.status + ": " + raw);
      retryDelay = 500;
      try { return JSON.parse(raw); } catch { return { raw }; }
    } catch (error) {
      if (attempt === 3) throw error;
      await new Promise(resolve => setTimeout(resolve, retryDelay));
      retryDelay = Math.min(retryDelay * 2, 8000);
    }
  }
});
