# Tasks

- [x] Resolve the per-role settings before both wake branches; pass `AIMOST_WAKE_ARGS` and `--settings` to the `-p`
      messenger (red first: `Wake.test_idle_wake_is_provider_aware_too`).
- [ ] Live check on the mp roles: after the runtime update, `wake <role>` lines appear without "claude -p failed",
      the `.woke` stamps stay fresh within `AIMOST_WAKE_VERIFY_S`, and events are read.
