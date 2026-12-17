"""Follow-up assessment precedes one current draft; temporary state and mocked transports only."""
import copy,secrets,tempfile,threading,unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
from belive import public_followup_jobs as jobs,public_draft_jobs as drafts,public_preview
from belive.service import Service
from belive.settings import Settings
from belive.workflow import complaint_level
from server import Tasks
from test_public_draft_jobs import DraftAI


class FollowupAI(DraftAI):
    def __init__(self):super().__init__();self.analysis_effect=None
    def analyse(self,context,examples):
        self.calls.append((copy.deepcopy(context),copy.deepcopy(examples)))
        if self.analysis_effect:return self.analysis_effect(context)
        return {'report_type':'COMPLAINT','relevance':'SUPPORT','category':'MAINTENANCE','severity':'LOW',
            'summary':'The customer supplied updated washer details.','uncertainty':False,
            'evidence':context['case']['description'],'evidence_field':'description','plan':'Review the latest supplied details.',
            'response':'Thank you for the update; staff can review the details.','requires_human':False,'record_ids':[]}
    def public_reply_preview(self,context):
        self.public_calls.append(copy.deepcopy(context))
        latest=context['public_followups'][-1]['text']
        return 'Thank you for the update: '+latest+' Staff can review these supplied details.'


class PublicFollowupJobTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.ai=FollowupAI()
        for context in [patch('belive.service.load_settings',return_value=Settings()),
            patch('belive.repository_memory.startup',return_value=None),
            patch('belive.public_diagnostics.prepare',return_value={'state':'NEEDS_DETAILS','details':{},'research_summary':'','sources':[]}),
            patch('belive.public_diagnostics.validate_reply',return_value=None)]:
            context.start();self.addCleanup(context.stop)
        self.blocked=[]
        for target in ('belive.connectors.request_json','belive.public_replies.publish','belive.google_replies.publish','belive.hosted_ai.generate'):
            context=patch(target,side_effect=AssertionError('No platform writes, network or provider calls in this test'))
            self.blocked.append(context.start());self.addCleanup(context.stop)
        self.s=Service(Path(self.tmp.name)/'case.db',self.ai)
        self.case=self.command('intake',title='Fictional shared washer complaint',
            description='The shared washer will not spin after an earlier report.',platform='FACEBOOK',source_id='111_222_333')
        self.case.update(category='MAINTENANCE',severity='LOW',status='AWAITING_CONTACT',handoff=False,
            analysis={'report_type':'COMPLAINT','relevance':'SUPPORT','category':'MAINTENANCE','severity':'LOW',
                      'uncertainty':False,'requires_human':False,'summary':'Earlier shared washer complaint.'})
        self.case['public_reply_preview']={'text':'Earlier preview based only on the original report.',
            'format_version':public_preview.VERSION,'source_version':self.case['source_versions'][-1],
            'input_fingerprint':public_preview.fingerprint(public_preview.context(self.case))}
        self.save(self.case)

    def tearDown(self):
        for transport in self.blocked:transport.assert_not_called()

    def command(self,name,**payload):return self.s.command(name,payload,secrets.token_hex(16))
    def save(self,case):
        with self.s.store.connect() as db:self.s.store.put(db,'case',case)
    def saved(self):
        with self.s.store.connect() as db:return self.s.store.get(db,'case',self.case['id'])
    def rows(self,kind):
        with self.s.store.connect() as db:return self.s.store.all(db,kind)
    def followup(self,text='The display now shows the fictional E20 code.'):
        current=self.saved()
        return self.command('public_followup',id=current['id'],revision=current['revision'],text=text,source_url='')
    def tasks(self,service=None):
        tasks=Tasks(service or self.s)
        # Preserve the real Tasks dispatch ordering while running its bounded workers synchronously.
        start=patch.object(tasks,'start',side_effect=lambda key,fn:fn());start.start();self.addCleanup(start.stop)
        return tasks
    def current_preview(self):
        with self.s.store.connect() as db:
            case=self.s.store.get(db,'case',self.case['id'])
            return public_preview.is_current(case,self.s.public_followups(db,case['id']))

    def test_existing_assessed_case_is_reassessed_then_gets_one_current_draft(self):
        original=copy.deepcopy(self.case);self.followup();self.assertFalse(self.current_preview())
        tasks=self.tasks();tasks.analyse(self.saved())
        self.assertEqual(len(self.ai.calls),1);self.assertEqual(len(self.ai.public_calls),1)
        self.assertEqual(self.saved()['public_followup_assessment']['status'],'COMPLETED')
        self.assertFalse(self.saved()['public_followup_assessment_pending']);self.assertTrue(self.current_preview())
        self.assertEqual(self.saved()['description'],original['description']);self.assertEqual(self.saved()['source_versions'],original['source_versions'])
        tasks.analyse(self.saved());self.assertEqual(len(self.ai.calls),1);self.assertEqual(len(self.ai.public_calls),1)
        self.assertEqual(self.rows('public_reply_attempt'),[])

    def test_latest_text_is_assessment_input_and_original_is_separate_grounded_evidence(self):
        entry=self.followup('There is no display code; the wash cycle stops.')
        jobs.run(self.s,self.case['id']);context=self.ai.calls[0][0];saved=self.saved()
        self.assertEqual(context['case']['description'],'There is no display code; the wash cycle stops.')
        self.assertEqual(context['original_public_report']['description'],self.case['description'])
        self.assertTrue(context['public_continuation'])
        self.assertEqual(saved['analysis']['evidence_followup_id'],entry['followup_id'])
        self.assertEqual(saved['analysis']['evidence_origin'],'PUBLIC_FOLLOWUP')
        self.assertEqual(saved['analysis']['evidence'],context['case']['description'])
        self.assertEqual(saved['description'],self.case['description'])

    def test_title_evidence_is_labelled_as_original_title_not_customer_followup(self):
        def answer(context):
            result=FollowupAI.analyse(FollowupAI(),context,[])
            result.update(evidence_field='title',evidence=context['case']['title']);return result
        self.ai.analysis_effect=answer;self.followup();jobs.run(self.s,self.case['id']);saved=self.saved()
        self.assertEqual(saved['analysis']['evidence_origin'],'ORIGINAL_PUBLIC_TITLE')
        self.assertEqual(saved['analysis']['evidence_source_version'],self.case['source_versions'][-1])
        self.assertNotIn('evidence_followup_id',saved['analysis'])

    def test_high_and_new_danger_bypass_routine_assessment_and_keep_staff_priority(self):
        for severity,text in [('HIGH','The same washer is still unusable.'),('LOW','There are sparks at the washer socket.')]:
            with self.subTest(severity=severity):
                case=self.saved();case.update(severity=severity,handoff=severity=='HIGH',status='HUMAN_REVIEW' if severity=='HIGH' else 'AWAITING_CONTACT')
                case['analysis']['severity']=severity;self.save(case);self.followup(text)
                before=len(self.ai.calls);result=jobs.run(self.s,self.case['id'])
                self.assertEqual(len(self.ai.calls),before);self.assertTrue(result['staff_only'])
                saved=self.saved();self.assertEqual(saved['public_followup_assessment']['status'],'STAFF_REQUIRED')
                self.assertFalse(saved['public_followup_assessment_pending']);self.assertTrue(saved['handoff'])
                self.assertIn(saved['severity'],{'HIGH','CRITICAL'})

    def test_staff_owner_deadlines_severity_floor_and_configured_route_are_preserved(self):
        self.command('routing_settings',departments={'WIFI':'Fictional connectivity desk','MAINTENANCE':'Fictional repairs desk'},confirmed=True)
        case=self.saved();case.update(owner='Fictional staff',status='IN_PROGRESS',handoff=True,severity='MEDIUM',
            ack_due='2030-01-01',action_due='2030-01-02',followup_due='2030-01-03')
        case['analysis']['severity']='MEDIUM';self.save(case)
        def answer(context):
            result=FollowupAI.analyse(FollowupAI(),context,[])
            result.update(category='WIFI',report_type='ENQUIRY',severity='LOW',requires_human=False);return result
        self.ai.analysis_effect=answer;self.followup('Could the washer network status explain the display?');jobs.run(self.s,case['id']);saved=self.saved()
        for key in ('owner','status','ack_due','action_due','followup_due'):self.assertEqual(saved[key],case[key])
        self.assertEqual(saved['severity'],'MEDIUM');self.assertEqual(complaint_level(saved),'MODERATE');self.assertTrue(saved['handoff'])
        self.assertEqual(saved['staff_destination'],'Fictional connectivity desk')
        self.assertEqual(saved['analysis']['report_type'],'COMPLAINT');self.assertEqual(saved['analysis']['followup_report_type'],'ENQUIRY')

    def test_failure_leaves_old_preview_stale_and_requires_manual_retry_or_new_reply(self):
        self.followup();old=copy.deepcopy(self.saved()['public_reply_preview'])
        self.ai.analysis_effect=lambda context:(_ for _ in ()).throw(RuntimeError('Fictional provider timeout'))
        tasks=self.tasks();tasks.analyse(self.saved());saved=self.saved()
        self.assertEqual(saved['public_followup_assessment']['status'],'FAILED');self.assertTrue(saved['public_followup_assessment_pending'])
        self.assertEqual(saved['public_reply_preview'],old);self.assertFalse(self.current_preview())
        self.assertEqual(self.ai.public_calls,[]);self.assertFalse(tasks.analyse(saved));self.assertIsNone(jobs.run(self.s,saved['id']))
        self.assertEqual(len(self.ai.calls),1);self.assertIsNone(drafts.queue_next(self.s))
        self.ai.analysis_effect=None;tasks.assess_followup_and_preview(saved['id'],manual=True)
        self.assertEqual(len(self.ai.calls),2);self.assertEqual(len(self.ai.public_calls),1);self.assertTrue(self.current_preview())

    def test_new_reply_after_failed_assessment_resumes_automatic_processing(self):
        self.followup('The fictional E20 code is still shown.')
        self.ai.analysis_effect=lambda context:(_ for _ in ()).throw(RuntimeError('Fictional timeout'))
        tasks=self.tasks();tasks.analyse(self.saved());self.ai.analysis_effect=None
        latest=self.followup('The display is now blank but the cycle still stops.');tasks.analyse(self.saved())
        self.assertEqual(len(self.ai.calls),2);self.assertEqual(len(self.ai.public_calls),1)
        self.assertEqual(self.saved()['analysis']['evidence_followup_id'],latest['followup_id']);self.assertTrue(self.current_preview())

    def test_invalid_quote_fails_closed_without_draft_or_automatic_retry(self):
        self.followup('The display code cannot be read.')
        def fabricated(context):
            result=FollowupAI.analyse(FollowupAI(),context,[]);result['evidence']='A quote never supplied by this customer.';return result
        self.ai.analysis_effect=fabricated;tasks=self.tasks();tasks.analyse(self.saved());saved=self.saved()
        self.assertEqual(saved['public_followup_assessment']['status'],'FAILED');self.assertTrue(saved['public_followup_assessment_pending'])
        self.assertEqual(self.ai.public_calls,[]);self.assertFalse(self.current_preview());self.assertFalse(tasks.analyse(saved))
        self.assertEqual(len(self.ai.calls),1)

    def test_duplicate_observation_does_not_repeat_assessment_or_generation(self):
        text='The same fictional E20 code is still shown.';self.followup(text);tasks=self.tasks();tasks.analyse(self.saved())
        current=self.saved();self.command('public_followup',id=current['id'],revision=current['revision'],text=text,source_url='')
        tasks.analyse(self.saved());self.assertEqual(len(self.ai.calls),1);self.assertEqual(len(self.ai.public_calls),1)
        self.assertEqual(len(self.rows('public_followup')),1);self.assertTrue(self.current_preview())

    def test_newer_customer_reply_supersedes_inflight_assessment_before_any_draft(self):
        self.followup('The fictional E20 code is still shown.');entered=threading.Event();release=threading.Event()
        def waiting(context):
            entered.set();self.assertTrue(release.wait(5),'Test worker was not released')
            return FollowupAI.analyse(FollowupAI(),context,[])
        self.ai.analysis_effect=waiting
        with ThreadPoolExecutor(max_workers=1) as pool:
            future=pool.submit(jobs.run,self.s,self.case['id'])
            try:
                self.assertTrue(entered.wait(5),'Assessment did not start')
                latest=self.followup('The display now shows a different fictional E30 code.')
            finally:release.set()
            result=future.result(timeout=5)
        self.assertEqual(result['status'],'STALE');self.assertTrue(self.saved()['public_followup_assessment_pending'])
        self.assertEqual(self.ai.public_calls,[]);self.assertNotEqual(self.saved()['analysis'].get('evidence_followup_id'),latest['followup_id'])
        self.ai.analysis_effect=None;self.tasks().analyse(self.saved())
        self.assertEqual(self.saved()['analysis']['evidence_followup_id'],latest['followup_id'])
        self.assertEqual(len(self.ai.calls),2);self.assertEqual(len(self.ai.public_calls),1);self.assertTrue(self.current_preview())

    def test_explicit_pause_blocks_auto_but_manual_check_and_draft_preserve_pause(self):
        case=self.saved();case['automation_paused']=True;self.save(case);self.followup()
        tasks=self.tasks();self.assertFalse(tasks.analyse(self.saved()))
        self.assertEqual(self.ai.calls,[]);self.assertEqual(self.ai.public_calls,[]);self.assertFalse(self.current_preview())
        tasks.assess_followup_and_preview(case['id'],manual=True)
        self.assertEqual(len(self.ai.calls),1);self.assertEqual(len(self.ai.public_calls),1)
        self.assertTrue(self.saved()['automation_paused']);self.assertTrue(self.current_preview())
        tasks.analyse(self.saved());self.assertEqual(len(self.ai.calls),1);self.assertEqual(len(self.ai.public_calls),1)

    def test_manual_safety_check_with_no_initial_assessment_finishes_without_a_draft(self):
        case=self.saved()
        case.update(automation_paused=True,analysis=None,severity='CRITICAL',handoff=True,status='HUMAN_REVIEW')
        case.pop('public_reply_preview')
        self.save(case)
        self.followup('Staff are needed at the building now.')
        result=self.tasks().assess_followup_and_preview(case['id'],manual=True)
        self.assertTrue(result['staff_only'])
        self.assertEqual(self.saved()['public_followup_assessment']['status'],'STAFF_REQUIRED')
        self.assertTrue(self.saved()['handoff'])
        self.assertEqual(self.ai.calls,[])
        self.assertEqual(self.ai.public_calls,[])
        self.assertEqual(self.rows('public_draft_job'),[])

    def test_duplicate_manual_check_does_not_rewrite_a_completed_draft(self):
        self.followup()
        tasks=self.tasks()
        tasks.assess_followup_and_preview(self.case['id'],manual=True)
        current=self.saved()
        self.assertIsNone(tasks.assess_followup_and_preview(self.case['id'],manual=True))
        self.assertEqual(self.saved(),current)
        self.assertEqual(len(self.ai.calls),1)
        self.assertEqual(len(self.ai.public_calls),1)

    def test_staff_closure_of_pending_case_blocks_refresher_and_manual_assessment(self):
        self.followup();case=self.saved()
        case.update(status='CLOSED',closure_reason='STAFF_CHECKED_OUTCOME',verification='Fictional checked closure',revision=case['revision']+1)
        self.save(case);old_preview=copy.deepcopy(case['public_reply_preview'])
        with self.s.store.connect() as db:self.assertFalse(jobs.ready(self.s,db,self.saved()))
        self.tasks().analyse(self.saved())
        self.assertIsNone(jobs.run(self.s,case['id'],manual=True))
        self.assertIsNone(drafts.queue_next(self.s))
        saved=self.saved();self.assertEqual(saved['status'],'CLOSED')
        self.assertEqual(saved['closure_reason'],'STAFF_CHECKED_OUTCOME')
        self.assertEqual(saved['verification'],'Fictional checked closure');self.assertEqual(saved['public_reply_preview'],old_preview)
        self.assertEqual(self.ai.calls,[]);self.assertEqual(self.ai.public_calls,[])

    def test_manual_request_cannot_duplicate_a_live_running_assessment(self):
        self.followup();entered=threading.Event();release=threading.Event()
        def waiting(context):
            entered.set();self.assertTrue(release.wait(5),'Held assessment was not released')
            return FollowupAI.analyse(FollowupAI(),context,[])
        self.ai.analysis_effect=waiting
        with ThreadPoolExecutor(max_workers=1) as pool:
            future=pool.submit(jobs.run,self.s,self.case['id'])
            try:
                self.assertTrue(entered.wait(5),'Assessment did not enter fake AI')
                state=copy.deepcopy(self.saved()['public_followup_assessment'])
                self.assertEqual(state['status'],'RUNNING')
                self.assertIsNone(jobs.run(self.s,self.case['id'],manual=True))
                self.assertEqual(self.saved()['public_followup_assessment']['job_id'],state['job_id'])
                self.assertEqual(len(self.ai.calls),1);self.assertEqual(self.ai.public_calls,[])
            finally:release.set()
            self.assertEqual(future.result(timeout=5)['status'],'COMPLETED')
        self.assertEqual(len(self.ai.calls),1)
        self.tasks().analyse(self.saved());self.assertEqual(len(self.ai.public_calls),1)

    def test_reopened_service_instance_resumes_persisted_pending_followup(self):
        entry=self.followup();peer=Service(self.s.store.path,self.ai)
        self.tasks(peer).analyse(self.saved())
        self.assertEqual(self.saved()['analysis']['evidence_followup_id'],entry['followup_id'])
        self.assertFalse(self.saved()['public_followup_assessment_pending']);self.assertEqual(len(self.ai.calls),1)
        self.assertEqual(len(self.ai.public_calls),1);self.assertTrue(self.current_preview())


if __name__=='__main__':unittest.main()
