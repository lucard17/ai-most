"""cardreq (edge spec, "The edge publishes a card on its bot's request"; change card-request-out-of-sight): the bridge
writes a card request into the bot's direct message with the edge account, never where the card goes, names the place
in the request, calls ``/agent card`` there and deletes the request."""

from __future__ import annotations

import unittest
import urllib.error

import helpers  # noqa: F401  (puts src on the path)
from aimost import attest, cardreq

ME, EDGE, PLACE, ROOT, DM = "bot1", "edge1", "chan1", "root1", "dm-bot1-edge1"


class FakeApi:
    def __init__(self, member=True):
        self.calls, self.posts, self.member, self.n = [], {}, member, 0

    def __call__(self, method, path, body=None):
        self.calls.append((method, path, body))
        if method == "GET" and path == f"/channels/{PLACE}/members/{ME}":
            if not self.member:
                raise urllib.error.HTTPError(path, 404, "not found", {}, None)
            return {"user_id": ME}
        if method == "GET" and path == "/users/me":
            return {"id": ME}
        if method == "POST" and path == "/channels/direct":
            return {"id": "dm-" + "-".join(sorted(body))}
        if method == "GET" and path.startswith("/teams/name/"):
            return {"id": "team1"}
        if method == "POST" and path == "/posts":
            self.n += 1
            pid = f"req{self.n}"
            self.posts[pid] = dict(body, id=pid, user_id=ME)
            return self.posts[pid]
        if method == "POST" and path == "/commands/execute":
            return {"text": "card card1"}
        if method == "GET" and path == "/posts/card1":
            req = next(p for p in self.posts.values())
            return {"id": "card1", "user_id": EDGE, "channel_id": PLACE, "root_id": ROOT,
                    "props": {attest.CARD: {"request": req["id"], "requester": ME}}}
        if method == "DELETE" and path.startswith("/posts/"):
            self.posts.pop(path.rsplit("/", 1)[1], None)
            return {}
        raise AssertionError(f"unexpected {method} {path}")


class CardRequest(unittest.TestCase):
    def test_ask_writes_the_request_into_the_edge_dm(self):
        api = FakeApi()
        orig = attest.card_of
        attest.card_of = lambda card, edge: (card.get("props") or {}).get(attest.CARD)
        try:
            cardreq.ask(api, {"TEAM": "t"}, EDGE, ME, PLACE, {"kind": "ask", "q": "q1"}, ROOT)
        finally:
            attest.card_of = orig
        req = next(b for m, p, b in api.calls if (m, p) == ("POST", "/posts"))
        self.assertEqual(req["channel_id"], DM, "the request goes to the bot's DM with the edge account")
        self.assertNotIn("root_id", req)
        self.assertEqual(req["props"][attest.CARD_REQUEST]["place"], {"channel_id": PLACE, "root_id": ROOT})
        cmd = next(b for m, p, b in api.calls if p == "/commands/execute")
        self.assertEqual(cmd["channel_id"], DM)
        self.assertNotIn("root_id", cmd)
        self.assertEqual(api.posts, {}, "the request is deleted")

    def test_ask_outside_the_channel_is_a_403(self):
        api = FakeApi(member=False)
        with self.assertRaises(urllib.error.HTTPError) as c:
            cardreq.ask(api, {"TEAM": "t"}, EDGE, ME, PLACE, {"kind": "ask", "q": "q1"}, ROOT)
        self.assertEqual(c.exception.code, 403, "the caller names the fix it names for a post it may not write")
        self.assertFalse(any(p == "/posts" for m, p, b in api.calls), "nothing is posted")

    def test_change_goes_to_the_edge_dm_without_a_place(self):
        api = FakeApi()
        card = {"id": "card1", "user_id": EDGE, "channel_id": PLACE, "root_id": ROOT}
        cardreq.change(api, {"TEAM": "t"}, card, {"kind": "close", "outcome": "cancelled", "why": ""})
        req = next(b for m, p, b in api.calls if (m, p) == ("POST", "/posts"))
        self.assertEqual(req["channel_id"], DM)
        self.assertNotIn("place", req["props"][attest.CARD_REQUEST])
        self.assertEqual(req["props"][attest.CARD_REQUEST]["card"], "card1")
        self.assertEqual(api.posts, {})


    def test_a_refusal_is_the_edges_word(self):
        """(authority: "A confirmation is asked through the edge's card") a refusal is the edge's own line, whole."""
        why = ("props prefix mismatch — the request carries aimost0123456789_card_request, this edge reads "
               "chat0123456789ab_card_request: set AIMOST_PROPS_PREFIX=chat0123456789ab for the bridge (or "
               "chat0123456789ab in <config>/props-prefix)")
        self.assertGreater(len("refused: " + why), 200)
        api = FakeApi()
        orig = FakeApi.__call__
        api_answer = {"text": "refused: " + why}

        def refusing(method, path, body=None):
            if (method, path) == ("POST", "/commands/execute"):
                api.calls.append((method, path, body))
                return api_answer
            return orig(api, method, path, body)
        with self.assertRaises(cardreq.EdgeDown) as c:
            cardreq.ask(refusing, {"TEAM": "t"}, EDGE, ME, PLACE, {"kind": "confirm", "id": "c1"}, ROOT)
        self.assertEqual(str(c.exception), "the edge refused: " + why)
        self.assertNotIn("retry later", str(c.exception))
        self.assertEqual(api.posts, {}, "the request is deleted")
        card = {"id": "card1", "user_id": EDGE, "channel_id": PLACE, "root_id": ROOT}
        with self.assertRaises(cardreq.EdgeDown) as c:
            cardreq.change(refusing, {"TEAM": "t"}, card, {"kind": "close", "outcome": "cancelled", "why": ""})
        self.assertEqual(str(c.exception), "the edge refused: " + why, "a close is refused in the same words")

        def failing(method, path, body=None):
            if (method, path) == ("POST", "/commands/execute"):
                raise urllib.error.HTTPError(path, 500, "down", {}, None)
            return orig(api, method, path, body)
        with self.assertRaises(cardreq.EdgeDown) as c:
            cardreq.ask(failing, {"TEAM": "t"}, EDGE, ME, PLACE, {"kind": "confirm", "id": "c1"}, ROOT)
        self.assertIn("did not answer", str(c.exception))


if __name__ == "__main__":
    unittest.main()
