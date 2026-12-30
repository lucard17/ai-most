package main

import (
	"net/http"
	"strings"

	"github.com/mattermost/mattermost/server/public/model"
)

// cardRules: what makes a post a card on this server — the edge account's id and the props prefix (spec: panel, "Only
// the edge account's posts are cards"; the bridge's rule is attest.card_of).
type cardRules struct {
	edgeID string
	prefix string
}

func (r cardRules) prop(post *model.Post, name string) any {
	return post.GetProp(r.prefix + "_" + name)
}

// card is what the index keeps of an open card.
type card struct {
	Kind  string   // "ask" or "confirm"
	Agent string   // the label of the session that asked
	To    []string // the addressees' logins
}

// cardOf returns the card the post is, or false: the author is the edge account and the props carry
// <prefix>_card with kind ask or confirm and a non-empty requester. The same props on any other author's post are an
// ordinary post's.
func (r cardRules) cardOf(post *model.Post) (card, bool) {
	if post == nil || r.edgeID == "" || post.UserId != r.edgeID {
		return card{}, false
	}
	meta, ok := r.prop(post, "card").(map[string]any)
	if !ok {
		return card{}, false
	}
	kind, _ := meta["kind"].(string)
	requester, _ := meta["requester"].(string)
	if (kind != "ask" && kind != "confirm") || requester == "" {
		return card{}, false
	}
	agent, _ := post.GetProp("agent").(string)
	if agent == "" {
		agent, _ = meta["agent"].(string)
	}
	c := card{Kind: kind, Agent: agent}
	if kind == "ask" {
		ask, _ := r.prop(post, "ask").(map[string]any)
		c.To = strings_(ask["to"])
	} else {
		c.To = confirmTo(post)
	}
	return c, true
}

// open: the card is open (spec: panel, "A card leaves the panel when it closes").
//
//	question      no <prefix>_cancelled, no <prefix>_declined, no <prefix>_answered, fewer <prefix>_answers than
//	              <prefix>_ask.parts (the rule of askstore.ask_state); the choices of a question of several parts are not answers
//	confirmation  no <prefix>_confirm, no <prefix>_closed, at least one button
//	any           not deleted
func (r cardRules) open(post *model.Post, c card) bool {
	if post.DeleteAt != 0 {
		return false
	}
	if c.Kind == "ask" {
		if truthy(r.prop(post, "cancelled")) || truthy(r.prop(post, "declined")) || truthy(r.prop(post, "answered")) {
			return false
		}
		ask, _ := r.prop(post, "ask").(map[string]any)
		parts, _ := ask["parts"].([]any)
		answers, _ := r.prop(post, "answers").(map[string]any)
		return !(len(parts) > 0 && len(answers) >= len(parts))
	}
	if truthy(r.prop(post, "confirm")) || truthy(r.prop(post, "closed")) {
		return false
	}
	for _, att := range post.Attachments() {
		if len(att.Actions) > 0 {
			return true
		}
	}
	return false
}

// openCard: the post is an open card.
func (r cardRules) openCard(post *model.Post) (card, bool) {
	c, ok := r.cardOf(post)
	if !ok || !r.open(post, c) {
		return card{}, false
	}
	return c, true
}

// choosing: a question of several parts whose buttons are all the edge's — a press is a choice until "Send answers"
// (questions.choosing).
func (r cardRules) choosing(post *model.Post) bool {
	ask, _ := r.prop(post, "ask").(map[string]any)
	parts, _ := ask["parts"].([]any)
	if len(parts) < 2 || truthy(ask["sink"]) {
		return false
	}
	for _, x := range parts {
		if part, ok := x.(map[string]any); ok && truthy(part["actions"]) {
			return false
		}
	}
	return true
}

// addressed: the login is among the addressees — case-insensitive, a leading "@" ignored on both sides.
func addressed(to []string, login string) bool {
	login = trimAt(login)
	for _, x := range to {
		if login != "" && strings.EqualFold(trimAt(x), login) {
			return true
		}
	}
	return false
}

// notFound: the server says the post is gone (404); any other error is a failed read, not a deletion.
func notFound(err *model.AppError) bool { return err != nil && err.StatusCode == http.StatusNotFound }

// confirmTo: the addressees of a confirmation — the `to` its own buttons carry in their context, the list the edge
// checks at the press.
func confirmTo(post *model.Post) []string {
	seen := map[string]bool{}
	out := []string{}
	for _, att := range post.Attachments() {
		for _, a := range att.Actions {
			if a == nil || a.Integration == nil {
				continue
			}
			for _, login := range strings_(a.Integration.Context["to"]) {
				if !seen[login] {
					seen[login] = true
					out = append(out, login)
				}
			}
		}
	}
	return out
}

// strings_: the strings of a JSON list (anything else is skipped), without a leading "@".
func strings_(v any) []string {
	out := []string{}
	switch xs := v.(type) {
	case []any:
		for _, x := range xs {
			if s, ok := x.(string); ok && s != "" {
				out = append(out, trimAt(s))
			}
		}
	case []string:
		for _, s := range xs {
			if s != "" {
				out = append(out, trimAt(s))
			}
		}
	}
	return out
}

func trimAt(s string) string {
	if len(s) > 0 && s[0] == '@' {
		return s[1:]
	}
	return s
}

// truthy: what Python's bool() says of a JSON value — the edge marks a state with a non-empty value.
func truthy(v any) bool {
	switch x := v.(type) {
	case nil:
		return false
	case bool:
		return x
	case string:
		return x != ""
	case float64:
		return x != 0
	case int:
		return x != 0
	case int64:
		return x != 0
	case map[string]any:
		return len(x) > 0
	case []any:
		return len(x) > 0
	}
	return true
}
