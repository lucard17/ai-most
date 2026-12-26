# Tasks — the "Waiting for you" panel

## 1. Red tests first
- [x] `mattermost-plugin/server`: Go tests over fixtures of *card* posts — `TestWaitingForAddressee`, `TestMirrorCardListed`, `TestOtherAddresseeHidden`, `TestNonMemberHidden`, `TestForeignAuthorIgnored`, `TestClosedStates` (question: cancelled, declined, all items answered, one of two answered stays open, choices not sent stay open; confirmation: done, closed, no buttons; deleted).
- [x] `tests/test_panel_it.py` on the disposable server: upload the bundle, a question through the edge, the route for `owner` and for `colleague`, a press through `POST /posts/{id}/actions/{action}`, the list after it; choices not sent; a *bot*'s imitation; a card from before the activation.
- Verify: the Go tests fail to build or fail; the integration cases fail without the plugin.

## 2. The server half
- [x] `plugin.json` (id `ai-most`, settings `EdgeAccount`, `PropsPrefix`, `BackfillDays`), `server/main.go`, activation and settings change resolving the edge account.
- [x] *card* recognition, addressees, open and closed (`cards.go`).
- [x] the index in the key-value store with compare-and-set, the three post hooks, the backfill by search (`index.go`).
- [x] the route `GET /api/waiting` with the membership check, the websocket event `waiting_changed` (`api.go`).
- Verify: the server tests pass: `cd mattermost-plugin/server && go test ./...`.

## 3. The web half
- [x] `webapp/main.js`: the channel header button with the counter, the right-hand panel, entries with text, attachments, age, channel, buttons and the link, the press through the post action, reload on `waiting_changed`.
- [x] `build.sh` → `dist/ai-most.tar.gz`; `dist/` ignored.
- Verify: the integration suite green; a look at the panel in a browser on the disposable server (screenshot in the PR).

## 4. CI
- [x] `tests/integration/compose.yaml`: plugins and plugin uploads on in the disposable server, no prepackaged plugins.
- [x] `.github/workflows/test.yml`: a Go job (`go test`, `build.sh`) when `mattermost-plugin/` moves; the integration job builds and uploads the bundle and requires the panel test to run; the classifier counts `mattermost-plugin/` as code.
- Verify: the PR's checks are green.

## 5. Documents
- [x] `docs/panel.md`: what the panel does, how to build, upload and set it up (`EdgeAccount`, `PropsPrefix` = the edge's `AIMOST_PROPS_PREFIX`), that it is optional.
- [x] `README.md`: one line about the optional panel with the link.
- Verify: `AIMOST_IT=0 python3 -m unittest tests.test_openspec_shape tests.test_glossary` — green.
