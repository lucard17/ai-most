"""A small in-memory Mattermost for the loop arbiter and the admin executor: users and bots, teams, channels and members,
posts with threads and props, preferences, sidebar categories, bot tokens. Only the endpoints those modules call; every
call is logged as (method, path)."""

from __future__ import annotations

import io
import json
import re
import secrets
import time
import urllib.error
import urllib.parse


def err(path: str, code: int, eid: str = "", msg: str = "fake"):
    """A server refusal; ``eid`` is the server's error id (probed on Mattermost 12.1.0: the id is what tells refusals apart)."""
    body = {"id": eid, "message": msg, "status_code": code} if eid else {}
    return urllib.error.HTTPError(path, code, "fake", {}, io.BytesIO(json.dumps(body).encode()))


def nid() -> str:
    return secrets.token_hex(13)


class Chat:
    def __init__(self):
        self.users, self.bots, self.teams, self.channels, self.members = {}, {}, {}, {}, {}
        self.posts, self.prefs, self.cats, self.tokens, self.team_members = {}, {}, {}, {}, {}
        self.calls = []
        self.reactions = []              # {user_id, post_id, emoji_name, create_at}, like the server's reaction rows
        self.born = 1_000_000_000_000    # ms: every account and bot gets the next one, like the server's ``create_at``
        self.writes = []                 # (method, path, body) of every call that is not a GET
        self.passwords, self.sessions, self.audits = {}, {}, {}   # uid → password; token → uid; uid → [password lines of the person]
        self.team_roles, self.channel_roles = {}, {}      # (uid, team id) / (uid, channel id) → "team_user team_admin", …
        self.role_perms = {"system_user": [], "team_user": [], "channel_user": [], "channel_admin": ["manage_channel_roles"],
                           "team_admin": ["manage_team", "edit_others_posts", "delete_others_posts"],
                           "system_admin": ["manage_system", "edit_others_posts", "delete_others_posts"]}
        self.patch_quirk = None          # None | "silent" (200, nothing changed) | "applied_400" (changed, but answers 400)
        self.me = self.edge = self.user("edge", bot=True)     # the edge's account: a bot here, a person's (admin) on a server
        self.t = int(time.time() * 1000) - 50000   # ms, like Mattermost: the arbiter reads posts since "now - 60 s"

    # building the world
    def user(self, name, bot=False, owner=None, deleted=False, at=None):
        uid = nid()
        self.born += 1000
        at = self.born if at is None else at
        self.users[uid] = {"id": uid, "username": name, "is_bot": bot, "roles": "system_user", "create_at": at}
        if bot:
            self.bots[uid] = {"user_id": uid, "username": name, "owner_id": owner or "", "delete_at": 1 if deleted else 0,
                              "create_at": at + 1}
        return uid

    def team(self, name):
        tid = nid()
        self.teams[tid] = {"id": tid, "name": name}
        return tid

    def channel(self, team, name, type_="O", members=()):
        cid = nid()
        self.channels[cid] = {"id": cid, "team_id": team, "name": name, "type": type_}
        self.members[cid] = set(members)
        return cid

    def post(self, channel, user, message="", root="", props=None, type_="", at=None, files=0):
        pid = nid()
        self.t = max(self.t + 1, int(time.time() * 1000))   # monotonic and real ms: marks carry real time
        at = self.t if at is None else at
        self.posts[pid] = {"id": pid, "channel_id": channel, "user_id": user, "message": message, "root_id": root,
                           "props": dict(props or {}), "type": type_, "create_at": at, "update_at": at,
                           "file_ids": ["f"] * files}
        return pid

    def react(self, post, user, emoji, at=None):
        """A reaction, as a person or a bot puts it; ``at`` (ms) — when."""
        if not any((x["user_id"], x["post_id"], x["emoji_name"]) == (user, post, emoji) for x in self.reactions):
            self.reactions.append({"user_id": user, "post_id": post, "emoji_name": emoji,
                                   "create_at": int(time.time() * 1000) if at is None else at})

    def _with_reactions(self, x):
        """A post as the server lists it: its reactions in ``metadata`` (absent when it has none)."""
        rs = [dict(r) for r in self.reactions if r["post_id"] == x["id"]]
        return dict(x, has_reactions=bool(rs), metadata={"reactions": rs} if rs else {})

    # the API
    def __call__(self, method, path, body=None):
        self.calls.append((method, path))
        if method != "GET":
            self.writes.append((method, path, body))
        p, _, q = path.partition("?")
        qs = urllib.parse.parse_qs(q)
        m = lambda rx: re.fullmatch(rx, p)  # noqa: E731
        I = r"([a-z0-9]{26})"
        for rx in list(getattr(self, "fail_once", [])):        # a scripted one-off server error (a flaky step)
            if re.fullmatch(rx, f"{method} {p}"):
                self.fail_once.remove(rx)
                raise err(path, 500)
        for rx, code, eid, msg in list(getattr(self, "fail_with", [])):   # a one-off refusal with the server's own words
            if re.fullmatch(rx, f"{method} {p}"):
                self.fail_with.remove((rx, code, eid, msg))
                raise err(path, code, eid, msg)
        for rx, code in getattr(self, "fail_always", []):          # a refusal that does not pass (a 403 on a path)
            if re.fullmatch(rx, f"{method} {p}"):
                raise err(path, code)
        if method == "GET" and p == "/users/me":
            return self.users[self.me]
        if method == "GET" and m(rf"/users/{I}/channels"):          # every channel of the user, all teams
            uid = m(rf"/users/{I}/channels").group(1)
            got = [dict(c) for cid, c in self.channels.items() if uid in self.members[cid]]
            if not got:     # the server's quirk (12.1): 200 with "[" and an error object — a body that is not JSON
                raise json.JSONDecodeError("Expecting ',' delimiter", '[{"id":"app.channel.get_channels.not_found"}', 44)
            return got
        if method == "GET" and m(rf"/posts/{I}/reactions"):
            pid = m(rf"/posts/{I}/reactions").group(1)
            return [dict(r) for r in self.reactions if r["post_id"] == pid]
        if method == "POST" and p == "/reactions":
            self.react(body["post_id"], body["user_id"], body["emoji_name"])
            return dict(body)
        if method == "DELETE" and m(rf"/users/{I}/posts/{I}/reactions/([a-z0-9_]+)"):
            r = m(rf"/users/{I}/posts/{I}/reactions/([a-z0-9_]+)")
            self.reactions = [x for x in self.reactions if (x["user_id"], x["post_id"], x["emoji_name"]) != r.groups()]
            return {"status": "OK"}
        if method == "GET" and m(rf"/users/{I}"):
            u = self.users.get(m(rf"/users/{I}").group(1))
            if not u:
                raise err(path, 404)
            return u
        if method == "GET" and m(r"/users/username/([^/]+)"):
            n = m(r"/users/username/([^/]+)").group(1)
            for u in self.users.values():
                if u["username"] == n.lower():
                    return u
            raise err(path, 404, "app.user.get_by_username.app_error")
        if method == "GET" and m(r"/users/email/([^/]+)"):
            n = urllib.parse.unquote(m(r"/users/email/([^/]+)").group(1)).lower()      # the server decodes %2B and friends
            for u in self.users.values():
                if u.get("email") == n:
                    return u
            raise err(path, 404, "app.user.missing_account.const")
        if method == "PUT" and m(rf"/users/{I}/password"):
            uid = m(rf"/users/{I}/password").group(1)
            if uid not in self.users:
                raise err(path, 404)
            self.set_password(uid, (body or {}).get("new_password") or "", path)      # an admin: no current password
            for t in [t for t, u in self.sessions.items() if u == uid]:         # the server ends every session
                del self.sessions[t]
            return {"status": "OK"}
        if method == "GET" and m(rf"/users/{I}/audits"):
            if m(rf"/users/{I}/audits").group(1) not in self.users:
                raise err(path, 404, "app.user.missing_account.const")
            lines = list(self.audits.get(m(rf"/users/{I}/audits").group(1)) or [])   # the person's own actions only
            page, per = int((qs.get("page") or ["0"])[0]), int((qs.get("per_page") or ["60"])[0])    # the server pages them
            return lines[page * per:(page + 1) * per]
        # a bot's own token reads no bot record at all (design Q13, probed on Mattermost 12.1.0): 403 on the list, 404 on
        # a bot — its own too; the admin's token (any non-bot caller here) reads them
        caller_is_bot = self.users[self.me]["is_bot"] and self.me != self.edge
        if method == "GET" and p == "/bots":
            if caller_is_bot:
                raise err(path, 403)
            page = int((qs.get("page") or ["0"])[0])
            # like the server: disabled bots only with include_deleted (and only for a caller that may list them)
            out = [b for b in self.bots.values() if "include_deleted" in qs or not b["delete_at"]]
            return out[page * 200:(page + 1) * 200]
        if method == "GET" and m(rf"/bots/{I}"):
            b = self.bots.get(m(rf"/bots/{I}").group(1))
            if caller_is_bot or not b or (b["delete_at"] and "include_deleted" not in qs):
                raise err(path, 404)
            return b
        if method == "POST" and p == "/bots":
            if self.users[self.me]["is_bot"]:      # Mattermost 12.1: createBot refuses a bot session, whatever the roles
                raise err(path, 403)
            uid = self.user(body["username"], bot=True)
            return self.bots[uid]
        if method == "POST" and p == "/users":     # an ordinary account, as an admin creates it (probed, Mattermost 12.1.0)
            body = body or {}
            name, mail = str(body.get("username") or "").lower(), str(body.get("email") or "").lower()
            if not name:
                raise err(path, 400, "model.user.is_valid.username.app_error")
            if not re.fullmatch(r"[^@\s]+@[^@\s]+", mail):
                raise err(path, 400, "model.user.is_valid.email.app_error")
            self.check_password(body.get("password") or "", path)
            if any(u["username"] == name for u in self.users.values()):      # the login is named first when both are taken
                raise err(path, 400, "app.user.save.username_exists.app_error")
            if any(u.get("email") == mail for u in self.users.values()):
                raise err(path, 400, "app.user.save.email_exists.app_error")
            uid = self.user(name)
            self.users[uid]["email"] = mail                 # the server lower-cases the address
            self.users[uid]["delete_at"] = 0
            self.passwords[uid] = body["password"]
            return self.users[uid]
        if method == "POST" and m(rf"/users/{I}/convert_to_bot"):
            uid = m(rf"/users/{I}/convert_to_bot").group(1)
            u = self.users.get(uid)
            if not u or u["is_bot"]:
                raise err(path, 400)
            u["is_bot"] = True
            self.bots[uid] = {"user_id": uid, "username": u["username"], "owner_id": uid, "delete_at": 0,
                              "display_name": "", "description": ""}
            return self.bots[uid]
        if method == "PUT" and m(rf"/bots/{I}"):
            b = self.bots.get(m(rf"/bots/{I}").group(1))
            if not b:
                raise err(path, 404)
            new = (body or {}).get("username")
            if new is not None and self.patch_quirk != "silent":
                if any(u["username"] == new and u["id"] != b["user_id"] for u in self.users.values()):
                    raise err(path, 400)            # the server: 400 app.user.save.username_exists.app_error
                b["username"] = self.users[b["user_id"]]["username"] = new
                if self.patch_quirk == "applied_400":
                    raise err(path, 400)
            for k in ("display_name", "description"):
                if body and k in body and self.patch_quirk != "silent":
                    b[k] = body[k]
            return b
        if method == "DELETE" and m(rf"/users/{I}"):
            uid = m(rf"/users/{I}").group(1)
            if uid not in self.users:
                raise err(path, 404)
            del self.users[uid]
            self.bots.pop(uid, None)
            for ms in self.members.values():
                ms.discard(uid)
            return {}
        if method == "GET" and p == "/config/client":     # the public part, readable by any account
            return {"SiteURL": "https://chat.test"}
        if method == "GET" and p == "/config":
            if getattr(self, "config_forbidden", False):
                raise err(path, 403)
            return {"ServiceSettings": {"SiteURL": "https://chat.test"},
                    "PasswordSettings": {"MinimumLength": 8, "Lowercase": False, "Uppercase": False, "Number": False,
                                         "Symbol": False}}
        if method == "PUT" and m(rf"/posts/{I}/patch"):
            pid = m(rf"/posts/{I}/patch").group(1)
            po = self.posts.get(pid)
            if not po:
                raise err(path, 404)
            if "message" in (body or {}):
                po["message"] = body["message"]
            if "props" in (body or {}):
                po["props"] = body["props"]
            self.t = max(self.t + 1, int(time.time() * 1000))
            po["edit_at"] = self.t                          # the server says when a post was edited, not by whom
            return po
        if method == "POST" and m(rf"/bots/{I}/assign/{I}"):
            r = m(rf"/bots/{I}/assign/{I}")
            self.bots[r.group(1)]["owner_id"] = r.group(2)
            return self.bots[r.group(1)]
        if method == "POST" and m(rf"/bots/{I}/(enable|disable)"):
            r = m(rf"/bots/{I}/(enable|disable)")
            self.bots[r.group(1)]["delete_at"] = 0 if r.group(2) == "enable" else 1
            return self.bots[r.group(1)]
        if method == "GET" and m(rf"/users/{I}/teams"):
            uid = m(rf"/users/{I}/teams").group(1)
            return [t for tid, t in self.teams.items() if uid in self.team_members.get(tid, set())]
        if method == "GET" and m(rf"/users/{I}/teams/{I}/channels"):
            r = m(rf"/users/{I}/teams/{I}/channels")
            return [c for cid, c in self.channels.items() if c["team_id"] == r.group(2) and r.group(1) in self.members[cid]]
        if method == "GET" and m(rf"/users/{I}/teams/members"):
            uid = m(rf"/users/{I}/teams/members").group(1)
            return [{"team_id": tid, "user_id": uid, "roles": self.team_roles.get((uid, tid), "team_user")}
                    for tid, ms in self.team_members.items() if uid in ms]
        if method == "GET" and m(rf"/users/{I}/teams/{I}/channels/members"):
            r = m(rf"/users/{I}/teams/{I}/channels/members")
            return [{"channel_id": cid, "user_id": r.group(1), "roles": self.channel_roles.get((r.group(1), cid), "channel_user")}
                    for cid, c in self.channels.items() if c["team_id"] == r.group(2) and r.group(1) in self.members[cid]]
        if method == "POST" and p == "/roles/names":
            return [{"name": n, "permissions": list(self.role_perms.get(n, []))} for n in body or []]
        if method == "POST" and m(rf"/teams/{I}/members"):
            self.team_members.setdefault(m(rf"/teams/{I}/members").group(1), set()).add(body["user_id"])
            return {}
        if method == "GET" and m(rf"/teams/{I}"):
            t = self.teams.get(m(rf"/teams/{I}").group(1))
            if not t:
                raise err(path, 404)
            return t
        if method == "GET" and m(r"/teams/name/([^/]+)"):
            n = m(r"/teams/name/([^/]+)").group(1)
            for t in self.teams.values():
                if t["name"] == n:
                    return t
            raise err(path, 404)
        if method == "GET" and m(rf"/teams/{I}/channels/name/([^/]+)"):
            r = m(rf"/teams/{I}/channels/name/([^/]+)")
            for c in self.channels.values():
                if c["team_id"] == r.group(1) and c["name"] == r.group(2):
                    return c
            raise err(path, 404)
        if method == "GET" and m(r"/teams/name/([^/]+)/channels/name/([^/]+)"):
            r = m(r"/teams/name/([^/]+)/channels/name/([^/]+)")
            for t in self.teams.values():
                if t["name"] == r.group(1):
                    for c in self.channels.values():
                        if c["team_id"] == t["id"] and c["name"] == r.group(2):
                            return c
            raise err(path, 404)
        if method == "GET" and m(rf"/channels/{I}"):
            c = self.channels.get(m(rf"/channels/{I}").group(1))
            if not c:
                raise err(path, 404)
            return c
        if method == "GET" and m(rf"/channels/{I}/posts"):
            cid = m(rf"/channels/{I}/posts").group(1)
            since = int((qs.get("since") or ["0"])[0])
            page = int((qs.get("page") or ["0"])[0])
            ps = sorted((x for x in self.posts.values() if x["channel_id"] == cid and
                         max(x["create_at"], x["update_at"]) > since), key=lambda x: -x["create_at"])
            if "page" in qs:
                ps = ps[page * 200:(page + 1) * 200]
            return {"order": [x["id"] for x in ps], "posts": {x["id"]: self._with_reactions(x) for x in ps}}
        if method == "GET" and m(rf"/channels/{I}/members"):
            cid = m(rf"/channels/{I}/members").group(1)
            page = int((qs.get("page") or ["0"])[0])
            return [{"user_id": u} for u in sorted(self.members[cid])][page * 200:(page + 1) * 200]
        if m(rf"/channels/{I}/members/{I}"):
            r = m(rf"/channels/{I}/members/{I}")
            if method == "GET":
                if r.group(2) not in self.members[r.group(1)]:
                    raise err(path, 404)
                roles = self.channel_roles.get((r.group(2), r.group(1)), "channel_user")
                return {"user_id": r.group(2), "roles": roles, "scheme_admin": "channel_admin" in roles.split()}
            if method == "DELETE":
                self.members[r.group(1)].discard(r.group(2))
                return {}
        if method == "POST" and p == "/channels/direct":     # the DM of a pair, made once — like the server's
            a, b = list(body or [])[:2]
            for cid in self.channels:
                if self.channels[cid]["type"] == "D" and self.members[cid] == {a, b}:
                    return self.channels[cid]
            name = "__".join(sorted(self.users[x]["username"] for x in (a, b)))
            cid = self.channel(next(iter(self.teams)), name, "D", {a, b})
            return self.channels[cid]
        if method == "POST" and m(rf"/channels/{I}/members"):
            self.members[m(rf"/channels/{I}/members").group(1)].add(body["user_id"])
            return {}
        if method == "GET" and m(rf"/posts/{I}"):
            x = self.posts.get(m(rf"/posts/{I}").group(1))
            if not x:
                raise err(path, 404)
            return json.loads(json.dumps(x))
        if method == "GET" and m(rf"/posts/{I}/thread"):
            root = m(rf"/posts/{I}/thread").group(1)
            if root not in self.posts:
                raise err(path, 404)
            root = self.posts[root]["root_id"] or root       # like the server: a reply's id gives the whole thread
            ps = {k: v for k, v in self.posts.items() if k == root or v["root_id"] == root}
            return {"order": sorted(ps, key=lambda k: ps[k]["create_at"]), "posts": json.loads(json.dumps(ps))}
        if method == "PUT" and m(rf"/posts/{I}/patch"):
            x = self.posts[m(rf"/posts/{I}/patch").group(1)]
            if "props" in body:
                x["props"] = dict(body["props"])
            if "message" in body:
                x["message"] = body["message"]
            self.t = max(self.t + 1, int(time.time() * 1000))
            x["update_at"] = x["edit_at"] = self.t        # the server says when a post was edited, not by whom
            return x
        if method == "POST" and p == "/commands/execute":
            hook = getattr(self, "commands_hook", None)   # the chat server calling the edge: set by the test
            if not hook:
                raise err(path, 404)
            return hook(self.me, body or {})
        if method == "POST" and p == "/posts":
            pid = self.post(body["channel_id"], self.me, body.get("message", ""), body.get("root_id", ""), body.get("props"))
            return self.posts[pid]
        if method == "DELETE" and m(rf"/posts/{I}"):
            pid = m(rf"/posts/{I}").group(1)
            if pid not in self.posts:
                raise err(path, 404)
            for k in [k for k, v in self.posts.items() if k == pid or v["root_id"] == pid]:
                self.posts.pop(k)
            return {}
        if m(rf"/users/{I}/preferences/(.+)") and method == "GET":
            r = m(rf"/users/{I}/preferences/(.+)")
            rows = [{"name": n, "value": v} for (u, c, n), v in self.prefs.items() if u == r.group(1) and c == r.group(2)]
            if not rows:
                raise err(path, 404)
            return rows
        if method == "PUT" and m(rf"/users/{I}/preferences"):
            for x in body:
                self.prefs[(x["user_id"], x["category"], x["name"])] = x["value"]
            return {}
        if method == "POST" and m(rf"/users/{I}/preferences/delete"):
            for x in body:
                self.prefs.pop((x["user_id"], x["category"], x["name"]), None)
            return {}
        if m(rf"/users/{I}/teams/{I}/channels/categories(?:/{I})?"):
            r = m(rf"/users/{I}/teams/{I}/channels/categories(?:/{I})?")
            key = (r.group(1), r.group(2))
            cats = self.cats.setdefault(key, [])
            if method == "GET":
                return {"categories": json.loads(json.dumps(cats))}
            if method == "POST":
                c = dict(body, id=nid())
                cats.append(c)
                return c
            if method == "PUT":
                for i, c in enumerate(cats):
                    if c["id"] == r.group(3):
                        cats[i] = dict(body)
                return body
            if method == "DELETE":
                self.cats[key] = [c for c in cats if c["id"] != r.group(3)]
                return {}
        if method == "GET" and m(rf"/users/{I}/tokens"):
            uid = m(rf"/users/{I}/tokens").group(1)
            page = int((qs.get("page") or ["0"])[0])
            return [t for t in self.tokens.values() if t["user_id"] == uid and t["is_active"]][page * 200:(page + 1) * 200]
        if method == "POST" and m(rf"/users/{I}/tokens"):
            uid = m(rf"/users/{I}/tokens").group(1)
            tid = self.token(uid)
            val = secrets.token_hex(13)
            self.tokens[tid]["value"] = val
            return {"id": tid, "token": val}
        if method == "POST" and p == "/users/tokens/revoke":
            # as the real server (checked on 12.1): only token_id is accepted, by value → 404
            tid = (body or {}).get("token_id")
            if tid not in self.tokens:
                raise err(path, 404)
            self.tokens[tid]["is_active"] = False
            return {}
        if method == "GET" and p == "/users" and "in_team" in qs:      # the active members of a team, page by page
            tid = qs["in_team"][0]
            page, per = int((qs.get("page") or ["0"])[0]), int((qs.get("per_page") or ["60"])[0])
            out = []
            for uid in sorted(self.team_members.get(tid, set())):
                u = self.users.get(uid)
                if not u or ((qs.get("active") or [""])[0] == "true" and (u.get("delete_at") or
                                                                          (self.bots.get(uid) or {}).get("delete_at"))):
                    continue
                b = self.bots.get(uid)
                out.append(dict(u, **({"bot_description": b.get("description", "")} if b else {})))
            return out[page * per:(page + 1) * per]
        if method == "GET" and m(rf"/channels/{I}/pinned"):
            cid = m(rf"/channels/{I}/pinned").group(1)
            ps = {k: v for k, v in self.posts.items() if v["channel_id"] == cid and v.get("is_pinned")}
            return {"order": sorted(ps, key=lambda k: -ps[k]["create_at"]), "posts": json.loads(json.dumps(ps))}
        if method == "POST" and m(rf"/posts/{I}/(pin|unpin)"):
            r = m(rf"/posts/{I}/(pin|unpin)")
            if r.group(1) not in self.posts:
                raise err(path, 404)
            self.posts[r.group(1)]["is_pinned"] = r.group(2) == "pin"
            return {"status": "OK"}
        raise err(path, 501)

    @staticmethod
    def check_password(pw, path):
        """The stand's rule: 8 to 72 characters, nothing else."""
        if len(pw) < 8:
            raise err(path, 400, "model.user.is_valid.pwd_min_length.app_error")
        if len(pw) > 72:
            raise err(path, 400, "model.user.is_valid.pwd_max_length.app_error")

    def set_password(self, uid, pw, path="/users/password"):
        self.check_password(pw, path)
        self.passwords[uid] = pw

    # the person's side, as a client of the server (not through the edge's token)
    def sign_in(self, login, password):
        """→ a session token, or None: the login or the address, a deactivated account refused."""
        for uid, u in self.users.items():
            if login.lower() in (u["username"], u.get("email")) and not u.get("delete_at") \
                    and self.passwords.get(uid) == password:
                tok = nid()
                self.sessions[tok] = uid
                return tok
        return None

    def alive(self, token):
        return token in self.sessions

    def change_password(self, token, old, new, via="id"):
        """The person changes their own password: the other sessions end, this one stays, the person's audit
        record gets the two lines the server writes. The line holds the path as the client sent it (probed on
        Mattermost 12.1.0): ``via="id"`` is ``PUT /users/{id}/password``, ``via="me"`` is ``PUT /users/me/password``."""
        uid = self.sessions[token]
        if self.passwords.get(uid) != old:
            raise err("/users/password", 400, "api.user.update_password.incorrect.app_error")
        self.set_password(uid, new)
        self.sessions = {t: u for t, u in self.sessions.items() if u != uid or t == token}
        self.audits.setdefault(uid, []).extend(
            {"action": f"/api/v4/users/{uid if via == 'id' else 'me'}/password", "extra_info": x, "user_id": uid,
             "create_at": int(time.time() * 1000)} for x in ("completed", "attempted"))

    def token(self, uid):
        tid = nid()
        self.tokens[tid] = {"id": tid, "user_id": uid, "is_active": True}
        return tid

    def now(self):
        return time.time()
