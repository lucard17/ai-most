# The "Waiting for you" panel — the open cards of a person in one place

## Why

A session asks the *[owner](../../../docs/glossary.md#owner)* a question in the thread where the work goes on, and a long thread buries it.
On 08.12 a question of a session waited in such a thread of a direct message; the *owner* was notified and still could not tell where to look.
The pinned "Waiting for you" post lists the open questions as links, one connection's *[bot](../../../docs/glossary.md#bot)* keeps it, and it cannot be answered from.
Every *[card](../../../docs/glossary.md#card)* is a post of the *[edge account](../../../docs/glossary.md#edge-account)* that names the asking *bot* as its requester and keeps its kind, its addressees and its state in the post's properties, so the chat server alone knows every open *card* — no *[bridge](../../../docs/glossary.md#bridge)* has to be asked.
A *[mirror card](../../../docs/glossary.md#mirror-card)* of a question asked in the terminal is such a *card* too.

## What changes

- A Mattermost plugin in this repository, `mattermost-plugin/`, with one feature: the "Waiting for you" panel.
- A button with a counter in the channel header, in every channel: how many *cards* wait for the person who looks.
- The button opens a right-hand panel: every open *card* addressed to that person, in every channel they belong to, the oldest first — the session that asked, how long ago, where, the question's text and its buttons.
  *Mirror cards* of terminal questions are listed like any other question *card*.
- A button pressed in the panel is a press on the *card* itself: the panel sends Mattermost's own post action for that *card*, the *[edge](../../../docs/glossary.md#edge)* receives, checks and records it exactly as a click in the thread.
  A link opens the *card* in its thread.
- A *card* leaves the panel and the counter goes down the moment it is answered, declined, cancelled, confirmed, closed or expired, wherever that happened; a question of several parts stays until its answers are sent.
- The plugin only reads: it never writes a post, never presses, never changes a *card*.
  The *bridge* and the *edge* work the same with the plugin installed or not, and the pinned "Waiting for you" post stays for servers without it.

- The Mattermost mobile app does not load a plugin's web part: the panel and the counter work in the desktop app and in a browser, a phone's browser included, not in the mobile app, where the pinned "Waiting for you" post stays the way to the open questions.

## Out of scope

- "Who read a post" — a separate plugin in its own repository, not part of ai-most.
- The local panel of `aimost ask answer --where panel`: it answers a question without a *card*, and this plugin lists only *cards*.

## Impact

- Affected specs: a new capability `panel`.
- Affected code: new `mattermost-plugin/` (a Go server half, a plain-JS web half with no bundler, `build.sh`, `plugin.json`); `.github/workflows/test.yml` (a Go job when `mattermost-plugin/` moves, the bundle built for the integration job); `tests/integration/compose.yaml` (plugins and plugin uploads on in the disposable server); the *bridge* and the *edge* are not changed.
- Deployment: optional, per server — a system admin uploads the plugin bundle and sets the *edge account*'s login and the properties' prefix in its settings.
  On the author's server — by the author's word; on another server — by its admin.
