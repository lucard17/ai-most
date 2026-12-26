package main

import (
	"bytes"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"sort"
	"strconv"
	"strings"
	"sync"
	"testing"

	"github.com/mattermost/mattermost/server/public/model"
	"github.com/mattermost/mattermost/server/public/plugin"
)

// fakeAPI is a hand-written plugin API over an in-memory server: users, channels with members, posts, teams and the
// key-value store. Every other method of the embedded (nil) plugin.API panics when called, so an unexpected API call
// fails the test. No testify and no plugintest: the test build then never reaches github.com/stretchr/objx.
type fakeAPI struct {
	plugin.API

	mu          sync.Mutex
	users       map[string]*model.User    // by id
	channels    map[string]*model.Channel // by id
	members     map[string]map[string]bool
	posts       map[string]*model.Post
	teams       map[string]*model.Team
	kv          map[string][]byte
	events      []sentEvent
	searches    []*model.SearchParams
	searchTeams []string
	config      map[string]any
	casFails    int  // the next CAS calls that lose to a writer in between
	readFails   bool // GetPost answers a server error, not "not found"
}

type sentEvent struct{ event, user string }

func newFakeAPI() *fakeAPI {
	return &fakeAPI{users: map[string]*model.User{}, channels: map[string]*model.Channel{},
		members: map[string]map[string]bool{}, posts: map[string]*model.Post{}, teams: map[string]*model.Team{},
		kv: map[string][]byte{}, config: map[string]any{}}
}

func (a *fakeAPI) addUser(id, login string, bot bool) {
	a.users[id] = &model.User{Id: id, Username: login, IsBot: bot}
}

func (a *fakeAPI) addChannel(id, team, typ, display string, members ...string) {
	a.channels[id] = &model.Channel{Id: id, TeamId: team, Type: model.ChannelType(typ), DisplayName: display,
		Name: id}
	a.members[id] = map[string]bool{}
	for _, m := range members {
		a.members[id][m] = true
	}
}

func (a *fakeAPI) LoadPluginConfiguration(dest any) error {
	b, _ := json.Marshal(a.config)
	return json.Unmarshal(b, dest)
}

func (a *fakeAPI) GetUser(id string) (*model.User, *model.AppError) {
	if u, ok := a.users[id]; ok {
		return u, nil
	}
	return nil, model.NewAppError("GetUser", "not found", nil, "", http.StatusNotFound)
}

func (a *fakeAPI) GetUserByUsername(name string) (*model.User, *model.AppError) {
	for _, u := range a.users {
		if u.Username == name {
			return u, nil
		}
	}
	return nil, model.NewAppError("GetUserByUsername", "not found", nil, "", http.StatusNotFound)
}

func (a *fakeAPI) GetChannel(id string) (*model.Channel, *model.AppError) {
	if c, ok := a.channels[id]; ok {
		return c, nil
	}
	return nil, model.NewAppError("GetChannel", "not found", nil, "", http.StatusNotFound)
}

func (a *fakeAPI) GetChannelMember(channelID, userID string) (*model.ChannelMember, *model.AppError) {
	if a.members[channelID][userID] {
		return &model.ChannelMember{ChannelId: channelID, UserId: userID}, nil
	}
	return nil, model.NewAppError("GetChannelMember", "not found", nil, "", http.StatusNotFound)
}

func (a *fakeAPI) GetTeam(id string) (*model.Team, *model.AppError) {
	if t, ok := a.teams[id]; ok {
		return t, nil
	}
	return nil, model.NewAppError("GetTeam", "not found", nil, "", http.StatusNotFound)
}

func (a *fakeAPI) GetTeams() ([]*model.Team, *model.AppError) {
	out := []*model.Team{}
	for _, t := range a.teams {
		out = append(out, t)
	}
	return out, nil
}

func (a *fakeAPI) GetPost(id string) (*model.Post, *model.AppError) {
	if a.readFails {
		return nil, model.NewAppError("GetPost", "database unavailable", nil, "", http.StatusInternalServerError)
	}
	if p, ok := a.posts[id]; ok {
		return p, nil
	}
	return nil, model.NewAppError("GetPost", "not found", nil, "", http.StatusNotFound)
}

