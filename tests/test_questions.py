"""Ask spec, question post rendering, cancel patch — offline (spec: questions). Posting — test_post."""

from __future__ import annotations

import json
import unittest

from helpers import IsolatedTest

from aimost import questions as q

AUTH = {"secret": "s3", "kid": "k1"}
URL = "http://edge.test:8767/action"


class Spec(IsolatedTest):
    def test_from_args(self):
        s = q.from_args(["Deploy now?", "yes", "no", "--rec", "2"])
        self.assertEqual(s["parts"], [{"title": "Deploy now?", "text": "", "options": ["yes", "no"], "rec": 2}])

    def test_rec_by_text_and_string_number(self):
        s = q.norm_rec({"parts": [{"options": ["yes", "no"], "rec": "no"}, {"options": ["yes", "no"], "rec": "1"}]})
        self.assertEqual([p["rec"] for p in s["parts"]], [2, 1])
        with self.assertRaises(q.AskError):
            q.norm_rec({"parts": [{"options": ["yes", "no"], "rec": 3}]})
        with self.assertRaises(q.AskError):
            q.norm_rec({"parts": [{"options": ["yes", "no"], "rec": True}]})

    def test_json_spec(self):
        f = self.tmp / "q.json"
        f.write_text(json.dumps({"context": "c", "parts": [{"title": "t", "options": ["yes", "no"], "rec": "no"}]}))
        s = q.from_args([str(f)])
        self.assertEqual((s["context"], s["parts"][0]["rec"], s["parts"][0]["text"]), ("c", 2, ""))

    def test_refusals(self):
        for args in (["Q?", "only"], ["Q?"], []):
            with self.assertRaises(q.AskError) as e:
                q.from_args(args)
            self.assertEqual(e.exception.code, 2)
        for t in ("x" * 301, "line one\nline two"):
            with self.assertRaises(q.AskError) as e:
                q.from_args([t, "yes", "no"])
            self.assertEqual(e.exception.code, 4)
        q.from_args(["x" * 300, "yes", "no"])

    def test_path_is_not_a_question(self):
        f = self.tmp / "retell.md"
        f.write_text("Deploy now?")
        for t in ("/tmp/l17-retell.md", "~/q.md", "./q.md", "../q.md", str(f), f" {f} "):
            with self.assertRaises(q.AskError) as e:
                q.from_args([t, "yes", "no"])
            self.assertEqual(e.exception.code, 4, t)
            self.assertIn("file path", str(e.exception))
        spec = {"parts": [{"title": "/tmp/q.md", "options": ["yes", "no"]}]}
        with self.assertRaises(q.AskError):
            q.check(spec)
        for t in ("Deploy now?", "Merge /tmp/x.md into the docs?", "Release?", "1/2 done — go on?"):
            q.from_args([t, "yes", "no"])


