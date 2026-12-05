## MODIFIED Requirements

### Requirement: The edge records presses next to the server
The edge SHALL record a choice in the properties of the question or confirmation post (`props.aimost_answers`), for display, and SHALL also post a record of the press as the edge account in the post's thread, carrying the pressed post, the answer, the pressing user's id taken from the chat server's callback, the hash of the post's text, the role of the post's author bot and, for a confirmation, its `merges` and `commands`, all read from the server at press time and never from the button's context; it MUST refuse a press on a post whose author is not the bot of the role it names; it SHALL take the addressees from the button context and MUST NOT record a press by a non-addressee.
Every property a press writes (`aimost_answers`, `aimost_confirm`, `aimost_waiting_drop`, `aimost_waiting_snooze`, `aimost_discuss`) SHALL be display and a pointer, and the same record SHALL stand behind each.
Whether an answer counts SHALL be decided by the owner's bridge, from the edge's record and never from the properties of the post.

#### Scenario: an addressee presses
- **WHEN** an addressee of a question presses a button
- **THEN** the post shows the choice, the edge's record is in the thread, and the bridge puts an `answer` into the asking session's inbox
Test: `test_edge.Addressees`, `test_edge_it.RealEdge.test_a_person_presses_a_button` (oracle `chat-ask-to.test.sh`, `chat-confirm-confirmers.test.sh`); NEW (`tests/test_edge.py`, the record)
