## 1. Edge (admin plugin)
- [x] 1.1 `bot-delete` in the closed list: validate, path list, dry run (own bot, live tokens, already-retired), press by the bot's owner; tests
- [x] 1.2 execute: revoke tokens, re-check, disable, verify `delete_at`; rollback: enable back, tokens not revived; tests
## 2. Owner side
- [x] 2.1 `botadmin`: `unadmit_session`, `rm` (revoke + disable + local cleanup), `forget` (local only); refusals 4/7; tests
- [x] 2.2 `aimost bot rm <role>` (`--forget`, `--shared`, `--prefix`, `--via`) — admin token path and request path (`bot_request` delete); tests
## 3. Docs
- [x] 3.1 README (retiring a bot), `ACTIONS_HELP`; live check on the disposable Mattermost; specs merged on archive
