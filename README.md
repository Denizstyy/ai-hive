# AI HIVE 2.2.1

AI HIVE is a native Linux desktop app that brings your open ChatGPT, Claude, Gemini and Perplexity tabs together. Write a question once, send it to the AIs you choose, and read or compare the answers in one window. It uses the sessions you are already signed in to in Firefox: no API keys, and no passwords or cookies are read.

Three parts work together:

| Part | What it does |
| --- | --- |
| `desktop.py` | The window (Python and Tkinter, no other packages) |
| `bridge/server.py` | A local server on `127.0.0.1:8765` that passes messages between the window and Firefox |
| `firefox/` | The connector add-on that types into the AI pages and reads the answers |

## Install or update

```bash
curl -fsSL https://raw.githubusercontent.com/Denizstyy/ai-hive/main/install.sh | bash
```

Run the same command again to update or repair. Settings and history are kept, and the old version is restored if the new one does not start. If something is missing, the installer names the package, usually `sudo apt install python3-tk`.

Open **AI HIVE** from the applications menu, or use the terminal:

```bash
ai-hive              # open the app
ai-hive --test       # check the window, the bridge and the connector on this computer
ai-hive status       # also: start, stop, restart
ai-hive update
ai-hive uninstall    # add --purge to delete settings and history too
```

If `ai-hive` is not found, use `~/.local/bin/ai-hive` or sign out and in once.

## Connect Firefox

1. Open `about:debugging#/runtime/this-firefox`.
2. Choose **Load Temporary Add-on** and select `~/AI-HIVE-Firefox/manifest.json`.
3. Open the AI sites and sign in. Each one shows as ready in the app within a few seconds.

The connector is in a visible folder because Ubuntu's Firefox is a snap, and snaps cannot read hidden folders such as `~/.local`. After an update, press **Reload** next to the add-on.

Firefox removes temporary add-ons when it closes, so repeat steps 1 and 2 after a restart. A permanent installation needs a package signed by Mozilla. The *Firefox extension package* workflow builds the unsigned package. Once it is signed and installed, the app asks once for permission to connect.

## Use

- Tick the AIs on the left. A message goes only to ticked AIs that are really connected. `@claude` in a message sends it to that AI alone.
- **Karşılaştır** shows the answers side by side and can ask one AI for a joint evaluation.
- **Düzenle** gives a session a name and a role. The role is added to the start of each message.
- When two or more AIs answer a question, each one is then sent the others' answers and can revise its own. This uses one extra message per account and round. Turn it off with **AI'lar birbirinin yanıtını görsün** under the message box, or choose 1 to 5 rounds in **Ayarlar**.
- **Proje** lets two AIs build something together. Describe the project and choose one AI for ideas and review and another for code. The first splits the work into sections and writes the task, the second writes the code, the code goes back for review, and the two continue until every section is approved. Each step uses one message in that account. The project pauses at the message limit, after 3 rejected fixes in one section, or when an AI does not answer; **Devam et** resumes it. **Dışa aktar** on that page saves the whole project. The app does not write or run the code files itself.
- Messages that you send on an AI's own page while the connector is active also appear in the app. Older conversations that you only open do not.
- `bash ~/.local/share/ai-hive/start-web.sh` opens an optional browser dashboard.

## Files

| Path | Content |
| --- | --- |
| `~/.local/share/ai-hive` | The app; replaced by updates |
| `~/.local/state/ai-hive` | Settings, history and the connector token, readable only by you |
| `~/.cache/ai-hive` | `bridge.log` and `app.log`; they never contain messages, tokens or cookies |
| `~/AI-HIVE-Firefox` | The connector |

## Limits

- The connector depends on the structure of each AI's page. If a site changes, the app reports the message as failed instead of pretending that it was sent. The selectors are in one table at the top of `firefox/content.js`.
- Automating these sites can be restricted by their terms of use. Check the terms for your accounts.
- The bridge accepts only local programs and connectors with the token, and rejects web pages. It does not protect against a malicious program that already runs as your user.

## Development

```bash
xvfb-run -a python3 -m unittest discover -s tests -v
node --check firefox/background.js && node --check firefox/content.js
shellcheck *.sh
```

`VERSION` holds the version number. `firefox/manifest.json` and this file must match it; the tests check that.
