"""A fake chat with one connection and bots, for the owner-notice tests: the owner, the role's bot and the relay."""

from __future__ import annotations

from unittest import mock

import fakechat

from aimost import mattermost, paths


class NoticeWorld:
    def __init__(self, test, owner="ann", role="s", relay="relay", members=(), env="", role_bot=True):
        self.test = test
        self.chat = fakechat.Chat()
        self.team = self.chat.team("t")
        self.owner_name = owner
        self.owner_id = self.chat.user(owner)
        self.role = role
        self.relay_name = relay
        self.bot_name = f"{owner}-{role}"
        self.relay_bot_name = f"{owner}-{relay}"
        self.bot_id = self.chat.user(self.bot_name, bot=True, owner=self.owner_id) if role_bot else ""
        self.relay_id = self.chat.user(self.relay_bot_name, bot=True, owner=self.owner_id)
        self.tokens = {}
        cfg = paths.config_dir()
        (cfg / "connections").mkdir(parents=True, exist_ok=True)
        (cfg / "bots" / "t").mkdir(parents=True, exist_ok=True)
        lines = ["URL=http://fake-chat", "TEAM=t", f"OWNER={owner}",
                 "SESSIONS=" + ",".join([role, *members]), f"RELAY={relay}"]
        if role_bot:
            (cfg / "bots" / "t" / role).write_text("tok-" + role)
            self.tokens["tok-" + role] = self.bot_id
        (cfg / "bots" / "t" / relay).write_text("tok-" + relay)
        self.tokens["tok-" + relay] = self.relay_id
        if env:
            lines.append(env.strip("\n"))
        (cfg / "connections" / "t.env").write_text("\n".join(lines) + "\n")
        patcher = mock.patch.object(mattermost, "api", self._api)
        patcher.start()
        test.addCleanup(patcher.stop)

    def _api(self, conn, method, path, body=None, token=None):
        self.chat.me = self.tokens[token]
        return self.chat(method, path, body)

    def posts(self, author=None):
        """Live posts of the fake chat, oldest first; ``author`` — a user id."""
        rows = sorted(self.chat.posts.values(), key=lambda p: p.get("create_at", 0))
        return [p for p in rows if not author or p.get("user_id") == author]

    def owner_posts(self, author=None):
        """Live posts in direct messages with the owner."""
        dms = {cid for cid, ch in self.chat.channels.items() if ch.get("type") == "D"}
        return [p for p in self.posts(author) if p.get("channel_id") in dms]


def notice_world(test, **kw):
    return NoticeWorld(test, **kw)
