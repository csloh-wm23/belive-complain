"""Public reaction learning uses confirmed posted receipts, never preview text or guesses."""
import copy,secrets,unittest
from datetime import datetime,timedelta,timezone
from unittest.mock import patch
import test_public_followup_case as case_fixtures
from belive import reply_learning,public_reaction_learning as reactions,public_followups


class ReactionAI:
    def __init__(self):self.cause='COMMUNICATION';self.reaction='DISSATISFIED';self.safe=True;self.hook=None
    def reply_improvement(self,question,reply,feedback):
        if self.hook:self.hook()
        return {'cause':self.cause,'reaction':self.reaction,'tone':'FRUSTRATED' if self.reaction=='DISSATISFIED' else 'CALM',
                'reason':'The customer reaction needs wording review separately from unfinished repair work.',
                'tip':'Acknowledge the details already supplied and do not repeat the same question.'}
    def review_writing_tip(self,tip):return self.safe


class PublicReactionTests(unittest.TestCase):
    seed_case=case_fixtures.PublicFollowupCaseTests.seed_case
    rows=case_fixtures.PublicFollowupCaseTests.rows
    case_row=case_fixtures.PublicFollowupCaseTests.case_row
    snapshot=case_fixtures.PublicFollowupCaseTests.snapshot
    bind=case_fixtures.PublicFollowupCaseTests.bind
    record=case_fixtures.PublicFollowupCaseTests.record

    def setUp(self):
        case_fixtures.PublicFollowupCaseTests.setUp(self)
        self.s.ai=ReactionAI();self.clock=datetime.now(timezone.utc)
        self.reserved=(self.clock-timedelta(minutes=3)).isoformat()
        self.posted=(self.clock-timedelta(minutes=2)).isoformat()
        self.created=(self.clock-timedelta(minutes=1)).isoformat()
        self.case['title']='[TEST] Public washer concern'
        with self.s.store.connect() as db:self.s.store.put(db,'case',self.case)
        self.bind();self.post()
        self.row.update(text='I already told you the error code. Your answer does not help.',parent_source_id='900_200',source_created_at=self.created)

    def tearDown(self):self.network.assert_not_called()

    def post(self,receipt='900_200',status='POSTED',text='Exact edited and approved public answer.',posted=True,**changes):
        result={'status':status,'platform':'FACEBOOK','target_id':self.case['source_id'],'receipt_id':receipt,
                'attempt_id':'ATTEMPT-'+receipt,'text':text,'at':self.reserved}
        if posted:result['posted_at']=self.posted
        result.update(changes)
        with self.s.store.connect() as db:
            self.s.store.put(db,'public_reply_attempt',{'id':result['attempt_id'],'case_id':self.case['id'],'result':result})
            case=self.s.store.get(db,'case',self.case['id']);case['public_reply']=copy.deepcopy(result)
            case['public_reply_preview']={'text':'An unposted preview with different wording.'};case['draft']='An unposted case draft.'
            self.s.store.put(db,'case',case)
        return result

    def discover(self):
        with self.s.store.connect() as db:reply_learning.discover(self.s,db)

    def command(self,action,**changes):
        item=self.rows('reply_learning')[0]
        return self.s.command('reply_learning_action',{'id':item['id'],'revision':item['revision'],'action':action,**changes},secrets.token_hex(16))

    def test_actual_posted_edited_text_and_exact_source_lineage_are_captured(self):
        result=self.record();item=self.rows('reply_learning')[0]
        self.assertEqual(item['reply'],'Exact edited and approved public answer.')
        self.assertNotIn('unposted',item['reply']);self.assertEqual(item['customer_feedback'],self.row['text'])
        self.assertEqual(item['feedback_attribution'],'EXPLICIT_PUBLIC_REPLY_PARENT')
        self.assertEqual(item['source_kind'],reactions.SOURCE_KIND);self.assertEqual(item['status'],'PENDING');self.assertFalse(item['approved'])
        self.assertEqual(item['public_reply_receipt_id'],'900_200');self.assertEqual(item['public_reply_attempt_id'],'ATTEMPT-900_200')
        self.assertEqual(item['public_followup_id'],result['followup_id']);self.assertEqual(item['public_followup_version'],1)
        self.assertEqual(item['reply_id'],'PUBLIC-REPLY:FACEBOOK:900_200')
        self.assertEqual(item['conversation_root_id'],self.case['source_id']);self.assertTrue(item['sample_data'])

    def test_failed_unknown_pending_or_preview_only_outbound_never_becomes_feedback(self):
        for status in ('FAILED','UNKNOWN','PENDING','SENDING'):
            with self.subTest(status=status):
                self.post(status=status);self.record({**self.row,'parent_source_id':self.case['source_id']});self.discover()
                self.assertEqual(self.rows('reply_learning'),[])
        with self.s.store.connect() as db:db.execute("DELETE FROM objects WHERE kind='public_reply_attempt'")
        self.discover();self.assertEqual(self.rows('reply_learning'),[])

    def test_provider_reply_before_real_confirmation_is_not_captured_even_after_reservation(self):
        stamp=(self.clock-timedelta(minutes=2,seconds=30)).isoformat()
        for i,parent in enumerate(('900_200',self.case['source_id'])):
            self.record({**self.row,'id':'900_'+str(101+i),'parent_source_id':parent,'source_created_at':stamp})
        self.discover();self.assertEqual(self.rows('reply_learning'),[])

    def test_legacy_receipt_without_posted_time_requires_explicit_causal_parent(self):
        self.post(posted=False)
        self.record({**self.row,'parent_source_id':self.case['source_id']});self.assertEqual(self.rows('reply_learning'),[])
        self.record({**self.row,'id':'900_102'})
        item=self.rows('reply_learning')[0]
        self.assertEqual(item['public_reply_time_basis'],'CAUSAL_LEGACY_RECEIPT');self.assertIsNone(item['public_reply_posted_at'])

    def test_invalid_present_posted_time_is_not_treated_as_legacy(self):
        self.post(posted_at='invalid');self.record();self.discover();self.assertEqual(self.rows('reply_learning'),[])

    def test_generic_same_thread_reaction_is_labelled_inferred_latest_confirmed_reply(self):
        later=(self.clock-timedelta(seconds=90)).isoformat()
        self.post(receipt='900_201',text='A later exact approved answer.',posted_at=later)
        self.record({**self.row,'parent_source_id':self.case['source_id']})
        item=self.rows('reply_learning')[0]
        self.assertEqual(item['public_reply_receipt_id'],'900_201')
        self.assertEqual(item['feedback_attribution'],'LATEST_CONFIRMED_PUBLIC_REPLY')
        self.assertEqual(item['reply'],'A later exact approved answer.')

    def test_nested_same_author_causal_chain_keeps_explicit_receipt_attribution(self):
        self.record({**self.row,'text':'I have already supplied the code.'})
        self.record({**self.row,'id':'900_102','parent_source_id':self.row['id'],'source_created_at':(self.clock-timedelta(seconds=30)).isoformat()})
        items=self.rows('reply_learning');self.assertEqual(len(items),2)
        self.assertTrue(all(x['feedback_attribution']=='EXPLICIT_PUBLIC_REPLY_PARENT' and x['public_reply_receipt_id']=='900_200' for x in items))

    def test_manual_observation_or_forged_official_marker_without_immutable_proof_is_excluded(self):
        case=self.case_row()
        self.s.command('public_followup',{'id':case['id'],'revision':case['revision'],'text':self.row['text'],'source_url':''},secrets.token_hex(16))
        self.discover();self.assertEqual(self.rows('reply_learning'),[])
        with self.s.store.connect() as db:
            manual=self.s.store.all(db,'public_followup')[0]
            manual.update(provenance='OFFICIAL_API_PUBLIC_FOLLOWUP',platform='FACEBOOK',source_id='900_101',version=1,
                          source_author_key='FACEBOOK:991',conversation_root_id=self.case['source_id'],platform_root_id='123_900',
                          collection_source_id=self.source['id'],parent_source_id='900_200',source_created_at=self.created,source_version=999999)
            self.s.store.put(db,'public_followup',manual)
        self.discover();self.assertEqual(self.rows('reply_learning'),[])

    def test_wrong_author_platform_thread_or_receipt_binding_does_not_capture(self):
        self.post(public_collection_binding={'original_source_id':self.case['source_id'],'platform_root_id':'123_900','source_author_key':'FACEBOOK:other'})
        self.record();self.discover();self.assertEqual(self.rows('reply_learning'),[])
        self.post(public_collection_binding={'original_source_id':self.case['source_id'],'platform_root_id':'123_900','source_author_key':'FACEBOOK:991','source_id':'another-source'})
        self.discover();self.assertEqual(self.rows('reply_learning'),[])
        self.post()
        with self.s.store.connect() as db:
            entry=self.s.store.all(db,'public_followup')[0];entry['source_author_key']='FACEBOOK:another';self.s.store.put(db,'public_followup',entry)
        self.discover();self.assertEqual(self.rows('reply_learning'),[])

    def test_legacy_subset_outbound_binding_is_accepted_without_platform_field(self):
        self.post(public_collection_binding={'original_source_id':self.case['source_id'],'platform_root_id':'123_900','source_author_key':'FACEBOOK:991','source_id':self.source['id']})
        self.record();self.assertEqual(len(self.rows('reply_learning')),1)

    def test_repeated_discovery_does_not_recreate_or_resurrect_rejected_candidate(self):
        self.record();item=self.rows('reply_learning')[0];self.command('revoke');before=self.snapshot()
        self.discover();self.record();self.assertEqual(self.snapshot(),before)
        self.assertEqual(self.rows('reply_learning')[0]['status'],'REJECTED')
        self.assertEqual(self.rows('reply_learning')[0]['id'],item['id'])

    def test_edit_invalidates_previous_approval_atomically_and_keeps_revision_history(self):
        self.record();item=self.rows('reply_learning')[0];reply_learning.execute(self.s,item['id'])
        self.command('approve',tip=self.rows('reply_learning')[0]['tip'],confirmed=True);reply_learning.execute(self.s,item['id'])
        self.assertTrue(self.rows('reply_learning')[0]['approved'])
        self.record({**self.row,'text':'Thanks, that explanation makes sense now.'})
        current=self.rows('reply_learning')[0]
        self.assertEqual(current['id'],item['id']);self.assertFalse(current['approved']);self.assertEqual(current['status'],'PENDING')
        self.assertEqual(current['public_followup_version'],2);self.assertEqual(current['tip'],'')
        with self.s.store.connect() as db:
            history=self.s.store.history(db,'reply_learning',item['id'])
            self.assertTrue(any(x.get('approved') is True for x in history))
            self.assertEqual(reply_learning.matching(self.s,db,self.case['description']),[])

    def test_communication_tip_requires_review_and_safety_approval_before_reuse(self):
        self.record();item=self.rows('reply_learning')[0];reply_learning.execute(self.s,item['id'])
        self.assertEqual(self.rows('reply_learning')[0]['status'],'PROPOSED');self.assertFalse(self.rows('reply_learning')[0]['approved'])
        self.command('approve',tip=self.rows('reply_learning')[0]['tip'],confirmed=True)
        self.s.ai.safe=False;reply_learning.execute(self.s,item['id']);self.assertFalse(self.rows('reply_learning')[0]['approved'])
        self.s.ai.safe=True;self.command('approve',tip=self.rows('reply_learning')[0]['tip'],confirmed=True);reply_learning.execute(self.s,item['id'])
        self.assertTrue(self.rows('reply_learning')[0]['approved'])
        self.command('revoke');self.assertFalse(self.rows('reply_learning')[0]['approved'])

    def test_service_action_dissatisfaction_is_not_promoted_to_a_wording_lesson(self):
        self.record();before=self.case_row();self.s.ai.cause='SERVICE_ACTION'
        reply_learning.execute(self.s,self.rows('reply_learning')[0]['id']);item=self.rows('reply_learning')[0]
        self.assertEqual(item['cause'],'SERVICE_ACTION');self.assertEqual(item['status'],'OBSERVED');self.assertEqual(item['tip'],'')
        self.assertTrue(item['signal']);self.assertFalse(item['approved']);self.assertEqual(self.case_row(),before)

    def test_positive_verified_reaction_is_observed_without_a_false_improvement_claim(self):
        self.record({**self.row,'text':'Thank you, the explanation is clear now.'});self.s.ai.reaction='POSITIVE'
        reply_learning.execute(self.s,self.rows('reply_learning')[0]['id']);item=self.rows('reply_learning')[0]
        self.assertEqual(item['status'],'OBSERVED');self.assertEqual(item['reaction'],'POSITIVE');self.assertFalse(item['approved']);self.assertFalse(item['signal'])

    def test_source_edit_during_analysis_cannot_apply_the_old_reaction_result(self):
        self.record();item=self.rows('reply_learning')[0]
        self.s.ai.hook=lambda:self.record({**self.row,'text':'Your latest explanation was clear, thank you.'})
        reply_learning.execute(self.s,item['id']);current=self.rows('reply_learning')[0]
        self.assertEqual(current['status'],'PENDING');self.assertEqual(current['public_followup_version'],2)
        self.assertEqual(current['customer_feedback'],'Your latest explanation was clear, thank you.');self.assertFalse(current['approved'])

    def test_own_company_comment_is_not_a_customer_reaction(self):
        with self.s.store.connect() as db:
            case=self.s.store.get(db,'case',self.case['id']);case['public_collection_binding']['source_author_key']='FACEBOOK:123'
            self.s.store.put(db,'case',case)
        self.record({**self.row,'source_author_key':'FACEBOOK:123'})
        self.discover();self.assertEqual(self.rows('reply_learning'),[])

    def threads_fixture(self,author='fixture_tenant'):
        source={'id':'SRC-threads','platform':'THREADS','resource':'700/threads','account_name':'fixture_company','enabled':True,'authorised':True}
        with self.s.store.connect() as db:
            self.s.store.put(db,'source',source);case=self.seed_case(db,'THREADS-case','THREADS','80001')
            original={'id':'80001','text':case['description'],'provider_verified':True,'source_author_key':'THREADS:'+author,'platform_root_id':'70001'}
            public_followups.enrich_original(self.s,db,source,case,original)
            result={'status':'POSTED','platform':'THREADS','target_id':'80001','receipt_id':'80009','attempt_id':'THREADS-attempt',
                    'text':'Exact confirmed Threads answer.','at':self.reserved,'posted_at':self.posted,'public_collection_binding':copy.deepcopy(case['public_collection_binding'])}
            case['public_reply']=result;self.s.store.put(db,'case',case)
            self.s.store.put(db,'public_reply_attempt',{'id':'THREADS-attempt','case_id':case['id'],'result':result})
        row={'id':'80002','case_id':case['id'],'platform':'THREADS','text':'I already supplied the model, this did not help.',
             'provider_verified':True,'source_author_key':'THREADS:'+author.upper(),'parent_source_id':'80009','conversation_root_id':'80001',
             'platform_root_id':'70001','source_created_at':self.created,'public_url':'https://www.threads.net/@fixture_tenant/post/FixtureA1'}
        return source,row

    def observed_threads_draft(self,reaction='NEUTRAL',cause='UNCLEAR'):
        from belive import public_learning,public_preview,public_followup_jobs
        from belive.store import digest,now
        source,row=self.threads_fixture()
        row['text']='I tried it already, but it is still not working.'
        self.s.ai.reaction=reaction;self.s.ai.cause=cause
        self.record(row,source)
        item=self.rows('reply_learning')[0]
        reply_learning.execute(self.s,item['id'])
        item=self.rows('reply_learning')[0]
        self.assertEqual((item['status'],item['feedback_attribution']),('OBSERVED','EXPLICIT_PUBLIC_REPLY_PARENT'))
        with self.s.store.connect() as db:
            case=self.s.store.get(db,'case',item['case_id'])
            fingerprint,followups=public_followup_jobs._inputs(self.s,db,case)
            case.update(status='HUMAN_REVIEW',severity='MEDIUM',handoff=True,
                public_followup_assessment_pending=False,
                public_followup_assessment={'status':'COMPLETED','followup_id':item['public_followup_id'],
                                            'input_fingerprint':fingerprint,'finished_at':now()})
            case['analysis'].update(severity='MEDIUM',category=case['category'],requires_human=True)
            draft='Thanks for trying that. Does the washer display an error code now?'
            case['public_reply_preview']=dict(text=draft,agent='Public Reply Preview Agent',at=now(),
                format_version=public_preview.VERSION,source_version=case['source_versions'][-1],
                input_fingerprint=public_preview.fingerprint(public_preview.context(case,followups)),
                learning_sources=[],learning_provided=public_learning.provided([]),learning_used=public_learning.unused(),
                learning_fingerprint=public_learning.fingerprint([]))
            self.s.store.put(db,'case',case)
            self.assertTrue(public_learning.current(self.s,db,case))
        tip='Acknowledge checks already tried. Ask for a new observation instead of repeating the same instructions.'
        return item,case,dict(confirmed=True,draft_hash=digest(draft),tip=tip)

    def test_neutral_public_followup_allows_only_a_reviewed_general_tip(self):
        from belive import public_learning,shared_memory
        item,case,payload=self.observed_threads_draft()
        attempts=self.rows('public_reply_attempt')
        queued=self.command('approve_draft_tip',**payload)
        self.assertEqual(queued['status'],'APPROVAL_QUEUED');self.assertFalse(queued['approved'])
        self.assertEqual(queued['reviewed_draft'],case['public_reply_preview']['text'])
        with self.s.store.connect() as db:self.assertEqual(reply_learning.matching(self.s,db,case['description']),[])
        with patch.object(self.s.ai,'review_writing_tip',return_value=True) as review:
            reply_learning.execute(self.s,item['id'])
        review.assert_called_once_with(payload['tip'])
        approved=self.rows('reply_learning')[0]
        self.assertTrue(approved['approved']);self.assertEqual(approved['status'],'APPROVED')
        for key in ('reaction','tone','cause','signal','reply','customer_feedback','public_reply_receipt_id'):
            self.assertEqual(approved[key],item[key],key)
        with self.s.store.connect() as db:
            self.assertEqual(self.s.store.get(db,'case',case['id']),case)
            self.assertEqual(self.s.public_lessons(db),{})
            exported=shared_memory.exports(self.s,db)['tip:'+item['id']][1]
            self.assertEqual(exported['tip'],payload['tip'])
            self.assertNotIn('reviewed_draft',exported)
            self.assertNotIn(approved['reviewed_draft'],str(exported))
            self.assertIs(exported['after_failed_check'],True)
            later=self.seed_case(db,'LATER','THREADS','80022','My shared washer stopped during the wash cycle.')
            self.assertEqual(public_learning.select(self.s,db,later),[])
            self.assertFalse(any(x.get('writing_tip') for x in self.s.styles(db,target=later)))
            later['description']='The shared washer still stops after restarting it.'
            self.assertTrue(any(x.get('writing_tip') for x in self.s.styles(db,target=later)))
            self.assertEqual([x['id'] for x in public_learning.select(self.s,db,later)],[item['id']])
        self.assertEqual(self.rows('public_reply_attempt'),attempts)
        self.command('revoke')
        with self.s.store.connect() as db:self.assertEqual(public_learning.select(self.s,db,later),[])

    def test_shared_followup_tip_requires_an_unsuccessful_attempt(self):
        from belive.memory_hub import clean
        tip=clean('tip',dict(id='approved',tip='Recognise the failed check.',after_failed_check=True))
        with self.assertRaises(ValueError):clean('tip',{**tip,'after_failed_check':'no'})
        for question in ('My phone drops Wi-Fi. What checks can I try?', 'My Wi-Fi is not working.',
                         'I restarted it and everything works now.'):
            self.assertFalse(reply_learning.applicable(tip,question))
            self.assertTrue(reply_learning.applicable({},question))
        for question in ('I tried that but it didn’t help.', 'I reconnected but the problem persists.',
                         'It still drops after I joined again.', '我已经试过，还是不行。'):
            self.assertTrue(reply_learning.applicable(tip,question))

    def test_staff_draft_tip_safety_rejection_does_not_claim_dissatisfaction(self):
        item,case,payload=self.observed_threads_draft('UNCLEAR')
        self.command('approve_draft_tip',**payload)
        self.s.ai.safe=False;reply_learning.execute(self.s,item['id'])
        saved=self.rows('reply_learning')[0]
        self.assertEqual((saved['status'],saved['reaction']),('OBSERVED','UNCLEAR'))
        self.assertFalse(saved['approved']);self.assertFalse(saved['signal'])
        with self.s.store.connect() as db:self.assertEqual(reply_learning.matching(self.s,db,case['description']),[])

    def test_staff_draft_tip_requires_confirmation_current_preview_and_latest_assessment(self):
        item,case,payload=self.observed_threads_draft()
        for change in ({'confirmed':False},{'draft_hash':'0'*64},{'tip':'Ask for the customer password.'}):
            with self.subTest(change=change),self.assertRaises(ValueError):
                self.command('approve_draft_tip',**{**payload,**change})
        for change in ({'public_followup_assessment_pending':True},
                       {'public_followup_assessment':{**case['public_followup_assessment'],'followup_id':'old'}},
                       {'public_reply_preview':{**case['public_reply_preview'],'input_fingerprint':'old'}},
                       {'public_reply_preview':{**case['public_reply_preview'],'text':'A different draft.'}}):
            with self.s.store.connect() as db:self.s.store.put(db,'case',{**case,**change})
            with self.subTest(fields=list(change)),self.assertRaises(ValueError):
                self.command('approve_draft_tip',**payload)
        self.assertEqual(self.rows('reply_learning')[0],item)

    def test_staff_draft_tip_cannot_turn_service_work_into_a_wording_lesson(self):
        _,_,payload=self.observed_threads_draft(cause='SERVICE_ACTION')
        with self.assertRaises(ValueError):self.command('approve_draft_tip',**payload)

    def test_staff_draft_tip_cannot_turn_positive_feedback_into_a_correction(self):
        _,_,payload=self.observed_threads_draft('POSITIVE')
        with self.assertRaises(ValueError):self.command('approve_draft_tip',**payload)

    def test_threads_verified_reaction_has_the_same_exact_receipt_and_lineage_rules(self):
        source,row=self.threads_fixture()
        with self.s.store.connect() as db:public_followups.record(self.s,db,source,row)
        item=self.rows('reply_learning')[0]
        self.assertEqual(item['platform'],'THREADS');self.assertEqual(item['reply'],'Exact confirmed Threads answer.')
        self.assertEqual(item['public_reply_receipt_id'],'80009');self.assertEqual(item['source_author_key'],'THREADS:fixture_tenant')
        self.assertEqual(item['feedback_attribution'],'EXPLICIT_PUBLIC_REPLY_PARENT')
        self.assertEqual(item['public_followup_url'],row['public_url'])

    def test_threads_connected_company_username_is_not_customer_feedback(self):
        source,row=self.threads_fixture('fixture_company')
        with self.s.store.connect() as db:public_followups.record(self.s,db,source,row)
        self.discover();self.assertEqual(self.rows('reply_learning'),[])

    def test_scheduler_tick_automatically_backfills_existing_verified_reaction(self):
        self.record()
        with self.s.store.connect() as db:
            db.execute("DELETE FROM objects WHERE kind='reply_learning'")
        self.s.tick();self.assertEqual(len(self.rows('reply_learning')),1)
        self.assertEqual(self.rows('reply_learning')[0]['source_kind'],reactions.SOURCE_KIND)


if __name__=='__main__':unittest.main()
