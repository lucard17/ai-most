# Tasks

- [ ] `fakechat`: faithful `POST /bots` (403 from a bot session), `POST /users`, `POST /users/<id>/convert_to_bot`,
      `PUT /bots/<id>`, `DELETE /users/<id>`, `GET /config`.
- [ ] `plugins`: `Registrar.startup`; `edge.STARTUP_CHECKS`, run in `check()`.
- [ ] `executor`: two-step `bot-create` (+ mail in `plan["data"]`, shown in the plan), rollback of a half-made user,
      path list (add four, drop `POST /bots`, add `PUT /posts/<id>/patch`), `startup_check`, expired press patches the
      post.
- [ ] `aimost_admin/__init__`: register the startup check.
- [ ] Tests: two-step end-to-end, half-made rollback, expired press, startup check; `test_api_paths` updated.
- [ ] Live acceptance on mp-chat (devops): test request `@l17-admin-probe`, `mmctl --local bot list`, remove after.
