# Personal Mattermost mentions over Telegram

The existing Telegram notification channel delivers waiting questions for a connection's owner. Extend Telegram support
to personal mentions for any employee who opts in, including people with no agent role.

A stateless Mattermost observer forwards signed recipient, channel and post IDs to the edge. The built-in Telegram plugin
at the edge operates the subscription commands, checks channel membership again, and retries delivery from a persistent
outbox. The observer skips bot and webhook authors so bridge questions remain on the existing reminder path.
The Telegram message contains only a generic notification and a link.

The edge owns the Telegram configuration. A separate observer secret authenticates event handoff. No token or
subscription state is needed in the Mattermost observer.
