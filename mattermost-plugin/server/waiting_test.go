package main

import (
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/mattermost/mattermost/server/public/model"
	"github.com/mattermost/mattermost/server/public/plugin"
)

// panel: "The panel lists the open cards addressed to the person who looks" — a question to owner in the direct
// message is listed for owner with its agent label and buttons, and owner is told the list changed.
func TestWaitingForAddressee(t *testing.T) {
	p, a := world(t)
	card := question(dmID, botID, "deployer", []string{"owner"}, []string{"now", "tonight"})
	posted(p, a, card)
	got := waiting(t, p, ownerID)
	if len(got) != 1 {
		t.Fatalf("owner's list: %d entries, want 1", len(got))
	}
	e := got[0]
	if e.PostID != card.Id || e.Agent != "deployer" || e.Kind != "ask" || e.ChannelID != dmID {
		t.Errorf("entry = %+v", e)
	}
	if e.Channel != "@deployer" {
		t.Errorf("a direct message is named by the other person: %q", e.Channel)
	}
	if len(e.Attachments) != 1 || len(e.Attachments[0].Buttons) != 2 || e.Attachments[0].Buttons[0].ID != "p1o1" ||
		e.Attachments[0].Buttons[1].Name != "tonight" || e.Attachments[0].Text != "what now?" {
		t.Errorf("attachments = %+v", e.Attachments)
	}
	if !hasEvent(a, ownerID) {
		t.Errorf("owner was not told the list changed: %v", a.events)
	}
}

// the web half never receives a button's hidden context (the signature stays on the server).
func TestNoContextInTheAnswer(t *testing.T) {
	p, a := world(t)
	posted(p, a, question(dmID, botID, "deployer", []string{"owner"}, []string{"yes"}))
	r := httptest.NewRequest(http.MethodGet, "/api/waiting", nil)
	r.Header.Set("Mattermost-User-Id", ownerID)
	w := httptest.NewRecorder()
	p.ServeHTTP(&plugin.Context{}, w, r)
	for _, secret := range []string{"secret-signature", "csig", "integration", "edge:8767"} {
		if strings.Contains(w.Body.String(), secret) {
			t.Errorf("the answer carries %q: %s", secret, w.Body.String())
		}
	}
}

func TestWithoutUser(t *testing.T) {
	p, _ := world(t)
	r := httptest.NewRequest(http.MethodGet, "/api/waiting", nil)
	w := httptest.NewRecorder()
	p.ServeHTTP(&plugin.Context{}, w, r)
	if w.Code != http.StatusUnauthorized {
		t.Errorf("no Mattermost-User-Id: %d, want 401", w.Code)
	}
}

// panel: a mirror card of a terminal question — asked through the relay, addressed to the owner — is listed.
func TestMirrorCardListed(t *testing.T) {
	p, a := world(t)
	card := question(dmID, relayID, "ops", []string{"owner"}, []string{"now", "tonight"})
	card.Message = "@owner 🗂 for @relay\n❓ asked in the terminal of session ops — a press here reaches the session when its dialog closes"
	posted(p, a, card)
	got := waiting(t, p, ownerID)
	if len(got) != 1 || got[0].Agent != "ops" {
		t.Fatalf("owner's list = %+v, want the mirror card", got)
	}
}

// panel: someone else's card is neither listed nor counted.
func TestOtherAddresseeHidden(t *testing.T) {
	p, a := world(t)
	posted(p, a, question(agentsID, botID, "deployer", []string{"colleague"}, []string{"yes", "no"}))
	if got := waiting(t, p, ownerID); len(got) != 0 {
		t.Errorf("owner sees colleague's card: %+v", got)
	}
	if got := waiting(t, p, colleagueID); len(got) != 1 {
		t.Errorf("colleague's list: %d, want 1", len(got))
	}
	if hasEvent(a, ownerID) {
		t.Errorf("owner was told about colleague's card")
	}
}

// panel: a card in a channel the addressee left is not listed.
func TestNonMemberHidden(t *testing.T) {
	p, a := world(t)
	posted(p, a, question(agentsID, botID, "deployer", []string{"owner"}, []string{"yes"}))
	delete(a.members[agentsID], ownerID)
	if got := waiting(t, p, ownerID); len(got) != 0 {
		t.Errorf("owner left the channel and still sees: %+v", got)
	}
}

