"""Provider failures invalidate AI work without erasing staff edits or handover receipts."""
import copy
import json
import secrets
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from belive import public_draft_jobs, public_learning, public_replies
from belive.ai import AgentFailure
from belive.service import Service
from belive.settings import Settings


class FailureFixtureAI:
    def __init__(self):
        self.failure = None
        self.effect = None

    def analyse(self, context, examples):
        if self.effect:
            self.effect()
        if self.failure:
            raise self.failure
        return dict(report_type='COMPLAINT', relevance='SUPPORT', category='WIFI',
                    severity='LOW', uncertainty=False, requires_human=False,
                    summary='The tenant reports intermittent connectivity.',
                    evidence=context['case']['description'], record_ids=[],
                    response='Which devices lose their connection, and when did this start?',
                    plan='Ask which devices are affected.')

    def public_reply_preview(self, context):
        return 'We are sorry the connection keeps dropping. Which devices are affected?'


class PublicFailureDraftTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        settings = patch('belive.service.load_settings', return_value=Settings())
        settings.start()
        self.addCleanup(settings.stop)
        shared = patch('belive.shared_memory.enabled', return_value=False)
        shared.start()
        self.addCleanup(shared.stop)
        network = patch('belive.public_replies.request_json', side_effect=AssertionError('No platform requests allowed'))
        self.platform = network.start()
        self.addCleanup(network.stop)
        provider = patch('belive.hosted_ai.generate', side_effect=AssertionError('No provider calls allowed'))
        provider.start()
        self.addCleanup(provider.stop)
        self.ai = FailureFixtureAI()
        self.service = Service(Path(self.tmp.name) / 'fixture.db', self.ai)

    def command(self, name, **data):
        return self.service.command(name, data, secrets.token_hex(12))

    def intake(self, platform='FACEBOOK', **extra):
        return self.command('intake', title='Intermittent room Wi-Fi',
                            description='The room connection disconnects every evening.',
                            platform=platform, source_id=secrets.token_hex(12), **extra)

    def saved(self, case):
        with self.service.store.connect() as db:
            return self.service.store.get(db, 'case', case['id'])

    def rows(self, kind):
        with self.service.store.connect() as db:
            return self.service.store.all(db, kind)

    def action(self, case, action, **extra):
        return self.command('case_action', id=case['id'], revision=self.saved(case)['revision'],
                            action=action, **extra)

    def fail(self, case):
        self.ai.failure = AgentFailure('HERMES_TIMEOUT', [
            {'agent': 'Complaint Analysis Agent', 'status': 'FAILED', 'error': 'HERMES_TIMEOUT'}])
        return self.service.analyse(case['id'])

    def test_initial_public_acknowledgement_is_not_retained_as_a_failed_ai_draft(self):
        for platform in ('GOOGLE', 'FACEBOOK', 'THREADS'):
            with self.subTest(platform=platform):
                case = self.intake(platform)
                self.assertIn('contact', case['draft'])
                job = self.fail(case)
                current = self.saved(case)
                self.assertEqual(job['status'], 'FAILED')
                self.assertEqual(job['error'], 'HERMES_TIMEOUT')
                self.assertEqual(job['agent_trace'][0]['status'], 'FAILED')
                self.assertEqual(current['status'], 'HUMAN_REVIEW')
                self.assertTrue(current['handoff'])
                self.assertEqual(current['draft'], '')
                self.assertIsNone(current['analysis'])
                self.assertIn('HERMES_TIMEOUT', current['review_reason'])
                self.assertTrue(any(row['entity'] == case['id'] and row['kind'] == 'STAFF_ALERT'
                                    for row in self.rows('outbox')))
        self.platform.assert_not_called()

    def test_failed_reassessment_archives_and_invalidates_previous_ai_draft_and_preview(self):
        case = self.intake()
        self.service.analyse(case['id'])
        with patch('belive.public_diagnostics.prepare', return_value={
                'state': 'NEEDS_DETAILS', 'details': {}, 'research_summary': '', 'sources': []}), \
             patch('belive.public_diagnostics.validate_reply'):
            self.service.prepare_public_preview(case['id'], self.saved(case)['revision'], 'Fixture reviewer')
        previous = self.saved(case)
        with self.service.store.connect() as db:
            self.assertTrue(public_learning.current(self.service, db, previous))
        self.fail(case)
        current = self.saved(case)
        self.assertEqual(current['draft'], '')
        self.assertIsNone(current['analysis'])
        for field in ('ai_draft_original', 'draft_tip_ids', 'public_reply_preview', 'public_guidance_prepared'):
            self.assertNotIn(field, current)
        with self.service.store.connect() as db:
            history = self.service.store.history(db, 'failed_ai_case_state', case['id'])
            self.assertEqual(history[0]['draft'], previous['draft'])
            self.assertEqual(history[0]['public_reply_preview'], previous['public_reply_preview'])
            self.assertFalse(public_learning.current(self.service, db, current))
            self.assertFalse(public_draft_jobs.eligible(current))
        self.assertFalse(public_replies.eligibility(self.service, current)['ready'])
        with self.assertRaisesRegex(ValueError, 'confirmed, active public complaint assessment'):
            self.service.prepare_public_preview(case['id'], current['revision'], 'Fixture reviewer')
        with self.assertRaisesRegex(ValueError, 'confirmed, active public complaint assessment'):
            public_draft_jobs.queue(self.service, case['id'], current['revision'], 'Fixture reviewer', manual=True)
        with self.assertRaisesRegex(ValueError, 'Assess this complaint'):
            public_replies.publish(self.service, {'id': case['id'], 'revision': current['revision'],
                'text': previous['public_reply_preview']['text'], 'confirmed': True},
                'Fixture reviewer', secrets.token_hex(12))
        self.platform.assert_not_called()

    def test_explicit_staff_draft_survives_failure_without_old_ai_attribution(self):
        for earlier_ai in (False, True):
            with self.subTest(earlier_ai=earlier_ai):
                case = self.intake()
                self.ai.failure = None
                if earlier_ai:
                    self.service.analyse(case['id'])
                text = 'Staff will review the connection history and contact you privately.'
                self.action(case, 'draft', note=text)
                self.fail(case)
                current = self.saved(case)
                self.assertEqual(current['draft'], text)
                self.assertIsNone(current['analysis'])
                self.assertNotIn('ai_draft_original', current)
                self.assertNotIn('draft_tip_ids', current)
                self.assertEqual(current['status'], 'HUMAN_REVIEW')

    def assessment_without_response(self, case):
        original=self.ai.analyse
        def assessment_only(context,examples):
            result=original(context,examples)
            result.pop('response',None);result.pop('plan',None)
            result['uncertainty']=True
            return result
        self.ai.analyse=assessment_only
        try:
            job=self.service.analyse(case['id'])
            self.assertEqual(job['status'],'COMPLETED')
            self.assertTrue(self.saved(case)['analysis']['uncertainty'])
        finally:self.ai.analyse=original

    def test_no_response_assessment_does_not_change_staff_draft_authorship(self):
        case=self.intake()
        text='Staff will review the signal history and contact you with the next step.'
        self.action(case,'draft',note=text)
        before=copy.deepcopy(self.saved(case)['draft_writer'])
        self.assessment_without_response(case)
        self.assertEqual(self.saved(case)['draft'],text)
        self.assertEqual(self.saved(case)['draft_writer'],before)
        self.fail(case)
        self.assertEqual(self.saved(case)['draft'],text)
        self.assertEqual(self.saved(case)['draft_writer'],before)
        self.assertIsNone(self.saved(case)['analysis'])
        self.assertNotIn('ai_draft_original',self.saved(case))

    def test_no_response_assessment_does_not_protect_stale_ai_draft(self):
        case=self.intake()
        self.service.analyse(case['id'])
        self.assertEqual(self.saved(case)['draft_writer']['kind'],'AI')
        self.assessment_without_response(case)
        self.assertTrue(self.saved(case)['draft'])
        self.fail(case)
        self.assertEqual(self.saved(case)['draft'],'')
        self.assertNotIn('draft_writer',self.saved(case))

    def test_explicit_staff_save_of_identical_ai_text_has_staff_authorship(self):
        case=self.intake()
        self.service.analyse(case['id'])
        text=self.saved(case)['draft']
        self.action(case,'draft',note=text)
        self.assertEqual(self.saved(case)['draft_writer']['kind'],'STAFF')
        self.assessment_without_response(case)
        self.fail(case)
        self.assertEqual(self.saved(case)['draft'],text)
        self.assertNotIn('ai_draft_original',self.saved(case))

    def test_changed_text_cannot_reuse_an_earlier_staff_author_marker(self):
        case=self.intake()
        self.action(case,'draft',note='Staff wrote this exact reviewed response.')
        with self.service.store.connect() as db:
            changed=self.service.store.get(db,'case',case['id'])
            changed['draft']='Different unproven text must not inherit that authorship.'
            self.service.store.put(db,'case',changed)
        self.fail(case)
        self.assertEqual(self.saved(case)['draft'],'')
        self.assertNotIn('draft_writer',self.saved(case))

    def test_legacy_ambiguous_authorship_fails_closed_and_archives_the_text(self):
        case=self.intake()
        text='A staff draft from an older installation without a content-bound marker.'
        self.action(case,'draft',note=text)
        with self.service.store.connect() as db:
            legacy=self.service.store.get(db,'case',case['id']);legacy.pop('draft_writer',None)
            self.service.store.put(db,'case',legacy)
        self.assessment_without_response(case)
        self.fail(case)
        self.assertEqual(self.saved(case)['draft'],'')
        with self.service.store.connect() as db:
            history=self.service.store.history(db,'failed_ai_case_state',case['id'])
        self.assertEqual(history[0]['draft'],text)

    def test_concurrent_staff_edit_keeps_priority_over_failed_generation(self):
        case = self.intake()
        text = 'New staff wording recorded while the model request was running.'
        self.ai.effect = lambda: self.action(case, 'draft', note=text)
        job = self.fail(case)
        self.assertEqual(job['status'], 'STALE')
        current = self.saved(case)
        self.assertEqual(current['draft'], text)
        self.assertIsNone(current['analysis'])
        with self.service.store.connect() as db:
            self.assertEqual(self.service.store.history(db, 'failed_ai_case_state', case['id']), [])

    def test_private_handover_receipt_remains_a_system_message_and_is_deduplicated(self):
        case = self.intake('INTERNAL', entrypoint='TENANT_WEBSITE')
        self.fail(case)
        self.fail(case)
        current = self.saved(case)
        self.assertEqual(current['draft'], '')
        messages = [row for row in self.rows('message') if row['case_id'] == case['id']]
        self.assertEqual(len(messages), 1)
        self.assertEqual(messages[0]['sender'], 'SYSTEM')
        self.assertIn('staff queue', messages[0]['text'])
        self.assertFalse(any(row['sender'] == 'AI_SUPPORT' for row in messages))

    def test_private_ai_draft_is_invalidated_after_failure_too(self):
        case = self.intake('INTERNAL')
        self.service.analyse(case['id'])
        self.assertTrue(self.saved(case)['draft'])
        self.fail(case)
        self.assertEqual(self.saved(case)['draft'], '')
        self.assertIsNone(self.saved(case)['analysis'])

    def test_failure_on_a_public_continuation_keeps_actual_provider_failure_visible(self):
        case = self.intake()
        with self.service.store.connect() as db:
            case['public_guidance_turn'] = {'id': 'fixture-turn', 'text': 'It still disconnects.'}
            self.service.store.put(db, 'case', case)
        job = self.fail(case)
        self.assertEqual(job['status'], 'FAILED')
        self.assertIn('HERMES_TIMEOUT', self.saved(case)['review_reason'])
        self.assertEqual(self.saved(case)['draft'], '')
        self.assertNotIn('public_guidance_turn', self.saved(case))

    def test_successful_explicit_retry_creates_a_new_validated_draft(self):
        case = self.intake()
        self.fail(case)
        self.ai.failure = None
        job = self.service.analyse(case['id'])
        current = self.saved(case)
        self.assertEqual(job['status'], 'COMPLETED')
        self.assertEqual(current['analysis']['report_type'], 'COMPLAINT')
        self.assertEqual(current['draft'], current['analysis']['response'])
        self.assertEqual(current['ai_draft_original'], current['draft'])

    def test_provider_error_details_never_enter_case_job_or_audit(self):
        case = self.intake()
        self.ai.failure = RuntimeError('fixture-private-provider-key-and-url')
        self.service.analyse(case['id'])
        with self.service.store.connect() as db:
            captured = json.dumps([self.saved(case), self.rows('job'), self.service.store.audit(db)])
        self.assertNotIn('fixture-private-provider-key-and-url', captured)
        self.assertIn('AI_FAILED_OR_INVALID', captured)


if __name__ == '__main__':
    unittest.main()
