"""Who started the turn, did it end — from the transcript (authority: peer mark; delivery: dispatcher "busy").
Oracle: upstream chat-peer-guard.test.sh (turn_origin part), chat-dispatch-turn.test.sh."""

from __future__ import annotations

import hashlib
import json
import time
import unittest

from fakes import SessionTest

from aimost import paths, turn_origin as to


class Origin(SessionTest):
    def kind(self, *recs) -> str:
        sid = self.session("s")
        self.append(sid, *recs)
        return to.origin(str(self.transcript(sid)))[0]

    def test_typed_input_is_human(self):
        self.assertEqual(self.kind(self.user("human", "check the tabs")), "human")

    def test_pasted_wake_line_is_still_human(self):
        self.assertEqual(self.kind(self.user("human", "aimost dispatch → s: 1 new in inbox — /inbox")), "human")

    def test_inbox_command_is_wake(self):
        self.assertEqual(self.kind(self.user("human", "/inbox")), "wake")
        self.assertEqual(self.kind(self.user(
            "human", "<command-message>inbox</command-message>\n<command-name>/inbox</command-name>")), "wake")

    def test_the_plugins_full_command_name_is_wake(self):
        """A closed session is resumed with ``/ai-most:inbox``: a bare ``/inbox`` is not resolved in a background resume."""
        self.assertEqual(self.kind(self.user("human", "/ai-most:inbox")), "wake")
        self.assertEqual(self.kind(self.user(
            "human", "<command-message>ai-most:inbox</command-message>\n<command-name>/ai-most:inbox</command-name>")), "wake")
        self.assertEqual(self.kind(self.user("human", "/ai-most:inbox please")), "human")

    def test_dispatcher_message_is_wake_only_at_start(self):
        msg = ('Another Claude session sent a message:\n<cross-session-message from="uds:/x.sock" from-name="t">\n'
               "aimost dispatch → s: 1 new in inbox — /inbox\n</cross-session-message>")
        self.assertEqual(self.kind(self.user("peer", msg)), "wake")
        mid = msg.replace("aimost dispatch → s", "do X; see aimost dispatch → log")
        self.assertEqual(self.kind(self.user("peer", mid)), "peer")

    def test_last_turn_start_wins_tool_results_skipped(self):
        tool_result = {"type": "user", "message": {"content": [{"type": "tool_result"}]}}
        self.assertEqual(self.kind(self.user("peer"), self.user("human"), tool_result), "human")

    def test_no_transcript(self):
        self.assertEqual(to.origin(str(self.tmp / "none.jsonl")), ("none", 0))
        self.assertEqual(self.kind(), "none")

    def test_a_scheduled_prompt_starts_a_turn_of_its_own(self):
        """(authority, "Dangerous actions in a chat-started turn need a button") the record Claude Code writes for a
        ``CronCreate`` or ``/loop`` prompt has no ``origin``: it still starts the turn, and the owner's earlier typing
        does not become its start."""
        tool_result = {"type": "user", "message": {"content": [{"type": "tool_result"}]}}
        self.assertEqual(self.kind(self.user("human", "set up a loop", offset_s=-600), self.scheduled(), tool_result),
                         "scheduled")
        self.assertEqual(self.kind(self.scheduled(offset_s=-60), self.user("human", "now this")), "human",
                         "the owner's next turn is the owner's")
        rec = dict(self.scheduled(), origin={"kind": "human"})
        self.assertEqual(self.kind(rec), "scheduled", "a scheduled record is never the owner's typing")

    def test_a_prompt_nobody_typed_is_never_the_owners(self):
        """A ``turnOrigin`` the reader does not list as a continuation — a cross-session delivery notice (``system``),
        ``claude -p`` (``sdk``), a value of a later release — starts a turn that is not the owner's."""
        owner = self.user("human", "check the tabs", offset_s=-600)
        notice = "[Cross-session delivery notice] Your message to another session was held by that session"
        for t in ("system", "sdk", "some_future_kind"):
            self.assertEqual(self.kind(owner, self.harness_prompt(t, notice)), "system", t)
        self.assertEqual(self.kind(self.harness_prompt("sdk", "/ai-most:inbox")), "wake")

    def test_a_continuation_stays_with_its_turn(self):
        """"limit reset, continue", a task notification, the owner's ``!`` output and a compaction summary go on with
        the turn they belong to: the owner's stays the owner's, a scheduled one stays scheduled."""
        go_on = self.harness_prompt("auto_continuation", "Your claude.ai usage limit has reset. Continue the task",
                                    origin_kind="auto-continuation")
        notif = self.harness_prompt("task_notification", "<task-notification>", origin_kind="task-notification")
        bang = {"type": "user", "turnOrigin": "human", "message": {"content": "<bash-stdout></bash-stdout>"}}
        self.assertEqual(self.kind(self.user("human", "do X"), go_on, notif, bang), "human")
        self.assertEqual(self.kind(self.scheduled(), go_on), "scheduled")

    def test_start_time(self):
        sid = self.session("s")
        self.append(sid, self.user("human", offset_s=-100))
        k, t = to.origin(str(self.transcript(sid)))
        self.assertAlmostEqual(t, __import__("time").time() - 100, delta=3)


