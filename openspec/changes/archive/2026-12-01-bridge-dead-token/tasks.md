## 1. Context build (delivery spec: "A dead role token skips the role, not the connection")
- [x] 1.1 `linkctx.Ctx`: per-bot probe guarded — 401/403 skips the role into `ctx.dead` with one warning naming role and
  error; other errors raise; `wanted` remembered so `context()` does not rebuild and re-probe on every call; tests
- [x] 1.2 `link.connect`: a connection whose bots are all dead names the dead roles in the log, not just "no role bots"; test
## 2. The pass (same requirement)
- [x] 2.1 `Link.once`: a failing `pass_bot` is logged and the remaining bots, the unrouted warnings, tick hooks and the
  heartbeat still run; tests
## 3. Retire names the owner's local copies (status spec)
- [x] 3.1 `botadmin.rm`: when nothing local was cleaned, the result names the owner's own copies and `--forget`; test
## 4. Live check
- [x] 4.1 disposable Mattermost: one role's token file poisoned beside a live one — the link comes up, the live role is
  delivered, the dead role is skipped (on the old code this test is red: `Link()` raises on the dead token)
