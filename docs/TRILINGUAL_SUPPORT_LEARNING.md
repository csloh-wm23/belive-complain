# Reviewed trilingual customer-support experience

Approved general complaint experience is stored once, with linked English, Malay and Chinese question/answer variants. This is retrieval-based learning, not model-parameter training.

- Approval still belongs to the original reviewed question and answer. A background native Hermes task translates that approved text and an independent native reviewer checks equivalence against exact source/translation quotes.
- One bounded correction can be reviewed again. Unreviewed or failed variants never replace the approved original. Revoking or correcting the source removes every language version from reuse; queued WhatsApp replies are revalidated.
- New approvals are queued automatically when customer work is idle. `python scripts/translate_approved_experiences.py` backfills existing approvals using the configured native Hermes connection. It never sends WhatsApp messages.
- Self-learning cards show the three versions and translation status. Supplied candidates, actual citations, simulated replies and confirmed WhatsApp delivery remain separate evidence.

## Staff guidance evidence

In **Staff help**, choose **Finished issues** to see read-only original messages, verified staff guidance, recording time and the source case. Closing a case or starting a new one no longer hides its finished guidance history. Archived requests are not labelled as verified repairs.

An informational question that is completely answered by current scoped approved experience can be answered directly even if unrelated future availability remains unknown. Native analysis must cite supporting evidence; independent reply safety review remains required. Missing stock, fees, exceptions and physical repair arrangements do not become authorised just because a related lesson exists.

## Fictional examples and live chats

Sample experience remains excluded from normal live customers. An explicit fictional `DEMO-...` lesson can be exercised only by simulated customers or a live chat separately enrolled by an operator through private `approved_demo_scopes` configuration. The customer typing a marker does not enrol the chat. The marker must also match the lesson, and removing the operator authorisation invalidates queued reuse. There is no customer-facing opt-in route.

Use simulated customer fixtures for ordinary rehearsals. Keep exact local customer/message identifiers, operator enrolments, transcripts, source SOP and empirical results private. Updating the Git repository does not transfer those records.

## Private backup compatibility

The existing encrypted knowledge backup includes reviewed variants and their source fingerprints. Update both installations before importing a new package with these fields. The archive and recovery key must stay outside the public repository and be transferred privately to an authorised teammate.

## Verification

- `python -m unittest discover -s tests -p test_learning_languages.py`
- `python -m unittest discover -s tests -p test_guidance_answerability.py`
- `python -m unittest discover -s tests -p test_scoped_demo_learning.py`
- `node tests/test_staff_history_ui.js`
- `python tests/rehearse_door_learning.py` is a manual real-native rehearsal with fictional cases and simulated transport. Inspect observed results rather than assuming every supplied lesson was used.
