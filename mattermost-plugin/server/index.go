package main

import (
	"bytes"
	"encoding/json"
	"strings"
	"time"

	"github.com/mattermost/mattermost/server/public/model"
	"github.com/mattermost/mattermost/server/public/plugin"
)

const (
	indexKey   = "open"            // the one document of the index
	casRetries = 20                // compare-and-set rounds before a write gives up
	eventName  = "waiting_changed" // the websocket event an addressee gets when their list may have changed
)

// entry is what the index keeps of one open card: post id → entry.
type entry struct {
	Channel  string   `json:"channel"`
	Root     string   `json:"root,omitempty"`
	CreateAt int64    `json:"create_at"`
	Kind     string   `json:"kind"`
	Agent    string   `json:"agent,omitempty"`
	To       []string `json:"to"` // the addressees' user ids
}

type index map[string]entry

// load reads the document; the raw bytes are the compare-and-set's old value.
func (p *Plugin) load() (index, []byte) {
	raw, err := p.API.KVGet(indexKey)
	if err != nil {
		p.API.LogError("ai-most: the index is not read", "err", err.Error())
		return index{}, nil
	}
	idx := index{}
	if len(raw) > 0 {
		if json.Unmarshal(raw, &idx) != nil {
			idx = index{}
		}
	}
	return idx, raw
}

// update applies f to the document under compare-and-set, retried while another writer got in between. f reports
// whether it changed anything; nothing changed — nothing is written.
func (p *Plugin) update(f func(index) bool) bool {
	p.kvMu.Lock()
	defer p.kvMu.Unlock()
	for i := 0; i < casRetries; i++ {
		idx, old := p.load()
		if !f(idx) {
			return true
		}
		next, err := json.Marshal(idx)
		if err != nil {
			return false
		}
		if bytes.Equal(next, old) {
			return true
		}
		ok, appErr := p.API.KVCompareAndSet(indexKey, old, next)
		if appErr != nil {
			p.API.LogError("ai-most: the index is not written", "err", appErr.Error())
			return false
		}
		if ok {
			return true
		}
	}
	p.API.LogWarn("ai-most: the index lost every compare-and-set round", "rounds", casRetries)
	return false
}

// indexed: the post is in the index (tests).
func (p *Plugin) indexed(postID string) bool {
	idx, _ := p.load()
	_, ok := idx[postID]
	return ok
}

// entryOf: the index entry of an open card, with its addressees resolved to user ids.
func (p *Plugin) entryOf(post *model.Post, c card) entry {
	ids := []string{}
	for _, login := range c.To {
		if u, err := p.API.GetUserByUsername(strings.ToLower(login)); err == nil && u != nil { // logins are lower case on the server
			ids = append(ids, u.Id)
		}
	}
	return entry{Channel: post.ChannelId, Root: post.RootId, CreateAt: post.CreateAt, Kind: c.Kind, Agent: c.Agent, To: ids}
}

// seen: a post was written, changed or deleted. Only the edge account's posts can be cards, so any other post costs
// nothing. The post is read again from the server: the copy a hook gets may have its buttons' integrations stripped,
// and a confirmation's addressees live there. An open card is put into the index (its addressees are told — also when
// a listed card was redrawn); a card that closed is removed (its addressees are told).
func (p *Plugin) seen(hooked *model.Post) {
	r := p.rules()
	if hooked == nil || r.edgeID == "" || hooked.UserId != r.edgeID {
		return
	}
	post := hooked
	if hooked.DeleteAt == 0 {
		fresh, err := p.API.GetPost(hooked.Id)
		switch {
		case notFound(err):
			fresh = hooked.Clone()
			fresh.DeleteAt = model.GetMillis() // gone from the server: closed
		case err != nil || fresh == nil:
			p.API.LogWarn("ai-most: a post is not read — the index keeps it as it was", "post", hooked.Id)
			return
		}
		post = fresh
	}
	c, open := r.openCard(post)
	var tell []string
	if open {
		e := p.entryOf(post, c)
		p.update(func(idx index) bool {
			tell = e.To
			if old, ok := idx[post.Id]; ok {
				tell = append(append([]string{}, e.To...), old.To...) // whoever left the list is told too
			}
			idx[post.Id] = e
			return true
		})
	} else {
		p.drop(post.Id, &tell)
	}
	p.notify(tell)
}

