# Slash commands

Mattermost calls only the *[edge](glossary.md#edge)*, so a slash command runs where its *[command kind](glossary.md#command-kind)* says.
An `edge` command is answered by the *edge* at once; a `bridge` or `session` command becomes a signed command post in the caller's direct message with the target *[bot](glossary.md#bot)*, and the *[owner](glossary.md#owner)*'s *[bridge](glossary.md#bridge)* runs it.
The behaviour is specified in [openspec/specs/commands/spec.md](../openspec/specs/commands/spec.md); `aimost commands register` registers the triggers on the server.

| Command | Kind | Who | What it does |
| ------- | ---- | --- | ------------ |
| `/agent status [role]` | edge | owner | state of your roles (or one), from the bridge heartbeat |
| `/agent who` | edge | owner | your roles with state and unread count |
| `/agent card <request post id>` | edge | a bot | a bot's request for the edge's own confirmation or question card |
| `/agent edge` | edge | a bot | the *edge*'s version and props prefix (`edge <version> prefix <prefix>`), read by `aimost setup --check` |
| `/agent waiting` | bridge | owner | the "Waiting for you" list |
| `/agent mute <role>`, `/agent follow <role>` | bridge | owner | mute the role in this thread, or follow it again |
| `/agent hours [<role> [on \| off [term]]]` | bridge | owner | the role's working hours |
| `/agent mode <role> [cli\|chat\|auto]` | bridge | owner | the role's inbox mode |
| `/agent remind …`, `/agent reminders [<role>]` | bridge | owner, co-owners | a role's reminders ([reminders.md](reminders.md)) |
| `/agent ask <role> "<text>"` | session | owner, people | a question that arrives in the role's inbox |
| `/merge <repo>!<N>\|<repo>#<N> [<role>]` | bridge | owner, co-owners, confirmers | allow one merge request to be merged by the role's session |
| `/bot add`, `/bot prefix` | edge | owner, people | order your own bot, claim a bot prefix; an admin confirms |
| `/bot rename --all <old> <new> \| <old login> <new login> \| <login> --drop-prefix \| status` | edge | owner, people | rename your own bots ([admin-relay.md](admin-relay.md)); an admin confirms |
| `/bot-token <bot> [revoke] \| key [revoke]` | edge | a bot's owner | issue or revoke a bot's token or button key |
| `/user invite …` | edge | owner, people | ask for a person's account; an admin confirms |
| `/post delete …` | edge | people named for it | ask to delete posts; an admin confirms |
| `/post expire rule <kind> <duration\|off> \| channel off\|on \| rules` | edge | channel admins, the edge owner; anyone reads `rules` | how long the bots' posts of each kind live in this channel ([admin-relay.md](admin-relay.md#bot-posts-that-go-by-themselves)) |
| `/post expire --dry-run \| --now` | edge | the edge owner, confirmers | what the expiry pass would delete, or run it; the report comes to your direct message with the edge account |
| `/post purge` | edge | system admins, the edge owner | delete the posts of this channel marked 🗑️ after your own ✅ |
| `/unfollow [@<bot> [period\|off] \| list]` | edge | owner, people | unfollow quiet bot threads |

## `/merge`

`/merge ai-most#230`, typed in the thread where the role's *bot* asked "merge #230?", is the *owner*'s confirmation of that one merge, with no *[card](glossary.md#card)* to press.
The *bot* that asked may also have posted a reply, or drawn a *card* there; in a direct message with a *bot*, that *bot* is the one.
Elsewhere, name the role: `/merge ai-most#230 ai-most`; without a role and with no such *bot* the *edge* answers with the usage and writes nothing.
The *owner*, a *[co-owner](glossary.md#co-owner)* or a *[confirmer](glossary.md#confirmer)* of the role may type it; naming the role, the *edge* sends it only to a *bot* of that role the caller may confirm for.
The session gets an `answer` event with the id, and the merge passes the guard once with `AIMOST_CONFIRM=<id>`, within the life of a confirmation (`AIMOST_CONFIRM_TTL_S`, 15 minutes by default) of the command.
What it covers and what not — [authority.md](authority.md), section 4.