// panel: "Only the edge account's posts are cards" — a bot's post with a card's props is ignored.
func TestForeignAuthorIgnored(t *testing.T) {
	p, a := world(t)
	fake := question(dmID, botID, "deployer", []string{"owner"}, []string{"yes"})
	fake.UserId = botID
	posted(p, a, fake)
	if got := waiting(t, p, ownerID); len(got) != 0 {
		t.Errorf("a bot's imitation is listed: %+v", got)
	}
	noRequester := question(dmID, "", "deployer", []string{"owner"}, []string{"yes"})
	posted(p, a, noRequester)
	if got := waiting(t, p, ownerID); len(got) != 0 {
		t.Errorf("a card without a requester is listed: %+v", got)
	}
}

// panel: the prefix of the settings is the one read; the default prefix is then foreign.
func TestPrefixSetting(t *testing.T) {
	p, a := world(t)
	a.config["PropsPrefix"] = "chat"
	if err := p.loadConfig(); err != nil {
		t.Fatal(err)
	}
	posted(p, a, question(dmID, botID, "deployer", []string{"owner"}, []string{"yes"}))
	if got := waiting(t, p, ownerID); len(got) != 0 {
		t.Errorf("aimost_ props read under the prefix chat: %+v", got)
	}
	card := question(dmID, botID, "deployer", []string{"owner"}, []string{"yes"})
	renamed := model.StringInterface{}
	for k, v := range card.Props {
		if len(k) > 7 && k[:7] == "aimost_" {
			k = "chat_" + k[7:]
		}
		renamed[k] = v
	}
	card.Props = renamed
	posted(p, a, card)
	if got := waiting(t, p, ownerID); len(got) != 1 {
		t.Errorf("chat_ props: %d listed, want 1", len(got))
	}
	a.config["PropsPrefix"] = "Bad-Prefix"
	if err := p.loadConfig(); err == nil {
		t.Errorf("a prefix outside [a-z][a-z0-9]{0,15} is accepted")
	}
}

// panel: a confirmation is addressed to the `to` of its buttons' context.
func TestConfirmationAddressees(t *testing.T) {
	p, a := world(t)
	posted(p, a, confirmation(agentsID, []string{"owner"}))
	got := waiting(t, p, ownerID)
	if len(got) != 1 || got[0].Kind != "confirm" || len(got[0].Attachments[0].Buttons) != 2 ||
		got[0].Attachments[0].Buttons[0].Style != "primary" {
		t.Fatalf("owner's list = %+v", got)
	}
	if len(waiting(t, p, colleagueID)) != 0 {
		t.Errorf("colleague sees a confirmation for owner")
	}
}

// panel: "A card leaves the panel when it closes" — each closed state removes the card, an open one stays.
func TestClosedStates(t *testing.T) {
	type tc struct {
		name   string
		make   func() *model.Post
		change func(*model.Post)
		open   bool
	}
	q1 := func() *model.Post { return question(dmID, botID, "deployer", []string{"owner"}, []string{"a", "b"}) }
	q2 := func() *model.Post {
		return question(dmID, botID, "deployer", []string{"owner"}, []string{"a", "b"}, []string{"c", "d"})
	}
	cf := func() *model.Post { return confirmation(dmID, []string{"owner"}) }
	cases := []tc{
		{"question cancelled", q1, func(x *model.Post) { x.AddProp("aimost_cancelled", map[string]any{"why": "x"}) }, false},
		{"question declined", q1, func(x *model.Post) { x.AddProp("aimost_declined", map[string]any{"by": "owner"}) }, false},
		{"question answered in the terminal", q1, func(x *model.Post) {
			x.AddProp("aimost_answered", map[string]any{"where": "terminal", "answer": "a"})
		}, false},
		{"question answered", q1, func(x *model.Post) {
			x.AddProp("aimost_answers", map[string]any{"1": map[string]any{"option": 1, "by": "owner"}})
		}, false},
		{"one of two answered", q2, func(x *model.Post) {
			x.AddProp("aimost_answers", map[string]any{"1": map[string]any{"option": 1, "by": "owner"}})
		}, true},
		{"choices not sent", q2, func(x *model.Post) {
			x.AddProp("aimost_choices", map[string]any{"1": map[string]any{"option": 1}, "2": map[string]any{"option": 2}})
		}, true},
		{"both answered", q2, func(x *model.Post) {
			x.AddProp("aimost_answers", map[string]any{"1": map[string]any{"option": 1}, "2": map[string]any{"option": 2}})
		}, false},
		{"confirmation done", cf, func(x *model.Post) {
			x.AddProp("aimost_confirm", map[string]any{"answer": "yes"})
		}, false},
		{"confirmation closed", cf, func(x *model.Post) {
			x.AddProp("aimost_closed", map[string]any{"outcome": "expired"})
		}, false},
		{"confirmation without buttons", cf, func(x *model.Post) { x.AddProp("attachments", []any{}) }, false},
		{"deleted", q1, func(x *model.Post) { x.DeleteAt = 5 }, false},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			p, a := world(t)
			card := c.make()
			posted(p, a, card)
			if len(waiting(t, p, ownerID)) != 1 {
				t.Fatalf("not listed before the change")
			}
			a.events = nil
			next := clone(card)
			c.change(next)
			if next.DeleteAt != 0 {
				a.posts[next.Id] = next
				p.MessageHasBeenDeleted(&plugin.Context{}, next)
			} else {
				updated(p, a, next)
			}
			got := waiting(t, p, ownerID)
			if c.open && len(got) != 1 || !c.open && len(got) != 0 {
				t.Errorf("listed %d, want open=%v", len(got), c.open)
			}
			if !c.open && p.indexed(card.Id) {
				t.Errorf("a closed card stays in the index")
			}
			if !hasEvent(a, ownerID) {
				t.Errorf("owner was not told: %v", a.events)
			}
		})
	}
}