// drop removes a card from the index; tell gets its addressees.
func (p *Plugin) drop(postID string, tell *[]string) {
	p.update(func(idx index) bool {
		old, ok := idx[postID]
		if !ok {
			return false
		}
		*tell = append(*tell, old.To...)
		delete(idx, postID)
		return true
	})
}

func (p *Plugin) notify(users []string) {
	seen := map[string]bool{}
	for _, uid := range users {
		if uid == "" || seen[uid] {
			continue
		}
		seen[uid] = true
		p.API.PublishWebSocketEvent(eventName, map[string]any{}, &model.WebsocketBroadcast{UserId: uid})
	}
}

// MessageHasBeenPosted: a new card.
func (p *Plugin) MessageHasBeenPosted(_ *plugin.Context, post *model.Post) { p.seen(post) }

// MessageHasBeenUpdated: a card answered, declined, cancelled, confirmed, closed or redrawn.
func (p *Plugin) MessageHasBeenUpdated(_ *plugin.Context, post, _ *model.Post) { p.seen(post) }

// MessageHasBeenDeleted: a deleted card is closed.
func (p *Plugin) MessageHasBeenDeleted(_ *plugin.Context, post *model.Post) {
	if post == nil {
		return
	}
	gone := post.Clone()
	if gone.DeleteAt == 0 {
		gone.DeleteAt = model.GetMillis()
	}
	p.seen(gone)
}

// onDateOf: the day (UTC) of a time in ms, as the search's on: date takes it.
func onDateOf(ms int64) string { return time.UnixMilli(ms).UTC().Format("2006-01-02") }

// searchPage is how many posts one search answers at most (the server's own limit).
const searchPage = 100

// pressRecordWord is a word of every press record's text ("🔒 press recorded: …"): a day full of them is searched
// again without them.
const pressRecordWord = "recorded"

// backfill rebuilds the index: the edge account's posts of the last BackfillDays days are searched across all teams
// and direct messages, one day at a time (a search answers one page), and the open cards among them are indexed; the
// cards indexed before are read again and kept only while open — so a card closed while the plugin was off leaves, and
// an open card older than the window stays. Everyone whose list changed is told.
//
// The search goes without a team: a team-scoped search finds only the posts of the team's members, and the edge
// account need not be one.
func (p *Plugin) backfill() {
	cfg, r := p.config(), p.rules()
	if r.edgeID == "" {
		return
	}
	found := index{}
	now := time.Now().UTC()
	for d := 0; d <= int(cfg.BackfillDays); d++ {
		day := now.AddDate(0, 0, -d).Format("2006-01-02")
		for _, post := range p.searchDay(cfg.EdgeAccount, day) {
			if c, ok := r.openCard(post); ok {
				found[post.Id] = p.entryOf(post, c)
			}
		}
	}
	var tell []string
	p.update(func(idx index) bool {
		tell = nil
		changed := false
		for id, e := range idx {
			if _, ok := found[id]; ok {
				continue
			}
			post, err := p.API.GetPost(id)
			if err != nil && !notFound(err) {
				continue // a failed read is not a deletion: the entry stays
			}
			if err == nil && post != nil {
				if _, ok := r.openCard(post); ok {
					continue
				}
			}
			delete(idx, id)
			tell = append(tell, e.To...)
			changed = true
		}
		for id, e := range found {
			if _, ok := idx[id]; !ok {
				tell = append(tell, e.To...)
				changed = true
			}
			idx[id] = e
		}
		return changed
	})
	p.notify(tell)
}

// searchDay: the edge account's posts of one day. A full page is searched again without the press records, which
// are most of the edge's posts on a busy day.
func (p *Plugin) searchDay(login, day string) []*model.Post {
	search := func(excluded string) []*model.Post {
		posts, err := p.API.SearchPostsInTeam("", []*model.SearchParams{{FromUsers: []string{login}, OnDate: day,
			ExcludedTerms: excluded, SearchWithoutUserId: true}})
		if err != nil {
			p.API.LogWarn("ai-most: a backfill search failed", "day", day, "err", err.Error())
			return nil
		}
		return posts
	}
	posts := search("")
	if len(posts) < searchPage {
		return posts
	}
	more := search(pressRecordWord)
	if len(more) >= searchPage {
		p.API.LogWarn("ai-most: the edge posted more than one search page on a day — some of its open cards may be "+
			"missing from the panel until they change", "day", day)
	}
	return append(posts, more...)
}