// SearchPostsInTeam answers every post of the named authors (logins), whatever the date: the day windows are the
// plugin's business, the test only counts them.
func (a *fakeAPI) SearchPostsInTeam(teamID string, params []*model.SearchParams) ([]*model.Post, *model.AppError) {
	a.searches = append(a.searches, params...)
	a.searchTeams = append(a.searchTeams, teamID)
	out := []*model.Post{}
	for _, p := range a.posts {
		u := a.users[p.UserId]
		for _, sp := range params {
			for _, from := range sp.FromUsers {
				if u != nil && u.Username == from && sp.OnDate == onDateOf(p.CreateAt) &&
					(sp.ExcludedTerms == "" || !strings.Contains(p.Message, sp.ExcludedTerms)) {
					out = append(out, p)
				}
			}
		}
	}
	sort.Slice(out, func(i, j int) bool { return out[i].CreateAt > out[j].CreateAt }) // newest first, as the server
	if len(out) > 100 {
		out = out[:100]
	}
	return out, nil
}

func (a *fakeAPI) KVGet(key string) ([]byte, *model.AppError) {
	a.mu.Lock()
	defer a.mu.Unlock()
	return a.kv[key], nil
}

func (a *fakeAPI) KVCompareAndSet(key string, old, new []byte) (bool, *model.AppError) {
	a.mu.Lock()
	defer a.mu.Unlock()
	if a.casFails > 0 {
		a.casFails--
		return false, nil
	}
	if !bytes.Equal(a.kv[key], old) {
		return false, nil
	}
	a.kv[key] = new
	return true, nil
}

func (a *fakeAPI) PublishWebSocketEvent(event string, _ map[string]any, b *model.WebsocketBroadcast) {
	a.events = append(a.events, sentEvent{event, b.UserId})
}

func (a *fakeAPI) LogDebug(string, ...any) {}
func (a *fakeAPI) LogInfo(string, ...any)  {}
func (a *fakeAPI) LogWarn(string, ...any)  {}
func (a *fakeAPI) LogError(string, ...any) {}

// ── the world of the tests ───────────────────────────────────────────────────────────────────────────────────────────

const (
	edgeID      = "edgeuseridxxxxxxxxxxxxxxxx"
	ownerID     = "owneruseridxxxxxxxxxxxxxxx"
	colleagueID = "colleagueidxxxxxxxxxxxxxxx"
	botID       = "deployerbotidxxxxxxxxxxxxx"
	relayID     = "relaybotidxxxxxxxxxxxxxxxx"
	dmID        = "dmchannelidxxxxxxxxxxxxxxx"
	agentsID    = "agentschannelidxxxxxxxxxxx"
	teamID      = "teamidxxxxxxxxxxxxxxxxxxxx"
)

// world: the edge account `edge`, people `owner` and `colleague`, bots `deployer` and `relay`, the direct message of
// owner and deployer, and the channel `agents` with everyone in it.
func world(t *testing.T) (*Plugin, *fakeAPI) {
	t.Helper()
	a := newFakeAPI()
	a.addUser(edgeID, "edge", false)
	a.addUser(ownerID, "owner", false)
	a.addUser(colleagueID, "colleague", false)
	a.addUser(botID, "deployer", true)
	a.addUser(relayID, "relay", true)
	a.teams[teamID] = &model.Team{Id: teamID, Name: "it"}
	a.addChannel(dmID, "", string(model.ChannelTypeDirect), "", ownerID, botID)
	a.channels[dmID].Name = botID + "__" + ownerID
	a.addChannel(agentsID, teamID, string(model.ChannelTypeOpen), "agents", ownerID, colleagueID, botID)
	a.config = map[string]any{"EdgeAccount": "edge", "PropsPrefix": "aimost", "BackfillDays": 14}
	p := &Plugin{}
	p.SetAPI(a)
	if err := p.loadConfig(); err != nil {
		t.Fatalf("loadConfig: %v", err)
	}
	return p, a
}

var seq int