class OptionMeaning(IsolatedTest):
    """A numbered button has its meaning on the card (spec: questions, "A button is a short label…")."""

    def refused(self, spec_or_args):
        with self.assertRaises(q.AskError) as e:
            q.from_args(spec_or_args) if isinstance(spec_or_args, list) else q.check(spec_or_args)
        self.assertEqual(e.exception.code, 4)
        return str(e.exception)

    def test_bare_labels_without_meaning_are_refused(self):
        m = self.refused(["What do we do with repo!58?", "1", "2", "3", "--rec", "1"])
        self.assertIn("meaning", m)
        self.assertIn('"1 :: <what and why>"', m)
        self.assertIn('{"label": "1", "text": "<what and why>"}', m)
        for opts in (["1.", "2."], ["A", "B"], ["a)", "b)"]):
            self.refused({"parts": [{"title": "Q?", "options": opts}]})
        self.refused({"context": "1. Merge", "parts": [{"title": "Q?", "options": ["1", "2"]}]})   # 2 has no line

    def test_the_list_in_context_or_text_passes(self):
        s = q.check({"context": "1. Merge as it is (Recommended)\n2. Ask for changes\n3. Close",
                     "parts": [{"title": "Q?", "options": ["1", "2", "3"]}]})
        self.assertEqual((s["context"], s["parts"][0]["explain"]),
                         ("", ["Merge as it is (Recommended)", "Ask for changes", "Close"]), "the lines move to the buttons")
        s = q.check({"parts": [{"title": "Q?", "text": "A) keep\nB) drop", "options": ["A", "B"]}]})
        self.assertEqual((s["parts"][0]["text"], s["parts"][0]["explain"]), ("", ["keep", "drop"]))
        s = q.check({"context": "Options:\n  1 — merge\n  2 — wait", "parts": [{"title": "Q?", "options": ["1", "2"]}]})
        self.assertEqual((s["context"], s["parts"][0]["explain"]), ("Options:", ["merge", "wait"]))

    def test_a_day_summary_is_no_meaning(self):
        """The prototype glued "1. #232 merged" of a day summary to button 1: a list that is not exactly one line per
        button, consecutive and in order, is refused."""
        day = "Today:\n1. #232 merged\n2. #233 open\nWhat next?\n1. Release\n2. Wait"
        m = self.refused({"context": day, "parts": [{"title": "Q?", "options": ["1", "2"]}]})
        self.assertIn("4 line(s)", m)
        for ctx in ("1. Release\nnote\n2. Wait",            # not consecutive
                    "2. Wait\n1. Release",                    # not in order
                    "1. Release\n2. Wait\n3. Later"):        # more lines than buttons
            with self.subTest(ctx=ctx):
                self.refused({"context": ctx, "parts": [{"title": "Q?", "options": ["1", "2"]}]})

    def test_prose_is_no_meaning(self):
        """Only a list item — the label, then "." or ")" or a dash, then a space — is a meaning; prose that starts with a
        button's letter or number is not."""
        for ctx, opts in (("A merge is pending.\nB-side tests are red.", ["A", "B"]),
                          ("Plan:\n1:30 deploy\n2:00 notify", ["1", "2"]),
                          ("1 file was removed\n2 files were kept", ["1", "2"]),
                          ("a) keep\nb) drop", ["A", "B"])):            # letters are case-sensitive
            with self.subTest(ctx=ctx):
                self.refused({"context": ctx, "parts": [{"title": "Q?", "options": opts}]})
        s = q.check({"context": "1 - merge\n2 — wait", "parts": [{"title": "Q?", "options": ["1", "2"]}]})
        self.assertEqual(s["parts"][0]["explain"], ["merge", "wait"])

    def test_the_edge_draws_an_older_bridges_list_as_it_came(self):
        """The edge checks a request with strict=False: a list that is not plainly the buttons' is the asking bridge's
        to refuse, and an older bridge did not."""
        for spec in ({"context": "1. Release\n2. Wait", "parts": [{"title": "Q?", "options": ["1", "2"]},
                                                                   {"title": "R?", "options": ["yes", "no"]}]},
                     {"context": "1. Release\n2. Wait\n3. Later", "parts": [{"title": "Q?", "options": ["1", "2"]}]}):
            with self.subTest(spec=spec):
                got = q.check(json.loads(json.dumps(spec)), strict=False)
                self.assertEqual(got["context"], spec["context"], "no lift")
                self.assertNotIn("explain", got["parts"][0])
                self.refused(json.loads(json.dumps(spec)))           # the bridge itself refuses it

    def test_several_parts_take_no_list_from_the_shared_context(self):
        self.refused({"context": "1. Release\n2. Wait", "parts": [{"title": "Q?", "options": ["1", "2"]},
                                                                  {"title": "R?", "options": ["yes", "no"]}]})
        s = q.check({"context": "", "parts": [{"title": "Q?", "text": "1. Release\n2. Wait", "options": ["1", "2"]},
                                              {"title": "R?", "options": ["yes", "no"]}]})
        self.assertEqual(s["parts"][0]["explain"], ["Release", "Wait"])

    def test_mixed_bare_and_word_buttons_are_refused(self):
        self.refused({"context": "1. Release", "parts": [{"title": "Q?", "options": ["1", "Wait"]}]})

    def test_word_options_are_not_checked(self):
        q.from_args(["Merge now?", "Merge", "Wait"])
        q.from_args(["Merge now?", "Yes", "No"])
        q.from_args(["Which one?", "v1.2", "v1.3"])

    def test_the_long_option_hint_no_longer_sends_the_list_away(self):
        with self.assertRaises(q.AskError) as e:
            q.from_args(["Deploy now?", "x" * 60, "No"])
        self.assertNotIn("separate post", str(e.exception))
        self.assertIn('"label"', str(e.exception))


