# AI HIVE — Multi-AI Desktop Command Center 1.8.0

AI HIVE is a **native Linux desktop application** with a local Python bridge and a Firefox connector. The desktop client is the primary interface; the browser dashboard is optional.

## Install on Linux

```bash
curl -fsSL https://raw.githubusercontent.com/Denizstyy/ai-hive/main/install.sh | bash
```

Launch **AI HIVE** from your applications menu, or run:

```bash
ai-hive
```

The installer creates the application icon and desktop launcher. The native window talks only to the local bridge at `127.0.0.1:8765`.

## Connect AI chat tabs

For development/testing, open `about:debugging#/runtime/this-firefox`, choose **Load Temporary Add-on**, and select `~/.local/share/ai-hive/firefox/manifest.json`. Open supported ChatGPT, Claude, Gemini and Perplexity chat tabs. The extension shares visible conversation text with the local app.

**Important:** Firefox temporary add-ons are removed when Firefox restarts and cannot use Firefox's normal automatic update channel. Automatic extension updates require a permanently installed, Mozilla-signed build. The repository now has a GitHub Actions workflow that packages the connector as an XPI when manually run or when a tag named `extension-v*` is pushed. That XPI still needs Mozilla signing (for example, through AMO) before Firefox can install and update it normally. The desktop app installer does not bypass Firefox's signature checks.

## Features

- Native desktop dashboard, live agent status and shared conversation feed
- Broadcast, selected-agent, round-robin, manual and @provider direct routing
- Extension handshake token, extension-ID header validation and rejected non-extension web origins
- Bounded reconnect backoff and shared turn-ID propagation
- Automatic forwarding controls, turn limits and cooldown
- Agent labels and roles, Markdown/JSON export
- In-app desktop app version check and self-update
- Original AI HIVE honeycomb/network app icon

## Privacy and limitations

- Conversation data is processed by the local bridge; the app does not use provider APIs or request AI account passwords.
- Only visible page text is collected. Browser sessions must remain open.
- The connector depends on each provider's page structure, which can change. Automatic submission is not guaranteed if a provider changes its interface.
- Disable automatic forwarding or select Manual mode to prevent messages from being sent between tabs.
- The bridge binds to loopback only. Firefox requests must pass the connector handshake and extension-ID check; ordinary native desktop requests use the local loopback interface. This is a local-app boundary, not protection against a compromised browser extension or a malicious process already running as your user.
- The optional web dashboard can be started with `bash start-web.sh`, but it is not the primary app.

## Development checks

```bash
python3 -m unittest discover -s tests -v
python3 -m compileall -q bridge desktop.py updater.py tools tests
node --check firefox/background.js
node --check firefox/content.js
```
