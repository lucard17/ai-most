package main

import (
	"encoding/json"
	"fmt"
	"net/http"
	"sort"
	"strings"

	"github.com/mattermost/mattermost/server/public/model"
	"github.com/mattermost/mattermost/server/public/plugin"
)

// waitingEntry is one card in the answer of GET /api/waiting.
type waitingEntry struct {
	PostID      string       `json:"post_id"`
	ChannelID   string       `json:"channel_id"`
	Channel     string       `json:"channel"`      // the display name; a direct message — "@<the other person>"
	ChannelType string       `json:"channel_type"` // O, P, D or G
	Team        string       `json:"team"`         // the team's name; "" for a direct or group message
	RootID      string       `json:"root_id"`      // the thread the card is in; "" — it starts its own
	CreateAt    int64        `json:"create_at"`    // ms
	Kind        string       `json:"kind"`         // ask or confirm
	Agent       string       `json:"agent"`        // the label of the session that asked
	Message     string       `json:"message"`      // the card's text
	Attachments []attachment `json:"attachments"`  // the card's attachments: where a question's parts live
	Answered    int          `json:"answered,omitempty"`
	Choosing    bool         `json:"choosing,omitempty"` // several parts: a press is a choice until "Send answers"
}

// attachment: what the panel shows of one attachment — never the buttons' integration (URL and signed context).
type attachment struct {
	Title   string   `json:"title,omitempty"`
	Text    string   `json:"text,omitempty"`
	Buttons []button `json:"buttons,omitempty"`
}

type button struct {
	ID    string `json:"id"`
	Name  string `json:"name"`
	Style string `json:"style,omitempty"`
}

// ServeHTTP routes the plugin's own addresses; Mattermost has already stripped /plugins/ai-most from the path and set
// Mattermost-User-Id for a signed-in caller.
//
//	GET /api/waiting   [waitingEntry]   the open cards addressed to the caller in channels they belong to, oldest first
func (p *Plugin) ServeHTTP(_ *plugin.Context, w http.ResponseWriter, r *http.Request) {
	defer func() {
		if v := recover(); v != nil && p.API != nil {
			p.API.LogError("ai-most: request panicked", "path", r.URL.Path, "panic", fmt.Sprint(v))
		}
	}()
	uid := r.Header.Get("Mattermost-User-Id")
	if uid == "" {
		http.Error(w, "", http.StatusUnauthorized)
		return
	}
	switch {
	case r.URL.Path == "/api/waiting" && r.Method == http.MethodGet:
		writeJSON(w, http.StatusOK, p.waitingFor(uid))
	default:
		http.NotFound(w, r)
	}
}

func writeJSON(w http.ResponseWriter, code int, v any) {
	if h := w.Header(); h != nil {
		h.Set("Content-Type", "application/json")
		h.Set("Cache-Control", "no-store")
	}
	w.WriteHeader(code)
	_ = json.NewEncoder(w).Encode(v)
}

// waitingFor: the caller's open cards. The index names the candidates; each is read from the server again, so a card
// that closed a moment ago is not shown (and leaves the index), the addressees are those the card names now, and the
// membership is checked now.
func (p *Plugin) waitingFor(uid string) []waitingEntry {
	r := p.rules()
	idx, _ := p.load()
	login := ""
	if u, err := p.API.GetUser(uid); err == nil && u != nil {
		login = u.Username
	}
	member := map[string]bool{}
	out := []waitingEntry{}
	var closed []string
	for id, e := range idx {
		if !contains(e.To, uid) {
			continue
		}
		in, known := member[e.Channel]
		if !known {
			_, err := p.API.GetChannelMember(e.Channel, uid)
			in = err == nil
			member[e.Channel] = in
		}
		if !in {
			continue
		}
		post, err := p.API.GetPost(id)
		if notFound(err) {
			closed = append(closed, id) // deleted: its hook was missed or came out of order
			continue
		}
		if err != nil || post == nil {
			continue // a failed read: not shown now, kept in the index
		}
		c, ok := r.openCard(post)
		if !ok {
			closed = append(closed, id)
			continue
		}
		if !addressed(c.To, login) { // the card as it is now names the addressees
			continue
		}
		we := waitingEntry{PostID: post.Id, ChannelID: post.ChannelId, RootID: post.RootId, CreateAt: post.CreateAt,
			Kind: c.Kind, Agent: c.Agent, Message: post.Message, Attachments: attachmentsOf(post),
			Choosing: c.Kind == "ask" && r.choosing(post)}
		if answers, ok := r.prop(post, "answers").(map[string]any); ok {
			we.Answered = len(answers)
		}
		p.describeChannel(&we, uid)
		out = append(out, we)
	}
	for _, id := range closed {
		var tell []string
		p.drop(id, &tell) // the index only; no post is written
	}
	sort.Slice(out, func(i, j int) bool {
		if out[i].CreateAt != out[j].CreateAt {
			return out[i].CreateAt < out[j].CreateAt
		}
		return out[i].PostID < out[j].PostID
	})
	return out
}

// describeChannel: the channel's name as the person knows it, and its team's name for the link.
func (p *Plugin) describeChannel(we *waitingEntry, uid string) {
	ch, err := p.API.GetChannel(we.ChannelID)
	if err != nil || ch == nil {
		return
	}
	we.ChannelType = string(ch.Type)
	we.Channel = ch.DisplayName
	if ch.Type == model.ChannelTypeDirect {
		other := uid
		for _, x := range strings.Split(ch.Name, "__") {
			if x != uid {
				other = x
			}
		}
		if u, err := p.API.GetUser(other); err == nil && u != nil {
			we.Channel = "@" + u.Username
		}
	}
	if ch.TeamId != "" {
		if t, err := p.API.GetTeam(ch.TeamId); err == nil && t != nil {
			we.Team = t.Name
		}
	}
}

// attachmentsOf: titles, texts and buttons (id, name, style) — the integration stays on the server.
func attachmentsOf(post *model.Post) []attachment {
	out := []attachment{}
	for _, att := range post.Attachments() {
		a := attachment{Title: att.Title, Text: att.Text}
		for _, act := range att.Actions {
			if act == nil || act.Id == "" {
				continue
			}
			a.Buttons = append(a.Buttons, button{ID: act.Id, Name: act.Name, Style: act.Style})
		}
		if a.Title == "" && a.Text == "" && len(a.Buttons) == 0 {
			continue
		}
		out = append(out, a)
	}
	return out
}

func contains(xs []string, x string) bool {
	for _, y := range xs {
		if y == x {
			return true
		}
	}
	return false
}
