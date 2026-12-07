"""Bounded official-read fixtures for continuing an existing public complaint."""
import copy
import unittest
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

from belive import connectors


def recent(days=0):
    return (datetime.now(timezone.utc)-timedelta(days=days,minutes=1)).isoformat()


def fb(identity='901',author='999',parent='888',**extra):
    return {'id':identity,'from':{'id':author},'parent':{'id':parent},
            'message':'It is still broken. Please ask staff to help.', 'created_time':recent(),
            'permalink_url':'https://www.facebook.com/111/posts/222?comment_id='+identity,**extra}


def thread(identity='403',author='alice',parent='402',root='400',**extra):
    return {'id':identity,'username':author,'replied_to':{'id':parent},'root_post':{'id':root},
            'is_reply':True,'is_reply_owned_by_me':False,'timestamp':recent(),
            'text':'It is still broken. Please ask staff to help.',
            'permalink':'https://www.threads.com/@'+author+'/post/reply'+identity,**extra}


class PublicFollowupConnectorTests(unittest.TestCase):
    def setUp(self):
        self.facebook={'id':'SRC-FB','platform':'FACEBOOK','resource':'111/feed','authorised':True,'enabled':True,'lookback_days':30}
        self.threads={'id':'SRC-TH','platform':'THREADS','resource':'123/threads','authorised':True,'enabled':True,'lookback_days':30}
        self.fb_anchor={'case_id':'BL-FB','source_id':'777','parent_source_id':'111_222',
                        'source_author_key':'FACEBOOK:999','public_reply_ids':['888']}
        self.th_anchor={'case_id':'BL-TH','source_id':'401','parent_source_id':'400',
                        'source_author_key':'THREADS:alice','public_reply_ids':['402']}
        self.responses={}

    def transport(self,url,token='',payload=None,headers=None,method=None):
        self.assertIsNone(payload,'Collection must never write to a platform')
        self.assertIn(method,(None,'GET'))
        self.assertEqual(token,'fixture-token')
        parsed=urlsplit(url)
        self.assertEqual(parsed.scheme,'https')
        self.assertIn(parsed.netloc,{'graph.facebook.com','graph.threads.com'})
        query=parse_qs(parsed.query)
        if '/comments' in parsed.path:
            self.assertEqual(query['filter'],['stream'])
            self.assertEqual(query['limit'],['25'])
        if parsed.path.endswith('/conversation'):
            self.assertEqual(query['limit'],['25'])
            self.assertEqual(query['reverse'],['true'])
            self.assertTrue({'username','root_post','replied_to'}<=set(query['fields'][0].split(',')))
        key=(parsed.netloc,parsed.path)
        self.assertIn(key,self.responses,'Unexpected read scope: '+url)
        value=self.responses[key]
        if isinstance(value,Exception):raise value
        return copy.deepcopy(value)

    def read(self,source,anchors):
        with patch.object(connectors,'get_value',side_effect=lambda name,*a,**k:'v27.0' if name=='BELIVE_FACEBOOK_VERSION' else 'fixture-token'), \
             patch.object(connectors,'request_json',side_effect=self.transport) as request:
            result=connectors.read_followups(source,anchors)
        return result,request

    def fb_setup(self,items=None,receipt_items=None):
        self.responses={('graph.facebook.com','/v27.0/me'):{'id':'111'},
                        ('graph.facebook.com','/v27.0/111_222'):{'id':'111_222','from':{'id':'111'}},
                        ('graph.facebook.com','/v27.0/777'):{'id':'777','from':{'id':'999'}},
                        ('graph.facebook.com','/v27.0/777/comments'):{'data':items or [],'paging':{'next':'https://evil.example/never-follow'}},
                        ('graph.facebook.com','/v27.0/888'):{'id':'888','from':{'id':'111'},'parent':{'id':'777'}},
                        ('graph.facebook.com','/v27.0/888/comments'):{'data':receipt_items or []}}

    def threads_setup(self,items=None):
        self.responses={('graph.threads.com','/v1.0/me'):{'id':'123','username':'belive'},
                        ('graph.threads.com','/v1.0/400'):{'id':'400','owner':{'id':'123'}},
                        ('graph.threads.com','/v1.0/401'):{'id':'401','username':'alice'},
                        ('graph.threads.com','/v1.0/400/conversation'):{'data':items or [],'paging':{'next':'https://evil.example/never-follow'}}}

    def own_thread(self):
        return thread('402','belive','401',is_reply_owned_by_me=True)

    def test_facebook_nested_original_author_reply_is_bound_to_existing_case(self):
        self.fb_setup([fb('900',parent='777')],[fb()])
        rows,request=self.read(self.facebook,[self.fb_anchor])
        self.assertEqual({r['id'] for r in rows},{'900','901'})
        row=next(r for r in rows if r['id']=='901')
        self.assertEqual((row['case_id'],row['conversation_root_id'],row['platform_root_id'],row['parent_source_id']),('BL-FB','777','111_222','888'))
        self.assertEqual(row['source_author_key'],'FACEBOOK:999')
        self.assertTrue(row['provider_verified'])
        self.assertEqual(request.call_count,6)

    def test_facebook_other_authors_page_replies_missing_authors_and_wrong_parent_are_excluded(self):
        missing=fb('903');missing.pop('from')
        badparent=fb('904',parent='another-thread')
        self.fb_setup([], [fb('901','998'),fb('902','111'),missing,badparent,fb('905',parent='9999')])
        self.assertEqual(self.read(self.facebook,[self.fb_anchor])[0],[])

    def test_facebook_revalidates_current_original_author_and_page_ownership(self):
        for field,value in [('original_author','998'),('root_owner','222')]:
            with self.subTest(field=field):
                self.fb_setup(receipt_items=[fb()])
                if field=='original_author':self.responses[('graph.facebook.com','/v27.0/777')]['from']['id']=value
                else:self.responses[('graph.facebook.com','/v27.0/111_222')]['from']['id']=value
                self.assertEqual(self.read(self.facebook,[self.fb_anchor])[0],[])

    def test_facebook_original_conflicting_parent_or_private_is_excluded(self):
        for update in ({'parent':{'id':'999_555'}},{'is_private':True}):
            self.fb_setup(receipt_items=[fb()])
            self.responses[('graph.facebook.com','/v27.0/777')].update(update)
            self.assertEqual(self.read(self.facebook,[self.fb_anchor])[0],[])

    def test_facebook_receipt_must_be_current_company_reply_to_original(self):
        for update in ({'from':{'id':'999'}},{'parent':{'id':'another-thread'}}):
            self.fb_setup(receipt_items=[fb()])
            self.responses[('graph.facebook.com','/v27.0/888')].update(update)
            rows,request=self.read(self.facebook,[self.fb_anchor])
            self.assertEqual(rows,[])
            self.assertFalse(any('/888/comments?' in c.args[0] for c in request.call_args_list))

    def test_facebook_duplicate_conflicting_nodes_cannot_supply_ancestry(self):
        self.fb_setup([fb('900',parent='777'),fb('900',parent='999'),fb('901',parent='900')])
        self.assertEqual(self.read(self.facebook,[self.fb_anchor])[0],[])

    def test_facebook_can_read_a_closed_case_anchor_without_inventing_case_state(self):
        self.fb_setup([fb(parent='777')])
        rows,_=self.read(self.facebook,[dict(self.fb_anchor,status='CLOSED',public_reply_ids=[])])
        self.assertEqual(len(rows),1)
        self.assertNotIn('status',rows[0])

    def test_facebook_selected_post_source_cannot_expand_to_another_post(self):
        self.fb_setup(receipt_items=[fb()])
        source=dict(self.facebook,resource='555_666/comments')
        rows,request=self.read(source,[self.fb_anchor])
        self.assertEqual(rows,[]);request.assert_not_called()

    def test_threads_nested_same_author_with_verified_ancestry_is_bound(self):
        self.threads_setup([self.own_thread(),thread(),thread('404',parent='403')])
        rows,request=self.read(self.threads,[self.th_anchor])
        self.assertEqual({r['id'] for r in rows},{'403','404'})
        self.assertTrue(all(r['conversation_root_id']=='401' and r['case_id']=='BL-TH' for r in rows))
        self.assertEqual(request.call_count,4)

    def test_threads_same_username_elsewhere_on_root_is_not_a_case_followup(self):
        self.threads_setup([self.own_thread(),thread('403',parent='400'),thread('404',parent='999')])
        self.assertEqual(self.read(self.threads,[self.th_anchor])[0],[])

    def test_threads_missing_author_parent_root_or_reply_flag_is_excluded(self):
        for field in ('username','replied_to','root_post','is_reply'):
            with self.subTest(field=field):
                candidate=thread();candidate.pop(field)
                self.threads_setup([self.own_thread(),candidate])
                self.assertEqual(self.read(self.threads,[self.th_anchor])[0],[])

    def test_threads_other_users_own_replies_hidden_and_wrong_root_are_excluded(self):
        self.threads_setup([self.own_thread(),thread('403','bob'),thread('404','belive'),
                           thread('405',is_reply_owned_by_me=True),thread('406',root='999'),thread('407',hide_status='HIDDEN')])
        self.assertEqual(self.read(self.threads,[self.th_anchor])[0],[])

    def test_threads_current_original_username_change_prevents_automatic_matching(self):
        self.threads_setup([self.own_thread(),thread()])
        self.responses[('graph.threads.com','/v1.0/401')]['username']='renamed_customer'
        rows,request=self.read(self.threads,[self.th_anchor])
        self.assertEqual(rows,[])
        self.assertFalse(any('/conversation?' in c.args[0] for c in request.call_args_list))

    def test_threads_original_username_missing_or_case_insensitive_match(self):
        self.threads_setup([self.own_thread(),thread(author='ALICE')])
        self.responses[('graph.threads.com','/v1.0/401')]['username']='Alice'
        self.assertEqual(len(self.read(self.threads,[self.th_anchor])[0]),1)
        self.responses[('graph.threads.com','/v1.0/401')].pop('username')
        self.assertEqual(self.read(self.threads,[self.th_anchor])[0],[])

    def test_threads_current_root_must_be_owned_by_connected_account(self):
        self.threads_setup([self.own_thread(),thread()])
        self.responses[('graph.threads.com','/v1.0/400')]['owner']['id']='999'
        rows,request=self.read(self.threads,[self.th_anchor])
        self.assertEqual(rows,[]);self.assertEqual(request.call_count,2)

    def test_threads_cycles_and_conflicting_duplicate_parents_are_excluded(self):
        self.threads_setup([thread('403',parent='404'),thread('404',parent='403'),
                           thread('405',parent='401'),thread('405',parent='400'),thread('406',parent='405')])
        self.assertEqual(self.read(self.threads,[self.th_anchor])[0],[])

    def test_lookback_missing_invalid_naive_and_future_dates_are_excluded(self):
        for date in [recent(31),None,'invalid','2026-12-07T00:00:00',
                     (datetime.now(timezone.utc)+timedelta(days=1)).isoformat()]:
            with self.subTest(date=date):
                self.threads_setup([self.own_thread(),thread(timestamp=date)])
                self.assertEqual(self.read(self.threads,[self.th_anchor])[0],[])
                self.fb_setup(receipt_items=[fb(created_time=date)])
                self.assertEqual(self.read(self.facebook,[self.fb_anchor])[0],[])

    def test_source_authorisation_pause_and_account_mismatch_prevent_reads(self):
        self.threads_setup([self.own_thread(),thread()])
        for change in ({'enabled':False},{'authorised':False},{'resource':'https://evil.example/replies'}):
            with self.subTest(change=change),self.assertRaises(ValueError):self.read(dict(self.threads,**change),[self.th_anchor])
        with self.assertRaisesRegex(ValueError,'FOLLOWUP_ACCOUNT_MISMATCH'):
            self.read(dict(self.threads,resource='999/threads'),[self.th_anchor])

    def test_missing_author_anchor_test_anchor_and_ambiguous_case_bindings_do_not_read(self):
        anchors=[dict(self.th_anchor,source_author_key=None),dict(self.th_anchor,test_only=True),
                 self.th_anchor,dict(self.th_anchor,case_id='BL-OTHER')]
        rows,request=self.read(self.threads,anchors)
        self.assertEqual(rows,[]);request.assert_not_called()

    def test_bounded_conversation_does_not_follow_paging_or_more_than_25_items(self):
        self.threads_setup([thread(str(500+i),parent='401') for i in range(40)])
        rows,request=self.read(self.threads,[self.th_anchor])
        self.assertEqual(len(rows),25);self.assertEqual(request.call_count,4)

    def test_unexpected_provider_errors_are_not_turned_into_success(self):
        self.threads_setup([thread(parent='401')])
        self.responses[('graph.threads.com','/v1.0/400/conversation')]={'error':{'message':'not exposed'}}
        with self.assertRaises(connectors.FollowupReadFailure) as failure:self.read(self.threads,[self.th_anchor])
        self.assertEqual(str(failure.exception),'FOLLOWUP_READ_FAILED')
        self.assertEqual(failure.exception.rows,[])
        self.assertEqual(failure.exception.failed_count,1)

    def test_unreadable_original_does_not_hide_another_cases_valid_followup(self):
        for platform in ('FACEBOOK','THREADS'):
            with self.subTest(platform=platform):
                if platform=='FACEBOOK':
                    self.fb_setup()
                    self.responses[('graph.facebook.com','/v27.0/777')]={'error':{'message':'private customer data'}}
                    self.responses[('graph.facebook.com','/v27.0/778')]={'id':'778','from':{'id':'999'}}
                    self.responses[('graph.facebook.com','/v27.0/778/comments')]={'data':[fb('903',parent='778')]}
                    source=self.facebook;bad=self.fb_anchor
                    good=dict(bad,case_id='BL-GOOD',source_id='778',public_reply_ids=[])
                else:
                    self.threads_setup([thread('403',parent='411')])
                    self.responses[('graph.threads.com','/v1.0/401')]=RuntimeError('deleted original; token must not leak')
                    self.responses[('graph.threads.com','/v1.0/411')]={'id':'411','username':'alice'}
                    source=self.threads;bad=self.th_anchor
                    good=dict(bad,case_id='BL-GOOD',source_id='411',public_reply_ids=[])
                with self.assertRaises(connectors.FollowupReadFailure) as failure:self.read(source,[bad,good])
                self.assertEqual(failure.exception.failed_count,1)
                self.assertEqual([row['case_id'] for row in failure.exception.rows],['BL-GOOD'])
                self.assertEqual(str(failure.exception),'FOLLOWUP_READ_FAILED')

    def test_google_and_empty_anchors_make_no_requests(self):
        for source,anchors in [({'platform':'GOOGLE'},[self.th_anchor]),(self.threads,[])]:
            rows,request=self.read(source,anchors)
            self.assertEqual(rows,[]);request.assert_not_called()

    def test_original_provider_metadata_records_author_and_exact_root(self):
        row=connectors._threads_item(thread('401',parent='400'), '400')
        self.assertTrue(row['provider_verified']);self.assertEqual(row['source_author_key'],'THREADS:alice')
        self.assertEqual(row['platform_root_id'],'400')
        fbrow=connectors._facebook_item(fb('777',parent='111_222'),'111_222',None,'111')
        self.assertTrue(fbrow['provider_verified']);self.assertEqual(fbrow['source_author_key'],'FACEBOOK:999')
        contradictory=connectors._threads_item(thread('401',parent='999'), '400')
        self.assertNotIn('provider_verified',contradictory)

    def test_parent_is_returned_before_child_even_with_inconsistent_provider_dates(self):
        self.threads_setup([thread('403',parent='401'),thread('404',parent='403',timestamp=recent(2))])
        rows,_=self.read(self.threads,[self.th_anchor])
        self.assertEqual([row['id'] for row in rows],['403','404'])

    def test_newly_eligible_older_child_precedes_newer_direct_sibling(self):
        self.threads_setup([thread('403',parent='401',timestamp=recent(3)),
                            thread('405',parent='401',timestamp=recent(1)),
                            thread('404',parent='403',timestamp=recent(2))])
        rows,_=self.read(self.threads,[self.th_anchor])
        self.assertEqual([row['id'] for row in rows],['403','404','405'])

    def test_other_author_intermediary_is_not_accepted_as_an_automatic_parent(self):
        self.threads_setup([thread('403','bob',parent='401'),thread('404',parent='403')])
        self.assertEqual(self.read(self.threads,[self.th_anchor])[0],[])

    def test_known_same_case_followup_can_anchor_a_deeper_reply(self):
        self.threads_setup([thread('404',parent='403')])
        self.assertEqual(self.read(self.threads,[self.th_anchor])[0],[])
        rows,_=self.read(self.threads,[dict(self.th_anchor,followup_ids=['403'])])
        self.assertEqual([row['id'] for row in rows],['404'])

    def test_current_conflicting_author_cannot_reuse_a_stored_followup_parent(self):
        self.threads_setup([thread('403','bob',parent='401'),thread('404',parent='403')])
        rows,_=self.read(self.threads,[dict(self.th_anchor,followup_ids=['403'])])
        self.assertEqual(rows,[])

    def test_unchanged_versions_do_not_fill_return_limit_and_edits_remain_visible(self):
        old=[thread(str(500+i),parent='401') for i in range(20)]
        new=[thread(str(600+i),parent='411') for i in range(5)]
        self.threads_setup(old+new)
        self.responses[('graph.threads.com','/v1.0/411')]={'id':'411','username':'alice'}
        hashes={r['id']:connectors.digest(connectors.redact(r['text'].strip())) for r in old}
        anchor=dict(self.th_anchor,followup_ids=list(hashes),followup_hashes=hashes)
        other=dict(self.th_anchor,case_id='BL-SECOND',source_id='411',public_reply_ids=[])
        rows,_=self.read(self.threads,[anchor,other])
        self.assertEqual({row['id'] for row in rows},{r['id'] for r in new})
        old[0]['text']='Updated follow-up: the machine is now leaking.'
        self.threads_setup(old)
        rows,_=self.read(self.threads,[anchor])
        self.assertEqual([row['id'] for row in rows],['500'])

    def test_case_cap_and_conversation_cache_bound_the_number_of_reads(self):
        items=[thread(str(500+i),parent=str(401+i)) for i in range(10)]
        self.threads_setup(items)
        anchors=[]
        for i in range(11):
            anchors.append(dict(self.th_anchor,case_id='BL-'+str(i),source_id=str(401+i),public_reply_ids=[]))
            if i<10:self.responses[('graph.threads.com','/v1.0/'+str(401+i))]={'id':str(401+i),'username':'alice'}
        rows,request=self.read(self.threads,anchors)
        self.assertEqual(len(rows),10)
        self.assertEqual(request.call_count,13)

    def test_only_three_confirmed_facebook_receipts_expand_the_read_scope(self):
        self.fb_setup()
        for i,receipt in enumerate(['888','889','890']):
            self.responses[('graph.facebook.com','/v27.0/'+receipt)]={'id':receipt,'from':{'id':'111'},'parent':{'id':'777'}}
            self.responses[('graph.facebook.com','/v27.0/'+receipt+'/comments')]={'data':[fb(str(901+i),parent=receipt)]}
        rows,request=self.read(self.facebook,[dict(self.fb_anchor,public_reply_ids=['888','889','890','891'])])
        self.assertEqual(len(rows),3);self.assertEqual(request.call_count,10)

    def test_global_cap_does_not_let_one_busy_case_starve_another_case(self):
        self.fb_setup([fb(str(900+i),parent='777') for i in range(25)])
        self.responses[('graph.facebook.com','/v27.0/778')]={'id':'778','from':{'id':'999'}}
        self.responses[('graph.facebook.com','/v27.0/778/comments')]={'data':[fb('1000',parent='778')]}
        first=dict(self.fb_anchor,public_reply_ids=[])
        second=dict(first,case_id='BL-SECOND',source_id='778')
        rows,_=self.read(self.facebook,[first,second])
        self.assertEqual(len(rows),25)
        self.assertEqual(rows[1]['case_id'],'BL-SECOND')
        self.assertEqual(sum(row['case_id']=='BL-FB' for row in rows),24)


if __name__=='__main__':unittest.main()