// the index survives a writer in between: compare-and-set loses, the retry wins.
func TestIndexRetriesCompareAndSet(t *testing.T) {
	p, a := world(t)
	a.casFails = 2
	posted(p, a, question(dmID, botID, "deployer", []string{"owner"}, []string{"yes"}))
	if len(waiting(t, p, ownerID)) != 1 {
		t.Errorf("the card was lost after two lost compare-and-set rounds")
	}
}

// the route answers the oldest first.
func TestOldestFirst(t *testing.T) {
	p, a := world(t)
	newer := question(dmID, botID, "deployer", []string{"owner"}, []string{"yes"})
	older := question(agentsID, botID, "deployer", []string{"owner"}, []string{"yes"})
	older.CreateAt = newer.CreateAt - 1000
	posted(p, a, newer)
	posted(p, a, older)
	got := waiting(t, p, ownerID)
	if len(got) != 2 || got[0].PostID != older.Id || got[0].Team != "it" || got[1].Team != "" {
		t.Errorf("order = %+v", got)
	}
}

// panel: "a card from before the activation" — the backfill searches the edge account's posts day by day and
// indexes the open cards; a hook-indexed card that closed meanwhile is dropped.
func TestBackfill(t *testing.T) {
	p, a := world(t)
	old := question(dmID, botID, "deployer", []string{"owner"}, []string{"yes"})
	old.CreateAt = time.Now().Add(-26 * time.Hour).UnixMilli()
	a.posts[old.Id] = old // posted while the plugin was off: no hook
	gone := question(dmID, botID, "deployer", []string{"owner"}, []string{"yes"})
	posted(p, a, gone)
	gone2 := clone(gone)
	gone2.AddProp("aimost_cancelled", map[string]any{"why": "x"})
	a.posts[gone.Id] = gone2 // closed while the plugin was off
	p.backfill()
	got := waiting(t, p, ownerID)
	if len(got) != 1 || got[0].PostID != old.Id {
		t.Errorf("after the backfill: %+v", got)
	}
	if p.indexed(gone.Id) {
		t.Errorf("a card closed while the plugin was off stays in the index")
	}
	if len(a.searches) < 14 || a.searches[0].FromUsers[0] != "edge" || a.searchTeams[0] != "" {
		t.Errorf("searches = %d, first %+v in team %q", len(a.searches), a.searches[0], a.searchTeams[0])
	}
}

// a day full of the edge's press records is searched again without them, so the day's card is still found.
func TestBackfillBusyDay(t *testing.T) {
	p, a := world(t)
	day := time.Now().Add(-26 * time.Hour).UnixMilli()
	for i := 0; i < 120; i++ {
		rec := &model.Post{Id: "rec" + itoa(i), UserId: edgeID, ChannelId: dmID, CreateAt: day + int64(i),
			Message: "🔒 press recorded: @owner · answer"}
		a.posts[rec.Id] = rec
	}
	card := question(dmID, botID, "deployer", []string{"owner"}, []string{"yes"})
	card.CreateAt = day - 1
	a.posts[card.Id] = card
	p.backfill()
	if got := waiting(t, p, ownerID); len(got) != 1 {
		t.Errorf("the card of a busy day: %d listed", len(got))
	}
}

func hasEvent(a *fakeAPI, uid string) bool {
	for _, e := range a.events {
		if e.user == uid && e.event == "waiting_changed" {
			return true
		}
	}
	return false
}

// stripped: the post as a post hook may see it — Mattermost strips the buttons' integrations from the shared post
// object before the hook runs; the server keeps them.
func stripped(post *model.Post) *model.Post {
	c := clone(post)
	atts := []any{}
	for _, att := range c.Attachments() {
		acts := []any{}
		for _, a := range att.Actions {
			acts = append(acts, map[string]any{"id": a.Id, "name": a.Name, "style": a.Style})
		}
		atts = append(atts, map[string]any{"title": att.Title, "text": att.Text, "actions": acts})
	}
	c.AddProp("attachments", atts)
	return c
}