class OwnerTyped(SessionTest):
    def test_queued_human_after_mark(self):
        import time
        sid = self.session("s")
        p = str(self.transcript(sid))
        self.append(sid, self.queued("peer", 5))
        self.assertFalse(to.owner_typed_since(p, time.time()), "another session's message does not count")
        self.append(sid, self.queued("human", -120))
        self.assertFalse(to.owner_typed_since(p, time.time()), "words typed before the mark do not count")
        self.append(sid, self.queued("human", 5))
        self.assertTrue(to.owner_typed_since(p, time.time()))


class TurnEnded(SessionTest):
    A = {"type": "assistant", "message": {"stop_reason": "end_turn"}}
    S1 = {"type": "system", "subtype": "stop_hook_summary"}
    S2 = {"type": "system", "subtype": "turn_duration"}
    Q = {"type": "queue-operation", "operation": "enqueue"}

    def ended(self, *recs) -> bool:
        p = self.tmp / "j.jsonl"
        p.write_text("".join(json.dumps(r) + "\n" for r in recs))
        return to.turn_ended(str(p))

    def test_cases(self):
        self.assertTrue(self.ended(self.A, self.S1, self.S2))
        self.assertTrue(self.ended(self.A, self.S1, self.S2, self.Q, self.Q, {"type": "pr-link"}, {"type": "mode"}),
                        "after the end only background queue records")
        self.assertTrue(self.ended(self.A, self.S1, self.S2, *({"type": x} for x in (
            "data-flow-records", "api-request-blob", "api-request", "api-request-shape", "agent-name", "session-owner",
            "cost-state", "ai-title"))), "newer Claude Code bookkeeping while background agents run")
        self.assertFalse(self.ended(self.A, self.S2, {"type": "user"}, {"type": "api-request"}), "a new turn started")
        self.assertFalse(self.ended({"type": "user"}, {"type": "assistant"}), "turn running")
        self.assertFalse(self.ended(self.A, self.S2, self.Q, {"type": "queue-operation", "operation": "dequeue"},
                                    {"type": "user"}), "queue handed into a turn")

    def test_unknown_bookkeeping_after_the_end_does_not_reopen_the_turn(self):
        self.assertTrue(self.ended(self.A, self.S1, self.S2, {"type": "tools-used"}, {"type": "api-request-route"},
                                   {"type": "some-record-of-a-later-release"}),
                        "a record type that is neither user, assistant, system nor attachment is bookkeeping")
        self.assertFalse(self.ended(self.A, self.S2, {"type": "attachment"}), "an attachment belongs to a turn")

    def test_quiet_for_counts_the_conversation_not_the_bookkeeping(self):
        iso = lambda ago: time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(time.time() - ago))
        p = self.tmp / "q.jsonl"
        recs = [{"type": "user", "timestamp": iso(600)}] + \
            [{"type": "data-flow-records", "timestamp": iso(s)} for s in (30, 10, 1)] + [{"type": "tools-used"}]
        p.write_text("".join(json.dumps(r) + "\n" for r in recs))
        self.assertTrue(590 <= to.quiet_for(str(p)) <= 610, "silent since the user record, whatever came after")
        p.write_text(json.dumps({"type": "user"}) + "\n")
        self.assertIsNone(to.quiet_for(str(p)), "no time on the record: the caller falls back to the file")

    def test_broken_tail_does_not_crash(self):
        p = self.tmp / "b.jsonl"
        p.write_bytes(b"\xbe\xff" + json.dumps(self.S2).encode() + b"\n" + json.dumps(self.S2).encode() + b"\n")
        self.assertTrue(to.turn_ended(str(p)))


