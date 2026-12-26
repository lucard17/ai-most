## ADDED Requirements

### Requirement: The panel lists the open cards addressed to the person who looks
The plugin SHALL show, to a signed-in person, every open *[card](../../../../../docs/glossary.md#card)* addressed to them in a channel they belong to, in every team, the oldest first, with the session's agent label, the age, the channel, the *card*'s text, its attachments and its buttons.
A *card* addressed to someone else, or in a channel the person does not belong to, MUST NOT be shown or counted for them; a person the *[edge](../../../../../docs/glossary.md#edge)* would also take a press from — the asking role's *[owner](../../../../../docs/glossary.md#owner)*, *[co-owner](../../../../../docs/glossary.md#co-owner)* or *[confirmer](../../../../../docs/glossary.md#confirmer)* — is not an addressee for the panel.
The channel header SHALL carry a button with the number of such *cards* in every channel; the button opens the panel.

#### Scenario: a question for the owner in a direct message
- **WHEN** a session's question addressed to `owner` stands open in a thread of the direct message between `owner` and the session's *[bot](../../../../../docs/glossary.md#bot)*
- **THEN** `owner`'s panel lists it with the agent label and the question's buttons, and the counter shows 1
Test: NEW `tests/test_panel_it.py` (Panel.test_an_open_question_is_listed), `mattermost-plugin/server` (`TestWaitingForAddressee`)

#### Scenario: a mirror card of a terminal question
- **WHEN** a session asks `owner` in the terminal dialog and its *[mirror card](../../../../../docs/glossary.md#mirror-card)* stands open in chat
- **THEN** `owner`'s panel lists the *mirror card* like any other question *card*
Test: NEW `mattermost-plugin/server` (`TestMirrorCardListed`)

#### Scenario: someone else's card
- **WHEN** a question addressed to `colleague` stands open in a channel `owner` also belongs to
- **THEN** `owner`'s panel does not list it and `owner`'s counter does not count it
Test: NEW `mattermost-plugin/server` (`TestOtherAddresseeHidden`), `tests/test_panel_it.py` (Panel.test_only_own_cards)

#### Scenario: a channel the addressee left
- **WHEN** a *card* is addressed to `owner` in a channel `owner` is no longer a member of
- **THEN** the panel does not list it
Test: NEW `mattermost-plugin/server` (`TestNonMemberHidden`)

### Requirement: Only the edge account's posts are cards
A post SHALL be taken as a *card* only when its author is the *[edge account](../../../../../docs/glossary.md#edge-account)* named in the plugin's settings and its properties carry the *card*'s mark (`<prefix>_card`, kind `ask` or `confirm`, a non-empty `requester`) under the prefix named in the settings.
The same properties on a post of any other author MUST be ignored.
The addressees SHALL be read from the *card* itself: of a question, its addressee list; of a confirmation, the addressees in the context of its own buttons.

#### Scenario: a bot imitates a card
- **WHEN** a role's *bot* posts a message whose properties copy a *card*'s mark and name `owner` as the addressee
- **THEN** no panel lists it
Test: NEW `mattermost-plugin/server` (`TestForeignAuthorIgnored`), `tests/test_panel_it.py` (Panel.test_a_bot_post_is_not_a_card)

### Requirement: A card leaves the panel when it closes
A *card* SHALL leave the panel, and the counter SHALL drop, within seconds of the *card* closing — answered on every item, declined, cancelled, confirmed, closed, expired or deleted — wherever the close happened, without the person reloading the page.
A question of several parts SHALL stay listed while its choices are not sent, and its entry SHALL show the *card* as the *edge* redrew it.
A *card* that existed before the plugin was activated, within the plugin's look-back window, SHALL be listed while it is open.

#### Scenario: answered in the thread
- **WHEN** `owner` presses an option of a listed question in its thread
- **THEN** the question leaves `owner`'s panel and the counter drops by one
Test: NEW `tests/test_panel_it.py` (Panel.test_an_answer_removes_the_card), `mattermost-plugin/server` (`TestClosedStates`)

#### Scenario: choices not sent yet
- **WHEN** `owner` has chosen an option in each part of a question of two parts and has not pressed "📨 Send answers"
- **THEN** the question stays in `owner`'s panel with the send button among its buttons
Test: NEW `mattermost-plugin/server` (`TestClosedStates`), `tests/test_panel_it.py` (Panel.test_choices_keep_the_card)

#### Scenario: a card from before the activation
- **WHEN** the plugin is activated while a question addressed to `owner` stands open
- **THEN** `owner`'s panel lists it
Test: NEW `tests/test_panel_it.py` (Panel.test_an_older_card_is_backfilled)

### Requirement: A press in the panel is a press on the card
A button pressed in the panel SHALL perform Mattermost's own post action of that button on the *card*, with the person's own session, so that the *edge* receives, checks and records it exactly as a press in the thread.
The panel SHALL offer a link that opens the *card* in its thread.
The plugin MUST NOT write, edit or delete any post, press any button itself, or hold a token.

#### Scenario: answered from the panel
- **WHEN** `owner` presses option 1 of a question in the panel
- **THEN** the *edge* records `owner`'s answer on the *card*, the *card* shows it as after a press in the thread, and the question leaves the panel
Test: NEW `tests/test_panel_it.py` (Panel.test_a_press_from_the_panel_is_recorded)

### Requirement: The panel is optional
The *[bridge](../../../../../docs/glossary.md#bridge)* and the *edge* SHALL work the same with the plugin installed, disabled or absent; nothing in them SHALL depend on it.
The pinned "Waiting for you" post SHALL keep working on a connection that enables it, with or without the plugin.

#### Scenario: a server without the plugin
- **WHEN** a session asks a question on a server where the plugin is not installed
- **THEN** the question is drawn, pressed and recorded as before
Test: the existing suite unchanged — `tests/test_edge_it.py` (EdgeCardsOnTheServer)