class OptionLength(IsolatedTest):
    """A button is a short label (spec: questions, "A button is a short label…")."""

    def refused(self, *opts, **kw):
        with self.assertRaises(q.AskError) as e:
            q.from_args(["Deploy now?", *opts])
        self.assertEqual(e.exception.code, 4)
        return str(e.exception)

    def test_a_long_option_is_refused_with_the_message(self):
        long = "Yes (Recommended): I will do A, then B, because " + "x" * 152
        self.assertEqual(len(long), 200)
        m = self.refused(long, "No")
        self.assertIn("option 1", m)
        self.assertIn("200 characters", m)
        self.assertIn("at most 40", m)
        self.assertIn("next to its button", m)
        self.assertIn('"1 :: <what and why>"', m)
        self.assertIn("--rec 1", m)

    def test_a_short_option_passes(self):
        s = q.from_args(["Deploy now?", "x" * 25, "No"])
        self.assertEqual(s["parts"][0]["options"][0], "x" * 25)

    def test_the_limit_is_inclusive(self):
        q.from_args(["Q?", "x" * 40, "no"])
        self.refused("x" * 41, "no")
        self.refused("yes", "x" * 41)

    def test_the_ends_are_trimmed_before_counting(self):
        q.from_args(["Q?", "  " + "x" * 40 + "  ", "no"])

    def test_characters_not_bytes(self):
        q.from_args(["Q?", "д" * 40, "no"])
        q.from_args(["Q?", "\U0001F600" * 40, "no"])
        self.refused("д" * 41, "no")
        self.refused("yes", "д" * 30 + "я" * 11)

    def test_a_non_string_option_is_read_as_text(self):
        q.check({"context": "1. one\n2. two", "parts": [{"title": "Q?", "options": [1, 2]}]})
        with self.assertRaises(q.AskError):
            q.check({"parts": [{"title": "Q?", "options": [10 ** 60, 2]}]})

    def test_numbers_and_numbered_labels_pass(self):
        s = q.check(q.norm_rec({"context": "1. one\n2. two\n3. three",
                                "parts": [{"title": "Q?", "options": ["1", "2", "3"], "rec": "1"}]}))
        self.assertEqual((s["parts"][0]["options"], s["parts"][0]["rec"]), (["1", "2", "3"], 1))
        q.from_args(["Q?", "1. Deploy now (Recommended)", "2. Wait"])

    def test_a_json_spec_is_checked(self):
        f = self.tmp / "q.json"
        f.write_text(json.dumps({"context": "c", "parts": [{"title": "t", "options": ["x" * 200, "no"]}]}))
        with self.assertRaises(q.AskError) as e:
            q.from_args([str(f)])
        self.assertEqual(e.exception.code, 4)
        with self.assertRaises(q.AskError):
            q.check({"parts": [{"title": "t", "options": ["x" * 200, "no"]}]})

    def test_the_message_names_the_option_and_the_limit(self):
        m = self.refused("Yes", "Yes (Recommended): I will do A, then B, because of C and D", "No")
        self.assertIn("option 2", m)
        self.assertIn("(\"Yes (Recommended): I will do A, then B, …\")", m)
        self.assertIn("at most 40", m)
        self.assertNotIn("more", m.splitlines()[0])

    def test_several_options_over_the_limit_are_counted(self):
        m = self.refused("a" * 50, "b", "c" * 60, "d" * 70)
        self.assertIn("option 1", m)
        self.assertIn("and 2 more", m)

    def test_a_huge_option_cannot_flood_the_message(self):
        self.assertLess(len(self.refused("x" * 3000, "no")), 1000)


