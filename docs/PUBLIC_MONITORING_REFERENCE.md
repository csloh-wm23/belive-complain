# Public-monitoring setup and reference

For the short click-and-say script, use [Public complaint demo](LOH_PUBLIC_COMPLAINT_DEMO.md). This page retains detailed setup and workflow information.

Your part starts with a selected permitted public source and produces a saved complaint, an explained decision, a staff destination and a tailored reply draft. An operator can review and send that draft to the exact original item through an authorised official API connection. Private support continues through the same ticket workflow.

## Automatic SIMPLE replies

In **Public reviews → Configure platform sources**, find the saved source and check **Send approved SIMPLE replies automatically on this source**. Review the destination and select **Confirm automatic posting**. This permits public messages from the connected account without a separate click for each qualifying reply. Uncheck it to stop. Each source starts off. Pausing or changing the source clears permission.

Only new original items created after activation and less than 24 hours old qualify. BeLive requires a confirmed SIMPLE complaint, a matching service category and one fixed public answer for a phone Wi-Fi check or a report about Wi-Fi, maintenance, cleaning or noise. The account must have publishing access. Google also needs an authorised Business Profile connection and local publishing enabled. A browser import cannot post. Staff review AI-written drafts and replies using lessons. Registered test cases, follow-ups, edits and cases that need staff stay out of automatic delivery.

Check **Public reply** on the case for the exact sent text and platform result. A draft alone proves no delivery. If confirmation is missing, check the original conversation before taking any further action. BeLive does not retry an uncertain send. Leave this setting off for a read-only demonstration.

**Live Facebook check, 18 December 2026.** An operator started a scan restricted to one fictional Wi-Fi comment on an authorised test Page. Native Hermes assessed the complaint and selected approved guidance. BeLive posted it automatically. Reading the conversation back confirmed the same reply ID, text and parent comment. Facebook recorded 33 seconds between the comment and reply. A second scan left one case and one reply. This timing applies to that run only. Automatic posting was switched off afterwards.

## Start

