## MODIFIED Requirements

### Requirement: The edge records presses next to the server
The edge SHALL record a choice in the properties of the question or confirmation post (`props.aimost_answers`), for display, and SHALL also post a record of the press as the edge account in the post's thread, carrying the pressed post, the answer and the pressing user's id taken from the chat server's callback; it SHALL take the addressees from the button context and MUST NOT record a press by a non-addressee.
Whether an answer counts SHALL be decided by the owner's bridge, from the edge's record and never from the properties of the post.

#### Scenario: an addressee presses
- **WHEN** an addressee of a question presses a button
- **THEN** the post shows the choice, the edge's record is in the thread, and the bridge puts an `answer` into the asking session's inbox
Test: `test_edge.Addressees`, `test_edge_it.RealEdge.test_a_person_presses_a_button` (oracle `chat-ask-to.test.sh`, `chat-confirm-confirmers.test.sh`); NEW (`tests/test_edge.py`, the record)