class Render(unittest.TestCase):
    spec = {"context": "Release 2", "parts": [{"title": "Deploy?", "text": "why", "options": ["yes", "no"], "rec": 1},
                                              {"title": "Notify?", "text": "", "options": ["yes", "no"]}]}

    def test_buttons_signed_and_slim(self):
        msg, atts = q.render("ask-1", self.spec, {}, "deployer", AUTH, URL)
        self.assertEqual(msg, f"❓ Release 2\n_Chosen 0 of 2 — a choice can change until {q.SEND} is pressed._")
        acts = atts[0]["actions"]
        self.assertEqual([a["name"] for a in acts], ["⭐ yes", "no", q.CUSTOM])
        ctx = acts[1]["integration"]["context"]
        self.assertEqual(ctx, {"q": "ask-1", "part": 1, "secret": "s3", "kid": "k1", "agent": "deployer", "option": 2})
        self.assertEqual(acts[1]["integration"]["url"], URL)
        self.assertTrue(acts[2]["integration"]["context"]["custom"])
        self.assertNotIn("spec", json.dumps(acts))

    def test_size_is_linear(self):
        big = {"context": "", "parts": [{"title": f"q{n}", "text": "x" * 600, "options": ["red", "green", "blue"]}
                                        for n in range(10)]}
        msg, atts = q.render("ask-1", big, {}, "r", AUTH, URL)
        self.assertLess(len(json.dumps(atts)), 100_000)

    def test_mentions_first_line_and_titles_in_body(self):
        s = dict(self.spec, mention=["ann", "bob"], context="")
        msg, _ = q.render("ask-1", s, {}, "r", AUTH, URL)
        self.assertEqual(msg.split("\n")[:3], ["@ann @bob", "❓ • Deploy?", "• Notify?"])

    def test_already_mentioned_not_repeated(self):
        s = dict(self.spec, mention=["ann"], context="@ann-bot writes; @ann please look")
        self.assertTrue(q.render("ask-1", s, {}, "r", AUTH, URL)[0].startswith("❓ @ann-bot"))
        s = dict(self.spec, mention=["ann"], context="@ann-bot writes")
        self.assertTrue(q.render("ask-1", s, {}, "r", AUTH, URL)[0].startswith("@ann\n"))

    def test_partial_and_done(self):
        msg, atts = q.render("ask-1", self.spec, {"1": {"option": 1, "by": "ann"}}, "r", AUTH, URL)
        self.assertIn("_Answered 1 of 2._", msg)
        self.assertNotIn("actions", atts[0])
        self.assertIn("✅ **yes** — @ann", atts[0]["text"])
        msg, _ = q.render("ask-1", self.spec, {"1": {"option": 1, "by": "ann"}, "2": {"text": "later", "by": "bob"}},
                          "r", AUTH, URL)
        self.assertEqual(msg, "✅ Release 2\nDeploy? → **yes** — @ann\nNotify? → **«later»** — @bob")

    def test_discuss_button_until_done(self):
        s = dict(self.spec, discuss=True, to=["ann"])
        _, atts = q.render("ask-1", s, {}, "r", AUTH, URL)
        d = atts[-1]["actions"][0]
        self.assertEqual((d["name"], d["integration"]["context"]["kind"], d["integration"]["context"]["to"]),
                         (q.DISCUSS, "discuss", ["ann"]))
        _, atts = q.render("ask-1", s, {"1": {"option": 1, "by": "a"}, "2": {"option": 1, "by": "a"}}, "r", AUTH, URL)
        self.assertNotIn(q.DISCUSS, json.dumps(atts, ensure_ascii=False))


