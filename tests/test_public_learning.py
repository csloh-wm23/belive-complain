"""Reviewed public-draft reuse and withdrawal checks; no provider or platform calls."""
import copy
import json
import secrets
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from belive import public_learning as learning, public_draft_jobs as jobs
from belive.ai import SupportAI
from belive.service import Service
from belive.settings import Settings


QUESTION = 'How should repeated noise in a shared corridor be reported?'
LESSON = 'Record the dates and approximate times, the affected shared area, and whether the noise is happening now. Avoid confrontation and private details.'
REPLY = 'I am sorry the repeated noise disturbed you. Record the dates and approximate times, the shared area and whether it is happening now. Avoid confrontation.'
TIP = 'Acknowledge the repeated disturbance and ask whether it is happening now; avoid repeating an already answered question.'


class PublicLearningTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.ai = SupportAI(Settings(llm_model='fixture-only', llm_api_key=''), Path(self.tmp.name)/'memory')
        for boundary in ('belive.service.load_settings', 'belive.repository_memory.startup', 'belive.credentials.apply'):
            p = patch(boundary, return_value=Settings() if boundary.endswith('load_settings') else None)
            p.start(); self.addCleanup(p.stop)
        for boundary in ('belive.ai.native_request', 'belive.connectors.request_json', 'belive.public_replies.request_json'):
            p = patch(boundary, side_effect=AssertionError('External calls are forbidden'))
            p.start(); self.addCleanup(p.stop)
        p = patch('belive.public_diagnostics.prepare', return_value={
            'state':'NOT_APPLICABLE', 'details':{}, 'research_summary':'', 'sources':[]})
        p.start(); self.addCleanup(p.stop)
        self.service = Service(Path(self.tmp.name)/'fixture.db', self.ai)
        self.case = self.make_case()
        self.review_uses = True
        self.review_effect = None
        self.calls = []
        p = patch.object(self.ai, 'generate', side_effect=self.generate)
        p.start(); self.addCleanup(p.stop)

    def command(self, name, **payload):
        return self.service.command(name, payload, secrets.token_hex(16))

    def make_case(self, sample=False, **changes):
        case = self.command('intake', title=('[TEST] ' if sample else '')+'Fictional repeated corridor noise',
            description='There is repeated late-night noise in the shared corridor. How should I report it?',
            platform='FACEBOOK', source_id='123_'+secrets.token_hex(4))
        case.update(category='HOUSE_RULES',severity='MEDIUM',status='HUMAN_REVIEW',handoff=True,
            owner='Fictional staff',draft='Existing staff draft',analysis={
                'report_type':'COMPLAINT','relevance':'SUPPORT','severity':'MEDIUM','uncertainty':False,
                'summary':'A repeated shared-corridor disturbance needs staff follow-up.'})
        case.update(changes); self.save(case); return case

    def save(self, case):
        with self.service.store.connect() as db: self.service.store.put(db,'case',case)

    def saved(self):
        with self.service.store.connect() as db: return self.service.store.get(db,'case',self.case['id'])

    def lesson(self, sample=False, **changes):
        source = self.make_case(sample, status='CLOSED',closure_reason='STAFF_VERIFIED',verification='Fictional checked outcome')
        feedback = self.command('feedback',id=source['id'],verdict='CORRECTED',publish_public=True,
                                public_question=QUESTION,text=LESSON)
        if changes:
            feedback.update(changes)
            with self.service.store.connect() as db: self.service.store.put(db,'feedback',feedback)
        return source, feedback

    def tip(self, **changes):
        item = {'id':'RLF-FIXTURE-'+secrets.token_hex(3),'case_id':self.case['id'],
            'question':QUESTION,'tip':TIP,'category':'HOUSE_RULES','scope_condo':None,
            'approved':True,'status':'APPROVED','sample_data':False,'revision':1,'at':'2030-01-01'}
        item.update(changes)
        with self.service.store.connect() as db: self.service.store.put(db,'reply_learning',item)
        return item

    def selected(self):
        with self.service.store.connect() as db: return learning.select(self.service,db,self.saved())

    def generate(self, role, instruction, context, examples):
        self.calls.append((role,copy.deepcopy(context),copy.deepcopy(examples)))
        if role == 'Public Reply Preview Agent': return {'reply':REPLY}
        if role == 'Public Learning Review Agent':
            if self.review_effect: return self.review_effect(context)
            return {'grounded':True,'safe':True,'uncertainty':False,'unsupported_claims':[],
                'uses':[{'id':x['id'],'quote':'whether it is happening now',
                         'reason':'The actual reply asks whether the reported disturbance is happening now.'}
                        for x in context['approved_learning']] if self.review_uses else []}
        raise AssertionError('Unexpected role '+role)

    def prepare(self):
        case = self.saved()
        return self.service.prepare_public_preview(case['id'],case['revision'],'Fictional operator')

    def test_solved_reviewed_general_experience_and_tip_reach_final_draft_with_actual_quote_evidence(self):
        _, lesson = self.lesson(); tip = self.tip(); before = self.saved()
        preview = self.prepare()
        self.assertEqual(preview['learning_provided'],{'experience_ids':[lesson['id']],'writing_tip_ids':[tip['id']]})
        self.assertEqual(preview['learning_used']['experience_ids'],[lesson['id']])
        self.assertEqual(preview['learning_used']['writing_tip_ids'],[tip['id']])
        self.assertEqual([x[0] for x in self.calls],['Public Reply Preview Agent','Public Learning Review Agent'])
        for use in preview['learning_used']['evidence']: self.assertIn(use['quote'],preview['text'])
        after = self.saved()
        for field in ('status','severity','handoff','owner','draft','description','source_versions'):
            self.assertEqual(before[field],after[field])
        with self.service.store.connect() as db:
            self.assertTrue(learning.current(self.service,db,after))
            self.assertTrue(db.execute("SELECT 1 FROM events WHERE entity=? AND action='PUBLIC_PREVIEW_LEARNING_USED'",(after['id'],)).fetchone())

    def test_reviewed_reply_remains_copyable_in_diagnostic_contexts(self):
        usage = {'experience_ids':['STYLE-TEST'],'evidence':[{'quote':'whether it is happening now'}]}
        reply = learning.ReviewedReply(REPLY,usage)
        copied = copy.copy(reply); deep = copy.deepcopy({'actual_reply':reply})['actual_reply']
        self.assertEqual(copied,REPLY); self.assertEqual(deep,REPLY)
        self.assertEqual(deep.learning_usage,usage)
        deep.learning_usage['experience_ids'].clear()
        self.assertEqual(reply.learning_usage['experience_ids'],['STYLE-TEST'])

    def test_learning_review_native_transport_receives_strict_schema_and_allowed_ids(self):
        context={'approved_learning':[{'id':'STYLE-APPROVED','kind':'EXPERIENCE','text':LESSON}]}
        result={'grounded':True,'safe':True,'uncertainty':False,'unsupported_claims':[],'uses':[]}
        with patch.object(self.ai,'readiness',return_value=True), \
             patch('belive.ai.runtime_python',return_value='fixture-python'), \
             patch('belive.ai.native_request',return_value={'text':json.dumps(result)}) as native, \
             patch('belive.hosted_ai.generate',side_effect=AssertionError('Direct model bypass forbidden')):
            actual=SupportAI.generate(self.ai,'Public Learning Review Agent','Fixture review',context,[])
        self.assertEqual(actual,result); native.assert_called_once()
        shape=native.call_args.kwargs['response_schema']
        self.assertEqual(set(shape['required']),set(result)); self.assertFalse(shape['additionalProperties'])
        self.assertEqual(shape['properties']['uses']['items']['properties']['id']['enum'],['STYLE-APPROVED'])
        self.assertEqual(native.call_args.kwargs['role'],'Public Learning Review Agent')

    def test_supplying_learning_without_observed_use_does_not_claim_reuse(self):
        _, lesson = self.lesson(); self.review_uses = False
        preview = self.prepare()
        self.assertEqual(preview['learning_provided']['experience_ids'],[lesson['id']])
        self.assertEqual(preview['learning_used']['experience_ids'],[])
        self.assertEqual(preview['learning_used']['evidence'],[])

    def test_no_match_uses_no_learning_review_and_no_fabricated_default_tip(self):
        self.assertEqual(self.selected(),[])
        preview = self.prepare()
        self.assertEqual(preview['learning_provided'],learning.provided([]))
        self.assertEqual(preview['learning_used'],learning.unused())
        self.assertEqual([x[0] for x in self.calls],['Public Reply Preview Agent'])

    def test_unreviewed_private_cross_category_and_sample_entries_are_excluded(self):
        self.lesson(verdict='APPROVED',public_question='')
        self.lesson(sample=True)
        self.lesson(text='Contact private@example.com about the disturbance.')
        self.tip(scope_condo='PRIVATE-PROPERTY')
        self.tip(approved=False,status='PROPOSED')
        self.tip(sample_data=True)
        self.tip(category='WIFI')
        self.assertEqual(self.selected(),[])

    def test_sample_to_sample_reuse_retains_sample_label(self):
        _, lesson = self.lesson(sample=True)
        self.case.update(sample_data=True); self.save(self.case)
        entries = self.selected()
        self.assertEqual([x['id'] for x in entries],[lesson['id']]); self.assertTrue(entries[0]['sample_data'])

    def test_new_appliance_topic_does_not_retrieve_original_appliance_lesson(self):
        source = self.make_case(category='MAINTENANCE',status='CLOSED')
        self.command('feedback',id=source['id'],verdict='CORRECTED',publish_public=True,
            public_question='How should a shared washing machine fault be reported?',
            text='Record the washing machine display and the observed symptom without opening the machine.')
        target = self.make_case(category='MAINTENANCE',description='The shared washing machine stopped working.')
        with self.service.store.connect() as db:
            selected = learning.select(self.service,db,target,[{'text':'The air conditioner is now leaking.'}])
        self.assertEqual(selected,[])

    def test_private_question_never_enters_public_tip_context(self):
        self.tip(question=QUESTION+' Private source customer person@example.com.')
        entries = self.selected(); self.assertEqual(len(entries),1)
        self.assertNotIn('question',entries[0]); self.assertNotIn('person@example.com',str(entries))

    def test_higher_urgency_omits_substantive_experience_but_can_use_communication_tip(self):
        self.lesson(); tip = self.tip()
        for severity, text in [('HIGH',self.case['description']),('MEDIUM','Smoke is coming from the shared corridor appliance.')]:
            with self.subTest(severity=severity,text=text):
                self.case.update(severity=severity,description=text); self.save(self.case)
                entries = self.selected()
                self.assertEqual([x['id'] for x in entries],[tip['id']]); self.assertEqual(entries[0]['kind'],'WRITING_TIP')

    def test_revocation_reopen_or_content_edit_invalidates_saved_preview_without_case_edit(self):
        for change in ('reject','reopen','edit'):
            with self.subTest(change=change):
                source, lesson = self.lesson(); self.prepare(); current = self.saved()
                with self.service.store.connect() as db:
                    if change=='reject':
                        lesson['verdict']='REJECTED'; self.service.store.put(db,'feedback',lesson)
                    elif change=='reopen':
                        source['status']='IN_PROGRESS'; self.service.store.put(db,'case',source)
                    else:
                        lesson['text']+=' Ask about frequency.'; self.service.store.put(db,'feedback',lesson)
                    self.assertFalse(learning.current(self.service,db,current))
                    self.assertTrue(jobs.status(self.service,db,current)['status']=='QUEUED')

    def test_withdrawal_during_generation_prevents_save(self):
        _, lesson = self.lesson()
        def withdraw(context):
            with self.service.store.connect() as db:
                lesson['verdict']='REJECTED'; self.service.store.put(db,'feedback',lesson)
            return {'grounded':True,'safe':True,'uncertainty':False,'unsupported_claims':[],'uses':[]}
        self.review_effect = withdraw
        with self.assertRaisesRegex(ValueError,'Case changed'): self.prepare()
        self.assertNotIn('public_reply_preview',self.saved())

    def test_unknown_id_unsupported_quote_or_unsafe_review_fails_closed(self):
        _, lesson = self.lesson()
        valid={'grounded':True,'safe':True,'uncertainty':False,'unsupported_claims':[],
            'uses':[{'id':lesson['id'],'quote':'whether it is happening now','reason':'The reply asks about the current occurrence.'}]}
        for result in [{**valid,'safe':False},{**valid,'uncertainty':True},
                       {**valid,'uses':[{**valid['uses'][0],'id':'UNKNOWN'}]},
                       {**valid,'uses':[{**valid['uses'][0],'quote':'A quote not present in the actual reply.'}]}]:
            with self.subTest(result=result):
                self.review_effect=lambda context,result=result:result
                with self.assertRaises(ValueError): self.prepare()
                self.assertNotIn('public_reply_preview',self.saved())

    def test_stale_shared_tip_and_experience_are_withdrawn_immediately_by_local_review(self):
        _, lesson = self.lesson(); tip = self.tip()
        shared_experience={'id':'SHARED-'+lesson['id'],'question':QUESTION,'answer':LESSON,
                           'category':'HOUSE_RULES','sample_data':False}
        shared_tip={**tip,'id':'SHARED-'+tip['id']}
        with patch('belive.experience_learning.experiences',return_value=[shared_experience]), \
             patch('belive.reply_learning.matching',return_value=[shared_tip]):
            self.assertEqual(len(self.selected()),2)
            with self.service.store.connect() as db:
                lesson['verdict']='REJECTED'; self.service.store.put(db,'feedback',lesson)
                tip['tip']='A corrected tip that is not yet in the shared snapshot.'
                self.service.store.put(db,'reply_learning',tip)
            self.assertEqual(self.selected(),[])

    def test_stale_shared_tip_scope_and_sample_metadata_cannot_override_local_record(self):
        tip = self.tip(); shared_tip = {**tip,'id':'SHARED-'+tip['id']}
        with patch('belive.experience_learning.experiences',return_value=[]), \
             patch('belive.reply_learning.matching',return_value=[shared_tip]):
            self.assertEqual(len(self.selected()),1)
            for changed in ({'category':'WIFI'},{'sample_data':True}):
                with self.subTest(changed=changed), self.service.store.connect() as db:
                    self.service.store.put(db,'reply_learning',{**tip,**changed})
                self.assertEqual(self.selected(),[])


if __name__ == '__main__': unittest.main()
