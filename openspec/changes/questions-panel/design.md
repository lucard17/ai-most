# Design: the "Waiting for you" panel

## Decisions

### D1. A plugin in this repository, built like its sibling

`mattermost-plugin/` holds a Mattermost plugin with the id `ai-most`: a server half in Go (`server/`, the `mattermost/server/public` module), a web half in plain JavaScript loaded as the bundle with no bundler and no imports (`webapp/main.js`, `window.React`), `plugin.json` and `build.sh`, which runs the Go tests and packs `dist/ai-most.tar.gz` for linux amd64 and arm64. This is the shape `mattermost-plugin-openspec` already proved on Mattermost 12.1; it needs `go` and nothing from Node.

Why here and not in a repository of its own: the plugin understands nothing but the *[cards](../../../docs/glossary.md#card)* of ai-most, and a change of a *card*'s properties must change the plugin in the same pull request.
The Python package stays without dependencies: the plugin is a separate artifact with its own build and is not part of the package.

### D2. Which posts are cards

A post is a *card* when both hold, the rule `attest.card_of` applies:
- its author is the *[edge account](../../../docs/glossary.md#edge-account)* — the plugin setting `EdgeAccount` names its login, the plugin resolves the id at activation and when the setting changes;
- its properties carry `<prefix>_card` with `kind` `ask` or `confirm` and a non-empty `requester`, the id of the *[bot](../../../docs/glossary.md#bot)* that asked.

The setting `PropsPrefix` (default `aimost`) names the prefix the server's *[edge](../../../docs/glossary.md#edge)* writes — its `AIMOST_PROPS_PREFIX`, which the *edge* reports in `GET /version`; it is checked by the same rule as the *edge*'s, `[a-z][a-z0-9]{0,15}`.
A *bot* may change the properties of its own posts but not those of another account, so what such a post says about its addressees and its state is the *edge*'s.
The same properties on a post of any other author are not a *card*; a *card* request, a press record and an admin status line of the *edge* carry no `<prefix>_card` and are not *cards* either.

A *[mirror card](../../../docs/glossary.md#mirror-card)* of a question asked in the terminal is an ordinary question *card*: the *edge* drew it at the request of the role's *bot* or of the relay, and it is listed like any other.

### D3. To whom a card is addressed

- A question: the logins in `<prefix>_ask.to` (a *mirror card*: the *[owner](../../../docs/glossary.md#owner)*).
- A confirmation: the `to` in the context of the *card*'s own buttons — the list the *edge* checks when the button is pressed.

The logins resolve to user ids when the *card* is indexed; the list reads the addressees again from the *card* as it is now, so a *card* redrawn with other addressees is not shown by the old ones.
A *card* is shown to an addressee only while they are a member of the *card*'s channel, checked when the list is read.

The *edge* takes a press on a question from more people than its addressees: also from the asking role's *owner*, *[co-owners](../../../docs/glossary.md#co-owner)* and *[confirmers](../../../docs/glossary.md#confirmer)*, which it reads from the asking *bot*'s heartbeat.
The panel lists a *card* only for its addressees: "waiting for you" means the *card* names you, and a *co-owner*'s counter does not fill with every question of a shared role.
Who may press stays the *edge*'s decision; the panel decides nothing about it.

### D4. Open and closed

- A question is open while it has no `<prefix>_cancelled`, no `<prefix>_declined`, and fewer answers in `<prefix>_answers` than items in `<prefix>_ask.parts` — the rule `askstore.ask_state` applies to a post.
  A question that expired, or a *mirror card* closed after an answer in the terminal, is cancelled by the *edge* (`close`), so it is closed by the same rule.
  The choices of a question of several parts (`<prefix>_choices`) are not answers: such a question stays open until "📨 Send answers" records them.
- A confirmation is open while it has no `<prefix>_confirm`, no `<prefix>_closed` and at least one button.
- A deleted post is closed.

The plugin reads the state the *edge* wrote on the *card* after it recorded a press; the press records themselves — posts of the *edge* in the *card*'s thread, or the *card*'s own `<prefix>_presses` — are not read.
The panel shows a claim in the properties, not an attested press: the properties are the *edge*'s own (D2), and the panel decides nothing — a press from it still goes through the *edge*, which checks it.

### D5. The index

The server half keeps the open *cards* in the plugin's key-value store: one document `open` — post id → {channel, root, created at, kind, agent, addressee ids}.
It is updated by the hooks `MessageHasBeenPosted`, `MessageHasBeenUpdated` and `MessageHasBeenDeleted` (a *card* that turns closed is removed), with compare-and-set and a retry, so two hooks at once lose nothing.
A hook reads the post again from the server before it decides: the copy a hook gets may have its buttons' integrations stripped, and a confirmation's addressees live there.
At activation, and when `EdgeAccount`, `PropsPrefix` or `BackfillDays` changes (not on every save of the server's settings), the plugin rebuilds the document: it searches the posts of the *edge account* of the last `BackfillDays` days (default 14) across all teams and direct messages, one day at a time, and indexes those that are open *cards*.
The search names no team: a team's search finds only the posts of the team's members, and the *edge account* need not be one.
A day that fills a search page is searched again without the press records, which are most of the *edge*'s posts on a busy day.
The document holds tens of entries on a working server, a few thousand at most; nothing else is stored.

### D6. The panel's route

`GET /plugins/ai-most/api/waiting` answers the caller named by Mattermost's `Mattermost-User-Id` header, and nobody else: the open *cards* addressed to them in channels they belong to, the oldest first.
Each entry: post id, channel id and display name (a direct message — the other person's login), team name (empty for a direct message), root id, created at, kind, the agent label, the post's text, and its attachments as the *card* draws them — the title and text of each, and its buttons with the id, name and style of each, read from the post at answer time.
A *card*'s question lives in its attachments, so the text alone would not show it.
No route writes a post; the list removes from the index a *card* it finds closed or deleted, since a hook may have come out of order.

### D7. Live counter

When the index adds or removes a *card*, or an open *card* is redrawn (a choice of a question of several parts), the server half sends a websocket event `waiting_changed` to each of the *card*'s addressees, with no content.
The web half reloads the list on that event, and when the panel opens; the counter in the channel header is the length of that list.

### D8. A press from the panel

The web half calls `POST /api/v4/posts/{card}/actions/{action id}` with the person's own session — the same call Mattermost's button makes in the thread.
The chat server calls the *edge* with the person's real user id, the *edge* checks and records the press as for any click; a button that opens a dialog ("✍️ own answer", "❓") opens it through the server's dialog event, the same way.
For the *[bridge](../../../docs/glossary.md#bridge)* it is a press in chat: the answer is recorded with `where: chat`, and a press on a *mirror card* reaches the session as one in the thread does.
It is not the `--where panel` answer of `aimost ask answer`, which serves a question without a *card*.
The *edge*'s reply lands where Mattermost puts it — an ephemeral line in the *card*'s channel; the panel shows "sent" on the entry until the next reload removes or redraws it.
The panel cannot see that line: when the *card* is still listed after the reload, the entry says so and offers the link to the *card* prominently, so a refusal is read where it was written.
The plugin's server half is not in this path and has no token of its own.

### D9. The web half

`registerChannelHeaderButtonAction` puts the button with the counter in every channel's header; `registerRightHandSidebarComponent` gives the panel.
An entry shows the agent label, the age ("2 h ago"), the channel, the *card*'s text and its attachments as Markdown, their buttons, and "→ to the *card*" (`/<team>/pl/<post id>`; the current team for a direct message).
An empty list says "Nothing waits for you".

### D10. What the plugin may see and show

The server half reads every post through its hooks, as any plugin does; it keeps only the *cards* (D5).
A person sees only the *cards* addressed to them in channels they belong to (D3, D6); the counter tells nobody else anything.
The plugin holds no secret: the *card*'s signatures stay in the button contexts on the server, and the web half receives only the buttons' ids, names and styles.

## Risks

- Mattermost's search may skip posts (a channel archived, a search index off), and one search answers at most a page of posts: then an old *card* is missing from the panel until it changes; new *cards* come through the hooks.
- A day the *edge* filled a search page is searched again without the word "recorded" (the press records): a *card* whose text has that word is missed on such a day until it changes.
- A server whose *edge* runs a different properties' prefix than the setting shows an empty panel — `PropsPrefix` must match the *edge*'s `AIMOST_PROPS_PREFIX` (`GET /version` of the *edge* names it).