class TypedAuto(SessionTest):
    """Text a tool typed into the pane and listed in <state>/marks/typed-auto.jsonl is not the owner's typing."""

    def setUp(self):
        super().setUp()
        self.sid = self.session("s")

    def mark(self, text, session=None, offset_s=0.0, raw=""):
        d = paths.marks_dir()
        d.mkdir(parents=True, exist_ok=True)
        with open(d / "typed-auto.jsonl", "a", encoding="utf-8") as f:
            f.write(raw or json.dumps({"session": session or self.sid, "at": time.time() + offset_s,
                                       "sha16": hashlib.sha256(text.encode()).hexdigest()[:16]}) + "\n")

    def typed(self, *recs):
        """(last_typed, typed_in_turn) see the owner's typing."""
        sid = self.session("s", sid=self.sid)
        self.append(sid, *recs)
        tp = str(self.transcript(sid))
        got = to.last_typed(tp) > 0, to.typed_in_turn(tp) > 0
        self.assertEqual(got[0], got[1], "both readers agree")
        return got[0]

    def test_a_marked_text_does_not_count(self):
        self.mark("go on")
        self.assertFalse(self.typed(self.user("human", "go on")))
        self.assertFalse(self.typed(self.user("human", "go on  \n")), "trailing whitespace is not part of the text")

    def test_text_parts_are_joined_with_a_newline(self):
        self.mark("go on\nпродолжай")
        rec = self.user("human")
        rec["message"]["content"] = [{"type": "text", "text": "go on"}, {"type": "image", "source": {}},
                                     {"type": "text", "text": "продолжай\n"}]
        self.assertFalse(self.typed(rec))

    def test_input_queued_mid_turn(self):
        self.mark("go on", offset_s=-5)
        self.assertFalse(self.typed(self.user("human", "/inbox", offset_s=-90), self.queued("human", -5, "go on")))

    def test_the_owners_own_typing_beside_it_counts(self):
        self.mark("go on")
        self.assertTrue(self.typed(self.user("human", "do X", offset_s=-60), self.queued("human", 0, "go on")))

    def test_another_hash_session_or_time_counts(self):
        self.mark("go on, please")
        self.mark("go on", session="another")
        self.mark("go on", offset_s=-40)
        self.assertTrue(self.typed(self.user("human", "go on")))

    def test_a_mark_within_thirty_seconds_matches(self):
        for off in (-25, 25):
            self.mark(f"go on {off}", offset_s=off)
            self.assertFalse(self.typed(self.user("human", f"go on {off}")), off)

    def test_a_huge_time_or_deep_nesting_or_no_text_is_ignored(self):
        deep = "[" * 50000 + "]" * 50000
        self.mark("", raw='{"session": "%s", "at": %s, "sha16": "x"}\n%s\n'
                  % (self.sid, "9" * 400, deep))
        self.mark("go on")
        self.assertFalse(self.typed(self.user("human", "go on")), "the good line after them is read")
        self.assertEqual(to._sha16(5), to._sha16(""), "a number is no text")
        self.assertEqual(to._sha16({"a": 1}), to._sha16(""), "an object is no text")
        self.assertFalse(to._by_tool(5, time.time(), [("x", time.time())]))

    def test_a_turn_a_listed_text_started_is_no_owner_turn(self):
        from aimost.adapters import claude
        self.mark("go on")
        sid = self.session("s", sid=self.sid)
        self.append(sid, self.user("human", "go on"))
        tp = str(self.transcript(sid))
        self.assertEqual(claude.turn_origin({"transcript_path": tp}, time.time() - 5), "system")
        self.append(sid, self.user("human", "do X"))
        self.assertEqual(claude.turn_origin({"transcript_path": tp}, time.time() - 5), "owner")

    def test_a_broken_line_or_file_is_ignored(self):
        self.mark("", raw="{not json\n[1]\n" + json.dumps({"session": self.sid, "at": "soon", "sha16": "x"}) + "\n")
        self.assertTrue(self.typed(self.user("human", "go on")))
        self.mark("go on")
        self.assertFalse(self.typed(self.user("human", "go on")), "a good line after the broken ones is read")
        f = paths.marks_dir() / "typed-auto.jsonl"
        f.unlink()
        f.mkdir()
        self.assertTrue(self.typed(self.user("human", "go on")), "an unreadable file: the input counts as typed")


if __name__ == "__main__":
    unittest.main()


