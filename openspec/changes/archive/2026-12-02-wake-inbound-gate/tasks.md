# Tasks — wake-inbound-gate

- [x] delivery spec delta: the wake-log requirement names the receiver's inbound gate for a message wake
- [x] `dispatch.verify`: hint in the "did not land" line, message mode only
- [x] test: `tests/test_dispatch.py` (`Wake.test_idle_message_and_verify` asserts the hint; resume/command lines stay bare)
- [x] README setup step 3: one sentence, sessions must not gate inbound messages
