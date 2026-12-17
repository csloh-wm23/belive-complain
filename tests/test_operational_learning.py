"""Operational learning checks. Temporary SQLite, fictional inputs, no model or platform calls."""
import secrets
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from belive import experience_learning, public_learning, reply_learning, shared_memory, whatsapp
from belive.service import Service
from belive.settings import Settings
from test_backend import FakeAI
from test_whatsapp import fixture_assessment, plan


QUESTION = 'My phone keeps losing Wi-Fi in the evening. What details should I record?'
ANSWER = 'Record when Wi-Fi drops and whether other devices lose their connection too.'
TIP = 'Ask what happened during the most recent disconnection.'


class LearningProbe(FakeAI):
    def __init__(self):
        super().__init__()
        self.observed = []
        self.hook = None

    def classify_public_guidance(self, title, text, prior, lessons):
        self.observed.append((set(lessons), set()))
        return {'can_answer': True, 'topics': list(lessons) or ['general_support']}

    def conversational_reply(self, history, text, lessons, known_location=None, writing_tips=None):
        self.observed.append((set(lessons), {x['id'] for x in writing_tips}))
        if self.hook:
            self.hook()
        return 'Please record what you observed.', list(lessons)

    def experience_reply(self, question, guidance):
        self.observed.append(guidance)
        return 'Please record your observations.'


class OperationalLearningTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ai = LearningProbe()
        with patch('belive.service.load_settings', return_value=Settings()):
            self.s = Service(Path(tmp.name)/'isolated.db', self.ai)
        self.net = self.enterContext(patch('belive.whatsapp.request_json', side_effect=AssertionError('No network')))
        self.addCleanup(self.net.assert_not_called)

    def command(self, name, **payload):
        return self.s.command(name, payload, secrets.token_hex(16))

    def seed(self, *, sample, shared=False, remote=False):
        with self.s.store.connect() as db:
            if not remote:
                self.s.store.put(db, 'case', dict(id='source', title='Source', description='Earlier request.', status='CLOSED',
                                                  category='WIFI', sample_data=sample))
                self.s.store.put(db, 'feedback', dict(id='exp', case_id='source', verdict='CORRECTED',
                                                      public_question=QUESTION, text=ANSWER, at='2026-01-01'))
                self.s.store.put(db, 'reply_learning', dict(id='tip', case_id='source', question=QUESTION, tip=TIP,
                    approved=True, status='APPROVED', category='WIFI', revision=1, scope_condo=None,
                    sample_data=sample, at='2026-01-01'))
            if shared:
                self.s.store.put(db, 'memory_connection', dict(id='shared', backend='repository'))
                for kind, fields in [('experience', dict(id='exp', answer=ANSWER)), ('tip', dict(id='tip', tip=TIP))]:
                    value = dict(**fields, question=QUESTION, enabled=True, sample_data=sample, category='WIFI')
                    key = kind+':'+value['id']
                    self.s.store.put(db, 'memory_record', dict(id=key, key=key, kind=kind, value=value, revision=1))

    def website(self, sample=False):
        receipt = self.s.website_submit(dict(title='Connection advice', description=QUESTION), secrets.token_hex(16))
        if sample:
            with self.s.store.connect() as db:
                case = self.s.store.get(db, 'case', receipt['id'])
                self.s.store.put(db, 'case', {**case, 'sample_data':True})
        return receipt

    def withdraw(self):
        self.command('feedback', id='source', verdict='REJECTED')
        self.command('reply_learning_action', id='tip', revision=1, action='revoke')

    def test_rejected_records_stay_in_history_but_leave_every_operational_path_before_sync(self):
        self.seed(shared=True, sample=False)
        self.withdraw()
        with self.s.store.connect() as db:
            self.assertIsNone(shared_memory.experiences(self.s, db)[0]['case_id'])
            self.assertTrue(shared_memory.records(self.s, db, 'tip')[0]['enabled'])
            self.assertEqual(self.s.public_lessons(db), {})
            self.assertEqual(self.s.styles(db), [])
            self.assertEqual(experience_learning.experiences(self.s, db), [])
            self.assertEqual(reply_learning.matching(self.s, db, QUESTION), [])
            self.assertEqual(whatsapp._approved_learning(self.s, db, QUESTION, simulated=False), ([], []))
        self.s.analyse(self.website()['id'])
        self.assertEqual(self.ai.observed, [(set(), set())])

    def test_withdrawal_during_website_reply_prevents_publication(self):
        self.seed(shared=True, sample=False)
        self.ai.hook = self.withdraw
        case = self.website()
        self.assertEqual(self.s.analyse(case['id'])['status'], 'STALE')
        self.assertEqual(self.ai.observed, [({'SHARED-exp'}, {'SHARED-tip'})])
        with self.s.store.connect() as db:
            self.assertNotIn('automatic_answer', self.s.store.get(db, 'case', case['id']))

    def test_withdrawal_while_comparison_is_queued_blocks_provider_call(self):
        self.seed(shared=True, sample=False)
        run = self.command('learning_start', category='WIFI', question=QUESTION)
        experience_learning.execute(self.s, run['id'])
        self.command('learning_improve', id=run['id'], confirmed=True)
        self.withdraw()
        experience_learning.execute(self.s, run['id'])
        self.assertEqual(self.ai.observed, [None])
        with self.s.store.connect() as db:
            self.assertEqual(self.s.store.get(db, 'learning_run', run['id'])['status'], 'STALE')

    def test_live_public_assessment_and_website_exclude_local_samples_but_demo_keeps_them(self):
        self.seed(sample=True)
        public = self.command('intake', platform='FACEBOOK', title='Public question', description=QUESTION)
        self.s.analyse(public['id'])
        self.assertEqual(self.ai.calls[-1][1], [])
        self.s.analyse(self.website()['id'])
        self.s.analyse(self.website(sample=True)['id'])
        self.assertEqual(self.ai.observed, [(set(), set()), (set(), set()), ({'exp'}, {'tip'})])

    def test_customer_supplied_title_and_flags_do_not_enable_demo_guidance(self):
        self.seed(sample=True)
        receipt = self.s.website_submit(dict(title='[TEST] My connection', description=QUESTION,
                                             sample_data=True, demo_only=True, test_only=True),
                                        secrets.token_hex(16), browser_token=self.s.browser_session(None))
        self.s.analyse(receipt['id'])
        self.assertEqual(self.ai.observed, [(set(), set())])
        with self.s.store.connect() as db:
            target = dict(entrypoint='TENANT_PORTAL', title='[SAMPLE] A real customer')
            self.assertEqual(self.s.styles(db, target=target), [])

    def test_registered_threads_test_can_use_demo_guidance_without_a_title_marker(self):
        self.seed(sample=True)
        target = dict(entrypoint='PUBLIC_SOURCE', platform='THREADS', title='TEST ONLY — Public tenant feedback',
                      public_source_kind='THREADS_OWN_REPLY_TEST', test_only=True, description=QUESTION, category='WIFI')
        with self.s.store.connect() as db:
            selected = public_learning.select(self.s, db, target)
            self.assertEqual({x['id'] for x in selected}, {'exp','tip'})

    def test_restored_samples_cannot_enter_real_replies_or_leave_a_simulator_queue(self):
        self.seed(shared=True, remote=True, sample=True)
        self.s.analyse(self.website()['id'])
        self.assertEqual(self.ai.observed, [(set(), set())])
        with self.s.store.connect() as db:
            self.assertEqual(whatsapp._approved_learning(self.s, db, QUESTION, simulated=False), ([], []))
            tips, lessons = whatsapp._approved_learning(self.s, db, QUESTION, simulated=True)
            self.assertEqual([x['id'] for x in tips+lessons], ['SHARED-tip', 'SHARED-exp'])
            versions = whatsapp._local_learning_versions(tips, lessons)
            self.assertFalse(whatsapp._local_learning_stale(self.s, db, versions, simulated=True))
            self.assertTrue(whatsapp._local_learning_stale(self.s, db, versions, simulated=False))

    def test_restored_approved_general_guidance_still_works_for_real_scope(self):
        self.seed(shared=True, remote=True, sample=False)
        self.s.analyse(self.website()['id'])
        self.assertEqual(self.ai.observed, [({'SHARED-exp'}, {'SHARED-tip'})])
        target = dict(platform='FACEBOOK', entrypoint='PUBLIC_SOURCE', category='WIFI', description=QUESTION)
        with self.s.store.connect() as db:
            self.assertEqual({x['id'] for x in public_learning.select(self.s, db, target)}, {'SHARED-exp','SHARED-tip'})
            tips, lessons = whatsapp._approved_learning(self.s, db, QUESTION, simulated=False)
            self.assertEqual([x['id'] for x in tips+lessons], ['SHARED-tip','SHARED-exp'])

    def test_private_wording_cannot_cross_customers_or_become_public_guidance(self):
        with self.s.store.connect() as db:
            self.s.store.put(db, 'case', dict(id='private', tenant_id='tenant-a', status='CLOSED', category='WIFI'))
            self.s.store.put(db, 'feedback', dict(id='private-wording', case_id='private', verdict='APPROVED',
                text='Private case detail from the original answer.', share=True))
            self.assertEqual(len(self.s.styles(db, target={'tenant_id':'tenant-a'})), 1)
            self.assertEqual(self.s.styles(db, target={'tenant_id':'tenant-b'}), [])
            self.assertEqual(self.s.styles(db, target={'entrypoint':'PUBLIC_SOURCE'}), [])
            self.assertEqual(self.s.public_lessons(db), {})

    def test_legacy_whatsapp_queue_without_local_evidence_is_reassessed_before_delivery(self):
        self.seed(sample=True)
        intake = self.command('wa_simulate', customer='isolated', text=QUESTION)
        with patch('belive.whatsapp.deliver'), patch('belive.whatsapp_ai.reply', return_value=plan()), \
             patch('belive.whatsapp_ai.review', return_value=True), \
             patch('belive.whatsapp_triage.assess', side_effect=fixture_assessment):
            whatsapp.process_thread(self.s, intake['thread_id'])
        with self.s.store.connect() as db:
            pending = self.s.store.all(db,'wa_outgoing')[0]
            self.assertEqual(pending['learning_provided']['experience_ids'], ['exp'])
            pending.pop('local_learning_versions')
            self.s.store.put(db, 'wa_outgoing', pending)
        self.assertEqual(whatsapp.deliver(self.s, pending['id'])['status'], 'SUPERSEDED')
        with self.s.store.connect() as db:
            self.assertTrue(any(x['status']=='PENDING' for x in self.s.store.all(db, 'wa_turn')))
            self.assertFalse(any(x['direction']=='AI' for x in self.s.store.all(db, 'wa_message')))


if __name__ == '__main__':
    unittest.main()
