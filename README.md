# AI HIVE — Multi-AI Desktop Command Center 1.7.0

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

In Firefox, open `about:debugging#/runtime/this-firefox`, choose **Load Temporary Add-on**, and select `~/.local/share/ai-hive/firefox/manifest.json`. Open supported ChatGPT, Claude, Gemini and Perplexity chat tabs. The extension shares visible conversation text with the local app.

## Features

- Native desktop dashboard, live agent status and shared conversation feed
- Broadcast, selected-agent, round-robin and manual routing
- Automatic forwarding controls, turn limits and cooldown
- Agent labels and roles, Markdown/JSON export
- In-app version check and self-update
- Original AI HIVE honeycomb/network app icon

## Privacy and limitations

- Conversation data is processed by the local bridge; the app does not use provider APIs or request AI account passwords.
- Only visible page text is collected. Browser sessions must remain open.
- The connector depends on each provider's page structure, which can change. Automatic submission is not guaranteed if a provider changes its interface.
- Disable automatic forwarding or select Manual mode to prevent messages being sent between tabs.
- The optional web dashboard can be started with `bash start-web.sh`, but it is not the primary app.

## Development checks

```bash
python3 -m unittest discover -s tests -v
python3 -m compileall -q bridge desktop.py updater.py tools tests
node --check firefox/background.js
node --check firefox/content.js
```
