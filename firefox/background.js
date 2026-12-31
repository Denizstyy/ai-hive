const BRIDGE = "http://127.0.0.1:8765";
const ALLOWED = new Set(["/api/register", "/api/response", "/api/poll"]);
browser.runtime.onMessage.addListener((message) => {
  if (!message || message.type !== "AI_HIVE_REQUEST" ||
      typeof message.path !== "string" || !ALLOWED.has(message.path)) return;
  const method = message.path === "/api/poll" ? "GET" : "POST";
  const url = BRIDGE + message.path + (method === "GET" && message.query ? "?" + new URLSearchParams(message.query) : "");
  return fetch(url, {
    method,
    headers: method === "POST" ? {"Content-Type": "application/json"} : undefined,
    body: method === "POST" ? JSON.stringify(message.data || {}) : undefined
  }).then(async response => {
    const body = await response.text();
    if (!response.ok) throw new Error("Bridge HTTP " + response.status + ": " + body);
    try { return JSON.parse(body); } catch { return {raw: body}; }
  });
});
