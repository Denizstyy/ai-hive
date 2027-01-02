"use strict";
// Talks to the local bridge for the content scripts and wakes them once a
// second. Timers in hidden tabs are throttled; messages from here are not, so
// several AI tabs in one window can work at the same time.

const BRIDGE = "http://127.0.0.1:8765";
const ALLOWED = new Set(["/api/register", "/api/response", "/api/poll", "/api/delivery"]);
const HELLO_MS = 5000;
const ports = new Map();
let token = null;
let tokenPromise = null;
let nextTokenAttempt = 0;

function showState(text, title) {
  browser.browserAction.setBadgeText({ text });
  browser.browserAction.setBadgeBackgroundColor({ color: text === "ON" ? "#1f8f63" : "#b3413f" });
  browser.browserAction.setTitle({ title: "AI HIVE: " + title });
}

const validToken = value => typeof value === "string" && value.length >= 32;

// The bridge writes this file next to the connector. A Mozilla-signed package
// has no such file and asks for permission in the desktop app instead.
async function tokenFromFile() {
  try {
    const url = browser.runtime.getURL("bridge-token.json");
    const data = await (await fetch(url, { cache: "no-store" })).json();
    return validToken(data.token) ? data.token : null;
  } catch { return null; }
}

async function accepted(candidate) {
  const response = await fetch(BRIDGE + "/api/poll?id=", {
    headers: { "X-AI-HIVE-Token": candidate }, cache: "no-store"
  });
  return response.ok;
}

async function findToken() {
  const stored = (await browser.storage.local.get("token")).token;
  for (const candidate of [await tokenFromFile(), stored]) {
    if (validToken(candidate) && await accepted(candidate)) return candidate;
  }
  const response = await fetch(BRIDGE + "/api/pair", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: "{}", cache: "no-store"
  });
  const answer = response.ok ? await response.json() : {};
  if (!validToken(answer.token)) {
    showState("!", "masaüstü uygulamasında bağlantı izni bekleniyor");
    throw new Error("waiting for permission in the desktop app");
  }
  await browser.storage.local.set({ token: answer.token });
  return answer.token;
}

function getToken() {
  if (token) return Promise.resolve(token);
  if (tokenPromise) return tokenPromise;
  if (Date.now() < nextTokenAttempt) return Promise.reject(new Error("not connected yet"));
  nextTokenAttempt = Date.now() + 2500;
  tokenPromise = findToken()
    .then(value => (token = value))
    .finally(() => { tokenPromise = null; });
  return tokenPromise;
}

async function call(path, data, query) {
  const get = path === "/api/poll";
  const headers = { "X-AI-HIVE-Token": await getToken() };
  if (!get) headers["Content-Type"] = "application/json";
  const response = await fetch(BRIDGE + path + (query ? "?" + new URLSearchParams(query) : ""), {
    method: get ? "GET" : "POST", headers,
    body: get ? undefined : JSON.stringify(data || {}), cache: "no-store"
  });
  if (response.status === 403) {
    token = null;
    throw new Error("the bridge rejected the token");
  }
  if (!response.ok) throw new Error("bridge HTTP " + response.status);
  showState("ON", "bağlı");
  return response.json();
}

browser.runtime.onMessage.addListener((message, sender) => {
  if (sender.id !== browser.runtime.id || message?.type !== "AI_HIVE_REQUEST" ||
      !ALLOWED.has(message.path)) return undefined;
  // Failures are returned, not thrown: content scripts retry on their own.
  return call(message.path, message.data, message.query)
    .then(result => ({ ok: true, result }))
    .catch(error => {
      if (error instanceof TypeError) showState("!", "AI HIVE uygulaması açık değil");
      return { ok: false, error: String(error.message || error) };
    });
});

browser.runtime.onConnect.addListener(port => {
  if (port.name !== "ai-hive") return;
  port.onMessage.addListener(message => {
    if (message?.type !== "hello") return;
    // A duplicated tab copies its session storage, and with it the id.
    const taken = [...ports].some(([other, id]) => other !== port && id === message.id);
    const id = taken ? crypto.randomUUID() : message.id;
    ports.set(port, id);
    port.postMessage({ type: "welcome", id });
  });
  port.onDisconnect.addListener(() => {
    const id = ports.get(port);
    ports.delete(port);
    if (id && ![...ports.values()].includes(id)) call("/api/unregister", { id }).catch(() => {});
  });
});

setInterval(() => {
  for (const port of ports.keys()) port.postMessage({ type: "tick" });
}, 1000);

// Lets the app show that the connector is installed before any AI tab is open.
const hello = () => call("/api/hello", { version: browser.runtime.getManifest().version }).catch(() => {});
setInterval(hello, HELLO_MS);

showState("", "AI HIVE uygulaması aranıyor");
hello();
