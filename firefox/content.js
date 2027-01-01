(() => {
  "use strict";

  const host = location.hostname;
  const site = host.includes("claude") ? "Claude"
    : host.includes("gemini") ? "Gemini"
    : host.includes("perplexity") ? "Perplexity" : "ChatGPT";
  const makeId = () => crypto.randomUUID();
  const storageKey = "ai-hive-id-" + site;
  const turnKey = "ai-hive-turn-" + site;
  const id = sessionStorage.getItem(storageKey) || makeId();
  let turnId = sessionStorage.getItem(turnKey) || makeId();
  sessionStorage.setItem(storageKey, id);
  sessionStorage.setItem(turnKey, turnId);

  const injectedTexts = new Set();
  const pending = [];
  let busy = false;
  let scanTimer = 0;
  let lastRegister = 0;

  const request = (path, data = {}, query = {}) =>
    browser.runtime.sendMessage({ type: "AI_HIVE_REQUEST", path, data, query });

  async function post(path, data) {
    try { return await request(path, data); }
    catch (error) {
      console.warn("[AI HIVE] Bridge request failed:", path, error);
      return null;
    }
  }

  function nodesFor(role) {
    const selectors = {
      ChatGPT: {
        user: '[data-message-author-role="user"]',
        assistant: '[data-message-author-role="assistant"]'
      },
      Claude: {
        user: '[data-testid="user-message"], [data-testid="chat-message"][data-message-author="human"]',
        assistant: '[data-testid="chat-message-content"]'
      },
      Gemini: {
        user: 'user-query, .query-text, [data-test-id="user-query"]',
        assistant: 'message-content'
      },
      Perplexity: {
        user: '[data-testid="query"], [data-testid="user-query"]',
        assistant: '[data-testid="answer"]'
      }
    };
    return [...document.querySelectorAll(selectors[site][role])];
  }

  function scan() {
    for (const role of ["user", "assistant"]) {
      for (const node of nodesFor(role).slice(-8)) {
        const text = (node.innerText || "").trim();
        if (text.length < 2 || text.startsWith("[AI HIVE")) continue;
        if (injectedTexts.has(text)) {
          injectedTexts.delete(text);
          node.dataset.hiveSent = role + "|" + text;
          continue;
        }
        const marker = role + "|" + text;
        if (node.dataset.hiveSent === marker) continue;
        if (node.dataset.hiveCandidate !== marker) {
          node.dataset.hiveCandidate = marker;
          continue;
        }
        node.dataset.hiveSent = marker;
        if (role === "user") {
          turnId = makeId();
          sessionStorage.setItem(turnKey, turnId);
        }
        post("/api/response", {
          id, site, role, text,
          event_id: site + "-" + makeId(),
          turn_id: turnId
        });
      }
    }
  }

  function composer() {
    const selectors = {
      ChatGPT: ['#prompt-textarea', '[contenteditable="true"][data-testid="prompt-textarea"]'],
      Claude: ['[contenteditable="true"].ProseMirror', '[contenteditable="true"][data-placeholder]'],
      Gemini: ['rich-textarea [contenteditable="true"]', '[contenteditable="true"][aria-label]'],
      Perplexity: ['textarea', '[contenteditable="true"]']
    };
    for (const selector of selectors[site]) {
      const element = document.querySelector(selector);
      if (element && element.isConnected && !element.hasAttribute("disabled")) return element;
    }
    return null;
  }

  function readComposer(element) {
    return element.tagName === "TEXTAREA" || element.tagName === "INPUT"
      ? element.value : element.innerText;
  }

  function sendButton() {
    const selectors = {
      ChatGPT: ['button[data-testid="send-button"]'],
      Claude: ['button[aria-label*="Send"]', 'button[aria-label*="Gönder"]'],
      Gemini: ['button[aria-label*="Send"]', 'button[aria-label*="Gönder"]'],
      Perplexity: ['button[aria-label*="Submit"]', 'button[aria-label*="Send"]']
    };
    for (const selector of selectors[site]) {
      const button = document.querySelector(selector);
      if (button && !button.disabled && button.getAttribute("aria-disabled") !== "true") return button;
    }
    return null;
  }

  function fill(element, value) {
    element.focus();
    if (element.tagName === "TEXTAREA" || element.tagName === "INPUT") {
      const proto = element.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
      const setter = Object.getOwnPropertyDescriptor(proto, "value")?.set;
      if (setter) setter.call(element, value);
      else element.value = value;
      element.dispatchEvent(new Event("input", { bubbles: true }));
    } else {
      element.replaceChildren();
      const paragraph = document.createElement("p");
      paragraph.textContent = value;
      element.appendChild(paragraph);
      element.dispatchEvent(new InputEvent("input", {
        bubbles: true, inputType: "insertText", data: value
      }));
    }
    injectedTexts.add(value);
  }

  async function processPending() {
    const item = pending[0];
    if (!item) return;
    const element = composer();
    if (!element) return;

    const current = (readComposer(element) || "").trim();
    if (item.state === "queued") {
      if (current) return;
      turnId = item.turnId || turnId;
      sessionStorage.setItem(turnKey, turnId);
      fill(element, item.text);
      item.state = "filled";
      item.startedAt = Date.now();
      return;
    }

    if (item.state === "filled") {
      if (current !== item.text.trim()) {
        console.warn("[AI HIVE] Draft changed by user; leaving it untouched and cancelling this queued send.");
        pending.shift();
        return;
      }
      const button = sendButton();
      if (!button) {
        if (Date.now() - item.startedAt > 20000) {
          console.warn("[AI HIVE] Send button was unavailable. Text was left in the composer.");
          pending.shift();
        }
        return;
      }
      button.click();
      item.state = "submitted";
      item.startedAt = Date.now();
      return;
    }

    if (item.state === "submitted") {
      if (!current) {
        pending.shift();
      } else if (Date.now() - item.startedAt > 20000) {
        console.warn("[AI HIVE] Could not confirm that the provider accepted the message; not sending it again.");
        pending.shift();
      }
    }
  }

  async function poll() {
    if (busy || pending.length || document.visibilityState !== "visible") return;
    const element = composer();
    if (!element || (readComposer(element) || "").trim()) return;
    busy = true;
    try {
      const result = await request("/api/poll", {}, { id });
      if (!result.settings?.enabled || !result.settings?.auto_send) return;
      for (const message of (result.messages || [])) {
        if (typeof message.text !== "string" || !message.text.trim()) continue;
        pending.push({ text: message.text, turnId: message.turn_id || turnId, state: "queued" });
      }
    } catch (error) {
      console.warn("[AI HIVE] Poll failed:", error);
    } finally {
      busy = false;
    }
  }

  async function heartbeat() {
    const now = Date.now();
    if (now - lastRegister < 10000) return;
    lastRegister = now;
    await post("/api/register", { id, site });
  }

  function scheduleScan() {
    if (scanTimer) return;
    scanTimer = setTimeout(() => {
      scanTimer = 0;
      scan();
    }, 250);
  }

  const observer = new MutationObserver(scheduleScan);
  observer.observe(document.documentElement, { childList: true, subtree: true });

  heartbeat();
  scan();
  setInterval(heartbeat, 4000);
  setInterval(() => {
    if (document.visibilityState === "visible") {
      scan();
      processPending();
      poll();
    }
  }, 900);

  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") {
      heartbeat();
      scheduleScan();
    }
  });

  console.info("[AI HIVE] Connector active:", site);
})();