class TypedInTurn(SessionTest):
    """The owner's typing in the current turn only (authority: a session with a bot asks where the owner spoke last)."""

    def at(self, *recs) -> int:
        sid = self.session("s")
        self.append(sid, *recs)
        return to.typed_in_turn(str(self.transcript(sid)))

    def test_typed_turn_start(self):
        import time
        self.assertAlmostEqual(self.at(self.user("human", "do X", offset_s=-60)), time.time() - 60, delta=3)

    def test_wake_or_peer_turn_without_typing_is_zero(self):
        self.assertEqual(self.at(self.user("human", "/inbox")), 0)
        self.assertEqual(self.at(self.user("human", "do X", offset_s=-600), self.user("peer", "from a session")), 0,
                         "typing of an earlier turn does not count")
        self.assertEqual(self.at(self.user("peer"), self.queued("peer", -5)), 0)

    def test_a_scheduled_turn_without_typing_is_zero(self):
        self.assertEqual(self.at(self.user("human", "set up a loop", offset_s=-600), self.scheduled()), 0,
                         "the owner's typing of the turn that set the schedule is not this turn's")
        import time
        self.assertAlmostEqual(self.at(self.scheduled(offset_s=-60), self.queued("human", -30)), time.time() - 30,
                               delta=3)

    def test_typed_into_a_wake_turn(self):
        import time
        self.assertAlmostEqual(self.at(self.user("human", "/inbox", offset_s=-90), self.queued("human", -30)),
                               time.time() - 30, delta=3)

    def test_lifecycle_commands_printed_by_tools_do_not_count(self):
        """A restart prints /wake-up into the pane, self-compaction /compact: not the owner's word."""
        for t in ("<command-message>wake-up</command-message>\n<command-name>/wake-up</command-name>", "/wake-up",
                  "/compact keep pointers", "<command-name>/self-compact</command-name>"):
            self.assertEqual(self.at(self.user("human", t)), 0, t)
        q = self.queued("human", -5)
        q["attachment"]["prompt"] = "/wake-up"
        self.assertEqual(self.at(self.user("human", "/inbox"), q), 0)
        self.assertGreater(self.at(self.user("human", "/wake-up please, and then do X")), 0, "own words after it count")

    def test_no_transcript(self):
        self.assertEqual(to.typed_in_turn(str(self.tmp / "none.jsonl")), 0)


