"""Provider-verified same-author replies append one versioned case; no live data or calls."""
import copy,json,tempfile,threading,unittest
from pathlib import Path
from unittest.mock import Mock,patch
from belive import public_followups as followups
from belive.service import Service
from belive.settings import Settings
from belive.store import Store,digest,now


class PublicFollowupCaseTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        # Bypass Service startup: no .env, private knowledge or runtime database is read.
        self.s=object.__new__(Service);self.s.store=Store(Path(self.tmp.name)/'test.db')
        self.s.settings=Settings();self.s.lock=threading.RLock();self.s.ai=Mock()
        self.network=patch('belive.connectors.request_json',side_effect=AssertionError('No network in case recording')).start()
        self.addCleanup(patch.stopall)
        self.source={'id':'SRC-fixture','platform':'FACEBOOK','resource':'123/feed','enabled':True,'authorised':True}
        with self.s.store.connect() as db:
            self.s.store.put(db,'source',self.source)
            self.case=self.seed_case(db)
        self.original={'id':'900_100','text':self.case['description'],'provider_verified':True,
                       'source_author_key':'FACEBOOK:991','parent_source_id':'123_900','platform_root_id':'123_900'}
        self.row={'id':'900_101','case_id':self.case['id'],'platform':'FACEBOOK','text':'not fixed',
                  'provider_verified':True,'source_author_key':'FACEBOOK:991','parent_source_id':'900_100',
                  'conversation_root_id':'900_100','platform_root_id':'123_900','source_created_at':now(),
                  'public_url':'https://www.facebook.com/123/posts/900?comment_id=101'}

    def tearDown(self):
        self.network.assert_not_called();self.assertEqual(self.s.ai.mock_calls,[])

    def seed_case(self,db,identifier='CASE-fixture',platform='FACEBOOK',source_id='900_100',text='The shared washer is still broken after an earlier report.'):
        version=db.execute('INSERT INTO sources(platform,source_id,hash,body,created_at) VALUES(?,?,?,?,?)',
                           (platform,source_id,digest(text),json.dumps({'text':text}),now())).lastrowid
        case={'id':identifier,'title':'Fictional washer complaint','description':text,'platform':platform,'source_id':source_id,
              'source_versions':[version],'entrypoint':'PUBLIC_SOURCE','category':'MAINTENANCE','severity':'LOW',
              'status':'AWAITING_CONTACT','revision':1,'owner':'','handoff':False,'tenant_id':'',
              'analysis':{'report_type':'COMPLAINT','relevance':'SUPPORT','severity':'LOW','uncertainty':False,'summary':'Earlier washer complaint.'},
              'draft':'Existing private draft','created_at':now(),'updated_at':now(),'verification':'','review_reason':'',
              'ack_due':None,'followup_due':None,'action_due':None}
        self.s.store.put(db,'case',case);return case

    def case_row(self):
        with self.s.store.connect() as db:return self.s.store.get(db,'case',self.case['id'])

    def rows(self,kind):
        with self.s.store.connect() as db:return self.s.store.all(db,kind)

    def snapshot(self):
        with self.s.store.connect() as db:
            return {table:[tuple(row) for row in db.execute('SELECT * FROM '+table+' ORDER BY 1,2')]
                    for table in ('objects','sources','events','record_history')}

    def bind(self,item=None):
        with self.s.store.connect() as db:
            case=self.s.store.get(db,'case',self.case['id'])
            return followups.enrich_original(self.s,db,self.source,case,item or self.original)

    def record(self,row=None,source=None):
        with self.s.lock,self.s.store.connect() as db:
            db.execute('BEGIN IMMEDIATE');return followups.record(self.s,db,source or self.source,row or self.row)

    def test_legacy_case_waits_for_exact_official_original_enrichment(self):
        before=self.snapshot();self.assertFalse(self.record()['handled']);self.assertEqual(self.snapshot(),before)
        for item in ({**self.original,'provider_verified':False},{**self.original,'text':'A different original complaint.'},
                     {**self.original,'source_author_key':''},{**self.original,'id':'900_999'}):
            self.assertFalse(self.bind(item));self.assertEqual(self.snapshot(),before)
        self.assertTrue(self.bind());after=self.snapshot();self.assertFalse(self.bind());self.assertEqual(self.snapshot(),after)
        self.assertEqual(self.rows('case')[0]['public_collection_binding']['source_author_key'],'FACEBOOK:991')

    def test_manual_intake_author_fields_cannot_spoof_an_official_binding(self):
        with self.s.store.connect() as db:
            case=self.s.create(db,{'title':'Fictional manual complaint','description':'This manual report claims to be an official comment.',
                'platform':'FACEBOOK','source_id':'900_777','provider_verified':True,'source_author_key':'FACEBOOK:991',
                'public_collection_binding':{'source_id':self.source['id']}})
            self.assertNotIn('public_collection_binding',case)
            self.assertEqual(followups.anchors(self.s,db,self.source),[])
        self.assertFalse(self.record({**self.row,'case_id':case['id'],'conversation_root_id':'900_777'})['handled'])

    def test_short_followup_preserves_original_and_requests_fresh_assessment(self):
        self.bind();before=self.case_row();result=self.record()
        self.assertTrue(result['changed']);self.assertTrue(result['needs_assessment']);self.assertEqual(result['case_id'],before['id'])
        saved=self.case_row()
        for field in ('description','source_id','source_versions','analysis','owner','handoff','draft'):
            self.assertEqual(saved[field],before[field],field)
        self.assertTrue(saved['public_followup_assessment_pending']);self.assertEqual(saved['revision'],before['revision']+1)
        self.assertEqual(len(self.rows('case')),1);self.assertEqual(self.rows('public_followup')[0]['text'],'not fixed')
        with self.s.store.connect() as db:
            evidence=json.loads(db.execute('SELECT body FROM sources WHERE id=?',(self.rows('public_followup')[0]['source_version'],)).fetchone()[0])
        self.assertEqual(evidence['provenance'],followups.PROVENANCE);self.assertEqual(evidence['source_author_key'],'FACEBOOK:991')
        self.assertEqual(self.rows('message'),[]);self.assertEqual(self.rows('outbox'),[])

    def test_repeated_scan_is_a_complete_noop(self):
        self.bind();first=self.record();before=self.snapshot();second=self.record()
        self.assertTrue(second['handled']);self.assertFalse(second['changed']);self.assertEqual(second['followup_id'],first['followup_id'])
        self.assertEqual(self.snapshot(),before)

    def test_same_id_edits_create_immutable_versions_without_new_case(self):
        self.bind();first=self.record();original=copy.deepcopy(self.case_row());second=self.record({**self.row,'text':'Still broken after the technician checked it.'})
        self.assertEqual(first['followup_id'],second['followup_id']);self.assertEqual(len(self.rows('case')),1)
        with self.s.store.connect() as db:
            versions=self.s.store.history(db,'public_followup',first['followup_id'])
            self.assertEqual(len(versions),2);self.assertEqual(versions[0]['version'],2)
            self.assertEqual(versions[1]['text'],'not fixed')
            old=json.loads(db.execute('SELECT body FROM sources WHERE id=?',(versions[1]['source_version'],)).fetchone()[0])
            self.assertEqual(old['text'],'not fixed')
        self.assertEqual(self.case_row()['source_versions'],original['source_versions'])
        self.record(self.row)
        with self.s.store.connect() as db:self.assertEqual(len(self.s.store.history(db,'public_followup',first['followup_id'])),3)
        self.assertTrue(any(x['action']=='PUBLIC_FOLLOWUP_UPDATED' for x in self.rows_audit()))

    def rows_audit(self):
        with self.s.store.connect() as db:return self.s.store.audit(db)

    def test_wrong_author_platform_root_case_or_unverified_row_never_merges(self):
        self.bind()
        for change in ({'source_author_key':'FACEBOOK:992'},{'platform':'THREADS'},{'conversation_root_id':'900_999'},
                       {'platform_root_id':'123_999'},{'case_id':'missing'},{'provider_verified':False},{'id':'900_100'}):
            with self.subTest(change=change):
                before=self.snapshot();self.assertFalse(self.record({**self.row,**change})['handled']);self.assertEqual(self.snapshot(),before)

    def test_unknown_parent_is_not_trusted_merely_because_root_field_matches(self):
        self.bind();before=self.snapshot()
        self.assertFalse(self.record({**self.row,'parent_source_id':'888_999'})['handled']);self.assertEqual(self.snapshot(),before)

    def test_confirmed_case_receipt_and_previous_same_author_reply_are_valid_parents(self):
        self.bind()
        with self.s.store.connect() as db:
            case=self.s.store.get(db,'case',self.case['id']);case['public_reply']={'platform':'FACEBOOK','status':'POSTED','receipt_id':'900_200'}
            self.s.store.put(db,'case',case)
        first={**self.row,'parent_source_id':'900_200'};self.assertTrue(self.record(first)['changed'])
        second={**self.row,'id':'900_102','parent_source_id':first['id'],'text':'staff'}
        self.assertTrue(self.record(second)['changed']);self.assertTrue(self.case_row()['handoff'])
        self.assertEqual(len(self.rows('public_followup')),2)

    def test_anchor_reuses_only_official_same_author_prior_ids_and_redacted_hashes(self):
        self.bind();self.record()
        with self.s.store.connect() as db:
            self.s.store.put(db,'public_followup',{'id':'manual','case_id':self.case['id'],'source_id':'900_555','text':'Manual observation','created_at':now(),'provenance':'OPERATOR_RECORDED_PUBLIC_FOLLOWUP'})
            anchor=followups.anchors(self.s,db,self.source)[0]
        self.assertEqual(anchor['followup_ids'],[self.row['id']])
        self.assertEqual(anchor['followup_hashes'],{self.row['id']:digest(self.row['text'])})
        self.assertNotIn('900_555',anchor['followup_ids'])

    def test_unknown_receipts_and_other_case_receipts_are_not_valid_parents(self):
        self.bind()
        with self.s.store.connect() as db:
            self.s.store.put(db,'public_reply_attempt',{'id':'attempt-other','case_id':'OTHER','result':{'platform':'FACEBOOK','status':'POSTED','receipt_id':'900_201'}})
            self.s.store.put(db,'public_reply_attempt',{'id':'attempt-unknown','case_id':self.case['id'],'result':{'platform':'FACEBOOK','status':'UNKNOWN','receipt_id':'900_202'}})
        for identifier in ('900_201','900_202'):
            self.assertFalse(self.record({**self.row,'parent_source_id':identifier})['handled'])

    def test_paused_removed_or_retargeted_source_prevents_attachment(self):
        self.bind()
        for change in ({'enabled':False},{'authorised':False},{'resource':'999/feed'}):
            with self.subTest(change=change):
                with self.s.store.connect() as db:self.s.store.put(db,'source',{**self.source,**change})
                before=self.snapshot();self.assertFalse(self.record()['handled']);self.assertEqual(self.snapshot(),before)
        with self.s.store.connect() as db:db.execute("DELETE FROM objects WHERE kind='source'")
        self.assertFalse(self.record()['handled'])

    def test_active_staff_owner_status_and_deadlines_survive_danger(self):
        self.bind()
        with self.s.store.connect() as db:
            case=self.s.store.get(db,'case',self.case['id']);case.update(owner='Fictional staff',status='IN_PROGRESS',handoff=True,severity='HIGH',
                staff_destination='Fictional maintenance desk',ack_due='2030-01-01',action_due='2030-01-02',followup_due='2030-01-03',next_action='Checked visit pending')
            self.s.store.put(db,'case',case)
        before=self.case_row();result=self.record({**self.row,'text':'sparks'})
        self.assertTrue(result['needs_assessment']);saved=self.case_row();self.assertEqual(saved['severity'],'CRITICAL')
        for key in ('owner','status','ack_due','action_due','followup_due','next_action'):self.assertEqual(saved[key],before[key])
        alert=self.rows('outbox')[0];self.assertEqual(alert['kind'],'STAFF_ALERT');self.assertEqual(alert['status'],'PENDING_APPROVAL')
        self.assertEqual(alert['target'],'Fictional maintenance desk')

    def test_short_explicit_staff_request_hands_over_without_model_or_public_send(self):
        self.bind();result=self.record({**self.row,'text':'staff'})
        self.assertTrue(result['needs_assessment']);self.assertTrue(self.case_row()['handoff'])
        self.assertEqual(self.case_row()['status'],'HUMAN_REVIEW');self.assertEqual(self.rows('outbox')[0]['status'],'PENDING_APPROVAL')

    def test_closed_unresolved_reply_reopens_and_revokes_the_previous_lesson(self):
        self.bind()
        with self.s.store.connect() as db:
            case=self.s.store.get(db,'case',self.case['id']);case.update(status='CLOSED',closed_at='2025-01-01T00:00:00+00:00',closure_reason='VERIFIED_OUTCOME',verification='Earlier checked outcome')
            self.s.store.put(db,'case',case)
            self.s.store.put(db,'feedback',{'id':'old-lesson','case_id':case['id'],'verdict':'CORRECTED','text':'Earlier general approved answer.','public_question':'How should a washer concern be reported?'})
            self.assertTrue(self.s.public_lessons(db))
        result=self.record();self.assertTrue(result['needs_assessment']);saved=self.case_row()
        self.assertEqual(saved['status'],'HUMAN_REVIEW');self.assertNotIn('closure_reason',saved);self.assertEqual(saved['verification'],'');self.assertNotIn('closed_at',saved)
        with self.s.store.connect() as db:
            self.assertEqual(self.s.public_lessons(db),{})
            prior=self.s.store.history(db,'public_followup_case_state',saved['id'])[0]
            self.assertEqual(prior['status'],'CLOSED');self.assertEqual(prior['verification'],'Earlier checked outcome');self.assertEqual(prior['closed_at'],'2025-01-01T00:00:00+00:00')

    def test_closed_clear_thanks_is_recorded_without_reopening_or_closing_anything_else(self):
        self.bind()
        with self.s.store.connect() as db:
            case=self.s.store.get(db,'case',self.case['id']);case.update(status='CLOSED',closure_reason='VERIFIED_OUTCOME')
            self.s.store.put(db,'case',case)
        result=self.record({**self.row,'text':'OK thanks!'});self.assertTrue(result['changed']);self.assertFalse(result['needs_assessment'])
        self.assertEqual(self.case_row()['status'],'CLOSED');self.assertEqual(self.rows('feedback'),[])

    def close_fixture(self,**changes):
        with self.s.store.connect() as db:
            case=self.s.store.get(db,'case',self.case['id'])
            case.update(status='CLOSED',closed_at='2030-01-01T00:00:00+00:00',closure_reason='VERIFIED_OUTCOME',verification='Checked fictional repair',public_followup_assessment_pending=False)
            case.update(changes);self.s.store.put(db,'case',case)
            self.s.store.put(db,'feedback',{'id':'checked-lesson','case_id':case['id'],'verdict':'CORRECTED','text':'Checked earlier general answer.','public_question':'How can a washer concern be reported?'})
        return case

    def assert_retained_closed(self,result):
        self.assertTrue(result['changed']);self.assertFalse(result['needs_assessment'])
        case=self.case_row();self.assertEqual(case['status'],'CLOSED');self.assertEqual(case['verification'],'Checked fictional repair')
        self.assertFalse(case['public_followup_assessment_pending']);self.assertEqual(self.rows('outbox'),[])
        self.assertEqual([f['verdict'] for f in self.rows('feedback')],['CORRECTED'])

    def test_preclosure_unresolved_or_dangerous_reply_is_history_not_a_reopen(self):
        self.bind();self.close_fixture()
        first=self.record({**self.row,'source_created_at':'2029-12-31T23:59:59+00:00'})
        self.assert_retained_closed(first)
        danger=self.record({**self.row,'id':'900_102','text':'sparks','source_created_at':'2029-12-31T23:59:59+00:00'})
        self.assert_retained_closed(danger);self.assertEqual(len(self.rows('public_followup')),2)

    def test_missing_invalid_naive_or_equal_timestamp_cannot_reopen_closed_case(self):
        self.bind();self.close_fixture()
        for i,stamp in enumerate([None,'not-a-date','2031-01-01T00:00:00','2030-01-01T00:00:00+00:00']):
            with self.subTest(stamp=stamp):
                result=self.record({**self.row,'id':'900_'+str(102+i),'source_created_at':stamp})
                self.assert_retained_closed(result)

    def test_old_reply_edit_without_official_update_time_retains_later_closure(self):
        self.bind();self.record({**self.row,'source_created_at':'2029-01-01T00:00:00+00:00'});self.close_fixture()
        result=self.record({**self.row,'text':'Still broken after another check.','source_created_at':'2029-01-01T00:00:00+00:00'})
        self.assert_retained_closed(result)
        with self.s.store.connect() as db:self.assertEqual(len(self.s.store.history(db,'public_followup',result['followup_id'])),2)

    def test_aware_later_danger_reopens_clears_closed_at_and_snapshots_old_times(self):
        self.bind();case=self.close_fixture(closed_at='2030-01-01T08:00:00+08:00')
        result=self.record({**self.row,'text':'sparks','source_created_at':'2030-01-01T00:00:01+00:00'})
        self.assertTrue(result['needs_assessment']);saved=self.case_row();self.assertEqual(saved['severity'],'CRITICAL')
        self.assertEqual(saved['status'],'HUMAN_REVIEW');self.assertNotIn('closed_at',saved)
        with self.s.store.connect() as db:
            before=self.s.store.history(db,'public_followup_case_state',saved['id'])[0]
        self.assertEqual(before['closed_at'],case['closed_at']);self.assertEqual(before['updated_at'],case['updated_at'])

    def test_absent_closure_time_uses_terminal_update_but_invalid_present_time_does_not(self):
        self.bind();case=self.close_fixture(updated_at='2029-01-01T00:00:00+00:00')
        with self.s.store.connect() as db:
            case.pop('closed_at');self.s.store.put(db,'case',case)
        result=self.record({**self.row,'source_created_at':'2029-01-01T00:00:01+00:00'})
        self.assertTrue(result['needs_assessment']);self.assertEqual(self.case_row()['status'],'HUMAN_REVIEW')
        self.close_fixture(closed_at='invalid',updated_at='2029-01-01T00:00:00+00:00')
        result=self.record({**self.row,'id':'900_102','source_created_at':'2031-01-01T00:00:00+00:00'})
        self.assertFalse(result['needs_assessment']);self.assertEqual(self.case_row()['status'],'CLOSED')

    def test_historical_observation_preserves_fallback_terminal_time_for_later_reply(self):
        self.bind();decision='2020-01-01T00:00:00+00:00'
        for i,status in enumerate(('SKIPPED','ANSWERED')):
            with self.subTest(status=status):
                with self.s.store.connect() as db:
                    case=self.s.store.get(db,'case',self.case['id']);case.pop('closed_at',None)
                    case.update(status=status,updated_at=decision,public_followup_assessment_pending=False)
                    self.s.store.put(db,'case',case)
                historical=self.record({**self.row,'id':'900_'+str(200+i*2),'source_created_at':'2019-12-31T00:00:00+00:00'})
                self.assertFalse(historical['needs_assessment']);self.assertEqual(self.case_row()['status'],status)
                self.assertEqual(self.case_row()['updated_at'],decision)
                current=self.record({**self.row,'id':'900_'+str(201+i*2),'source_created_at':'2020-01-02T00:00:00+00:00'})
                self.assertTrue(current['needs_assessment']);self.assertEqual(self.case_row()['status'],'HUMAN_REVIEW')
                self.assertTrue(self.case_row()['public_followup_assessment_pending'])

    def test_public_contacts_are_redacted_in_current_and_immutable_followup_evidence(self):
        self.bind();self.record({**self.row,'text':'Still broken; email fake-user@example.invalid or +60125551234.'})
        with self.s.store.connect() as db:
            bodies=' '.join(row[0] for row in db.execute("SELECT body FROM sources UNION ALL SELECT body FROM record_history WHERE kind='public_followup'"))
        self.assertNotIn('fake-user@example.invalid',bodies);self.assertNotIn('+60125551234',bodies)
        self.assertIn('[email removed]',bodies);self.assertIn('[number removed]',bodies)

    def test_malformed_or_cross_platform_links_do_not_partially_write(self):
        self.bind()
        for change in ({'text':''},{'text':None},{'text':'x'*6001},{'public_url':'https://www.threads.net/@fake/post/ABC'},{'public_url':'http://www.facebook.com/123/posts/900'}):
            before=self.snapshot();self.assertFalse(self.record({**self.row,**change})['handled']);self.assertEqual(self.snapshot(),before)

    def test_threads_author_is_casefolded_but_different_author_never_attaches(self):
        source={'id':'SRC-threads','platform':'THREADS','resource':'700/threads','authorised':True,'enabled':True}
        with self.s.store.connect() as db:
            self.s.store.put(db,'source',source)
            case=self.seed_case(db,'CASE-threads','THREADS','80001')
            original={'id':'80001','text':case['description'],'provider_verified':True,'platform_root_id':'70001','source_author_key':'THREADS:Fictional_Tenant'}
            self.assertTrue(followups.enrich_original(self.s,db,source,case,original))
            row={'id':'80002','case_id':case['id'],'platform':'THREADS','text':'still bad','provider_verified':True,
                 'source_author_key':'THREADS:FICTIONAL_TENANT','parent_source_id':'80001','conversation_root_id':'80001','platform_root_id':'70001','source_created_at':now()}
            self.assertTrue(followups.record(self.s,db,source,row)['changed'])
            self.assertFalse(followups.record(self.s,db,source,{**row,'id':'80003','source_author_key':'THREADS:another_tenant'})['handled'])

    def test_provider_author_changes_do_not_silently_rebind_existing_case(self):
        self.bind();before=self.snapshot();self.assertFalse(self.bind({**self.original,'source_author_key':'FACEBOOK:992'}))
        self.assertEqual(self.snapshot(),before)


if __name__=='__main__':unittest.main()
