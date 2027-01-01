# AI HIVE — Multi-AI Command Center 1.5.0

AI HIVE collects visible user prompts and AI replies from supported Firefox chat tabs into a local desktop activity feed. It uses no provider API keys or cloud relay.

## Install
```bash
curl -fsSL https://raw.githubusercontent.com/Denizstyy/ai-hive/main/install.sh | bash
```

Load `~/.local/share/ai-hive/firefox/manifest.json` from Firefox `about:debugging#/runtime/this-firefox`.

## 1.5.0
- Fixed composer layout and sidebar text wrapping.
- Added message role labels, timestamps, and distinct colors.
- Added per-agent selection, Broadcast, Round-Robin, and Manual routing modes.
- Added max AI-turn and cooldown controls.
- Added connection states based on heartbeat age.
- Added Markdown and JSON export.
- Added session profile support in the bridge data model.
- Added in-app version check and one-click update with automatic desktop and bridge restart.

## Safety and limitations
- Only visible DOM text is collected; cookies, credentials, and session tokens are not accessed.
- The bridge binds to 127.0.0.1.
- Automatic forwarding can submit text into other open AI tabs. Disable automatic send or choose Manual mode to prevent this.
- Site DOM changes can break selectors. This is an unofficial browser UI integration, not a provider API.
- Heartbeat reports tab/connector activity, not whether an AI is currently generating.
