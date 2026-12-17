"""SIMPLE public replies with synthetic API traffic, no real tokens or platform writes."""
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

from belive import automation, connectors, public_draft_jobs, public_replies, simple_auto
from belive.service import Service
from belive.store import digest, now
from test_backend import FakeAI


QUESTION = 'Wi-Fi keeps disconnecting on my phone. What checks can I try if the laptop still works?'
APPROVED = automation.PUBLIC_SOURCE_WORDING['wifi_checks']
FREE_TEXT = 'This draft is for staff review only and must never be sent automatically.'
LOCATION = 'accounts/111/locations/222'


def minutes_ago(count):
    return (datetime.now(timezone.utc) - timedelta(minutes=count)).isoformat()


class SimpleAI(FakeAI):
    def classify_public_guidance(self, title, question, original, lessons):
        return {'can_answer': True, 'topics': ['wifi_checks']}

    def public_reply_preview(self, context):
        return FREE_TEXT


class SimpleAutoSendTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.service = Service(Path(temporary.name) / 'synthetic.db', SimpleAI())
        self.calls = []
        self.on_first_read = None
        self.uncertain_write = False
        self.visible_text = QUESTION
        self.live_facebook_author = '999'
        self.live_threads_user = 'resident'
        self.google_existing = ''
        self.enterContext(patch.dict(os.environ, BELIVE_GOOGLE_REPLY_ENABLED='true'))
        self.enterContext(patch('belive.public_diagnostics.prepare', return_value={
            'state': 'NEEDS_DETAILS', 'details': {}, 'research_summary': '', 'sources': []}))
        for module in ('belive.google_replies', 'belive.public_replies'):
            self.enterContext(patch(module + '.request_json', side_effect=self.transport))
            self.enterContext(patch(module + '.get_value', side_effect=lambda name, **kw:
                                    'v27.0' if name == 'BELIVE_FACEBOOK_VERSION' else 'local-fixture'))
        self.enterContext(patch('belive.connectors.read_followups', return_value=[]))
        self.enterContext(patch('belive.connectors.request_json', side_effect=AssertionError('Unexpected connector')))
        self.enterContext(patch('belive.hosted_ai.generate', side_effect=AssertionError('Unexpected model call')))

    def transport(self, url, token, payload=None, method=None, **kwargs):
        path = urlsplit(url).path
        self.calls.append((path, payload, method))
        if payload is not None:
            if self.uncertain_write:
                raise TimeoutError('Simulated loss of acknowledgement')
            if path.endswith('/777/comments'):
                return {'id': '777_123'}
            if path.endswith('/111/threads'):
                return {'id': '444'}
            if path.endswith('/111/threads_publish'):
                return {'id': '555'}
            if path.endswith('/reviews/reviewA/reply'):
                return {'comment': payload['comment'], 'updateTime': now()}
        if self.on_first_read:
            hook, self.on_first_read = self.on_first_read, None
            hook()
        if path.endswith('/me'):
            return {'id': '111', 'username': 'company', 'name': 'Example', 'category': 'Test Page'}
        if path.endswith('/111_222'):
            return {'id': '111_222', 'from': {'id': '111'}}
        if path.endswith('/111_222/comments'):
            return {'data': [{'id': '777', 'message': self.visible_text, 'can_comment': True,
                              'from': {'id': self.live_facebook_author}}]}
        if path.endswith('/222'):
            return {'id': '222', 'owner': {'id': '111'}}
        if path.endswith('/222/replies'):
            return {'data': [{'id': '333', 'text': self.visible_text, 'username': self.live_threads_user}]}
        if path.endswith('/444'):
            return {'id': '444', 'status': 'FINISHED'}
        if path.endswith('/reviews/reviewA'):
            review = {'name': LOCATION + '/reviews/reviewA', 'comment': self.visible_text}
            if self.google_existing:
                review['reviewReply'] = {'comment': self.google_existing, 'updateTime': now()}
            return review
        raise AssertionError('Unexpected local test request: ' + path)

    def writes(self):
        return [(path, payload, method) for path, payload, method in self.calls if payload is not None]

    def collect(self, platform='FACEBOOK', enabled=True, age=1, guidance=True, **overrides):
        resource = {'FACEBOOK': '111/feed', 'THREADS': '111/threads', 'GOOGLE': LOCATION}[platform]
        source = dict(id='SRC-' + platform, platform=platform, resource=resource, authorised=True,
                      enabled=True, lookback_days=30, auto_reply_simple=enabled,
                      auto_reply_since=minutes_ago(2) if enabled else '')
        with self.service.store.connect() as db:
            self.service.store.put(db, 'source', source)
        timestamp = minutes_ago(age)
        row = dict(text=QUESTION, source_created_at=timestamp)
        if platform == 'FACEBOOK':
            row.update(id='777', parent_source_id='111_222', public_source_kind='FACEBOOK_COMMENT',
                       source_author_key='FACEBOOK:999', platform_root_id='111_222', provider_verified=True)
        elif platform == 'THREADS':
            row.update(id='333', parent_source_id='222', platform_root_id='222',
                       source_author_key='THREADS:resident', provider_verified=True)
        else:
            row.update(id=LOCATION + '/reviewA', source_updated_at=timestamp)
        row.update(overrides)
        with patch.object(connectors, 'read_source', return_value=[row]):
            ids = connectors.scan(self.service, source['id'])
        self.assertEqual(len(ids), 1)
        self.cid = ids[0]
        self.assertEqual(self.service.analyse(self.cid)['status'], 'COMPLETED')
        if guidance:
            self.assertEqual(self.current()['draft'], APPROVED)

    def current(self):
        with self.service.store.connect() as db:
            return self.service.store.get(db, 'case', self.cid)

    def change(self, kind='case', **values):
        with self.service.store.connect() as db:
            key = self.cid if kind == 'case' else 'SRC-' + self.current()['platform']
            record = self.service.store.get(db, kind, key)
            record.update(values)
            self.service.store.put(db, kind, record)

    def draft(self, manual=False):
        public_draft_jobs.queue(self.service, self.cid, self.current()['revision'],
                                'Staff rewrite' if manual else 'Automatic public reply draft', manual=manual)
        public_draft_jobs.run_next(self.service)
        preview = self.current()['public_reply_preview']
        if preview['agent'] == 'Approved SIMPLE guidance':
            self.assertFalse(manual)
            self.assertEqual(preview['text'], APPROVED)
        else:
            self.assertEqual(preview['text'], FREE_TEXT)

    def assert_automatic(self):
        receipt = self.current()['public_reply']
        self.assertIs(receipt['automatic'], True)
        self.assertEqual(receipt['status'], 'POSTED')
        self.assertEqual(receipt['text'], APPROVED)
        self.assertEqual(receipt['guidance_topic'], 'wifi_checks')
        with self.service.store.connect() as db:
            actions = [r[0] for r in db.execute('SELECT action FROM events WHERE entity=?', (self.cid,))]
        self.assertIn('SIMPLE_AUTO_REPLY_STARTED', actions)
        self.assertIn('PUBLIC_REPLY_POSTED', actions)
        self.assertNotIn('PUBLIC_REPLY_APPROVED', actions)

    def test_facebook_sends_approved_text_once_under_original_comment(self):
        self.collect()
        self.draft()
        self.assert_automatic()
        simple_auto.maybe_send(self.service, self.cid)
        self.assertEqual(len(self.writes()), 1)
        path, body, _ = self.writes()[0]
        self.assertTrue(path.endswith('/777/comments'))
        self.assertEqual(body, {'message': APPROVED})

    def test_threads_targets_exact_reply_and_publishes_only_one_container(self):
        self.collect('THREADS')
        self.draft()
        self.assert_automatic()
        simple_auto.maybe_send(self.service, self.cid)
        self.assertEqual(len(self.writes()), 2)
        create, publish = self.writes()
        self.assertEqual(create[1]['text'], APPROVED)
        self.assertEqual(create[1]['reply_to_id'], '333')
        self.assertEqual(publish[1], {'creation_id': '444'})

    def test_google_targets_individual_review(self):
        self.collect('GOOGLE')
        self.draft()
        self.assert_automatic()
        self.assertEqual(len(self.writes()), 1)
        path, body, method = self.writes()[0]
        self.assertTrue(path.endswith('/reviews/reviewA/reply'))
        self.assertEqual((method, body), ('PUT', {'comment': APPROVED}))

    def test_existing_google_reply_cannot_be_replaced(self):
        self.google_existing = 'A member of staff already replied.'
        self.collect('GOOGLE')
        self.draft()
        self.assertFalse(self.writes())

    def test_disabled_source_stays_in_preview(self):
        self.collect(enabled=False)
        self.draft()
        self.assertEqual(self.current()['public_reply_preview']['text'], APPROVED)
        self.assertFalse(self.calls)

    def test_older_comment_stays_in_preview(self):
        self.collect(age=15)
        self.draft()
        self.assertFalse(self.calls)

    def test_source_time_missing_stays_in_preview(self):
        self.collect(source_created_at=None)
        self.draft()
        self.assertFalse(self.calls)

    def test_unverified_facebook_author_stays_in_preview(self):
        self.collect(provider_verified=False)
        self.draft()
        self.assertFalse(self.calls)

    def test_edited_item_stays_in_preview(self):
        self.collect(source_updated_at=now())
        self.draft()
        self.assertFalse(self.calls)

    def test_google_publishing_disabled_keeps_draft_only(self):
        with patch.dict(os.environ, BELIVE_GOOGLE_REPLY_ENABLED='false'):
            self.collect('GOOGLE')
            self.draft()
        self.assertFalse(self.calls)

    def test_manual_rewrite_never_triggers_a_send(self):
        self.collect()
        self.draft(manual=True)
        self.assertFalse(self.calls)

    def test_reenabled_source_does_not_inherit_queued_consent(self):
        self.collect()
        self.change('source', auto_reply_since=now())
        self.draft()
        self.assertFalse(self.calls)

    def test_disabling_source_during_preflight_stops_delivery(self):
        self.collect()
        self.on_first_read = lambda: self.change('source', auto_reply_simple=False)
        self.draft()
        self.assertIsNone(self.on_first_read)
        self.assertFalse(self.writes())

    def test_comment_edited_on_platform_stops_delivery(self):
        self.collect()
        self.visible_text = 'I now need a person to help.'
        self.draft()
        self.assertTrue(self.calls)
        self.assertFalse(self.writes())

    def test_author_changed_even_with_identical_facebook_text(self):
        self.collect()
        self.live_facebook_author = '888'
        self.draft()
        self.assertTrue(self.calls)
        self.assertFalse(self.writes())

    def test_cannot_reply_to_own_threads_account(self):
        self.live_threads_user = 'company'
        self.collect('THREADS', source_author_key='THREADS:company')
        self.draft()
        self.assertFalse(self.writes())

    def test_explicit_request_for_staff_overrides_low_risk_assessment(self):
        self.collect(text=QUESTION + ' Please get a staff member to help.', guidance=False)
        self.draft()
        self.assertTrue(self.current()['handoff'])
        self.assertFalse(self.calls)

    def test_unconfirmed_write_never_retried(self):
        self.collect()
        self.uncertain_write = True
        self.draft()
        self.assertEqual(self.current()['public_reply']['status'], 'UNKNOWN')
        simple_auto.maybe_send(self.service, self.cid)
        self.assertEqual(len(self.writes()), 1)

    def test_staff_confirmation_cannot_be_bypassed_with_automatic_field(self):
        self.collect()
        self.draft(manual=True)
        with self.assertRaises(ValueError):
            public_replies.publish(self.service, dict(id=self.cid, revision=self.current()['revision'],
                                   text=FREE_TEXT, automatic=True), 'Staff', 'staff-edit-001')
        self.assertFalse(self.calls)

    def test_unsafe_cases_never_auto_send(self):
        self.collect()
        # Prepare a current preview without dispatching it. Each change tests one guard.
        with patch.object(simple_auto, 'maybe_send', return_value=None):
            self.draft()
        baseline = self.current()
        for change in (
            {'severity': 'MEDIUM'}, {'severity': 'HIGH'}, {'handoff': True}, {'owner': 'Staff'},
            {'automation_paused': True}, {'status': 'CLOSED'}, {'public_test_fixture': True},
            {'test_only': True}, {'source_versions': baseline['source_versions'] * 2},
            {'public_collection_binding': {}}, {'auto_reply_origin': {}},
            {'public_guidance_topics': ['wifi_checks', 'report_wifi']},
            {'draft_writer': {'kind': 'STAFF', 'content_hash': digest(APPROVED)}},
            {'public_reply': {'status': 'POSTED'}}, {'public_reply': {'status': 'PENDING'}},
            {'public_reply': {'status': 'FAILED'}}, {'public_reply': {'status': 'UNKNOWN'}},
            {'public_guidance_prepared': False}, {'public_guidance_topics': ['custom']},
            {'draft': FREE_TEXT, 'draft_writer': {'kind': 'AI', 'content_hash': digest(FREE_TEXT)}},
            {'analysis': dict(baseline['analysis'], report_type='ENQUIRY')},
            {'analysis': dict(baseline['analysis'], requires_human=True)},
            {'analysis': dict(baseline['analysis'], uncertainty=True)},
            {'analysis': dict(baseline['analysis'], severity='HIGH')},
        ):
            with self.subTest(change=change):
                with self.service.store.connect() as db:
                    self.service.store.put(db, 'case', {**baseline, **change})
                simple_auto.maybe_send(self.service, self.cid)
                self.assertFalse(self.writes())
