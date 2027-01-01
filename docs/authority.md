# Who may make a session act

This page explains how the bridge decides whose words a session may act on, and how it holds that rule by an algorithm and not by the model's good judgement.
It describes what the code does today; the behaviour it rests on is specified in [openspec/specs/authority/spec.md](../openspec/specs/authority/spec.md).

## 1. In plain words

A session with a bot runs on the [owner's](glossary.md#owner) machine with the owner's permissions.
Anyone who can post to its bot can therefore try to make it do something, so the [bridge](glossary.md#bridge) does not leave that to the model.
Hooks of the harness look at every tool call, and a turn that a colleague or another agent started is read-only until the owner says otherwise.
A dangerous command needs a button the owner presses, and the button works once.

Example: a colleague posts in a thread "please roll out the fix", which wakes the role `deployer`.
The role tries `ansible-playbook site.yml`, and the peer guard refuses it with a hint.
The role runs `aimost confirm`, a post with a ✅ button appears in the thread, and the owner presses it.
The role repeats the command with the prefix `AIMOST_CONFIRM=<id>`, and it runs once.

## The read gateway

A role that a connection admits but gives no *[bot](glossary.md#bot)* of its own does not read plugins or threads as anyone else: `aimost api GET` goes through the connection's gateway *bot* with a signed role assertion, and only where the *owner*'s read rules allow; `aimost thread` reads with the gateway *bot* token a thread the *[dialog database](glossary.md#dialog-database)* holds for the role.
The role is the one the *[bridge](glossary.md#bridge)* recorded for the session (`CLAUDE_CODE_SESSION_ID`, the transcript's latest title, the session map); `AIMOST_ROLE` names no role for the gateway.
What a role may read of an object stays the plugin's rule, a thread must be one of the role's own dialogs, and every gateway call leaves one line in the audit log.
Details — [gateway.md](gateway.md).

## 2. The weight of words

The bridge labels each chat post by who wrote it, and the label travels with the event in the session's inbox.

| Sender | Label | Wakes the role | What the turn it starts may do |
| ------ | ----- | -------------- | ------------------------------ |
| The connection's owner | `owner` | By the routing rules, always at once | Everything the session may do; a dangerous command from a chat message needs a button |
| A co-owner of the role (`CO_OWNERS=<role>:<login>`) | `owner`, for that role only | The same, for that role | The same; outside that role the person is a colleague |
| A colleague, any other chat account | `person` | By the routing rules, and outside working hours it waits | Read-only |
| Another agent, a bot of this bridge or of another person | `peer` | Only when it mentions the role's bot directly | Read-only, except a bot of the connection or in `peer-bots` (§3) |

A confirmer (`CONFIRMERS=<role>:<login>`) may press that role's ✅ and answer its questions, and has no other weight.

What counts as the owner's word is decided by what the chat server attests, never by what a bot can write.
The owner is the account id the connection remembers, and the word arrives in one of three ways: a post of that account, a reaction by it, or the edge account's record of a button press by it.
The properties of a bot's post (`aimost_answers`, `aimost_confirm` and the other marks), a signature made with a key the session can read, a file of the state directory and the session's own inbox are never proof.
A command post is run only when the edge account wrote it; one written by any bot is marked done with a `not-routed` record `command-not-from-edge` and gets no reply.

Two more things follow from the label.
A peer's or colleague's post is not handed into a turn the owner started; the session gets one line saying that N posts wait, and the post is handled in a turn of its own.
In a turn the owner did not start (a wake, another session's message) the line says instead that the posts come at the end of this turn, and that the turn which reads them is read-only (unless the post is a trusted bot's), yet a reply in the thread passes.
A post of another session on the same machine carries no chat connection, so it does not set the peer mark described below.

## 3. A peer-started turn

When the hook hands a session an event from a colleague or a peer agent, the bridge writes a mark `<role>.peer` into its marks directory, naming the senders.
The mark is set even when the same batch holds a message of the owner, because the owner's message in some other thread must not clear it.
While the mark exists, the peer guard sees every tool call, and a tool nobody listed is refused.
A post of a bot does not set the mark when the bot is one of the connection's own bots or a bot whose login the owner listed in `<config>/peer-bots` (one login per line, a leading `@` allowed, blank lines and `#` comments ignored).
Such a post is still a peer's for delivery — it waits for a turn of its own in the owner's turn — but the turn it starts is not read-only.
A post of a colleague, of another person and of any other bot sets the mark as before; a file that cannot be read adds no bot, and the connection's own bots stay trusted.

- **Bash** passes only when every command of the chain is on the read-only list or matches a template of `<config>/peer-state`, and every redirect lands in a scratch directory.
  The list holds reading tools such as `cat`, `grep`, `ls`, `jq`, the reading subcommands of `git`, `glab` and `gh`, and `aimost post`, `aimost confirm` and `aimost inbox`.
  Shell grammar (`for`, `if`, `{ … }`) is not a command, a line break ends a command like `;`, and the text of `$(…)`, back-ticks and process substitutions `<(…)`, `>(…)` (also after a redirect, `> >(…)`) is checked as commands too.
  A heredoc body is data when its end word is quoted (`<<'EOF'`); with an unquoted one (`<<EOF`) the shell runs the `$(…)` and back-ticks in it, so a body with either is refused (`$VAR` is fine).
  A `<<` inside quotes or a comment, or a here-string `<<<`, starts no heredoc: the lines after it are commands.
  A command with both `$'…'` and `<<` is refused: inside `$'…'` a `\'` does not end the quote, which would misplace the heredoc.
  `aimost remind list` and `aimost remind add` for the session's own role pass too; the reminder carries the colleague's weight, so the turn it starts is read-only as well, and `rm`, any option but `--via` and `--thread`, any variable the command sets (`AIMOST_ROLE=`, `env …`), `$` or a back-tick anywhere, or an unquoted `[ * ?
  { ~` the shell may expand is refused (`docs/reminders.md`).
  `env -S` and env's options other than `-i` are refused, and `xargs` only feeds a plain reading command — one without a read rule of its own (`git`, `gh`, `sed`, `find`, `aimost` have one), since its arguments come from stdin unseen.
  The owner adds names in `<config>/peer-readonly`, one per line.
  A refusal names the command of the chain that is not on the list, and says that the reading ones — a reply with `aimost post` among them — pass when run as a command of their own.
  The owner also names state commands in `<config>/peer-state` — commands that write the session's own state, such as compressing its context, marking a step of a deploy window or setting a reminder.
  One template per line, blank lines and `#` comments ignored: words separated by spaces, each a regular expression matched whole — the first against the basename of the command, the following against its arguments in order; words after the template are free arguments, so an option that must not pass is matched by a template word.
  A line whose expression does not compile is skipped; a variable set before the command (an assignment, a `for`/`select` loop variable, `read`, `printf -v`) or earlier in the chain makes it no state command, and a wrapper before it matches no template.
  A command word carrying `$`, a back-tick, a glob or a brace expansion is refused: the expansion, not the word matched, would pick the file.
  A command with a read rule of its own (`aimost remind`, `git`, …) is checked by that rule, never by a template, and a command named by a path inside a scratch directory (as of that point of the chain) is refused: the session may have written that file itself.
  A `cd` that may not change the directory of the rest of the chain — behind `&&`, `||`, `|`, `|&`, `&`, or inside an `if`/loop/group command — leaves the directory unknown, and a relative path then does not pass.
  A state template passes no command matching `confirm-deny` — as the command itself or inside a substitution — and opens no file write; a file that cannot be read adds no template, which `aimost setup --check` says.
- **Edit, Write and NotebookEdit** pass only for a file inside a scratch directory.
  The scratch directories are `/tmp` (or `AIMOST_PEER_TMP`), the directories in `AIMOST_PEER_WRITABLE` (separated by `:`) and the lines of `<config>/peer-writable`.
  A path is resolved to its real location first, so a link out of `/tmp` does not help.
- A command that starts with `AIMOST_CONFIRM=<id>` passes when that confirmation is unused and within its life (15 minutes by default); see section 4.
- A command matching `confirm-deny` is refused in a peer turn too: no confirmation and no grant lifts it.
- A refused shell command passes when a plugin's grant (`confirm.GRANTS`, for example a step of an agreed run) answers a reason for the role, the command and the hook input.
  The grants are asked only for a command the read-only list refuses, and a grant opens no other command and no file write.
- A plugin that does not grant may say why: a grant answers `confirm.NoGrant(<why>)` (false, it lets nothing through), or a refusal registered with `reg.grant_refusal` answers a reason; the confirmation guard's refusal, and the peer guard's refusal of a read-only-list command, then end with one line `plugin <name>: <why>` per reason (at most 300 characters).
  Without a reason the refusal reads as before.
- **Tools that only read** (for Claude Code `Read`, `Grep`, `Glob`, `WebFetch` and the like) pass.
  Any other tool is refused with a reason that names it: an MCP tool, a subagent tool (`Task`, `Agent`), a tool the harness's adapter does not list.
  The owner adds the tools they know never to write in `<config>/peer-tools`, one name per line, blank lines and `#` comments ignored.
  The file only adds: a tool that writes stays checked by its paths even when it is named there, and a file that cannot be read leaves the adapter's lists in force, which `aimost setup --check` says.

How the owner takes the turn back: the guard reads the session's transcript and clears the mark when the owner started a turn in the terminal after the mark was set, or typed into the session in the middle of the turn.
The transcript records who started a turn and where mid-turn input came from, and a chat post cannot write those records, because the harness writes them for what arrives at its own prompt.
A message of another session does not clear the mark.
The mark also goes away at the end of a turn when nothing waits in the inbox.

## 4. Dangerous actions need a button

A turn that starts from the owner's chat message has the mark `<role>.chat`, and the confirmation guard then looks at Bash commands.
So does a turn that a scheduled prompt started — Claude Code's `CronCreate` or `/loop` — even with no mark: such a prompt is not the owner's word, whoever set the schedule, so a dangerous command in it needs a button as from chat.
The guard learns it from the transcript, where the harness records a scheduled turn's start with `turnOrigin: scheduled` and no `origin`; the owner's typing of an earlier turn does not carry over into it.
Any other prompt nobody typed — a cross-session delivery notice (`turnOrigin: system`), `claude -p` (`sdk`), a kind a later Claude Code adds — is held the same way; only a task notification and the "limit reset, continue" prompt go on with the turn they belong to, so a turn of the owner's stays the owner's.
The owner typing into a scheduled turn does not lift the need of a button — strict on purpose; the owner's next turn of their own is theirs.
A scheduled turn is not read-only: only a peer's post handed into it makes the rest of it so.

- A command that matches `confirm-deny` never runs from chat; the built-in pattern is writing SQL through a database client.
  A line `# hint: <text>` right above a pattern, with no blank line between them, tells the session what to do instead, and the guard's refusal shows it; any other comment is free text, and `confirm-patterns` takes no hints.
- A command that matches `confirm-patterns` runs only with a confirmation.
  The built-ins are `terraform apply`, `ansible-playbook`, `kubectl` and `helm` changes, `glab mr merge`, `gh pr merge`, restarts over `ssh`, silences in Alertmanager, and `aimost connection set` and `unset`.
  A change of a connection needs the button whatever the key: `CONFIRMERS` or `EDGE_ACCOUNT` is no secret, but it says whose word counts, and `URL` says where the bot tokens go.
  In a peer's turn `aimost connection ls` and `show` pass and nothing else of that command does; see [connections.md](connections.md).
  The owner's files add patterns and never remove a built-in.

The session asks with `aimost confirm --spec <action.json>`.
The spec says what the action is, why and at whose request, the steps, what stays the same and how to undo it; a spec with a missing field is refused before anything is posted.
An entry of `commands` that matches `confirm-deny` is refused too, with exit code 4 and nothing posted, in any turn: a "yes" could not let it through.
The refusal names the entry, the pattern and its hint; `steps` are words and are not matched.

```text
# hint: write a migration and ask the owner to run it
\bpsql\b.*\bdelete\b
```

With this `confirm-deny`, a spec whose `commands` hold `psql -c "delete from jobs"` is refused as `commands[1]`, naming the pattern and "write a migration and ask the owner to run it".
The bot posts a short [card](glossary.md#card) request and calls the slash command `/agent card` with its own bot; the [edge](glossary.md#edge) reads the request from the chat server and publishes the card itself, with ✅ and ❌ that it wrote.
The card is a post of the [edge account](glossary.md#edge-account), never of the bot, and its first line names the bot that asks; the bridge takes it as its own only when its author is the edge account, it answers this request and it names this bot, then deletes the request and waits.
When the wait ends with a press, `aimost confirm --json` prints who pressed — the login and id from the edge account's record, never from the card — so a tool that runs a step of a particular person checks it was that person; `--to` only mentions.
With the edge down, the confirmation is refused with exit code 3 before anything is shown to the owner.
A confirmation lives from the post of its card for its life: `--ttl <seconds>`, else `ttl` in the spec, else `AIMOST_CONFIRM_TTL_S` (900 seconds — 15 minutes); a positive number of seconds, at most a week, or the command refuses with exit code 2 (`ttl` in the spec — code 4).
The card's rule line names that life ("one action, 1 hour"), the record and the mark keep it, and every check of age — the guard, the bridge's reading of a late press and its closing of the card — uses that confirmation's own life; a record written by an older release lives the 15 minutes its card showed.
The rule line the owner saw is part of what the edge records, so a mark file given a longer life than its card named is not attested.
An edge older than this setting ignores the life and draws its own 15 minutes; the confirmation then lives the 15 minutes its card says, and `aimost confirm` says so.
The default wait of `aimost confirm` is the life, at most 15 minutes: a longer life leaves the card open after the wait (exit code 2), and a later press comes as an event; when the wait reaches the end of the life with no press, the command ends with exit code 2 and closes the card as "⌛ expired without an answer".
When a shorter `--timeout` runs out first (exit code 2), the card stays open for the rest of the life, and the session need not wait; at the end of the life the bridge closes the card on its next pass, after reading the presses on it first.
When the edge does not answer a close, the bridge tries again on each pass, within a week.
The session keeps a record of each confirmation from the post of its card, `pending/<id>.json` beside its marks, for a week; the record gets the outcome — the answer and who pressed, or the close — and the bridge reads only a record with no outcome whose wait has ended, so a press is told once.
A later press reaches the session as an `answer` event that wakes it: after ✅ the bridge writes the mark from the edge's record, as the waiting command would have, and the event says to repeat the command with `AIMOST_CONFIRM=<id>`; after ❌ it says not to run it; a press later than the life writes no mark and says to ask again.
The event is only a notice: a command passes through the mark written from the record, never through the inbox, and a mark the session already has, spent or not, is not written again.

**Closing a confirmation.** `aimost post --cancel <confirmation id|post id> "<why>"` closes the role's own confirmation card: the edge removes the buttons and adds "⏹ cancelled: <why>", and a waiting `aimost confirm` stops (exit code 2).
After ✅ it withdraws the confirmation: the mark stops passing at once, even with the edge down (then exit code 3, the card unchanged), and the card keeps "✅ confirmed" and gets "⏹ withdrawn: <why>".
The withdrawal is kept in the mark and in the ledger, so neither a mark written later from the same ✅ nor a marks file set back from a copy passes; an edge older than the withdrawal leaves the pressed card as it was, and then the command ends with exit code 3 and says the card was not changed.
An action that already ran is not withdrawn (exit code 2); of several `commands`, only those that have not run are withdrawn, and the answer names the ones that ran.
A declined, closed or unknown confirmation is refused with exit code 2, and another role's card with exit code 3 — each changing nothing.
The edge marks a closed card with `aimost_closed`; a press on it from a screen that still shows the buttons gets "⏹ This confirmation is closed: <why> — the press is not taken", and the hook's check against the server refuses a mark whose card is closed.
The edge records the press as a post of its own account in the card's thread, with the pressing user's id taken from the chat server's callback, and the bridge, which reads that record from the server, writes a mark with a fresh id that names the record.
Where the edge runs with `EDGE_PRESS_POSTS=off`, the record goes into the card itself instead — its own list `aimost_presses`, written in the same change that shows the choice — and the thread gets no "🔒 press recorded" line; the record is as trusted, because no role's bot can change the edge account's card, and the bridge reads records from both places, never from a list on anyone else's post.
Turn the setting off only after the bridges of the server run a release after 0.2.1: an older bridge reads only record posts and takes the presses as missing.
The buttons of the pin "Waiting for you" sit on a bot's post, so their presses keep a post.
A property of the card, a typed "yes" and a reaction never confirm: only the edge's record of a button press does.
The session repeats the command with `AIMOST_CONFIRM=<id>` in front, and before the command runs the hook reads the record from the server again.
The card shows the `commands` of the spec in a code block, so the owner sees what will run.
A dangerous command that is not a merge passes only when the text after the prefix is one of those commands as a whole, runs of spaces collapsed.
A prefix or a chain does not match: `deploy.sh prod && rm -rf data` is not `deploy.sh prod`.
A command that does not match is refused and the confirmation stays unspent, so the session can correct itself within the life; a confirmation without `commands` covers no such command.
Each listed command goes through once, in any order, and the confirmation is spent when the last one has run: an action of four steps is one "yes".
A second run of a listed command, or any use after the life, is refused; what has run is kept per command in a ledger of the bridge's state, so setting the mark's file back to unused does not give a command a second run.
The hook checks the mark against the server: the record's author is the edge account, the pressing user is allowed, the id matches, the record is no older than the life its card named, the card it names is a post of the edge account that names the role's bot as its requester and still has the text the edge read, and the commands and merges in the mark's file are exactly what the card showed.
A mark written by hand has no such record and is refused; with the chat server unreachable the command is refused after about five seconds with "chat unreachable, retry later".
A card that is gone fails that check as not attested: the guard stays closed, but the session loses a ✅ it was given.
So `/post delete` never takes a finished card younger than `EDGE_CARD_KEEP_MIN` minutes from its last edit, and the setting never goes under 15, the default life of a confirmation: a deletion within that life could take a ✅ from a session that is about to spend it (see [admin relay](admin-relay.md#what-post-delete-takes-of-the-edges-own-posts)).
The edge does not know a longer life a card was asked for, so where confirmations live longer, set `EDGE_CARD_KEEP_MIN` on the edge to at least that life.

A merge is stricter: `glab mr merge` and `gh pr merge` pass on `merges` only when the command is exactly one merge (optionally after `cd <dir> &&`) and the confirmation names that merge request in its `merges` field.
A merge string inside a chain or a comment does not count, and a confirmation with no `merges` covers no merge; such a command is compared with `commands` like any other.
A merge request is named either way, `repo!N` or `repo#N`: `web!3` in `merges` covers `gh pr merge 3`, which the guard reads as `web#3`.
Each merge request in `merges` goes through once, as the card's rule line promises, and the confirmation is spent when the last of them has merged.
A "yes" to closing a review whose card shows a merge request does not cover merging it.

**The owner's typed `/merge`.** The *owner* may also allow one merge by typing it: `/merge <repo>#<N>` (or `<repo>!<N>`) in the thread where the role's *[bot](glossary.md#bot)* asked, or `/merge <ref> <role>` anywhere ([commands.md](commands.md)).
A slash command carries the caller's user id from the chat server to the *edge*, so the *edge*'s command post is as attested as its record of a press, and the *bridge* takes it as the confirmation itself, with no *card*.
Without a role, the *edge* addresses the command post to the *bot* that asked, never to the caller's freshest *bot*: the thread root's *bot* (its post or a *card* it requested), else the one role *bot* that posted in the thread, else the *bot* of a direct message with the caller.
When it finds none, finds two in the thread or cannot read the server, it answers with the usage at once.
With a role, it takes a *bot* of that role the caller may confirm for — first one the caller owns, else one whose *bridge* lists the caller in its heartbeat, which is only the *bot*'s own word.
In a thread where another's *bot* of that role asked, a caller it does not list is refused, and so is a caller who may confirm for none.

The *bridge* refuses in the command post's thread, writing nothing:
- a caller who is not the *owner*, a *[co-owner](glossary.md#co-owner)* or a *[confirmer](glossary.md#confirmer)* of the role;
- a merge request a plugin's merge request card reports merged or closed (a draft is named in the answer, and one no plugin knows is not checked, which the answer says);
- a command post older than the life of a confirmation (`AIMOST_CONFIRM_TTL_S`, 15 minutes by default) by the server's time or by its own (`AIMOST_MERGE_TTL_S` may shorten it, a value that is not a finite number keeps that life) — an old `/merge` never gets the "still needed?"
  buttons of an old command, because a merge needs a fresh word.

Otherwise it writes the role's mark — `merges` the one merge request, no `commands`, its record the command post — and puts one `answer` event: "merge ai-most#230 allowed by @ann with /merge — run it with `AIMOST_CONFIRM=<id>`".
The guard spends it as any confirmation of a merge, once and within that time, and reads the command post from the server again: the *edge account* wrote it, the *owner*'s key signed it, it is addressed to the role's *bot* (and names this role, when it names one), its caller may confirm, it is young enough, and it names the mark's one merge request.
It covers that merge and nothing else: a deploy under its id is refused as a command it does not list, and a mark widened to a second merge request is not attested.
When the guard refuses a merge, its hint names `/merge` beside `aimost confirm`.

The card shows each command in a code block of its own, and the edge copies them as a list, so a command of two lines is not two commands; a "no" on a confirmation settles it for good, and the edge records no press on a card a bot drew or one that was edited after the edge's own last write.
The buttons of a card are the edge's, so "❌ Cancel" is "no" whatever the session wrote in its request.
`aimost setup --check` fails when a role's bot holds the right to edit or delete other people's posts (`edit_others_posts`, `delete_others_posts`) on the server, in a team or in a channel: with it the bot could change a card.
A connection that sets `ASK_BUTTON=on` adds a "❓" button to the cards; its text reaches the session as a `question` event and never counts as an answer or a confirmation.
The edge account is the id the chat server says belongs to `EDGE_ACCOUNT`: the remembered id in the state directory is only a hint, because a session can write that file.

Who may press: the owner, the role's co-owners and the confirmers of that role.
A press by anyone else in the thread does not count, and a confirmer of another role does not count either.
Outside a direct message the card mentions the owner and the allowed people who wrote in the thread.

A question card takes a press from its addressees and from the role's owner, co-owners and confirmers.
The edge reads their chat ids from the asking bot's heartbeat (`confirmers`), and a missing or stale heartbeat leaves only the addressees.
An answer, a decline, a discussion, a question about the card and a sent batch all count from those people; a confirmer's word keeps the sender role `person`, and a sink question stays with the owner only.

## 5. Where a question goes

A role's question goes to the terminal only where the owner sits in its session; anywhere else the `ask-guard` hook refuses the harness's own terminal dialog and shows the way to ask in chat.
The owner sits in a session while less than `AIMOST_ASK_TERMINAL_S` (600 seconds) has passed since they last typed into it, in whatever turn: a turn that runs longer does not extend it.
A typing time more than a minute in the future does not count: the clock was stepped back since.
`aimost ask place <role>` answers the same question for other tools ([asks.md](asks.md)).

For a role with a bot, the session's mode decides first: `cli` or `chat` set by the owner, else `auto`.

| Mode | The question goes |
| ----- | ----------------- |
| `chat` | Always to chat, with buttons (`aimost post --ask`) |
| `cli` | To the terminal where the owner sits, whatever chat word came later; else to chat |
| `auto` (the default) | To the terminal where the owner sits and typed after their latest chat word; else to chat |

In chat the question goes into the thread of the owner's latest chat word, or the direct message when there is none.

**A role without a bot.** A role has a bot when a connection that admits it gives it one.
For a role with none, sitting alone decides, whatever its mode: where the owner sits the dialog opens, and elsewhere it is refused.
The refusal names one way to ask in chat, the first that applies:

1. The relay of the connection `ASK_MIRROR_VIA` names, when it can post for the role: `aimost post --via <connection> --to <owner> --ask …`.
   The relay signs the card with the role's name, and the press reaches the role's inbox with the owner's weight.
2. The mediator, a role named by the key `ASK_RELAY_ROLE_<role>` of the role's own connection, else of the default one: `aimost inbox put <mediator> --from <role> "<question>"`.
   The mediator's answer arrives as a peer's message: information, not a permission for a merge, a deploy or production.
3. Neither: the refusal says that the role has no way to ask in chat and names both settings.

For example, `ASK_RELAY_ROLE_worker=lead` in the default connection sends the questions of the role `worker`, which has no bot and no relay, to the role `lead`.

**What does not count as the owner typing.** A wake-up from the inbox, another session's message, the harness's lifecycle commands printed into the pane (such as `/wake-up` after a restart) and a text a tool typed.
In the transcript a text typed by a tool looks like the owner's, so the tool that types it appends one line to `<state>/marks/typed-auto.jsonl`:

```
{"session": "<session id>", "at": <unix seconds>, "sha16": "<first 16 hex of sha256 of the typed text>"}
```

The text is hashed as UTF-8 without its trailing whitespace.
An input of that session with the same hash within 30 seconds of `at` is not the owner's typing.
The bridge only reads the file and ignores a line it cannot read; the tool drops its lines older than a day itself, by writing a new file and renaming it over the old one.
A tool's own slash commands go into `<config>/lifecycle` instead, one name per line.

The peer guard reads the same list: a listed text, at the start of a turn or typed into a running one, does not clear the peer mark, so a tool that types "go on" does not lift the read-only limit of a peer's turn.
A turn a listed text started is no more the owner's word: the guards see a turn a program put in, and a dangerous command there needs a confirmation.
The same text typed by the owner and not listed clears it, and so does a lifecycle command, as before: a session that compacts itself in the middle of a turn goes on after `/wake-up`.

The guard works both ways.
Where the owner sits and the terminal is the place — mode `cli`, or `auto` with a bot when the owner typed last — a shell command `aimost post … --ask` addressed to the owner (no `--to`, or a `--to` that names the owner) is refused with a hint to ask in the terminal and end the turn.
Where the owner does not sit, the card passes whatever the mode: it is the only way to ask.
A question to other people (`--to` without the owner), `aimost confirm` and a post without `--ask` pass.

The confirmation guard's hint follows the same place.
In mode `cli` it sends the session to the terminal only where the owner sits, and elsewhere to a confirmation by button.
A role without a bot has no confirmation: where the owner does not sit, the hint names the way to ask above and says that an answer is not a confirmation, so the command stays refused in that turn.

A card `--ask` is for people: a bot in `--to` is refused with exit code 6, and the hint says how a bot or a role is asked — mention its bot in the thread, or `aimost inbox put <role>`.

**Waiting for the owner without a card.** A turn that ends with the session waiting for the owner's answer, word or decision — in the first person: «жду ответа», «waiting for your answer», «пока владелец не ответит» — is stopped once per turn by the `wait-guard` Stop hook when the role has no open question card addressed to the owner and no live confirmation card: no question, no answer — ask with a card (`/ask`, or `aimost post --ask …`; a role without a bot — through the relay with `--via`) or do not wait.
Quoted text and code are not read, nor a negated wait or a third-person «the job is waiting»; waiting for another actor (`от ai-plan`, `from ai-plan`) or for the inbox is not waiting for the owner.
The hook is silent where the owner sits in the terminal (they see the words there), where the role has no way to ask with a card (no bot and no relay), for a session that is no role or a subagent, where the bridge is not set up, and at a Stop that hands unread inbox events or has just handed them.

## 6. What is specific to a harness today

The guards were written against Claude Code, and Codex runs the same hooks with the differences below.
These rows are facts of the harness that its bundled [adapter](glossary.md#adapter) names (`WRITE_TOOLS`, `READ_TOOLS`, `role_of`, `turn_origin`, `refuse`), and the hook reads them from there; the policy is one for both and lives in `src/aimost/hooks.py`.

| What | Claude Code | Codex |
| ---- | ----------- | ----- |
| Write tools the peer guard checks | `Bash`, `Edit`, `Write`, `NotebookEdit` | `Bash` and `apply_patch` (the paths of a patch read from its `Add File`, `Update File`, `Delete File` and `Move to` headers) |
| How the guard learns who started the turn | Reads the Claude transcript through its adapter's `turn_origin` | Reads the [turn label](glossary.md#turn-label) the bridge's own `UserPromptSubmit` hook writes for the turn's `turn_id`: `owner`, `owner_chat`, `peer`, or `system` for the label `listed` (a text a tool typed); `unknown` for a wake not yet raised by its events, no label or a label of another turn, and the marks decide |
| Where the events of a turn the owner started are handed | At the end of the turn, a peer's post held back | At the turn's `Stop` too: nothing at `UserPromptSubmit`, so the model takes them as a request of their own |
| How a hook refuses | JSON with `permissionDecision: deny` and a reason | The reason on stderr and exit code 2 |
| How the hooks are installed | The Claude Code plugin registers them | `aimost setup --codex` writes them into `$CODEX_HOME/hooks.json`, and the owner trusts them in Codex (`/hooks`, or Settings → Hooks in the desktop app); an untrusted hook is skipped without a word |

How the Codex side works step by step is in [codex.md](codex.md).

## 7. Known limits

The guards are hooks, not a sandbox; the threat model in short is in `SECURITY.md`.

- Read-only is judged by command names, arguments and a list of write patterns for interpreters.
  A name the owner adds to `peer-readonly` or `peer-tools`, and a template of `peer-state`, is trusted as it stands.
- Scratch directories are writable, `/tmp` included, so a peer turn can leave files there.
- A confirmation is bound to the role, the id and the time, to the named merge request for a merge, and to the listed `commands` for anything else.
  It holds an honest session to the action the owner saw, and a session that fakes the owner's press with its own bot's token gets nothing: a fake press needs the edge account's token (see the same-machine exception below).
- A role session is trusted but steerable.
  The hooks, the confirmations and the sender weights guard against its mistakes and against injected text, such as a peer's post or a page it read; they do not guard against a session that sets out to defeat its own machine.
  It runs as the bridge's operating-system user, so it can read the bridge's configuration, write the state directory (the ledger of what has run included), skip a hook by changing its own settings and write its own inbox.
  What the rule closes is acting as the owner through the chat without the owner's account or the edge's token.
- Files of the owner that the session can write are trusted as they stand: `peer-tools`, `peer-bots`, `peer-readonly`, `peer-state`, `confirm-patterns`, `confirm-deny` and the marks `.chat` and `.peer`; a removed `.chat` switches the confirmation guard off.
  A command the guard's patterns do not recognise, such as a direct call of the code host's merge API with `curl`, is not stopped.
  Neither is protected while the session and the bridge share an operating-system user; the remedy is OS-level isolation.
- Where the chat server or the edge runs on the same machine under reach of the session's user (for instance the user is in the `docker` group), a session can read the edge's token and forge a press; that is a consciously accepted risk, and the recommendation is to run agents in a sandbox or inside a container.
  `aimost setup --check` warns about it when the chat server is on the same machine and the user can reach the container runtime.
- A card is the edge's own post, so no bot decides what its buttons carry: the swapped context of a "Cancel" button and the swapped number of an option are closed.
  This holds while no bot may edit or delete another account's post; the server's default permissions give a bot neither, and `aimost setup --check` fails on a bot that holds either.
  A dangerous action still waits only for a confirmation, never for an answer to a question: a typed word never counts.
- The registry of questions (`askstore`) is a file of the session's own user: the asker, the addressees and the sink are read from it, so a session that edits its own state can rewrite them, which is the same-user limit above.
  What the bridge adds is the text hash: a one-part question is counted only for a press on the text the role posted; a question of several parts is redrawn after each part, so no single text stands for it and none is checked.
  On a question of several parts a press is a choice the card shows and the person may change; it has no record and counts for nothing.
  Only "📨 Send answers" is recorded, one record per part under one batch id, and the bridge tells the session once, when the records of every part of the send are there.
- The edge listens for the chat server, and it trusts a press by the button's key and the user id the callback names; a session that can reach the edge's port and read the key can post a press itself.
  The edge must be reachable from the chat server only; `aimost setup --check` tries to connect to `EDGE_PUBLIC` from the machine and warns when it answers.
- A message of another session on the same machine does not set the peer mark.
- The guards fail open: with no marks directory, a missing mark or an unreadable one, the call passes.
- On Codex the guards hold only once the owner has trusted the hook block; an untrusted hook is skipped without a word, and `aimost setup --check` says which of the block's handlers have no trust entry.
- On Codex the turn label is a file of the session's own user like the marks; a turn without a label for its `turn_id` (the block not trusted, an older bridge, a failed write) falls back on the marks, which fails closed.

## The sequence for one peer request

```mermaid
---
title: A colleague asks a session for a dangerous command
---
sequenceDiagram
    participant C as Colleague
    participant M as Mattermost and the edge
    participant L as aimost link
    participant I as inbox and marks
    participant S as Session
    participant H as PreToolUse hooks
    participant O as Owner

    C->>M: post mentioning the role's bot
    M->>L: the post
    L->>I: event with label person, and the peer mark
    I->>S: hook hands the event, a read-only turn starts
    S->>H: Bash ansible-playbook site.yml
    H->>H: peer guard, no scratch path, not read-only
    H-->>S: deny, with a hint to aimost confirm
    S->>M: aimost confirm posts a card request as the bot and calls /agent card
    M->>M: the edge publishes the card, with buttons it wrote, and the bot waits
    O->>M: presses a button
    M->>M: the edge records the press next to the card
    M-->>S: aimost confirm reads the answer
    alt the owner pressed ✅
        S->>I: record with a fresh id
        S->>H: AIMOST_CONFIRM=id ansible-playbook site.yml
        H->>I: spend the id
        H-->>S: pass, once
    else the owner pressed ❌
        S->>M: tells the colleague in the thread that the owner declined
    else no answer in time
        S->>M: tells the colleague that the action waits for the owner
    end
```

## The decision of the peer guard for one tool call

```mermaid
---
title: The peer guard decides on one tool call
---
flowchart TD
    A[Tool call] --> B{in READ_TOOLS of the harness's adapter}
    B -- yes --> P[pass]
    B -- no --> C{peer mark of the role, or the adapter says a peer started the turn}
    C -- neither --> P
    C -- yes --> D{owner started a turn or typed since the mark}
    D -- yes --> E[clear the mark] --> P
    D -- no --> F{which tool}
    F -- in WRITE_TOOLS, a file tool --> G{every path in a scratch directory}
    G -- yes --> P
    G -- no, or paths unreadable --> X[deny with a hint]
    F -- Bash --> DN{matches confirm-deny}
    DN -- yes --> X
    DN -- no --> GR{refused by the read-only list, and a plugin's grant names it}
    GR -- yes --> P
    GR -- no --> H{starts with AIMOST_CONFIRM}
    H -- yes --> H2{id fresh and unused}
    H2 -- yes --> P
    H2 -- no --> X
    H -- no --> I{every command read-only or a peer-state template, every redirect in scratch}
    I -- yes --> P
    I -- no --> X
    F -- any other tool --> T{named in peer-tools}
    T -- yes --> P
    T -- no --> X
```
