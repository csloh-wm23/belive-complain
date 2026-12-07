"""Scheduled collection continues the same public case without external writes."""
import copy
import secrets
import tempfile
import unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path
from unittest.mock import patch

from belive import connectors, public_preview
from belive.service import Service
from server import Tasks
from test_backend import FakeAI


class ContinuationAI(FakeAI):
    def __init__(self):
        super().__init__()
        self.drafts=[]

    def analyse(self,context,examples):
        result=super().analyse(context,examples)
        return {**result,'category':'MAINTENANCE','severity':'MEDIUM','requires_human':True,
                'summary':'The shared washer still needs attention.','evidence_field':'description'}

    def public_reply_preview(self,context):
        self.drafts.append(copy.deepcopy(context))
        latest=(context.get('public_followups') or [{}])[-1].get('text','')
        return 'We have noted your update: '+latest if latest else 'What brand and model is the shared washer?'


class PublicFollowupPipelineTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.ai=ContinuationAI();self.service=Service(Path(self.tmp.name)/'test.db',self.ai)
        self.tasks=Tasks(self.service)
        self.source=self.service.command('source',{'platform':'FACEBOOK','resource':'123/feed','authorised':True},secrets.token_hex(16))
        at=(datetime.now(timezone.utc)-timedelta(minutes=1)).isoformat()
        self.original={'id':'123_10_20','text':'The shared washing machine is broken and nobody has updated me.',
                       'parent_source_id':'123_10','platform_root_id':'123_10','source_author_key':'FACEBOOK:55',
                       'provider_verified':True,'source_created_at':at,'public_source_kind':'FACEBOOK_COMMENT',
                       'public_url':'https://www.facebook.com/123/posts/10?comment_id=20'}
        self.initial=patch('belive.connectors.read_source',return_value=[self.original]).start()
        self.addCleanup(patch.stopall)
        self.followups=patch('belive.connectors.read_followups',return_value=[]).start()
        patch.object(self.tasks,'start',side_effect=lambda key,fn:fn()).start()
        patch('belive.public_diagnostics.prepare',return_value={'state':'NEEDS_DETAILS','details':{},'research_summary':'','sources':[]}).start()
        patch('belive.public_diagnostics.validate_reply',return_value=None).start()
        for target in ['belive.connectors.request_json','belive.public_replies.request_json','belive.google_replies.request_json','belive.hosted_ai.generate']:
            patch(target,side_effect=AssertionError('No platform write or live model in this fixture')).start()

    def rows(self,kind):
        with self.service.store.connect() as db:return self.service.store.all(db,kind)

    def scan(self):
        self.tasks.scan(self.source['id'])
        return self.rows('case')[0]

    def reply(self,case,**changes):
        return {'case_id':case['id'],'platform':'FACEBOOK','id':'123_10_21','text':'Still broken. I want staff to help.',
                'parent_source_id':self.original['id'],'conversation_root_id':self.original['id'],
                'platform_root_id':'123_10','source_author_key':'FACEBOOK:55','provider_verified':True,
                'public_url':'https://www.facebook.com/123/posts/10?comment_id=20&reply_comment_id=21',
                'source_created_at':self.original['source_created_at'],**changes}

    def test_scan_attaches_assesses_and_drafts_once_without_another_button(self):
        first=self.scan();original_description=first['description'];original_versions=first['source_versions']
        self.followups.return_value=[self.reply(first)]
        saved=self.scan()
        self.assertEqual(len(self.rows('case')),1)
        self.assertEqual(saved['id'],first['id'])
        self.assertEqual(saved['description'],original_description)
        self.assertEqual(saved['source_versions'],original_versions)
        self.assertEqual(len(self.rows('public_followup')),1)
        self.assertEqual(len(self.ai.calls),2)
        self.assertEqual(len(self.ai.drafts),2)
        self.assertEqual(self.ai.calls[-1][0]['case']['description'],self.reply(first)['text'])
        self.assertTrue(saved['handoff'])
        self.assertTrue(public_preview.is_current(saved,self.rows('public_followup')))
        self.assertIn('Still broken',saved['public_reply_preview']['text'])
        source=self.rows('source')[0]
        self.assertEqual(source['last_new_count'],0)
        self.assertEqual(source['last_followup_count'],1)
        self.scan()
        self.assertEqual(len(self.ai.calls),2)
        self.assertEqual(len(self.ai.drafts),2)
        self.assertEqual(self.rows('source')[0]['last_followup_count'],0)

    def test_wrong_author_never_creates_or_attaches_another_case(self):
        first=self.scan()
        self.followups.return_value=[self.reply(first,source_author_key='FACEBOOK:66')]
        saved=self.scan()
        self.assertEqual(saved['id'],first['id'])
        self.assertEqual(len(self.rows('case')),1)
        self.assertEqual(self.rows('public_followup'),[])
        self.assertEqual(len(self.ai.calls),1)

    def test_nested_read_failure_keeps_initial_collection_and_automatic_assessment(self):
        self.followups.side_effect=RuntimeError('A selected nested resource is unavailable')
        saved=self.scan()
        self.assertIsNotNone(saved['analysis'])
        self.assertIn('public_reply_preview',saved)
        source=self.rows('source')[0]
        self.assertEqual(source['status'],'COMPLETED')
        self.assertEqual(source['followup_status'],'FAILED')
        self.assertEqual(source['last_new_count'],1)

    def test_partial_nested_read_keeps_good_reply_and_records_warning(self):
        first=self.scan()
        self.followups.side_effect=connectors.FollowupReadFailure([self.reply(first)],1)
        saved=self.scan()
        self.assertEqual(len(self.rows('public_followup')),1)
        self.assertIn('Still broken',saved['public_reply_preview']['text'])
        self.assertEqual(self.rows('source')[0]['followup_status'],'PARTIAL')


if __name__=='__main__':unittest.main()
