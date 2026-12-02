# Tasks

- [x] Resolve the per-role settings before both wake branches; pass `AIMOST_WAKE_ARGS` and `--settings` to the `-p`
      messenger (red first: `Wake.test_idle_wake_is_provider_aware_too`).
- [x] Live check on the mp roles (02.12 16:08–16:10, runtime 0.1.20): seven roles woken — all "— message",
      "read within 6–49 s", zero "claude -p failed" after the restart; needed the unit env `EXT_AI_PROJECT=mp` too
      (see the deploy note).