// question: a question card of the edge, asked by `requester`, addressed to `to`, with one part per option list.
func question(channel, requester, agent string, to []string, parts ...[]string) *model.Post {
	seq++
	ps := []any{}
	atts := []any{}
	for n, opts := range parts {
		ps = append(ps, map[string]any{"title": "part", "text": "", "options": toAny(opts)})
		acts := []any{}
		for m, o := range opts {
			acts = append(acts, map[string]any{"id": "p" + itoa(n+1) + "o" + itoa(m+1), "name": o, "type": "button",
				"integration": map[string]any{"url": "http://edge:8767/action", "context": map[string]any{"q": "ask-1",
					"part": n + 1, "option": m + 1, "card": "nonce", "csig": "secret-signature"}}})
		}
		atts = append(atts, map[string]any{"title": "Part " + itoa(n+1), "text": "what now?", "actions": acts})
	}
	return &model.Post{Id: "card" + itoa(seq), UserId: edgeID, ChannelId: channel, CreateAt: 1_000_000 + int64(seq),
		Message: "@owner 🗂 for @deployer\n❓ restart?",
		Props: model.StringInterface{
			"attachments": atts, "agent": agent, "aimost_question": "ask-1",
			"aimost_ask":  map[string]any{"to": toAny(to), "parts": ps},
			"aimost_card": map[string]any{"kind": "ask", "q": "ask-1", "requester": requester, "agent": agent, "nonce": "nonce"},
		}}
}

// confirmation: a confirmation card of the edge whose buttons name `to`.
func confirmation(channel string, to []string) *model.Post {
	seq++
	ctx := func(ans string) map[string]any {
		return map[string]any{"kind": "confirm", "v": 2, "id": "abcd1234", "agent": "deployer", "to": toAny(to),
			"answer": ans, "card": "nonce", "csig": "sig"}
	}
	return &model.Post{Id: "conf" + itoa(seq), UserId: edgeID, ChannelId: channel, CreateAt: 1_000_000 + int64(seq),
		Message: "🗂 for @deployer\nrestart api?",
		Props: model.StringInterface{
			"attachments": []any{map[string]any{"text": "", "actions": []any{
				map[string]any{"id": "yes", "name": "✅ Confirm", "style": "primary",
					"integration": map[string]any{"url": "http://edge:8767/action", "context": ctx("yes")}},
				map[string]any{"id": "no", "name": "❌ Cancel", "style": "danger",
					"integration": map[string]any{"url": "http://edge:8767/action", "context": ctx("no")}}}}},
			"agent":       "deployer",
			"aimost_card": map[string]any{"kind": "confirm", "id": "abcd1234", "requester": botID, "agent": "deployer"},
		}}
}

func toAny(xs []string) []any {
	out := make([]any, len(xs))
	for i, x := range xs {
		out[i] = x
	}
	return out
}

func itoa(n int) string { return strconv.Itoa(n) }

// posted: the post enters the fake server and the plugin's hook sees it.
func posted(p *Plugin, a *fakeAPI, post *model.Post) {
	a.posts[post.Id] = post
	p.MessageHasBeenPosted(&plugin.Context{}, post)
}

// updated: the post's new version replaces the old one and the hook sees it.
func updated(p *Plugin, a *fakeAPI, post *model.Post) {
	old := a.posts[post.Id]
	a.posts[post.Id] = post
	p.MessageHasBeenUpdated(&plugin.Context{}, post, old)
}

// waiting: GET /api/waiting as the user.
func waiting(t *testing.T, p *Plugin, uid string) []waitingEntry {
	t.Helper()
	r := httptest.NewRequest(http.MethodGet, "/api/waiting", nil)
	if uid != "" {
		r.Header.Set("Mattermost-User-Id", uid)
	}
	w := httptest.NewRecorder()
	p.ServeHTTP(&plugin.Context{}, w, r)
	if w.Code != http.StatusOK {
		t.Fatalf("GET /api/waiting as %q: %d %s", uid, w.Code, w.Body.String())
	}
	var out []waitingEntry
	if err := json.Unmarshal(w.Body.Bytes(), &out); err != nil {
		t.Fatalf("body is not a list: %v (%s)", err, w.Body.String())
	}
	return out
}

func clone(post *model.Post) *model.Post {
	b, _ := json.Marshal(post)
	var out model.Post
	_ = json.Unmarshal(b, &out)
	return &out
}