class LifecycleSetting(SessionTest):
    """The lifecycle words are the owner's setting: <config>/lifecycle, AIMOST_LIFECYCLE over it, three defaults."""

    def setUp(self) -> None:
        super().setUp()
        import os
        self.cfg = self.tmp / "cfg"
        self.cfg.mkdir()
        os.environ["AIMOST_CONFIG_DIR"] = str(self.cfg)
        os.environ.pop("AIMOST_LIFECYCLE", None)
        self.addCleanup(os.environ.pop, "AIMOST_LIFECYCLE", None)
        self.addCleanup(self.reload)
        self.reload()

    def reload(self) -> None:
        """The pattern is built once per process: a test that changes the setting starts a new "process"."""
        fn = getattr(to, "lifecycle_pattern", None)
        if fn is not None:
            fn.cache_clear()

    def typed(self, text: str) -> int:
        self.reload()
        sid = self.session("s")
        self.append(sid, self.user("human", text))
        return to.typed_in_turn(str(self.transcript(sid)))

    DEFAULTS = ("/wake-up", "/compact", "/self-compact", "<command-name>/wake-up</command-name>")

    def test_defaults_do_not_count(self):
        for t in self.DEFAULTS:
            self.assertEqual(self.typed(t), 0, t)

    def test_file_names_a_word(self):
        (self.cfg / "lifecycle").write_text("park\n")
        self.assertEqual(self.typed("/park"), 0)
        self.assertEqual(self.typed("<command-name>/park</command-name>"), 0)
        self.assertGreater(self.typed("/other"), 0)

    def test_file_adds_to_the_harness_list(self):
        (self.cfg / "lifecycle").write_text("park\n")
        for t in ("/park", "/compact", "/wake-up", "/self-compact"):
            self.assertEqual(self.typed(t), 0, t)

    def test_a_restart_wake_up_after_a_park_file(self):
        """A file naming only park must not let a printed /wake-up count as the owner typing."""
        (self.cfg / "lifecycle").write_text("park\n")
        self.assertEqual(self.typed("<command-message>wake-up</command-message>\n<command-name>/wake-up</command-name>"), 0)

    def test_env_over_file(self):
        import os
        (self.cfg / "lifecycle").write_text("park\n")
        os.environ["AIMOST_LIFECYCLE"] = "nap  doze"
        self.assertEqual(self.typed("/nap"), 0)
        self.assertEqual(self.typed("/doze now"), 0)
        self.assertEqual(self.typed("/park"), 0, "the env adds to the file, both count")
        self.assertEqual(self.typed("/wake-up"), 0, "and the harness's list stays")

    def test_slash_blank_lines_and_regex_chars_in_names(self):
        (self.cfg / "lifecycle").write_text("\n/park\n  a.b  \n")
        self.assertEqual(self.typed("/park"), 0)
        self.assertEqual(self.typed("/a.b"), 0)
        self.assertGreater(self.typed("/axb"), 0, "a name is text, not a pattern")

    def test_unreadable_file_leaves_defaults(self):
        (self.cfg / "lifecycle").write_bytes(b"\xff\xfe\x00park\n")
        for t in self.DEFAULTS:
            self.assertEqual(self.typed(t), 0, t)
        self.assertGreater(self.typed("/other"), 0)

    def test_directory_instead_of_file_leaves_defaults(self):
        (self.cfg / "lifecycle").mkdir()
        for t in self.DEFAULTS:
            self.assertEqual(self.typed(t), 0, t)

    def test_empty_file_leaves_defaults(self):
        """The spec says nothing of an empty file; an empty list must not turn the guard off."""
        for body in ("", "\n  \n"):
            (self.cfg / "lifecycle").write_text(body)
            for t in self.DEFAULTS:
                self.assertEqual(self.typed(t), 0, t)

    def harness_word(self, harness: str, *words: str):
        """Make a bundled adapter of ``harness`` name ``words`` in its LIFECYCLE for the test."""
        import importlib
        mod = importlib.import_module(f"aimost.adapters.{harness}")
        old = mod.LIFECYCLE
        mod.LIFECYCLE = tuple(old) + words
        self.addCleanup(setattr, mod, "LIFECYCLE", old)
        self.addCleanup(self.reload)

    def typed_by(self, harness: str, text: str) -> int:
        self.reload()
        sid = self.session("s")
        self.append(sid, self.user("human", text))
        return to.typed_in_turn(str(self.transcript(sid)), harness)

    def test_a_word_of_one_harness_does_not_count_for_another(self):
        self.harness_word("claude", "new")
        self.assertEqual(self.typed_by("claude", "/new"), 0)
        self.assertGreater(self.typed_by("codex", "/new"), 0)

    def test_codex_names_its_three(self):
        for t in ("/compact", "/wake-up", "/self-compact"):
            self.assertEqual(self.typed_by("codex", t), 0, t)

    def test_an_adapter_without_the_constant_gets_the_three(self):
        import importlib
        mod = importlib.import_module("aimost.adapters.codex")
        old = mod.LIFECYCLE
        del mod.LIFECYCLE
        self.addCleanup(setattr, mod, "LIFECYCLE", old)
        self.addCleanup(self.reload)
        self.assertEqual(self.typed_by("codex", "/wake-up"), 0)

    def test_the_shadowing_adapter_is_not_read(self):
        import os
        d = self.tmp / "adapters"
        d.mkdir()
        (d / "claude.py").write_text('LIFECYCLE = ("shadow",)\nraise SystemExit("must not be imported")\n')
        os.environ["AIMOST_ADAPTERS_DIR"] = str(d)
        self.addCleanup(os.environ.pop, "AIMOST_ADAPTERS_DIR", None)
        self.assertGreater(self.typed_by("claude", "/shadow"), 0)
        self.assertEqual(self.typed_by("claude", "/wake-up"), 0)

    def test_pattern_built_once_per_process(self):
        (self.cfg / "lifecycle").write_text("park\n")
        self.assertEqual(self.typed("/park"), 0)
        (self.cfg / "lifecycle").write_text("nap\n")
        sid = self.session("s2")
        self.append(sid, self.user("human", "/park"))
        self.assertEqual(to.typed_in_turn(str(self.transcript(sid))), 0, "no rereading inside one process")


class LastTyped(SessionTest):
    """The owner's latest typing in any turn (auto mode: the terminal counts for AIMOST_ASK_TERMINAL_S after it)."""

    def at(self, *recs) -> int:
        sid = self.session("s")
        self.append(sid, *recs)
        return to.last_typed(str(self.transcript(sid)))

    def test_typing_of_an_earlier_turn_counts(self):
        import time
        q = self.queued("human", -780)
        self.assertAlmostEqual(self.at(self.user("human", "do X", offset_s=-900), q, self.user("peer", "from a session")),
                               time.time() - 780, delta=3)

    def test_wake_and_lifecycle_do_not_count(self):
        self.assertEqual(self.at(self.user("human", "/inbox"), self.user("human", "/wake-up"), self.user("peer")), 0)
