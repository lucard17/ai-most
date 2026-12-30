# The "Waiting for you" panel

An optional Mattermost plugin that puts every open *[card](glossary.md#card)* addressed to a person in one place.
A button with a counter sits in the header of every channel; it opens a right-hand panel with those *cards*, the oldest first, and each *card* is answered there with its own buttons.
The behaviour is specified in `openspec/changes/questions-panel/specs/panel/spec.md`; the code is in `mattermost-plugin/`.

Example: in a thread of a busy channel, session `ops` asks the *[owner](glossary.md#owner)* "Restart the worker?".
The counter in the *owner*'s channel header turns to 1 in whatever channel they look at.
The panel shows `ops`, "2 min ago", `~deploys`, the question and its buttons "now" and "tonight"; the *owner* presses "tonight" in the panel, the *[edge](glossary.md#edge)* records it as a press in the thread, and the entry and the counter go away.

## What it lists

A *card* is a post of the *[edge account](glossary.md#edge-account)* that names the asking *[bot](glossary.md#bot)* as its requester (`docs/asks.md`, `openspec/specs/edge/spec.md`).
The plugin takes a post as a *card* only when its author is the *edge account* named in its settings and its properties carry `<prefix>_card`; the same properties on any other author's post are ignored.

- **Who sees it.** The *card*'s addressees: the `to` of a question, or the `to` in the context of a confirmation's buttons.
  A *[mirror card](glossary.md#mirror-card)* of a terminal question is addressed to the *owner* and listed like any question *card*.
  The *edge* also takes a press on a question from the asking role's *owner*, *[co-owners](glossary.md#co-owner)* and *[confirmers](glossary.md#confirmer)*; the panel does not list the *card* for them, because it does not name them.
- **Where.** In every channel and direct message the person belongs to; a *card* in a channel they left is not shown.
- **How long.** While the *card* is open: a question until it is cancelled, declined, answered on every part or answered outside chat (the *edge*'s `answered` close) — a question of several parts stays until "📨 Send answers"; a confirmation until it is confirmed, cancelled, closed or expired; any *card* until it is deleted.
  A *card* leaves the panel within seconds of closing, wherever it closed.

## A press in the panel

A button in the panel makes the same call as the button in the thread, `POST /api/v4/posts/{card}/actions/{button}`, with the person's own session.
The *edge* receives it with the person's id, checks it and records it as any press; a button that opens a dialog opens it the same way.
For the *[bridge](glossary.md#bridge)* it is an answer in chat, `where: chat` — not the local panel of `aimost ask answer --where panel`, which answers any question and closes a question's *card* as `✅ Ответ дан в панели: <answer>`.
"→ to the *card*" opens the *card* in its thread.

The plugin itself never writes, edits or deletes a post, never presses a button and holds no token.
The web page receives only the buttons' ids, names and styles; their signed context stays on the server.

## Build

```sh
cd mattermost-plugin
./build.sh            # Go tests, then dist/ai-most.tar.gz for linux amd64 and arm64
./build.sh amd64      # one architecture
```

`build.sh` needs `go` (the version in `server/go.mod`); there is no Node step, the web half is one plain JavaScript file.
Without a local Go, the same in a container:

```sh
docker run --rm --user "$(id -u):$(id -g)" -e HOME=/tmp -v "$PWD":/src -w /src golang:1.26 ./build.sh
```

## Install and set up

A system admin of the chat server:

1. Uploads `dist/ai-most.tar.gz` in System Console → Plugins → Plugin Management (plugin uploads must be on: `PluginSettings.EnableUploads`).
2. Sets the plugin's settings:
   - `Edge account` — the login of the account the *edge* posts as (`EDGE_ACCOUNT` in the *bridge*'s connection);
   - `Props prefix` — the *edge*'s `AIMOST_PROPS_PREFIX`, `aimost` unless set; the *edge*'s `GET /version` names it as `props_prefix`;
   - `Look-back days` — how far back the activation looks for open *cards* (14).
3. Enables the plugin.

At activation, and on every change of the settings, the plugin finds the open *cards* of the look-back days by searching the *edge account*'s posts, one day at a time; later *cards* come through the post hooks.
A server whose search is off or skips posts lists an older *card* only once it changes.
A wrong prefix or *edge account* shows an empty panel, and the plugin's log names a missing *edge account*.

## Optional

The *bridge* and the *edge* work the same with the plugin installed, disabled or absent.
The pinned "Waiting for you" post of a connection keeps working beside it.

The Mattermost mobile app does not load a plugin's web part: the panel and the counter work in the desktop app and in a browser, a phone's browser included, not in the mobile app.
On a phone the pinned "Waiting for you" post stays the way to the open questions.

After a press the entry reads "sent".
The *edge* answers a refused press with a line only the presser sees in the *card*'s channel; when the *card* is still listed after the reload, the entry says so and offers "→ to the *card*" to read it there.

## Tests

`mattermost-plugin/server` has Go tests over *card* fixtures (`go test ./...`, run by `build.sh`).
`tests/test_panel_it.py` uploads the bundle to the disposable Mattermost of the integration suite (`tests/integration/up.sh`, which turns plugin uploads on) and reads the panel's route as a person; without a built bundle it is skipped, and CI sets `AIMOST_IT_PANEL=required` so that it runs.