1. Launch BeLive and open [the staff dashboard](http://127.0.0.1:8877/).
2. Sign in using an account for this database. Obtain local account details privately; there is no shared default password.
3. Use **Connection settings → Test AI connection** and inspect official native Hermes with the configured GPT model.
4. Use an isolated fixture workspace for testing. The browser integration checks mock every platform request; they do not send real replies.

## Collect a permitted review

1. Open **Public reviews → Import a Google review from a link**.
2. Paste an individual Google review Share link from a source you are authorised to read. An individual link is different from the general Maps listing.
3. Select **Import review**. A new capture saves the visible source and queues assessment; an existing match opens without duplicating the case.
4. Select **Open original Google review** and check that it opens the intended individual review.
5. Inspect source evidence and activity. Preserve the difference between raw browser capture, a manual summary and a fresh assessment.

On a prepared installation, choose the labelled saved Google review by topic using your private runbook. Source-link correction preserves the saved case and does not itself rerun analysis. Show the actual saved assessment rather than copying a level from a separate test workspace.

If the page is unavailable, name saved evidence as saved evidence. **Record a public complaint** is a manual fallback; do not call it an automatic crawl.

## Collect Facebook customer comments

1. Save the authorised test Page's token and compatible Graph API version in **System setup → AI & knowledge → Connection settings → Platform API access → Facebook**.
2. Open **Public reviews → Configure platform sources**, select **Facebook customer comments**, and enter `PAGE_ID/feed`. **Look back (days)** starts at 30 and accepts 1–365. If a Facebook source already exists, the form prefills its resource and saved days. Change the days here, confirm this selected source is authorised, and use the same **Save source & start checks** button to update it. The source follows comments under recent posts from that Page; you do not need to enter each new post ID or create another source for a new history window.
3. Use a clearly labelled student test post on the authorised Page. Place the fictional complaint as a comment from a permitted test account, using that account's identity rather than the Page's identity. A Page-authored comment is excluded, as are confirmed replies previously sent by BeLive.
4. Open **Scheduled collection with API access** and press **Collect feedback now**. The same source is also checked on the saved interval while BeLive runs.
5. Under **Discovered complaints**, open a case labelled **Facebook comment**. Inspect its actual comment text and stable source ID. **Open original Facebook comment** opens the exact API-provided comment permalink when available. **Open parent post** is a separate context link. If an exact comment link is unavailable, say so; the parent link is not proof that an individual-comment link was captured.
6. Show the saved **AI assessment**, reason for SIMPLE/MODERATE/HIGH, staff destination and tailored draft on that comment's case. The author is a public commenter whose tenancy is not automatically verified. Keep the reply in preview for a read-only demo; **Send reply to Facebook** is a separate deliberate action that writes publicly.
7. Collect again and compare case IDs/counts. An unchanged comment should reuse its case. The results distinguish items seen, new or changed cases and comments queued for the next check.

The Page check discovers up to 25 Page-owned posts within your chosen number of days and up to 25 top-level comments per post, importing at most 25 new or changed comments per run. Comments must also be within the selected window. Remaining discovered comments wait for another check. The separate bounded follow-up check described below can attach a later reply to a provider-linked existing complaint; it does not provide complete nested history. Increasing the days does not remove these collection limits. To monitor one specific post, use `POST_ID/comments`; that selected-post source permits an older parent but reads up to 25 comments within the selected days. **Collection schedule** separately controls how often checks run.

The earlier washing-machine Page-post test remains an earlier **Page post**, not evidence of collecting a customer's comment. Use the newly labelled **Facebook comment** case to demonstrate this corrected workflow. A fictional comment read from the live Facebook API proves collection wiring; it does not prove a real tenant complaint or completed repair.

## Set API collection history for Google and Threads

Use **Public reviews → Configure platform sources → Look back (days)** for any of the three platforms. Enter 1–365 days; 30 is the default. Each platform retains its own entered value when you switch the Service selector. Change the value on the existing source and use the same **Save source & start checks** button. The history window and the interval under **Collection schedule** are separate settings.

- **Google Business Profile reviews:** select the official Google service, use the authorised `accounts/ACCOUNT_ID/locations/LOCATION_ID` resource and choose the days. BeLive reads up to 25 recent reviews and retains those updated within that window, using creation time if an update time is absent. A saved window does not provide API approval or authorisation; verify a real read only after the company connection is available. An individual review-link import remains age-independent, and this setting does not promise a date filter for browser bulk collection.
- **Threads connected account:** select Threads, choose the days and save. The form uses the account already connected by its token, so it does not ask for each new post ID. The account scan covers up to 25 parent posts and 25 top-level replies per parent within the selected days, with up to 25 new or changed replies imported per run. Your account’s own replies are excluded. Existing selected-post sources can retain an older parent; their replies must still fit the chosen window.

The source card shows the saved days and collection limits. Collect twice to check that the same source IDs/text reuse their saved cases. Changing the days does not delete older saved cases or prove that all history was retrieved. Missing or invalid dates are not invented. Keep external replies in preview during the collection test.

An earlier **Threads account reply · earlier test/capture** case came from the connected account itself. Keep it labelled as earlier evidence. Current monitoring excludes that account's own replies, so the next scan can correctly find zero new customer items while the historical case is still visible. Use a permitted different account's comment to test new customer-reply collection; the comment still does not establish a verified tenancy.

## Optional batch collection

**Collect up to 10 reviews** reads visible written low-rated reviews from the selected listing, or individual review links entered one per line. It may return fewer than ten. Repeated content should reopen existing cases rather than create duplicates.

Collection runs in headless Chrome, including when a saved collector profile is used. The measured signed-out test read two unique low-rated reviews from duplicate input. This does not promise every listing is readable or always returns ten. If Google blocks the page, report the limitation; do not bypass login challenges or access controls.

## Explain the assessment

Open **AI assessment** and show:

- Complaint/Enquiry/non-support and relevance.
- Category, SIMPLE/MODERATE/HIGH, and the reason supported by the source.
- Actual agent status, uncertainty and configured staff destination.
- Exact source evidence and immutable history, viewed privately.

| Result | Action |
|---|---|
| Outside support | Exclude praise/unrelated content from the complaint workflow. |
| Supported SIMPLE | Prepare allowed local guidance after checks; no external posting in the rehearsal. |
| MODERATE | AI can assist, while staff reviews substantive handling. |
| HIGH | Staff priority; immediate danger bypasses routine troubleshooting. |

The recorded public rehearsals produced MODERATE and staff handling on their selected reports. That is an observed result, not a required label for every negative review. A low star rating alone does not determine severity.

## Show the automatic reply draft

1. Open **Public reply** after assessment. An eligible confirmed public complaint at SIMPLE, MODERATE or HIGH queues its draft automatically. Show the queued/running status and wait for the current editable draft; no Prepare click is needed. Staff responsibility remains unchanged.
2. Show **Public Reply Preview Agent** separately from **Complaint Analysis Agent**. Analysis and composition are distinct jobs.
3. Explain how the preview acknowledges the reported concern and asks a useful next question. An appliance complaint can ask for its exact brand/model and display code instead of repeating a generic contact-support sentence. Private details stay private and the draft promises no work or resolution.
4. Open **More reply options** to show **Rewrite reply** and **Copy reply**. A failed generation displays **Retry draft**. An earlier saved draft remains labelled as earlier evidence and cannot be sent as the current response.

The earlier measured native run used four model calls across those two roles. The fresh December 8 Google run used six across analysis, conditional diagnostic details and preview. Both saved local responses without a public send. Detailed source identifiers and screenshots stay private.

## Review the exact destination before sending

The main action is **Send reply to Google**, **Send reply to Facebook**, or **Send reply to Threads**, according to the selected case. Review the original-source link and editable text before pressing it. That click approves the displayed text; there is no second approval checkbox. Automatic assessment and draft generation never press Send.

- Google requires the exact official review resource, an authorised verified Business Profile location and reply-enabled credentials. A Maps browser import alone cannot enable sending.
- Facebook replies under the exact saved customer comment after checking its configured Page binding, parent-post ownership, recent comment membership and current source text. Earlier explicitly captured Page-post targets retain their separate legacy handling; collection now produces customer-comment cases.
- Threads creates a reply container whose `reply_to_id` is the exact saved complaint, then publishes that container after it is ready. It does not create an unrelated root post or reply to a different parent.

The outcome is saved with an idempotency key. A platform receipt is required for **POSTED**. **PENDING** means a saved Threads container is still processing and can be continued without creating another container. **FAILED** records a rejected or blocked attempt. **UNKNOWN** requires checking the original platform; do not repeat an uncertain write. Sending a public reply does not close the case, change its severity or mark staff work complete.

For a live demonstration, use only an authorised test resource and press Send deliberately. Configured tokens and successful reads do not by themselves establish current write permissions. The automated demonstration harness uses synthetic API receipts and verifies the destination without contacting a platform.

## Continue after the customer provides details

For a configured Facebook or Threads source, the same **Collect feedback now** action and saved schedule also check a bounded set of later replies on already linked complaints. No separate paste or Prepare action is needed when the provider supplies enough evidence to match the answer:

1. The original collected comment/reply must have a provider-verified author and conversation binding. An older or manually recorded case without that evidence cannot be matched just by its title or text.
2. The new reply must come from that same public author, within the bound conversation and through a validated parent chain to the complaint or a confirmed BeLive reply. Another person's comment on the same post is not the same customer. BeLive's own replies are excluded.
3. Open the existing case after the check. Inspect the appended public follow-up and its source evidence. An unchanged reply is deduplicated; changed text is retained as another immutable follow-up version.
4. Wait for the updated assessment and then the current reply draft. The new message can change the reason, urgency and staff need. An earlier draft is not a current answer while the assessment is pending or has failed.
5. Show the actual new decision. Existing staff ownership/handover and high-priority handling are retained; a newly reported immediate danger takes the staff path before routine troubleshooting. A substantive reply created after a finished complaint's recorded outcome reopens it for review and revokes its old reusable lessons. A delayed older reply, an unknown timestamp or a clear gratitude-only reply records evidence without reopening the case.

Each check considers at most ten linked cases, up to 25 rows per nested read, up to three confirmed BeLive reply targets per case and 25 matched follow-up rows overall. It does not paginate complete history or guarantee that every reply will be found. Google collection retains its separate review workflow; this automatic nested matching is for Facebook and Threads.

If identity, parent or conversation evidence is missing or conflicting, the collector does not attach the item to a guessed customer. Use its separate collected case when available, or use **Add a reply manually (fallback)** on a case after checking the observed answer yourself. Paste the text and, when available, its original same-platform link, then choose **Update draft with this answer** once. The saved answer queues its assessment and then a current draft automatically. Manual recording remains labelled as a staff observation, not provider-verified author identification or proof that an earlier draft was posted.

With an exact supported appliance brand/model and customer-typed error code (or an explicit statement that there is no code), Hermes can search the configured official manufacturer sources. The source-backed draft must pass a separate native safety and model-compatibility check. Open **Manufacturer sources used** to inspect the evidence. Missing details or unavailable matching evidence lead to a focused question rather than an invented fix. HIGH/danger bypasses routine diagnostics. MODERATE cases remain visible to staff while AI gathers details or prepares safe assistance.

Automatic attachment uses the checked public-source relationship only; it does not verify tenancy or merge a public author with a private WhatsApp identity. Real private WhatsApp support uses its existing same-conversation research workflow. Automated fixture checks mock platform/provider transport. A live Facebook continuation trial completed on 8 December 2026 with one clearly labelled fictional same-author reply, official API collection, the same case, native reassessment and a fresh unsent draft. Its two native roles recorded five model calls in the observed interval, and 18 factual workflow checks passed. These are workflow checks, not accuracy or satisfaction scores. Live Threads continuation remains a separate acceptance test. These steps do not replace or rescore the historical four-call rehearsal above.

## Demonstrate reviewed learning

Use a checked completed case with useful general guidance, then show its later use in a public draft:

1. Open its actual saved reply and checked outcome. Under **Teach future replies**, fill **Reply as the customer should see it** and **General question this answers (for public reuse)**. Confirm it is safe for any customer, contains no private/property/account details, and choose **Save corrected lesson**. An unconfirmed inactive-customer closure is not a solved learning source.
2. Find that current item under **Self-learning**. Use an explicitly approved general case lesson or unscoped communication tip; merely closing a case does not approve all its content. SAMPLE guidance is restricted to labelled sample cases and must not influence an ordinary real public complaint.
3. Collect or record a genuinely matching new complaint. Wait for its native assessment and current public draft. An unrelated request should not force a lesson match.
4. Inspect **Reviewed guidance used: X approved case lesson(s), Y writing tip(s).** Matched items provided to the writer appear separately. Open **See the lesson used in this reply** to show its source, exact reply quote and the independent native review's reason. Providing an item is not evidence that the answer used it.
5. Rejection, correction or reopening withdraws old reusable guidance. A draft depending on changed guidance becomes outdated and must not be sent as current.

HIGH cases can use suitable communication tips for acknowledgement and handover, but receive no routine troubleshooting from past experiences. MODERATE retains staff visibility. Reviewed guidance is not a replacement for current company facts or exact manufacturer evidence.

The counters distinguish matched/provided drafts, independently reviewed draft use and confirmed public posts using the exact reviewed text. Editing the reply before sending does not automatically carry the old use claim into the posted-use count. None of these counts is a satisfaction score.

To show reaction-informed learning, open **Self-learning → Improve replies from customer feedback** after a confirmed sent reply and its linked provider-observed customer answer. Communication/unclear dissatisfaction can produce a proposed general correction. Review/edit it, confirm it contains no private facts or unverified promises, then choose **Approve & use writing tip**. A safety check must pass before reuse. Pure service-action dissatisfaction can remain an observation without a writing lesson. Inspect actual use on a later matching draft.

A calm customer may say the suggested steps failed. For a verified public reply with a neutral or unclear reaction, BeLive can show the latest reassessed draft while the case is with staff. Review the example and enter a general writing tip. Confirm the wording, then choose **Approve example & review tip for safety**. The example stays local. Only the tip goes through the safety check for reuse. BeLive limits these tips to similar messages reporting a failed attempt. A first request for basic checks keeps its usual guidance. Approval leaves the reaction, case and delivery status unchanged. A positive response, a service-action issue or a high-risk case does not qualify for this option. Open **See the latest draft using this tip** to check the later words the review agent identified. Do not publish a test response merely to manufacture this demonstration.

The earlier solved-case rehearsal has genuine native replies with explicitly fictional staff outcomes. Its baseline and lesson-assisted answers were both useful; no overall quality percentage is claimed. The current public consumer has separate verification and must not rescore that historical run. This is reviewed retrieval, not weight retraining or measured tenant satisfaction.

On another computer, privately restored guidance does not bring over the original customer conversation or case history. A source-case link works only when that case exists in the selected database. Inspect the approved shared item and current quoted use, or create a separate labelled test case locally; do not expect the source-code pull to recreate someone else's cases or account.

Use the [shared operating guide](FYP_DEMO_GUIDE.md) for staff review and closure. Legacy formatting exercises are separate from completed-case knowledge reuse.

## Reproduce safely

The subsequent live Facebook trial collected a naturally worded new personal-account comment through the official API. A temporary exact-item administrator registration classified that one authorised demonstration input internally as SAMPLE before its first save; no keyword in ordinary public text can activate sample learning. Native assessment, automatic drafting and a separate actual-use review confirmed one approved main-site case lesson and zero writing tips used. The normal website source-check button then completed another scan without changing the target or creating another case/draft. The registration was cleared and normal monitoring left enabled. The source and copied outcome remain fictional informational test data; no public AI reply or satisfaction improvement is claimed. The first scan also imported an edited earlier authorised comment as another historical case, so preserve that edit-handling finding separately from unchanged-input duplicate protection. A subsequent Facebook-only correction now retains one case for a verified same-author, same-root and same-source edit; conflicting history is flagged for staff instead of duplicated or merged. Affected automated fixtures verified the correction separately from the recorded live trial.

The later December 8 main-website check used two new labelled fictional noise cases in the active database. The first received a genuine automatic Hermes draft; the operator completed its informational test, recorded the checked outcome and approved a corrected general reply through the normal website controls. A different matching complaint then received a fresh automatic draft with one independently confirmed approved case lesson and an exact-use quote. Two items were provided, but no writing tip use was confirmed. Both records used local demonstration source IDs without real public post URLs, so their Send controls were disabled. The approved test lesson remains active for matching test cases; this is not a claim of real noise resolution, public delivery, causal answer-quality improvement or tenant satisfaction. Use the short demo guide for that current main-site source-to-later-case route.

The December 8 isolated native learning check used a shared-corridor noise example, rather than a Wi-Fi-only script. It recorded a baseline without approved learning, approved solved-case guidance, same-question reuse, later matching reuse and a reviewed reaction-derived writing tip. Exact output quotes showed both the case lesson and communication tip being applied; revocation then made the prior draft outdated. There were 39 recorded completed native calls across five roles, with earlier unobserved feedback calls excluded and failed checkpoints retained. The customer messages, closure/approval and historical send receipt were fictional fixtures; no new public post was made. This is evidence of reviewed-content reuse, not a quality score or a newly observed live customer round trip.

Those cases live in a private isolated rehearsal database. They are not automatically installed in the normal dashboard or another computer by pulling code. Use the private runbook to inspect saved evidence, or follow the normal steps above with the selected database's own labelled test case.

```sh
python scripts/rehearse_public_review.py --run-live --capture-ui
```

This deliberately performs real headless reads and native-model calls using an isolated workspace. Provider charges may apply. The default permitted example may change; use `--review-url "INDIVIDUAL_GOOGLE_REVIEW_URL"` to select another authorised source. No old local case IDs are required. If live content is unavailable and no matching saved capture exists, the result is blocked without inventing text or ratings. Without `--run-live`, no live work occurs.

## Explain connection limits

Browser collection does not grant Google Business Profile API access. Scheduled Google, Facebook and Threads scans need permitted resources, credentials and live verification. Connected-account Threads monitoring discovers replies under recent posts in the configured account; it is not platform-wide discovery. A selected-post connection monitors that selected post. A single imported review is not a live subscription to all future replies. A local alert is not a delivered notification. Public sending is available only when the exact-source, current-draft and connection checks pass; actual delivery is established by the saved API result.

See [the rehearsal checklist](FRIDAY_DEMO_CHECKLIST.md) for measured counts and [the results checklist](CHAPTER5_EVIDENCE.md) for non-identifying reporting.