// a confirmation whose hook copy lost the button contexts is still addressed by the post the server keeps.
func TestConfirmationFromStrippedHookPost(t *testing.T) {
	p, a := world(t)
	card := confirmation(agentsID, []string{"owner"})
	a.posts[card.Id] = card
	p.MessageHasBeenPosted(&plugin.Context{}, stripped(card))
	if got := waiting(t, p, ownerID); len(got) != 1 {
		t.Fatalf("owner's list after a stripped hook post: %d, want 1", len(got))
	}
	if !hasEvent(a, ownerID) {
		t.Errorf("owner was not told")
	}
}

// a card redrawn with other addressees is shown by the card as it is now, not by the list the index kept.
func TestAddresseesReadFromTheCardNow(t *testing.T) {
	p, a := world(t)
	card := question(agentsID, botID, "deployer", []string{"owner"}, []string{"yes"})
	posted(p, a, card)
	now := clone(card)
	now.AddProp("aimost_ask", map[string]any{"to": []any{"colleague"}, "parts": []any{map[string]any{"title": "x"}}})
	a.posts[card.Id] = now // the hook for the redraw has not come yet
	if got := waiting(t, p, ownerID); len(got) != 0 {
		t.Errorf("owner still sees a card now addressed to colleague: %+v", got)
	}
}

// a closed card the list meets (its hook came out of order) leaves the index.
func TestListDropsClosedCards(t *testing.T) {
	p, a := world(t)
	card := question(dmID, botID, "deployer", []string{"owner"}, []string{"yes"})
	posted(p, a, card)
	closed := clone(card)
	closed.AddProp("aimost_cancelled", map[string]any{"why": "x"})
	a.posts[card.Id] = closed
	if got := waiting(t, p, ownerID); len(got) != 0 {
		t.Fatalf("listed a closed card")
	}
	if p.indexed(card.Id) {
		t.Errorf("the closed card stays in the index")
	}
}

// a settings save that changes nothing the index depends on does not rebuild it; a new edge account does.
func TestConfigChangeRebuildsOnlyOnChange(t *testing.T) {
	p, a := world(t)
	if p.configChanged() {
		t.Fatalf("a fresh load reports a change on the next call")
	}
	if err := p.OnConfigurationChange(); err != nil {
		t.Fatal(err)
	}
	if p.configChanged() {
		t.Errorf("the same settings count as a change")
	}
	a.addUser("edge2idxxxxxxxxxxxxxxxxxxx", "edge2", false)
	a.config["EdgeAccount"] = "edge2"
	if err := p.loadConfig(); err != nil {
		t.Fatal(err)
	}
	if !p.configChanged() {
		t.Errorf("a new edge account is not a change")
	}
}

// a server error on reading a card is not its deletion: the card stays in the index for the next read.
func TestTransientReadKeepsTheCard(t *testing.T) {
	p, a := world(t)
	card := question(dmID, botID, "deployer", []string{"owner"}, []string{"yes"})
	posted(p, a, card)
	a.readFails = true
	p.MessageHasBeenUpdated(&plugin.Context{}, card, card)
	waiting(t, p, ownerID)
	p.backfill()
	if !p.indexed(card.Id) {
		t.Fatalf("a read error dropped an open card from the index")
	}
	a.readFails = false
	if got := waiting(t, p, ownerID); len(got) != 1 {
		t.Errorf("after the error passed: %d listed, want 1", len(got))
	}
}

// the edge keeps logins as they were given: "@Owner" addresses owner.
func TestAddresseeLoginCaseAndAt(t *testing.T) {
	p, a := world(t)
	posted(p, a, question(dmID, botID, "deployer", []string{"@Owner"}, []string{"yes"}))
	if got := waiting(t, p, ownerID); len(got) != 1 {
		t.Errorf("a card for @Owner: %d listed for owner, want 1", len(got))
	}
}

// a question of several parts drawn by the edge is marked choosing: a press there is a choice, not an answer.
func TestChoosingFlag(t *testing.T) {
	p, a := world(t)
	posted(p, a, question(dmID, botID, "deployer", []string{"owner"}, []string{"a"}, []string{"b"}))
	posted(p, a, question(agentsID, botID, "deployer", []string{"owner"}, []string{"a"}))
	got := waiting(t, p, ownerID)
	if len(got) != 2 || !got[0].Choosing || got[1].Choosing {
		t.Errorf("choosing flags = %v, %v", len(got) > 0 && got[0].Choosing, len(got) > 1 && got[1].Choosing)
	}
}
