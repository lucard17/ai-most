## ADDED Requirements

### Requirement: The owner lifts a role's hours from chat
A `bridge` command `/agent hours [<role> [on | off [<duration> | until HH:MM]]]` SHALL show the hours and exceptions of the
owner's roles, and with `off` lift the schedule of the role until the end of the day or the given term, with `on` restore it —
the same as `aimost hours`. Only the owner MAY change it; the answer comes in the command post's thread.

#### Scenario: from the phone
- **WHEN** the owner calls `/agent hours review off 3h` at 21:00
- **THEN** the answer reads "review: no schedule until 00:00"; held posts of review are delivered
NEW. Test: `tests/test_commands.py` (Hours)

#### Scenario: not the owner
- **WHEN** another person calls `/agent hours review off`
- **THEN** refused; the hours are unchanged
Test: `tests/test_link.py` (test_command_closed_to_the_caller)