class CardOptions(IsolatedTest):
    """(questions: "An option carries its meaning on the card") a label with its meaning, shown one line per button."""

    def test_a_dict_option(self):
        s = q.check(q.norm_rec({"parts": [{"title": "Merge?", "options": [
            {"label": "✅ Merge", "text": "merge the spec, code starts"}, {"label": "⏳ Wait"}], "rec": "✅ Merge"}]}))
        part = s["parts"][0]
        self.assertEqual((part["options"], part["explain"], part["rec"]),
                         (["✅ Merge", "⏳ Wait"], ["merge the spec, code starts", ""], 1))
        with self.assertRaises(q.AskError) as e:
            q.check({"parts": [{"title": "Q?", "options": [{"text": "no label"}, "b"]}]})
        self.assertEqual(e.exception.code, 4)

    def test_a_colon_colon_option_on_the_command_line(self):
        s = q.from_args(["Merge?", "✅ Merge :: merge the spec", "⏳ Wait :: not yet", "--rec", "1"])
        self.assertEqual((s["parts"][0]["options"], s["parts"][0]["explain"]),
                         (["✅ Merge", "⏳ Wait"], ["merge the spec", "not yet"]))
        s = q.from_args(["Which?", "std::move", "copy"])
        self.assertEqual(s["parts"][0]["options"], ["std::move", "copy"], "no spaces around — part of the label")
        self.assertNotIn("explain", s["parts"][0])

    def test_the_label_limit_counts_the_label_only(self):
        q.from_args(["Merge?", "Merge :: " + "x" * 300, "Wait"])
        with self.assertRaises(q.AskError):
            q.from_args(["Merge?", "x" * 41 + " :: meaning", "Wait"])

    def test_a_numbered_button_with_its_meaning_needs_no_list(self):
        s = q.from_args(["What do we do?", "1 :: merge", "2 :: wait", "--rec", "1"])
        self.assertEqual(s["parts"][0]["explain"], ["merge", "wait"])

    def test_one_line_per_button_above_the_buttons(self):
        spec = q.from_args(["Merge?", "✅ Merge :: merge the spec, **code** starts", "⏳ Wait :: not yet", "--rec", "1"])
        spec["parts"][0]["text"] = "why"
        _, atts = q.render("ask-1", spec, {}, "r", AUTH, URL)
        self.assertEqual(atts[0]["title"], "Merge?", "one part: the question alone, no number")
        self.assertEqual(atts[0]["text"], "why\n\n⭐ **✅ Merge** — merge the spec, **code** starts\n**⏳ Wait** — not yet")
        self.assertEqual([a["name"] for a in atts[0]["actions"]], ["⭐ ✅ Merge", "⏳ Wait", q.CUSTOM])

    def test_an_answered_part_shows_the_label_its_meaning_and_who(self):
        spec = q.from_args(["Merge?", "✅ Merge :: merge the spec", "⏳ Wait :: not yet"])
        _, atts = q.render("ask-1", spec, {"1": {"option": 1, "by": "ann"}}, "r", AUTH, URL)
        self.assertEqual(atts[0]["text"], "✅ **✅ Merge** — merge the spec · @ann")

    def test_several_parts_are_titled_question_n_of_m(self):
        spec = {"context": "", "parts": [{"title": "A?", "text": "", "options": ["y", "n"]},
                                         {"title": "B?", "text": "", "options": ["y", "n"]}]}
        _, atts = q.render("ask-1", spec, {}, "r", AUTH, URL)
        self.assertEqual([a["title"] for a in atts], ["Question 1 of 2: A?", "Question 2 of 2: B?"])

    def test_the_card_as_the_person_sees_it(self):
        spec = q.from_args(["Merge?", "✅ Merge :: merge the spec", "⏳ Wait :: not yet", "--rec", "1"])
        text = q.preview(spec, ["🚫 Decline"])
        self.assertIn("Merge?\n⭐ **✅ Merge** — merge the spec\n**⏳ Wait** — not yet\n"
                      f"[⭐ ✅ Merge]  [⏳ Wait]  [{q.CUSTOM}]", text)
        self.assertTrue(text.endswith("[🚫 Decline]\n\n" + q.OLD_EDGE_NOTE), "and says how an older edge shows them")
        self.assertNotIn(q.OLD_EDGE_NOTE, q.preview(q.from_args(["Merge?", "Merge", "Wait"])), "no meanings, no note")

    def test_an_empty_label_before_the_separator_is_refused(self):
        for opt in (" :: meaning", "   :: meaning"):
            with self.subTest(opt=opt), self.assertRaises(q.AskError) as e:
                q.from_args(["Merge?", opt, "Wait"])
            self.assertEqual(e.exception.code, 4)


