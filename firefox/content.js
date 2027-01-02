(() => {
  "use strict";

  const HOSTS = {
    "chatgpt.com": "ChatGPT", "chat.openai.com": "ChatGPT", "claude.ai": "Claude", "gemini.google.com": "Gemini",
    "perplexity.ai": "Perplexity", "chat.deepseek.com": "DeepSeek", "grok.com": "Grok",
    "copilot.microsoft.com": "Copilot", "chat.mistral.ai": "Mistral", "chat.qwen.ai": "Qwen", "kimi.com": "Kimi",
    "chat.z.ai": "Z.ai", "meta.ai": "Meta AI"
  };
  const site = HOSTS[location.hostname.replace(/^www\./, "")];
  if (!site) return;

  // Everything that depends on a provider's page structure is in this table.
  // Sites that are not in it are read by shape: the lowest large text box, the
  // labelled button beside it (else Enter), and the text after the question.
  const UNKNOWN = { composer: [], send: [], stop: [], user: "ai-hive-none", assistant: "ai-hive-none" };
  const PAGE = {
    ChatGPT: {
      composer: ['#prompt-textarea[contenteditable="true"]', "textarea#prompt-textarea",
                 '[data-composer-markdown][contenteditable="true"]'],
      send: ['button[data-testid="send-button"]', 'button#composer-submit-button:not([data-testid="stop-button"])'],
      stop: ['button[data-testid="stop-button"]'],
      user: '[data-message-author-role="user"]',
      assistant: '[data-message-author-role="assistant"], [data-chatgpt-assistant-response]'
    },
    Claude: {
      composer: ['.ProseMirror[contenteditable="true"]', '[contenteditable="true"][data-placeholder]'],
      send: ['button[aria-label="Send message" i]', 'button[aria-label*="Mesaj gönder" i]',
             'button[aria-label*="Mesajı gönder" i]', 'fieldset button[type="submit"]'],
      stop: ['button[aria-label*="Stop response" i]', 'button[aria-label*="Yanıtı durdur" i]',
             '[data-is-streaming="true"]'],
      user: '[data-testid="user-message"]',
      assistant: '.font-claude-response, .font-claude-message, [data-testid="chat-message-content"]'
    },
    Gemini: {
      composer: ['rich-textarea .ql-editor[contenteditable="true"]', 'rich-textarea [contenteditable="true"]',
                 '[data-lexical-editor][role="textbox"][contenteditable="true"]'],
      send: ['button.send-button:not(.stop)', 'button[aria-label*="Send message" i]',
             'button[aria-label*="Mesaj gönder" i]'],
      stop: ["button.send-button.stop", 'button[aria-label*="Stop response" i]',
             'button[aria-label*="Yanıtı durdur" i]'],
      user: 'user-query, [data-testid="user-prompt-content"]',
      assistant: "message-content, .model-response-text, [data-model-response-turn-id]"
    },
    Perplexity: {
      composer: ["#ask-input", 'textarea[placeholder]', '[contenteditable="true"][role="textbox"]'],
      send: ['button[data-testid="submit-button"]', 'button[aria-label="Submit" i]', 'button[aria-label="Gönder" i]'],
      stop: ['button[data-testid="stop-generating-response-button"]', 'button[aria-label*="Stop" i]',
             'button[aria-label*="Durdur" i]'],
      user: '[data-testid="user-query"], [data-testid="query"], h1[class*="query"], div[class*="group/query"]',
      assistant: '[id^="markdown-content-"], [data-testid="answer"]'
    }
  }[site] || UNKNOWN;

  const STABLE_MS = 3000;
  const GUESS_STABLE_MS = PAGE === UNKNOWN ? 10000 : 6000;     // without a stop button a pause may not be the end
  const SEND_MS = 25000;
  const RECOGNISE_MS = 20000;       // then a known page is read like an unknown one
  const NO_ANSWER_MS = 180000;
  const ANSWER_MS = 870000;
  const ID_KEY = "ai-hive-id-" + site;

  let id = sessionStorage.getItem(ID_KEY) || crypto.randomUUID();
  let fresh = true;       // this page was just loaded
  let job = null;         // a message from AI HIVE on its way into the page
  let active = null;      // a question whose answer is being followed
  let guessPath = "";
  let busy = false;
  let lastReport = 0;
  let lastReported = "";

  const visible = element => element.isConnected && element.getClientRects().length > 0;
  const first = (selectors, test = () => true) => {
    for (const selector of selectors) {
      for (const element of document.querySelectorAll(selector)) {
        if (visible(element) && test(element)) return element;
      }
    }
    return null;
  };
  const usable = button => !button.disabled && button.getAttribute("aria-disabled") !== "true";

  // Sites rename their elements often. When no known selector matches, take the
  // lowest large text box on the page, which is where a chat box sits.
  function editables() {
    return [...document.querySelectorAll('textarea, [contenteditable]:not([contenteditable="false"])')]
      .filter(element => element.tagName === "TEXTAREA" || element.isContentEditable)
      .filter(element => !element.parentElement?.closest('[contenteditable]:not([contenteditable="false"])'));
  }
  function guessComposer() {
    return editables()
      .filter(element => visible(element) && !element.disabled && !element.readOnly && element.offsetWidth >= 200)
      .sort((a, b) => b.getBoundingClientRect().bottom - a.getBoundingClientRect().bottom)[0] || null;
  }
  const composer = () => first(PAGE.composer, element => !element.disabled) || guessComposer();

  const SEND_LABEL = /^(send|submit|gönder|mesaj[ıi]? gönder|ask|sor)\b/i;
  const STOP_LABEL = /^(stop|durdur|yanıtı durdur|yanıtlamayı durdur|oluşturmayı durdur)\b/i;
  function buttonNearComposer(pattern) {
    let area = composer();
    for (let level = 0; area && level < 6; level++) {
      area = area.parentElement;
      for (const button of area?.querySelectorAll("button, [role=button]") || []) {
        const label = button.getAttribute("aria-label") || button.title || button.innerText || "";
        if (visible(button) && usable(button) && pattern.test(label.trim())) return button;
      }
    }
    return null;
  }
  const sendButton = () => first(PAGE.send, usable) || buttonNearComposer(SEND_LABEL);

  const LOGIN_LABEL = /^(log in|login|sign in|oturum aç|oturum açın|giriş yap|giriş)$/i;
  const signedOut = () => [...document.querySelectorAll("a, button")]
    .some(element => LOGIN_LABEL.test((element.innerText || "").trim()) && visible(element));

  // Names and counts of page elements only, never their text: enough to repair
  // the table above from bridge.log after a site has changed.
  const plain = value => value.replace(/[0-9a-f-]{8,}/gi, "*").slice(0, 40);      // no conversation ids
  const name = element => [element.tagName.toLowerCase(), element.id && "#" + plain(element.id),
    ...Object.keys(element.dataset).slice(0, 4).map(key => `[data-${key}]`),
    element.dataset.turnStatus && `[durum=${plain(element.dataset.turnStatus)}]`,
    element.dataset.testid && `[testid=${plain(element.dataset.testid)}]`,
    element.getAttribute("role") && `[role=${element.getAttribute("role")}]`,
    ...[...element.classList].slice(0, 2).map(value => "." + plain(value)),
    visible(element) ? "" : "(gizli)"].filter(Boolean).join("");
  function describePage() {
    return [`kutu: ${editables().slice(0, 5).map(name).join(" ") || "yok"}`,
      `bilinen kutu: ${first(PAGE.composer) ? "var" : "yok"}`, `gönder: ${sendButton() ? "var" : "yok"}`,
      `soru: ${users().length}`, `yanıt: ${answers().length}`, `giriş düğmesi: ${signedOut() ? "var" : "yok"}`,
      `tahmin: ${guessPath || "yok"}`
    ].join(", ");
  }
  const generating = () => first(PAGE.stop) !== null || buttonNearComposer(STOP_LABEL) !== null;
  const isField = element => "value" in element && element.tagName === "TEXTAREA";
  const draft = element => (isField(element) ? element.value : element.innerText) || "";
  // Editors and message bubbles differ in whitespace and in Markdown marks.
  const letters = text => (text || "").normalize("NFKC").replace(/[^\p{L}\p{N}]+/gu, "");
  const sameText = (a, b) => a.replace(/\s+/g, "") === b.replace(/\s+/g, "");
  const textOf = node => (node?.innerText || "").trim();
  const outermost = nodes => nodes.filter(node => !nodes.some(other => other !== node && other.contains(node)));
  const users = () => outermost([...document.querySelectorAll(PAGE.user)]);
  const answers = () => outermost([...document.querySelectorAll(PAGE.assistant)]);

  async function request(path, data, query) {
    const reply = await browser.runtime.sendMessage({ type: "AI_HIVE_REQUEST", path, data, query });
    if (!reply?.ok) throw new Error(reply?.error || "no reply");
    return reply.result;
  }
  const deliver = (turnId, state, reason = "") =>
    request("/api/delivery", { id, turn_id: turnId, state, reason }).catch(() => {});

  function readiness() {
    if (!navigator.onLine) return [false, "İnternet bağlantısı yok"];
    const element = composer();
    if (!element) {
      return [false, signedOut() ? "Oturum kapalı; Firefox'ta bu siteye giriş yap"
        : "Mesaj kutusu bulunamadı; sayfayı yenile"];
    }
    if (!job && draft(element).trim()) return [true, "Sohbet kutusunda gönderilmemiş bir taslak var"];
    return [true, ""];
  }

  async function report() {
    const [ready, detail] = readiness();
    const activity = active || job || generating() ? "generating" : "idle";
    const summary = [ready, detail, activity].join("|");
    if (!fresh && summary === lastReported && Date.now() - lastReport < 4000) return ready;
    const { open } = await request("/api/register", {
      id, site, ready, detail, activity, fresh, page: describePage(), version: browser.runtime.getManifest().version
    });
    // Stopped in the app: do not keep the next message waiting for this answer.
    if (active?.source === "hive" && open && !open.includes(active.turnId)) active = null;
    fresh = false;
    lastReported = summary;
    lastReport = Date.now();
    return ready;
  }

  // -- sending ---------------------------------------------------------------
  function selectAll(element) {
    element.focus();
    const range = document.createRange();
    range.selectNodeContents(element);
    const selection = getSelection();
    selection.removeAllRanges();
    selection.addRange(range);
  }

  const FILLERS = [
    (element, text) => {          // rich editors turn a paste into paragraphs
      // The AI sites turn a long paste into a file attachment.
      if (isField(element) || text.length > 3000) return;
      selectAll(element);
      // Firefox fills synthetic clipboard events from these two fields only.
      element.dispatchEvent(new ClipboardEvent("paste", {
        dataType: "text/plain", data: text, bubbles: true, cancelable: true
      }));
    },
    (element, text) => {
      if (isField(element)) {
        element.focus();
        element.select();
        document.execCommand("insertText", false, text);
        return;
      }
      selectAll(element);
      document.execCommand("delete");
      text.split("\n").forEach((line, index) => {
        if (index) document.execCommand("insertParagraph");
        if (line) document.execCommand("insertText", false, line);
      });
    },
    (element, text) => {
      element.focus();
      if (isField(element)) {
        Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set.call(element, text);
      } else {
        element.replaceChildren(...text.split("\n").map(line => {
          const paragraph = document.createElement("p");
          paragraph.append(line || document.createElement("br"));
          return paragraph;
        }));
      }
      element.dispatchEvent(new InputEvent("input", { bubbles: true, inputType: "insertText", data: text }));
    }
  ];

  function follow(turnId, source, text) {
    const questions = findQuestions(text);
    const replies = answers();
    return {
      turnId, source, text, eventId: crypto.randomUUID(), startedAt: Date.now(),
      before: new Set([...questions, ...users(), ...replies]),
      signatures: new Set(replies.map(signature).filter(Boolean)),
      oldText: questions.length ? joined(readAfter(questions.at(-1))) : "", stoppable: false,
      answer: "", changedAt: Date.now(), answering: false, posted: source !== "web"
    };
  }

  function failJob(reason) {
    deliver(job.turnId, "failed", reason);
    job = null;
  }

  function stepJob() {
    const element = composer();
    if (Date.now() - job.startedAt > SEND_MS) {
      return failJob(job.phase === "sent" ? "Site mesajı kabul etmedi" : "Gönder düğmesi bulunamadı; metin kutuda bırakıldı");
    }
    if (!element) return undefined;
    const current = draft(element);
    if (job.phase === "fill") {
      if (sameText(current, job.text)) {
        job.phase = "send";
        job.waited = 0;
      } else if (current.trim() && !job.filled) {
        return failJob("Sohbet kutusunda gönderilmemiş bir taslak var");
      } else if (job.filler < FILLERS.length) {
        job.filled = true;
        FILLERS[job.filler++](element, job.text);
        return undefined;
      } else {
        return failJob("Metin sohbet kutusuna yazılamadı");
      }
    }
    if (job.phase === "send") {
      if (!sameText(current, job.text)) return failJob("Taslak değiştirildiği için gönderilmedi");
      const button = sendButton();
      if (!button && ++job.waited < 5) return undefined;
      job.follow = follow(job.turnId, "hive", job.text);
      job.phase = "sent";
      if (button) button.click();
      else element.dispatchEvent(new KeyboardEvent("keydown", {
        key: "Enter", code: "Enter", keyCode: 13, which: 13, bubbles: true, cancelable: true
      }));
      return undefined;
    }
    if (job.phase === "sent" && !sameText(current, job.text)) {
      active = job.follow;
      job = null;
      deliver(active.turnId, "submitted");
    }
    return undefined;
  }

  // -- following the answer --------------------------------------------------
  const QUESTION_LABEL = /^(yousaid|you|sen|siz|şunudediniz|şunudedin|söylediğiniz)/iu;
  const ANSWER_LABEL = /^(chatgpt|gemini|claude|perplexity|deepseek|grok|copilot|mistral|le chat|vibe|qwen[\w.-]*|kimi|z\.ai|glm[\w.-]*|meta ai)( said| says| dedi( ki)?| şunu söyledi| yanıtı)?\s*:?$/i;
  const NOISE = /can make mistakes|hata yapabilir|yanlış bilgi verebilir/i;
  const WAITING = /^(thinking|düşünüyor|düşünülüyor|searching|aranıyor|analyzing|just a sec)[^\n]{0,20}$/i;

  function inColumn(element, box) {
    const area = element.getBoundingClientRect();
    const column = box.getBoundingClientRect();
    return area.right > column.left && area.left < column.right;
  }

  // Without a known selector, the question is the element that holds exactly
  // the sent text, in the same column as the chat box (so not a side menu).
  function findQuestions(text) {
    const box = composer();
    const sent = letters(text);
    if (!box || !sent) return [];
    const start = letters(text.trim().split("\n")[0]).slice(0, 20);
    const shown = element => {
      const own = letters(element.textContent);
      return own.startsWith(start) ? own : own.replace(QUESTION_LABEL, "");
    };
    // The whole text if it is there, else the largest part of it (one paragraph
    // is not the question), else a shortened copy with a "show more" label.
    const enclosing = element => {
      let part = null;
      let shortened = null;
      for (; element && letters(element.textContent).length <= sent.length + 40; element = element.parentElement) {
        const text = shown(element);
        if (text === sent) return element;
        if (sent.length <= 60 || text.length < 60) continue;
        if (sent.startsWith(text)) part = element;
        else if (text.startsWith(sent.slice(0, 60))) shortened ||= element;
      }
      return part || shortened;
    };
    const found = new Set();
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    while (walker.nextNode()) {
      if (!letters(walker.currentNode.data).includes(start)) continue;
      const inner = walker.currentNode.parentElement;
      if (!inner || box.contains(inner) || inner.closest("script, style, nav, aside, a, [role=navigation], " + PAGE.assistant)) continue;
      const element = enclosing(inner);
      if (element && !element.contains(box) && visible(element) && inColumn(element, box)) found.add(element);
    }
    return outermost([...found]);
  }

  function readable(node) {
    const buttons = new Set([...node.querySelectorAll("button, [role=button]")]
      .flatMap(button => (button.innerText || "").split("\n").map(line => line.trim())).filter(Boolean));
    return (node.innerText || "").split("\n").filter(line => {
      const value = line.trim();
      return !buttons.has(value) && !ANSWER_LABEL.test(value) && !NOISE.test(value);
    }).join("\n").replace(/\n{3,}/g, "\n\n").trim();
  }

  function trail(element, next) {
    const names = [];
    for (let depth = 0; element && depth < 5; depth++, element = next(element)) names.push(name(element));
    return names.join(" > ");
  }

  // What the page shows after a question, up to the chat box.
  function readAfter(question) {
    const box = composer();
    const parts = [];
    for (let node = question; node && node !== document.body; node = node.parentElement) {
      for (let next = node.nextElementSibling; next; next = next.nextElementSibling) {
        if (next.contains(box) || next.matches("script, style, nav, aside, button, [role=button]")) {
          if (next.contains(box)) break;
          continue;
        }
        const text = visible(next) && inColumn(next, box) ? readable(next) : "";
        if (text) parts.push([next, text]);
      }
      if (node.parentElement?.contains(box)) break;
    }
    return parts;
  }
  const joined = parts => parts.map(part => part[1]).join("\n\n");

  function guessAnswer() {
    const found = findQuestions(active.text).filter(element => !active.before.has(element))
      .map(question => ({ question, parts: readAfter(question) }));
    // Long chats unload and reload old messages. An old question that came back
    // is followed by the old answer.
    const isOld = item => active.oldText && joined(item.parts).startsWith(active.oldText);
    const match = found.find(item => !isOld(item)) ||
      (Date.now() - active.startedAt > RECOGNISE_MS ? found.at(-1) : null);
    if (!match) {
      guessPath = "soru bulunamadı | kutu " + trail(composer(), element => element.parentElement);
      return null;
    }
    const { question, parts } = match;
    const largest = element => [...element.children].sort((a, b) => b.textContent.length - a.textContent.length)[0];
    guessPath = "soru " + trail(question, element => element.parentElement) +
      (parts[0] ? " | yanıt " + trail(parts[0][0], largest) : " | yanıt yok");
    const text = joined(parts);
    return WAITING.test(text) ? "" : text;
  }

  function currentAnswer() {
    const known = knownAnswer();
    if (known) {
      guessPath = "gerekmedi";
      return known;
    }
    // On a page whose structure is known, the answer has just not started yet.
    const early = first(PAGE.composer) && (generating() || Date.now() - active.startedAt < RECOGNISE_MS);
    return early ? known : guessAnswer() ?? known;
  }

  // Counting messages is not enough: long chats unload the old ones.
  const TURN_IDS = ["data-model-response-turn-id", "data-message-id", "data-content-search-unit-key"];
  function signature(node) {
    const key = TURN_IDS.map(attribute => node.getAttribute(attribute)).find(Boolean);
    return key ? key + "|" + textOf(node) : "";
  }

  function knownAnswer() {
    const sent = letters(active.text).slice(0, 40);
    const replies = answers().filter(node => !active.before.has(node) && !active.signatures.has(signature(node)));
    const shown = users();
    if (!shown.length) return textsOf(replies.slice(-1)) || null;
    const question = shown.filter(node => !active.before.has(node) && letters(textOf(node)).includes(sent)).at(-1);
    if (!question) return null;
    return textsOf(replies.filter(node =>
      question.compareDocumentPosition(node) & Node.DOCUMENT_POSITION_FOLLOWING));
  }
  const textsOf = nodes => nodes.map(textOf).filter(Boolean).join("\n\n");

  async function stepActive() {
    const now = Date.now();
    const answer = currentAnswer();
    if (active.source === "web" && !active.posted) {
      if (answer === null) {
        if (now - active.startedAt > SEND_MS) active = null;    // it was never sent
        return;
      }
      await request("/api/response", {
        id, site, role: "user", text: active.text, turn_id: active.turnId, event_id: active.turnId + "-user"
      });
      active.posted = true;
    }
    if ((answer || "") !== active.answer) {
      active.answer = answer || "";
      active.changedAt = now;
    }
    if (active.answer && !active.answering) {
      active.answering = true;
      deliver(active.turnId, "answering");
    }
    const working = generating();
    active.stoppable ||= working;
    if (active.answer && !working && now - active.changedAt >= (active.stoppable ? STABLE_MS : GUESS_STABLE_MS)) {
      await request("/api/response", {
        id, site, role: "assistant", text: active.answer, turn_id: active.turnId, event_id: active.eventId
      });
      active = null;
    } else if (now - active.startedAt > ANSWER_MS ||
               (!active.answer && !working && now - active.startedAt > NO_ANSWER_MS)) {
      deliver(active.turnId, "failed", "Yanıt sayfada bulunamadı; sekmeyi kontrol et");
      active = null;
    }
  }

  // Messages that the person sends on the provider's own page. Old messages of
  // a conversation that is merely opened are never collected.
  function personSends() {
    if (job || (active && !active.answer)) return;
    if (active) {             // the page is moving on, so this answer is complete
      request("/api/response", {
        id, site, role: "assistant", text: active.answer, turn_id: active.turnId, event_id: active.eventId
      }).catch(() => {});
      active = null;
    }
    const element = composer();
    const text = element ? draft(element).trim() : "";
    if (text) active = follow(crypto.randomUUID(), "web", text);
  }
  document.addEventListener("keydown", event => {
    if (event.isTrusted && event.key === "Enter" && !event.shiftKey && !event.isComposing &&
        composer()?.contains(event.target)) personSends();
  }, true);
  document.addEventListener("click", event => {
    if (event.isTrusted && event.target instanceof Element && sendButton()?.contains(event.target)) personSends();
  }, true);

  async function tick() {
    if (busy) return;
    busy = true;
    try {
      if (job) stepJob();
      else if (active) await stepActive();
      const ready = await report();
      if (ready && !job && !active && !generating() && !draft(composer()).trim()) {
        const { messages = [] } = await request("/api/poll", undefined, { id });
        const message = messages[0];
        if (message?.text) {
          job = { turnId: message.turn_id, text: message.text.trim(), phase: "fill", filler: 0, startedAt: Date.now() };
          stepJob();
        }
      }
    } catch {
      // The bridge is closed or not paired yet. State is kept; the next tick retries.
    } finally {
      busy = false;
    }
  }

  const port = browser.runtime.connect({ name: "ai-hive" });
  port.onMessage.addListener(message => {
    if (message.type === "welcome") {
      id = message.id;
      sessionStorage.setItem(ID_KEY, id);
    } else if (message.type === "tick") {
      tick();
    }
  });
  port.postMessage({ type: "hello", id });
})();
