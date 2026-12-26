// Web half of the ai-most plugin: the "Waiting for you" panel (spec: panel). Plain JS, no bundler, no imports:
// Mattermost loads this file as the bundle. A button with a counter in every channel header opens a right-hand panel
// with the open cards addressed to the person; a button pressed there is Mattermost's own post action on the card.
(function () {
    const React = window.React;
    const h = React.createElement;
    const ID = "ai-most";
    const root = () => (window.basename || "").replace(/\/$/, "");
    const push = (to) => {
        const bh = window.WebappUtils && window.WebappUtils.browserHistory;
        if (bh && bh.push) bh.push(to); else location.assign(root() + to);
    };

    // ── state: the list from /api/waiting, shared by the counter and the panel ──────────────────────────────────────
    let store = null;
    // sent: post id → {name, open}; open — the card was still listed after the reload that followed the press, so the
    // edge may have refused it: its answer is an ephemeral line in the card's channel, which the panel cannot see
    const state = {list: [], error: "", loaded: false, sent: {}};
    const subs = new Set();
    const emit = () => subs.forEach((f) => f());
    function useWaiting() {
        const [, tick] = React.useState(0);
        React.useEffect(() => {
            const f = () => tick((n) => n + 1);
            subs.add(f);
            return () => subs.delete(f);
        }, []);
        return state;
    }

    let loading = null;
    let again = false;
    // load: one request at a time; a reload asked for meanwhile runs once after it
    function load() {
        if (loading) { again = true; return loading; }
        loading = fetch(`${root()}/plugins/${ID}/api/waiting`, {credentials: "same-origin", headers: {"X-Requested-With": "XMLHttpRequest"}})
            .then(async (r) => {
                const body = await r.json().catch(() => null);
                if (!r.ok) throw new Error((body && body.error) || `HTTP ${r.status}`);
                state.list = Array.isArray(body) ? body : [];
                state.error = "";
                const listed = new Set(state.list.map((e) => e.post_id));
                for (const id of Object.keys(state.sent)) {
                    if (!listed.has(id)) delete state.sent[id];
                    else if (state.sent[id].answered) state.sent[id].open = true;
                }
            })
            .catch((e) => { state.error = String(e && e.message || e); })
            .then(() => {
                state.loaded = true;
                loading = null;
                emit();
                if (again) { again = false; load(); }
            });
        return loading;
    }

    function csrf() {
        const m = /(?:^|;\s*)MMCSRF=([^;]*)/.exec(document.cookie || "");
        return m ? decodeURIComponent(m[1]) : "";
    }

    // press: the same call Mattermost's own button makes in the thread — the edge receives it with the person's id
    function press(entry, button) {
        state.sent[entry.post_id] = {name: button.name, open: false, answered: false};
        emit();
        return fetch(`${root()}/api/v4/posts/${encodeURIComponent(entry.post_id)}/actions/${encodeURIComponent(button.id)}`, {
            method: "POST", credentials: "same-origin", body: "{}",
            headers: {"X-Requested-With": "XMLHttpRequest", "X-CSRF-Token": csrf(), "Content-Type": "application/json"},
        }).then((r) => {
            if (!r.ok) {
                delete state.sent[entry.post_id];
                state.error = `the press was not sent: HTTP ${r.status}`;
                emit();
            } else if (state.sent[entry.post_id]) {
                state.sent[entry.post_id].answered = true; // the server took it; the next reload tells if the card closed
            }
            setTimeout(load, 1500); // the websocket event normally comes first; this is the fallback
        }, (e) => {
            delete state.sent[entry.post_id];
            state.error = `the press was not sent: ${e}`;
            emit();
        });
    }

    function currentTeam() {
        try {
            const t = store.getState().entities.teams;
            return (t.teams[t.currentTeamId] || {}).name || "";
        } catch (e) {
            return "";
        }
    }
    const linkOf = (e) => `/${e.team || currentTeam()}/pl/${e.post_id}`;

    function age(ms) {
        const s = Math.max(0, (Date.now() - ms) / 1000);
        if (s < 60) return "just now";
        if (s < 3600) return `${Math.floor(s / 60)} min ago`;
        if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
        return `${Math.floor(s / 86400)} d ago`;
    }

    // Markdown the way Mattermost draws posts; plain text when the host does not expose its renderer
    function Md({text}) {
        const pu = window.PostUtils;
        if (!text) return null;
        if (pu && pu.formatText && pu.messageHtmlToComponent) {
            try {
                return h("div", {className: "post-message__text"},
                    pu.messageHtmlToComponent(pu.formatText(text, {atMentions: true, markdown: true}), false, {mentionHighlight: false}));
            } catch (e) { /* fall through */ }
        }
        return h("div", {style: {whiteSpace: "pre-wrap"}}, text);
    }

    const BUTTON_STYLE = {
        primary: {background: "var(--button-bg)", color: "var(--button-color)", border: "1px solid var(--button-bg)"},
        danger: {background: "var(--error-text)", color: "#fff", border: "1px solid var(--error-text)"},
    };

    function Entry({entry, sent}) {
        const where = entry.channel_type === "D" ? entry.channel : (entry.channel ? `~${entry.channel}` : "");
        return h("div", {"data-testid": "aimost-entry", style: {padding: "12px 16px", borderBottom: "1px solid rgba(var(--center-channel-color-rgb), 0.12)"}},
            h("div", {style: {display: "flex", gap: 8, alignItems: "baseline", flexWrap: "wrap", marginBottom: 6}},
                h("strong", null, entry.agent || "?"),
                h("span", {style: {opacity: 0.64, fontSize: 12}}, age(entry.create_at)),
                where && h("span", {style: {opacity: 0.64, fontSize: 12}}, where),
                h("a", {href: root() + linkOf(entry), style: {marginLeft: "auto", fontSize: 12},
                    onClick: (ev) => { ev.preventDefault(); push(linkOf(entry)); }}, "→ to the card")),
            h(Md, {text: entry.message}),
            (entry.attachments || []).map((att, i) => h("div", {key: i, style: {borderLeft: "3px solid rgba(var(--center-channel-color-rgb), 0.24)", padding: "4px 0 4px 10px", margin: "8px 0"}},
                att.title && h("div", {style: {fontWeight: 600}}, att.title),
                h(Md, {text: att.text}),
                (att.buttons || []).length > 0 && h("div", {style: {display: "flex", flexWrap: "wrap", gap: 6, marginTop: 6}},
                    att.buttons.map((b) => h("button", {
                        key: b.id, className: "btn btn-sm btn-tertiary", disabled: !!(sent && !sent.open),
                        style: BUTTON_STYLE[b.style] || {}, onClick: () => press(entry, b)}, b.name))))),
            sent && !sent.open && h("div", {style: {fontSize: 12, opacity: 0.72, marginTop: 4}}, `sent: ${sent.name}`),
            sent && sent.open && entry.choosing && h("div", {style: {fontSize: 12, opacity: 0.72, marginTop: 4}},
                `choice saved: ${sent.name} — send the answers on the card`),
            sent && sent.open && !entry.choosing && h("div", {style: {marginTop: 6, padding: "6px 8px", borderRadius: 4,
                background: "rgba(var(--center-channel-color-rgb), 0.08)"}},
                `sent: ${sent.name} — the card is still open; the edge's answer is in the card's channel `,
                h("a", {href: root() + linkOf(entry), style: {fontWeight: 600},
                    onClick: (ev) => { ev.preventDefault(); push(linkOf(entry)); }}, "→ to the card")));
    }

    function Panel() {
        const s = useWaiting();
        const [, tick] = React.useState(0);
        React.useEffect(() => {
            load();
            const t = setInterval(() => tick((n) => n + 1), 60000); // the ages move on
            return () => clearInterval(t);
        }, []);
        return h("div", {style: {height: "100%", overflowY: "auto"}},
            s.error && h("div", {style: {padding: "8px 16px", color: "var(--error-text)"}}, s.error),
            !s.loaded ? h("div", {style: {padding: 16, opacity: 0.64}}, "Loading…")
                : s.list.length === 0 ? h("div", {style: {padding: 16, opacity: 0.64}}, "Nothing waits for you")
                    : s.list.map((e) => h(Entry, {key: e.post_id, entry: e, sent: s.sent[e.post_id]})));
    }

    // the counter: in the channel header, or in the App Bar where Mattermost 10+ puts header buttons (a small white
    // round slot) — so the colours are explicit and a non-zero count replaces the bell
    function HeaderIcon() {
        const s = useWaiting();
        const n = s.list.length;
        const box = {display: "inline-flex", alignItems: "center", justifyContent: "center", minWidth: 20, height: 20,
            color: "var(--button-bg, #1c58d9)"};
        return h("span", {style: box, "data-testid": "aimost-counter", title: `Waiting for you: ${n}`},
            n > 0 ? h("span", {style: {fontSize: 12, fontWeight: 700, lineHeight: "20px", padding: "0 5px", borderRadius: 10,
                background: "var(--mention-bg, #ffffff)", color: "var(--mention-color, #145dbf)",
                border: "1px solid currentColor"}}, n > 99 ? "99+" : String(n))
                : h("i", {className: "icon icon-bell-outline", style: {color: "inherit", fontSize: 18}}));
    }

    class Plugin {
        initialize(registry, reduxStore) {
            store = reduxStore;
            const rhs = registry.registerRightHandSidebarComponent({component: Panel, title: "Waiting for you"}) ||
                registry.registerRightHandSidebarComponent(Panel, "Waiting for you");
            registry.registerChannelHeaderButtonAction(h(HeaderIcon),
                () => { if (rhs && rhs.toggleRHSPlugin) store.dispatch(rhs.toggleRHSPlugin); },
                "Waiting for you", "Waiting for you");
            registry.registerWebSocketEventHandler(`custom_${ID}_waiting_changed`, () => load());
            if (registry.registerReconnectHandler) registry.registerReconnectHandler(() => load());
            load();
        }
    }

    window.__aimostPanelTest = {age, linkOf, state, load};
    window.registerPlugin(ID, new Plugin());
})();