class OldEdge(IsolatedTest):
    """(questions: "An option carries its meaning on the card") an edge older than the meanings still shows them."""

    def test_the_meanings_are_folded_into_the_text_and_taken_out_again(self):
        spec = q.from_args(["Merge?", "1 :: merge the spec", "2 :: wait"])
        spec["parts"][0]["text"] = "why"
        sent = q.wire(spec)
        part = sent["parts"][0]
        self.assertEqual(part["text"], "why\n\n1 — merge the spec\n2 — wait", "what an old edge draws: text")
        self.assertEqual(spec["parts"][0]["text"], "why", "the spec itself is not touched")
        # an old edge's own check: a bare label needs a line starting with it — the folded lines are those lines
        for label in ("1", "2"):
            self.assertTrue(any(ln.startswith(label + " ") for ln in part["text"].splitlines()))
        back = q.check(q.norm_rec(json.loads(json.dumps(sent))))
        self.assertEqual(back["parts"][0], spec["parts"][0], "a current edge takes the fold out again")

    def test_nothing_is_folded_without_meanings(self):
        spec = q.from_args(["Merge?", "Merge", "Wait"])
        self.assertEqual(q.wire(spec), spec)


class Choices(unittest.TestCase):
    """(questions: "Several questions are answered together") a choice is shown and can change; 📨 sends them all."""
    spec = {"context": "c", "parts": [{"title": "A?", "text": "", "options": ["y", "n"], "rec": 1},
                                      {"title": "B?", "text": "", "options": ["y", "n"]}]}

    def test_a_choice_carries_a_check_and_the_send_button_waits_for_every_part(self):
        msg, atts = q.render("ask-1", self.spec, {}, "r", AUTH, URL, drafts={"1": {"option": 2, "by": "ann"}})
        self.assertEqual([a["name"] for a in atts[0]["actions"]][:2], ["⭐ y", "✅ n"])
        self.assertNotIn(q.SEND, json.dumps(atts, ensure_ascii=False))
        self.assertIn("Chosen 1 of 2", msg)
        msg, atts = q.render("ask-1", self.spec, {}, "r", AUTH, URL,
                             drafts={"1": {"option": 2, "by": "ann"}, "2": {"text": "later", "by": "ann"}})
        self.assertIn("✅ «later»", atts[1]["text"])
        self.assertEqual(atts[1]["actions"][-1]["name"], "✅ " + q.CUSTOM)
        send = atts[2]["actions"][0]
        self.assertEqual((send["name"], send["integration"]["context"]["kind"]), (q.SEND, "send"))
        self.assertIn("All chosen", msg)

    def test_a_single_question_and_a_sinks_question_do_not_choose(self):
        one = {"context": "", "parts": [self.spec["parts"][0]]}
        self.assertFalse(q.choosing(one))
        self.assertFalse(q.choosing(dict(self.spec, sink="tracker")))
        self.assertTrue(q.choosing(self.spec))
        msg, _ = q.render("ask-1", one, {}, "r", AUTH, URL, drafts={"1": {"option": 2, "by": "ann"}})
        self.assertIn("Answered 0 of 1", msg)


