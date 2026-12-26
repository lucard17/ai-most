// Package main is the server half of the ai-most plugin: the "Waiting for you" panel (spec: panel).
//
// It keeps an index of the open cards of the ai-most edge — confirmations and questions with buttons, posts of the edge
// account — in the plugin's key-value store, fed by the post hooks and a backfill by search, and answers each signed-in
// person the open cards addressed to them under /plugins/ai-most/api/waiting. It only reads: it never writes a post,
// never presses a button and holds no token.
package main

import (
	"fmt"
	"regexp"
	"strconv"
	"strings"
	"sync"

	"github.com/mattermost/mattermost/server/public/plugin"
)

const defaultBackfillDays = 14

// prefixRule is the edge's own rule for the props prefix (names.py).
var prefixRule = regexp.MustCompile(`^[a-z][a-z0-9]{0,15}$`)

// flexInt reads a number setting given either as a JSON number or as a string.
type flexInt int

func (f *flexInt) UnmarshalJSON(b []byte) error {
	s := strings.Trim(strings.TrimSpace(string(b)), `"`)
	if s == "" || s == "null" {
		*f = 0
		return nil
	}
	n, err := strconv.ParseFloat(s, 64)
	if err != nil {
		return fmt.Errorf("not a number: %s", s)
	}
	*f = flexInt(n)
	return nil
}

// configuration: the system console settings (System console → Plugins → ai-most).
type configuration struct {
	EdgeAccount  string  // the login of the edge account: only its posts are cards
	PropsPrefix  string  // the prefix of the props the edge writes (its AIMOST_PROPS_PREFIX), default "aimost"
	BackfillDays flexInt // how many days back the activation searches for open cards, default 14
}

// Plugin is the server half.
type Plugin struct {
	plugin.MattermostPlugin

	mu     sync.RWMutex
	cfg    configuration
	edgeID string // the id EdgeAccount resolves to; "" — no card is recognised

	kvMu sync.Mutex // one index writer per process; compare-and-set orders writers across processes

	loaded  bool // the settings were read once
	changed bool // the last read changed what the index depends on (edge account, prefix, look-back)
}

// loadConfig reads the settings and resolves the edge account. A prefix outside the edge's rule is refused.
func (p *Plugin) loadConfig() error {
	var c configuration
	if err := p.API.LoadPluginConfiguration(&c); err != nil {
		return err
	}
	c.EdgeAccount = strings.TrimPrefix(strings.TrimSpace(c.EdgeAccount), "@")
	c.PropsPrefix = strings.TrimSpace(c.PropsPrefix)
	if c.PropsPrefix == "" {
		c.PropsPrefix = "aimost"
	}
	if !prefixRule.MatchString(c.PropsPrefix) {
		return fmt.Errorf("PropsPrefix %q: expected [a-z][a-z0-9]{0,15}, the edge's AIMOST_PROPS_PREFIX", c.PropsPrefix)
	}
	if c.BackfillDays <= 0 {
		c.BackfillDays = defaultBackfillDays
	}
	id := ""
	if c.EdgeAccount != "" {
		if u, err := p.API.GetUserByUsername(c.EdgeAccount); err == nil && u != nil {
			id = u.Id
		} else {
			p.API.LogWarn("ai-most: the edge account is not on the server — no card is recognised",
				"EdgeAccount", c.EdgeAccount)
		}
	} else {
		p.API.LogWarn("ai-most: EdgeAccount is not set — no card is recognised")
	}
	p.mu.Lock()
	p.changed = p.loaded && (c != p.cfg || id != p.edgeID)
	p.cfg, p.edgeID, p.loaded = c, id, true
	p.mu.Unlock()
	return nil
}

// configChanged: the last read of the settings changed what the index depends on. The first read is not a change:
// the activation rebuilds the index anyway.
func (p *Plugin) configChanged() bool {
	p.mu.RLock()
	defer p.mu.RUnlock()
	return p.changed
}

func (p *Plugin) rules() cardRules {
	p.mu.RLock()
	defer p.mu.RUnlock()
	return cardRules{edgeID: p.edgeID, prefix: p.cfg.PropsPrefix}
}

func (p *Plugin) config() configuration {
	p.mu.RLock()
	defer p.mu.RUnlock()
	return p.cfg
}

// OnActivate reads the settings and rebuilds the index in the background.
func (p *Plugin) OnActivate() error {
	if err := p.loadConfig(); err != nil {
		return err
	}
	go p.backfill()
	return nil
}

// OnConfigurationChange: another edge account, prefix or look-back makes other posts cards — the index is rebuilt;
// any other save of the server's settings (every node gets it) leaves the index alone.
func (p *Plugin) OnConfigurationChange() error {
	if p.API == nil {
		return nil
	}
	if err := p.loadConfig(); err != nil {
		return err
	}
	if p.configChanged() {
		go p.backfill()
	}
	return nil
}

func main() { plugin.ClientMain(&Plugin{}) }
