# AI HIVE — Multi-AI Command Center 1.6.0

AI HIVE now includes a browser-based command center. The web interface is served by the local bridge; no Tkinter desktop window is needed.

## Start the web app (Linux)

After installing or updating the repository:

```bash
cd ~/.local/share/ai-hive
bash start-web.sh
```

Then open **http://127.0.0.1:8765** in your browser. Keep the local bridge running while using AI HIVE. Open your supported AI chat tabs in Firefox and load the extension from `firefox/manifest.json` via `about:debugging#/runtime/this-firefox`.

The web dashboard provides live connected-agent status, shared message feed, broadcast prompts, routing mode, automatic-forwarding settings, turn limits, cooldown, and JSON export.

## Architecture and limits

- The dashboard runs in your browser; the local Python bridge runs on your computer at `127.0.0.1:8765`.
- This is not a publicly hosted cloud service. Keeping the bridge local lets the Firefox connector communicate with the dashboard without sending chat data to a third-party relay.
- ChatGPT, Claude, Gemini and Perplexity tabs must be open and connected through the Firefox extension.
- Only visible page text is collected; cookies, credentials and session tokens are not accessed.
- Automatic forwarding can submit text into other open AI tabs. Disable it or choose Manual mode to prevent forwarding.
- Site DOM changes can break selectors. This is an unofficial browser UI integration, not a provider API.
- Heartbeat reports tab/connector activity, not whether an AI is currently generating.

## Desktop client

The legacy native desktop client remains available through `./run.sh`, but the recommended interface is now the browser dashboard.