class Misc(unittest.TestCase):
    def test_action_url(self):
        self.assertEqual(q.action_url({"EDGE_PUBLIC": "edge:8767"}), "http://edge:8767/action")
        self.assertEqual(q.action_url({"EDGE_PUBLIC": "https://edge.test/"}), "https://edge.test/action")
        self.assertEqual(q.client_auth({"EDGE_SECRET": "s"}), {"secret": "s"})

    def test_title(self):
        self.assertEqual(q.title(Render.spec), "Deploy? (+1)")

    def test_cancelled_patch_keeps_props(self):
        post = {"message": "❓ Q", "props": {"agent": "r", "aimost_question": "ask-1", "attachments": [
            {"title": "1. Q", "text": "t", "actions": [{"id": "x"}]}]}}
        p = q.cancelled_patch(post, "moot", by="r", at=5)
        self.assertEqual(p["message"], "⏹ Question cancelled: moot\n❓ Q")
        self.assertEqual(p["props"]["attachments"], [{"title": "1. Q", "text": "t"}])
        self.assertEqual(p["props"]["aimost_cancelled"], {"why": "moot", "at": 5, "by": "r"})
        self.assertEqual((p["props"]["agent"], p["props"]["aimost_question"]), ("r", "ask-1"))
        self.assertIn("actions", post["props"]["attachments"][0])

    def test_answered_patch_keeps_props(self):
        post = {"message": "❓ Q", "props": {"agent": "r", "aimost_question": "ask-1", "attachments": [
            {"title": "1. Q", "text": "t", "actions": [{"id": "x"}]}]}}
        p = q.answered_patch(post, "terminal", "tonight", by="r", at=5)
        self.assertEqual(p["message"], "✅ Ответ дан в терминале: tonight\n❓ Q")
        self.assertEqual(p["props"]["attachments"], [{"title": "1. Q", "text": "t"}])
        self.assertEqual(p["props"]["aimost_answered"],
                         {"where": "terminal", "answer": "tonight", "at": 5, "by": "r"})
        self.assertEqual((p["props"]["agent"], p["props"]["aimost_question"]), ("r", "ask-1"))
        self.assertIn("actions", post["props"]["attachments"][0])
        panel = q.answered_patch(post, "panel", "later", at=6)
        self.assertEqual(panel["message"], "✅ Ответ дан в панели: later\n❓ Q")
        self.assertEqual(panel["props"]["aimost_answered"], {"where": "panel", "answer": "later", "at": 6})
        for where, answer in (("chat", "x"), ("terminal", "")):
            with self.assertRaises(ValueError):
                q.answered_patch(post, where, answer)


class SinkButtons(unittest.TestCase):
    def test_a_part_with_the_sinks_buttons_shows_them_instead_of_the_edges(self):
        acts = q.sink_actions([{"name": "yes", "integration": {"url": "/plugins/x/a", "context": {"option": 1}}},
                               {"name": "no", "integration": {"url": "/plugins/x/a"}}], 2)
        self.assertEqual([(a["id"], a["type"], a["integration"]["context"]) for a in acts],
                         [("p2s1", "button", {"option": 1}), ("p2s2", "button", {})])
        spec = {"context": "", "parts": [{"title": "a?", "text": "", "options": ["x", "y"]},
                                         {"title": "b?", "text": "", "options": ["yes", "no"], "actions": acts}]}
        _, atts = q.render("ask-1", spec, {}, "role", {"secret": "s"}, "http://edge/action")
        self.assertEqual([a["id"] for a in atts[0]["actions"]], ["p1o1", "p1o2", "p1custom"])
        self.assertEqual(atts[1]["actions"], acts)
        _, atts = q.render("ask-1", spec, {"2": {"option": 1, "by": "owner"}}, "role", {"secret": "s"}, "http://edge/action")
        self.assertNotIn("actions", atts[1])

    def test_broken_sink_buttons_are_refused(self):
        for bad in ([], None, [{"name": "x"}], [{"integration": {"url": "/a"}}], [{"name": " ", "integration": {"url": "/a"}}],
                    [{"name": "x", "integration": {"url": "/a", "context": "s"}}], ["x"]):
            with self.assertRaises(q.AskError, msg=repr(bad)):
                q.sink_actions(bad, 1)


if __name__ == "__main__":
    unittest.main()
