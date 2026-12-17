"""Read-only Facebook Page monitoring fixtures; no real accounts or platform writes."""
import copy
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from unittest.mock import Mock, patch

from belive import connectors
from belive.service import Service
from belive.store import now


def post(post_id='111_222', owner='111', **extra):
    return {'id':post_id, 'from':{'id':owner},
            'permalink_url':'https://www.facebook.com/111/posts/' + post_id.split('_')[-1],
            'created_time':now(), **extra}


def comment(comment_id='777', author='999', **extra):
    value = {'id':comment_id, 'message':'TEST: The shared washing machine has been broken for five days.',
             'created_time':(datetime.now(timezone.utc)-timedelta(minutes=1)).isoformat(),
             'permalink_url':'https://www.facebook.com/111/posts/222?comment_id=' + comment_id}
    if author is not None:
        value['from'] = {'id':author}
    value.update(extra)
    return value


class FacebookCommentTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ai = Mock()
        self.service = Service(Path(self.tmp.name) / 'test.db', self.ai)
        self.source = self.service.command('source', {
            'platform':'FACEBOOK','resource':'111/feed','authorised':True,
        }, 'fixture-facebook-page')

    def tearDown(self):
        self.tmp.cleanup()

    def transport(self, posts, comments, parent=None):
        def read(url, token='', payload=None, method=None, **kwargs):
            self.assertIsNone(payload, 'Collection must never send a platform write')
            self.assertNotEqual(method, 'POST')
            parsed = urlsplit(url)
            self.assertEqual(parsed.netloc, 'graph.facebook.com')
            self.assertEqual(parsed.scheme, 'https')
            self.assertTrue(parsed.path.startswith('/v27.0/'))
            self.assertEqual(token, 'fixture-facebook-token')
            path = parsed.path.removeprefix('/v27.0/')
            query = parse_qs(parsed.query)
            if path == '111/posts':
                self.assertEqual(query.get('limit'), ['25'])
                self.assertIn('since', query)
                return {'data':posts, 'paging':{'next':'https://evil.example/do-not-follow'}}
            if path.endswith('/comments'):
                self.assertEqual(query.get('limit'), ['25'])
                self.assertEqual(query.get('filter'), ['toplevel'])
                self.assertEqual(query.get('order'), ['reverse_chronological'])
                value = comments.get(path.removesuffix('/comments'), [])
                if isinstance(value, Exception):
                    raise value
                return {'data':value, 'paging':{'next':'https://evil.example/do-not-follow'}}
            return parent or post(path)
        return read

    def patched(self, posts, comments, parent=None):
        return patch.object(connectors, 'request_json', side_effect=self.transport(posts, comments, parent))

    def settings(self):
        return patch.object(connectors, 'get_value', side_effect=lambda name, *args, **kwargs:
                            'v27.0' if name=='BELIVE_FACEBOOK_VERSION' else 'fixture-facebook-token')

    def scan(self, posts, comments, parent=None):
        with self.settings(), self.patched(posts, comments, parent) as read:
            result = connectors.scan(self.service, self.source['id'])
        return result, read

    def current(self):
        with self.service.store.connect() as db:
            return self.service.store.all(db, 'case'), self.service.store.get(db, 'source', self.source['id'])

    def test_facebook_lookback_defaults_and_rejects_invalid_days(self):
        payload = {'platform':'FACEBOOK','resource':'111/feed','authorised':True}
        self.assertEqual(connectors.validate_source(payload)['lookback_days'], 30)
        for days in (1,7,30,365):
            with self.subTest(days=days):
                self.assertEqual(connectors.validate_source(dict(payload,lookback_days=days))['lookback_days'], days)
        for days in (0,366,-1,True,False,'30',30.5,None):
            with self.subTest(days=days), self.assertRaises(ValueError):
                connectors.validate_source(dict(payload,lookback_days=days))

    def test_facebook_page_and_post_resources_have_distinct_identifier_shapes(self):
        payload = {'platform':'FACEBOOK','authorised':True}
        for resource in ('123/feed','123_456/comments','123456/comments'):
            with self.subTest(resource=resource):
                self.assertEqual(connectors.validate_source(dict(payload,resource=resource))['resource'], resource)
        for resource in ('123_456/feed','me/feed','@fixture/feed','123/posts',
                         'https://www.facebook.com/123/feed','123/feed?limit=25'):
            with self.subTest(resource=resource), self.assertRaises(ValueError):
                connectors.validate_source(dict(payload,resource=resource))

    def test_resaving_same_page_changes_lookback_without_duplicating_source(self):
        updated = self.service.command('source', {
            'platform':'FACEBOOK','resource':'111/feed','authorised':True,'lookback_days':7,
        }, 'fixture-facebook-lookback-change')
        self.assertEqual(updated['id'], self.source['id'])
        self.assertEqual(updated['lookback_days'], 7)
        with self.service.store.connect() as db:
            self.assertEqual(len(self.service.store.all(db,'source')), 1)
            self.assertEqual(self.service.store.get(db,'source',self.source['id'])['lookback_days'], 7)

    def test_custom_lookback_controls_request_and_defensive_post_filter(self):
        current_time = datetime.now(timezone.utc)
        posts = [post('111_'+str(100+i), created_time=(current_time-timedelta(days=age)).isoformat())
                 for i,age in enumerate((2,20,200,400))]
        comments = {item['id']:[comment(str(1000+i))] for i,item in enumerate(posts)}
        for days, expected in ((7,{'1000'}),(30,{'1000','1001'}),(365,{'1000','1001','1002'})):
            with self.subTest(days=days), self.settings(), self.patched(posts, comments) as read:
                rows = connectors.read_source(dict(self.source,lookback_days=days))
                self.assertEqual({row['id'] for row in rows}, expected)
                since = parse_qs(urlsplit(read.call_args_list[0].args[0]).query)['since'][0]
                try:
                    cutoff = datetime.fromtimestamp(float(since), timezone.utc)
                except ValueError:
                    cutoff = datetime.fromisoformat(since.replace('Z','+00:00'))
                expected_cutoff = current_time-timedelta(days=days)
                self.assertLess(abs((cutoff-expected_cutoff).total_seconds()), 30)

    def test_existing_page_source_without_lookback_uses_30_day_default(self):
        source = dict(self.source)
        source.pop('lookback_days', None)
        current_time = datetime.now(timezone.utc)
        posts = [post(),post('111_333',created_time=(current_time-timedelta(days=31)).isoformat())]
        with self.settings(), self.patched(posts, {'111_222':[comment()],'111_333':[comment('778')]}) as read:
            rows = connectors.read_source(source)
        self.assertEqual([row['id'] for row in rows], ['777'])
        self.assertEqual(read.call_count, 2)

    def test_page_announcements_are_discovery_parents_not_complaint_cases(self):
        self.scan([post(message='We have a washing-machine maintenance announcement.')], {'111_222':[]})
        cases, source = self.current()
        self.assertEqual(cases, [])
        self.assertEqual(source['status'], 'COMPLETED')
        self.ai.analyse.assert_not_called()

    def test_customer_comments_are_collected_under_page_owned_posts_only(self):
        posts = [post(), post('888_333',owner='888'), {'id':'111_444'}]
        with self.settings(), self.patched(posts, {'111_222':[comment()]}) as read:
            rows = connectors.read_source(self.source)
        self.assertEqual([row['id'] for row in rows], ['777'])
        self.assertEqual(read.call_count, 2)
        self.assertEqual(rows[0]['parent_source_id'], '111_222')
        self.assertEqual(rows[0]['public_source_kind'], 'FACEBOOK_COMMENT')

    def test_page_posts_endpoint_allows_omitted_author_but_never_explicit_foreign_author(self):
        parent = post()
        parent.pop('from')
        with self.settings(), self.patched([parent,post('888_333',owner='888')], {'111_222':[comment()]}) as read:
            rows = connectors.read_source(self.source)
        self.assertEqual([row['id'] for row in rows], ['777'])
        self.assertEqual(read.call_count, 2)

    def test_default_page_monitoring_reads_only_valid_recent_posts(self):
        old = (datetime.now(timezone.utc) - timedelta(days=31)).isoformat()
        future = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
        posts = [post(),post('111_333',created_time=old),post('111_444',created_time='not-a-date'),
                 post('111_555',created_time=future)]
        missing = post('111_666')
        missing.pop('created_time')
        posts.append(missing)
        with self.settings(), self.patched(posts, {'111_222':[comment()]}) as read:
            rows = connectors.read_source(self.source)
        self.assertEqual([row['id'] for row in rows], ['777'])
        self.assertEqual(read.call_count, 2)
        post_request = urlsplit(read.call_args_list[0].args[0])
        self.assertEqual(post_request.path, '/v27.0/111/posts')
        self.assertIn('since', parse_qs(post_request.query))

    def test_private_and_nested_comments_cannot_start_standalone_cases(self):
        self.scan([post()], {'111_222':[
            comment('601',is_private=True),
            comment('602',parent={'id':'601'}),
            comment('603',parent={'id':'111_222'},is_private=False),
        ]})
        cases,_ = self.current()
        self.assertEqual([c['source_id'] for c in cases],['603'])

    def test_config_change_during_read_discards_old_batch_and_preserves_new_schedule(self):
        def pause_during_read(source):
            self.service.command('source',dict(platform='FACEBOOK',resource='111/feed',
                authorised=True,enabled=False,lookback_days=1),'fixture-pause-during-read')
            return [{'id':'701','text':'The shared washing machine is not working.'}]
        with patch.object(connectors,'read_source',side_effect=pause_during_read), \
                patch.object(connectors,'read_followups') as followups:
            self.assertEqual(connectors.scan(self.service,self.source['id']),[])
            followups.assert_not_called()
        cases,current = self.current()
        self.assertEqual(cases,[])
        self.assertFalse(current['enabled'])
        self.assertIsNone(current['last_scan'])
        self.assertEqual(current['lookback_days'],1)

    def test_unapproved_saved_source_cannot_read(self):
        with self.service.store.connect() as db:
            self.service.store.put(db,'source',dict(self.source,authorised=False))
        with patch.object(connectors,'read_source') as read:
            with self.assertRaisesRegex(ValueError,'authorisation'):
                connectors.scan(self.service,self.source['id'])
            read.assert_not_called()

    def test_page_authored_comments_never_become_customer_cases(self):
        self.scan([post()], {'111_222':[
            comment('777',author='111',message='We have received your washing machine report.'),
            comment('778',author='999'),
        ]})
        cases, _ = self.current()
        self.assertEqual([case['source_id'] for case in cases], ['778'])

    def test_comment_time_window_applies_even_under_a_recent_or_explicit_parent(self):
        items = [comment('777',created_time=(datetime.now(timezone.utc)-timedelta(days=2)).isoformat()),
                 comment('778',created_time=(datetime.now(timezone.utc)-timedelta(days=20)).isoformat()),
                 comment('779',created_time=(datetime.now(timezone.utc)+timedelta(days=2)).isoformat()),
                 comment('780',created_time='invalid')]
        missing = comment('781')
        missing.pop('created_time')
        items.append(missing)
        for resource in ('111/feed','111_222/comments'):
            with self.subTest(resource=resource), self.settings(), self.patched([post()],{'111_222':items}):
                rows = connectors.read_source(dict(self.source,resource=resource,lookback_days=7))
                self.assertEqual([row['id'] for row in rows],['777'])

    def test_confirmed_published_receipt_ids_are_excluded_even_when_author_is_missing(self):
        previous = self.service.command('intake', {
            'platform':'FACEBOOK','source_id':'700','title':'Earlier fixture case',
            'description':'TEST: An earlier fictional tenant complaint.',
        }, 'fixture-earlier-case')
        with self.service.store.connect() as db:
            previous['public_reply'] = {'status':'POSTED','receipt_id':'790'}
            self.service.store.put(db, 'case', previous)
            self.service.store.put(db, 'public_reply_attempt', {
                'id':'fixture-confirmed-attempt','case_id':previous['id'],
                'result':{'platform':'FACEBOOK','status':'POSTED','receipt_id':'791'},
            })
            self.service.store.put(db, 'public_reply_attempt', {
                'id':'fixture-unconfirmed-attempt','case_id':previous['id'],
                'result':{'platform':'FACEBOOK','status':'UNKNOWN','receipt_id':'792'},
            })
        self.scan([post()], {'111_222':[comment('790',None), comment('791',None),
                                      comment('792','999'), comment('7909','999')]})
        cases, _ = self.current()
        self.assertEqual({case['source_id'] for case in cases}, {'700','792','7909'})

    def test_repeated_reads_do_not_duplicate_and_new_posts_are_discovered(self):
        posts = [post()]
        comments = {'111_222':[comment()]}
        first, _ = self.scan(posts, comments)
        self.scan(posts, comments)
        cases, source = self.current()
        self.assertEqual(len(cases), 1)
        self.assertEqual(source['last_new_count'], 0)
        posts.insert(0, post('111_333'))
        comments['111_333'] = [comment('779',message='TEST: The shared refrigerator is not cooling.',
                                       permalink_url='https://www.facebook.com/111/posts/333?comment_id=779')]
        future, _ = self.scan(posts, comments)
        cases, source = self.current()
        self.assertEqual(len(cases), 2)
        self.assertEqual(len(future), 1)
        self.assertNotEqual(first, future)
        self.assertEqual(source['last_new_count'], 1)
        self.assertEqual({case['source_id'] for case in cases}, {'777','779'})

    def test_changed_comment_keeps_original_evidence_and_adds_an_immutable_version(self):
        original = comment()
        self.scan([post()], {'111_222':[original]})
        changed = dict(original, message='TEST: The washing machine is still broken after seven days.')
        self.scan([post()], {'111_222':[changed]})
        with self.service.store.connect() as db:
            rows = [json.loads(row[0]) for row in db.execute(
                'SELECT body FROM sources WHERE platform=? AND source_id=?', ('FACEBOOK','777'))]
        self.assertEqual(len(rows), 2)
        self.assertEqual({row['text'] for row in rows}, {original['message'],changed['message']})
        cases,source=self.current();self.assertEqual(len(cases),1)
        self.assertEqual(cases[0]['description'],changed['message']);self.assertEqual(len(cases[0]['source_versions']),2)
        self.assertEqual(source['last_new_count'],0);self.assertEqual(source['last_updated_count'],1)
        self.scan([post()],{'111_222':[changed]});_,source=self.current()
        self.assertEqual(source['last_new_count'],0);self.assertEqual(source['last_updated_count'],0)

    def test_contact_redaction_remains_duplicate_safe(self):
        item = comment(message='TEST: Please contact me on 0123456789 or tenant@example.test about the broken washer.')
        self.scan([post()], {'111_222':[item]})
        self.scan([post()], {'111_222':[item]})
        cases, source = self.current()
        self.assertEqual(len(cases), 1)
        self.assertNotIn('0123456789', cases[0]['description'])
        self.assertNotIn('tenant@example.test', cases[0]['description'])
        self.assertIn('[email removed]', cases[0]['description'])
        self.assertIn('[number removed]', cases[0]['description'])
        self.assertEqual(source['last_new_count'], 0)

    def test_new_comments_behind_seen_comments_are_not_starved_by_the_import_cap(self):
        seen = [comment(str(1000+i)) for i in range(25)]
        self.scan([post()], {'111_222':seen})
        posts = [post(), post('111_333')]
        result, _ = self.scan(posts, {'111_222':seen, '111_333':[comment('2000')]})
        cases, source = self.current()
        self.assertEqual(len(result), 1)
        self.assertEqual(len(cases), 26)
        self.assertEqual(source['last_new_count'], 1)

    def test_import_cap_defers_unseen_comments_to_later_scans(self):
        posts = [post(),post('111_333')]
        comments = {'111_222':[comment(str(1000+i)) for i in range(25)],
                    '111_333':[comment(str(2000+i)) for i in range(5)]}
        first, _ = self.scan(posts, comments)
        self.assertEqual(len(first), 25)
        cases, source = self.current()
        self.assertEqual(len(cases), 25)
        self.assertEqual(source['last_seen_count'], 30)
        self.assertEqual(source['last_deferred_count'], 5)
        self.assertEqual(source['last_new_count'], 25)
        second, _ = self.scan(posts, comments)
        cases, source = self.current()
        self.assertEqual(len(second), 5)
        self.assertEqual(len(cases), 30)
        self.assertEqual(source['last_deferred_count'], 0)

    def test_exact_comment_permalink_and_parent_metadata_are_preserved(self):
        url = 'https://www.facebook.com/111/posts/222?comment_id=777&reply_comment_id=778'
        item = comment(permalink_url=url)
        self.scan([post()], {'111_222':[item]})
        cases, _ = self.current()
        case = cases[0]
        self.assertEqual(case['source_id'], '777')
        self.assertEqual(case['public_url'], url)
        self.assertEqual(case['parent_source_id'], '111_222')
        self.assertEqual(case['parent_public_url'], 'https://www.facebook.com/111/posts/222')
        self.assertEqual(case['source_created_at'], item['created_time'])
        self.assertEqual(case['public_source_kind'], 'FACEBOOK_COMMENT')

    def test_missing_or_unsafe_comment_permalink_is_not_guessed(self):
        for url in ('', 'http://www.facebook.com/111/posts/222?comment_id=777',
                    'https://facebook.com.evil.example/111/posts/222?comment_id=777',
                    'https://user:password@www.facebook.com/111/posts/222?comment_id=777',
                    'javascript:alert(1)'):
            with self.subTest(url=url), self.settings(), self.patched([post()], {'111_222':[comment(permalink_url=url)]}):
                rows = connectors.read_source(self.source)
                self.assertEqual(len(rows), 1)
                self.assertFalse(rows[0].get('public_url'))
                self.assertEqual(rows[0]['parent_public_url'], 'https://www.facebook.com/111/posts/222')

    def test_permalink_keeps_comment_target_but_removes_tracking_and_credentials(self):
        url = ('https://www.facebook.com/permalink.php?story_fbid=222&id=111&comment_id=777'
               '&reply_comment_id=778&fbclid=fixture-tracking&access_token=fixture-secret#tracking')
        with self.settings(), self.patched([post()], {'111_222':[comment(permalink_url=url)]}):
            rows = connectors.read_source(self.source)
        parsed = urlsplit(rows[0]['public_url'])
        self.assertEqual(parsed.path, '/permalink.php')
        self.assertEqual(parse_qs(parsed.query), {
            'story_fbid':['222'],'id':['111'],'comment_id':['777'],'reply_comment_id':['778'],
        })
        self.assertEqual(parsed.fragment, '')
        self.assertNotIn('fixture-secret', rows[0]['public_url'])

    def test_legacy_page_post_case_is_not_relabelled_or_replaced_by_comment_collection(self):
        legacy = self.service.command('intake', {
            'platform':'FACEBOOK','source_id':'111_222','title':'Legacy fixture company post',
            'description':'TEST: A previously imported fictional company announcement.',
        }, 'fixture-legacy-post')
        legacy.update(public_source_kind='FACEBOOK_PAGE_POST', public_url='https://www.facebook.com/111/posts/222',
                      analysis={'summary':'Earlier saved assessment.'}, draft='Earlier saved staff draft.')
        with self.service.store.connect() as db:
            self.service.store.put(db,'case',legacy)
        original = copy.deepcopy(legacy)
        self.scan([post()], {'111_222':[comment()]})
        cases, _ = self.current()
        self.assertEqual(len(cases), 2)
        self.assertEqual(next(case for case in cases if case['id']==legacy['id']), original)
        self.assertEqual(next(case for case in cases if case['source_id']=='777')['public_source_kind'], 'FACEBOOK_COMMENT')

    def test_missing_metadata_is_enriched_without_changing_case_or_ai_results(self):
        self.scan([post()], {'111_222':[comment(permalink_url='')]})
        cases, _ = self.current()
        case = cases[0]
        case.update(status='HUMAN_REVIEW', owner='Fixture operator', draft='Reviewed fixture draft.',
                    analysis={'report_type':'COMPLAINT','summary':'Saved fixture AI assessment.'},
                    public_reply_preview={'text':'Saved public preview.'},
                    public_reply={'status':'POSTED','receipt_id':'111_999','text':'Previously approved wording.'})
        with self.service.store.connect() as db:
            self.service.store.put(db, 'case', case)
            versions_before = [tuple(row) for row in db.execute('SELECT * FROM sources')]
        before = copy.deepcopy(case)
        self.scan([post()], {'111_222':[comment()]})
        cases, source = self.current()
        self.assertEqual(len(cases), 1)
        after = cases[0]
        self.assertEqual(after['public_url'], comment()['permalink_url'])
        for key in ('id','source_id','description','source_versions','status','owner','draft','analysis',
                    'public_reply','public_reply_preview'):
            self.assertEqual(after[key], before[key], key)
        with self.service.store.connect() as db:
            self.assertEqual([tuple(row) for row in db.execute('SELECT * FROM sources')], versions_before)
        self.assertEqual(source['last_new_count'], 0)
        self.ai.analyse.assert_not_called()

    def test_selected_single_post_comments_still_work(self):
        self.source = self.service.command('source', {
            'platform':'FACEBOOK','resource':'111_222/comments','authorised':True,
        }, 'fixture-facebook-post')
        self.scan([], {'111_222':[comment(),comment('778','111')]}, parent=post())
        cases, _ = self.current()
        self.assertEqual([case['source_id'] for case in cases], ['777'])
        self.assertEqual(cases[0]['parent_source_id'], '111_222')
        self.assertEqual(cases[0]['public_source_kind'], 'FACEBOOK_COMMENT')

    def test_explicit_selected_old_post_is_not_hidden_by_page_discovery_lookback(self):
        self.source = self.service.command('source', {
            'platform':'FACEBOOK','resource':'111_222/comments','authorised':True,'lookback_days':1,
        }, 'fixture-explicit-old-post')
        old = (datetime.now(timezone.utc)-timedelta(days=400)).isoformat()
        self.scan([], {'111_222':[comment()]}, parent=post(created_time=old))
        cases, source = self.current()
        self.assertEqual([case['source_id'] for case in cases], ['777'])
        self.assertEqual(source['status'], 'COMPLETED')

    def test_page_and_comment_pages_are_bounded_without_following_next_links(self):
        posts = [post('111_' + str(100+i)) for i in range(26)]
        comments = {item['id']:[comment(str(10000+i*100+j)) for j in range(26)]
                    for i,item in enumerate(posts)}
        with self.settings(), self.patched(posts, comments) as read:
            rows = connectors.read_source(self.source)
        self.assertEqual(read.call_count, 26)
        self.assertEqual(len(rows), 625)

    def test_partial_comment_read_failure_does_not_claim_success(self):
        result, _ = self.scan([post(),post('111_333')], {
            '111_222':[comment()], '111_333':RuntimeError('Fixture platform read failed'),
        })
        cases, source = self.current()
        self.assertEqual(result, [])
        self.assertEqual(cases, [])
        self.assertEqual(source['status'], 'FAILED')
        self.assertEqual(source['error'], 'CONNECTOR_READ_FAILED')


    def edit_case(self, **changes):
        self.scan([post()],{'111_222':[comment()]})
        cases,_=self.current();case=cases[0]
        case.update(category='MAINTENANCE',severity='MEDIUM',status='IN_PROGRESS',owner='Existing fixture staff',handoff=True,
            analysis={'report_type':'COMPLAINT','relevance':'SUPPORT','severity':'MEDIUM','uncertainty':False,'summary':'Earlier assessment'},
            public_reply_preview={'text':'Earlier unsent draft','source_version':case['source_versions'][-1],'format_version':4})
        case.update(changes)
        with self.service.store.connect()as db:self.service.store.put(db,'case',case)
        return case

    def test_verified_edit_keeps_case_owner_scope_and_queues_fresh_assessment(self):
        before=self.edit_case(title='[TEST] Existing source',sample_data=True)
        changed=comment(message='The shared washing machine is still broken after seven days.')
        ids,_=self.scan([post()],{'111_222':[changed]});cases,source=self.current();after=cases[0]
        self.assertEqual(ids,[before['id']]);self.assertEqual(len(cases),1)
        self.assertEqual(after['owner'],before['owner']);self.assertTrue(after['handoff']);self.assertTrue(after['sample_data'])
        self.assertIsNone(after['analysis']);self.assertTrue(after['ai_assistance_pending'])
        self.assertNotEqual(after['public_reply_preview']['source_version'],after['source_versions'][-1])
        from server import Tasks
        tasks=Tasks(self.service)
        with patch.object(tasks,'start',return_value=True)as start:
            self.assertTrue(tasks.analyse(after));self.assertEqual(start.call_args.args[0],'ai-'+before['id'])
        self.assertEqual(source['last_new_count'],0)

    def test_edit_reopens_closed_source_and_revokes_earlier_reusable_feedback(self):
        before=self.edit_case(status='CLOSED',closure_reason='STAFF_VERIFIED',verification='Checked fictional outcome',automation_paused=True)
        with self.service.store.connect()as db:
            self.service.store.put(db,'feedback',{'id':'OLD-LESSON','case_id':before['id'],'verdict':'CORRECTED',
                'public_question':'How should a broken washer be reported?','text':'Record the displayed code and previous checks.'})
        self.scan([post()],{'111_222':[comment(message='The washer is still broken and needs another staff review.')]})
        cases,_=self.current();after=cases[0]
        self.assertEqual(after['id'],before['id']);self.assertEqual(after['status'],'HUMAN_REVIEW')
        self.assertEqual(after['verification'],'');self.assertNotIn('closure_reason',after)
        self.assertTrue(after['automation_paused']);self.assertFalse(after['ai_assistance_pending'])
        with self.service.store.connect()as db:self.assertEqual(self.service.store.all(db,'feedback')[0]['verdict'],'REJECTED')

    def test_new_danger_and_prior_high_priority_bypass_routine_edit_reassessment(self):
        self.edit_case(severity='HIGH')
        self.scan([post()],{'111_222':[comment(message='The shared washer remains broken after the earlier report.')]})
        cases,_=self.current();self.assertEqual(cases[0]['severity'],'HIGH');self.assertFalse(cases[0]['ai_assistance_pending'])
        self.scan([post()],{'111_222':[comment(message='Smoke is coming from the electrical socket beside the shared washer right now.')]})
        cases,_=self.current();self.assertEqual(len(cases),1);self.assertEqual(cases[0]['severity'],'CRITICAL')
        self.assertTrue(cases[0]['handoff']);self.assertFalse(cases[0]['ai_assistance_pending'])
        with self.service.store.connect()as db:
            self.assertTrue(self.service.store.all(db,'outbox'));self.assertEqual(self.service.store.all(db,'public_reply_attempt'),[])

    def test_unverified_author_change_is_conflict_without_new_case_or_evidence(self):
        before=self.edit_case()
        self.scan([post()],{'111_222':[comment(author='998',message='A changed author must not take over this complaint history.')]})
        cases,source=self.current();self.assertEqual(len(cases),1);self.assertEqual(cases[0],before)
        self.assertEqual(source['status'],'PARTIAL');self.assertEqual(source['error'],'PUBLIC_SOURCE_EDIT_REVIEW_REQUIRED')
        with self.service.store.connect()as db:self.assertEqual(len(self.service.store.all(db,'public_source_conflict')),1)

    def test_historical_duplicate_id_is_not_merged_and_conflict_is_deduplicated(self):
        before=self.edit_case()
        self.service.command('intake',{'platform':'FACEBOOK','source_id':'777','title':'Historical duplicate',
            'description':'Historical second capture with a different source body.'},'historical-duplicate')
        changed=comment(message='A third changed source body must not create a third customer case.')
        for _ in range(2):self.scan([post()],{'111_222':[changed]})
        cases,source=self.current();self.assertEqual(len(cases),2);self.assertEqual(source['last_new_count'],0)
        with self.service.store.connect()as db:
            self.assertEqual(len(self.service.store.all(db,'public_source_conflict')),1)
            self.assertEqual(sum(e['action']=='PUBLIC_SOURCE_EDIT_CONFLICT'for e in self.service.store.audit(db)),2)
            self.assertEqual(db.execute("SELECT COUNT(*)FROM sources WHERE platform='FACEBOOK'AND source_id='777'").fetchone()[0],2)

    def test_edit_reuses_prior_capture_when_text_reverts_without_adding_duplicate_snapshot(self):
        original=comment();self.scan([post()],{'111_222':[original]});before,_=self.current()
        self.scan([post()],{'111_222':[comment(message='A different temporary source version for the same washer complaint.')]})
        self.scan([post()],{'111_222':[original]});cases,_=self.current()
        self.assertEqual(len(cases),1);self.assertEqual(cases[0]['id'],before[0]['id'])
        self.assertEqual(cases[0]['source_versions'][0],cases[0]['source_versions'][-1])
        with self.service.store.connect()as db:
            self.assertEqual(db.execute("SELECT COUNT(*)FROM sources WHERE platform='FACEBOOK'AND source_id='777'").fetchone()[0],2)

    def registration(self, **changes):
        from belive.store import digest,redact
        text='BELIVE TEST — Fictional demo: repeated late-night corridor noise needs documentation.'
        value={'comment_id':'777','parent_id':'111_222','author_key':'FACEBOOK:999',
               'text_sha256':digest(redact(text)),
               'expires_at':(datetime.now(timezone.utc)+timedelta(minutes=30)).isoformat()}
        value.update(changes)
        return text,value

    def register(self, **changes):
        text,value=self.registration(**changes)
        self.source=self.service.command('source',{'id':self.source['id'],'platform':'FACEBOOK',
            'resource':'111/feed','authorised':True,'public_test':value},'register-'+value['expires_at']+str(changes))
        return text

    def test_public_test_registration_is_exact_facebook_only_and_validated(self):
        _,value=self.registration()
        payload={'platform':'FACEBOOK','resource':'111/feed','authorised':True,'public_test':value}
        self.assertEqual(connectors.validate_source(payload)['public_test'],value)
        for changes in ({'comment_id':'bad'}, {'parent_id':'999_222'}, {'author_key':'FACEBOOK:111'},
                        {'text_sha256':'bad'}, {'expires_at':now()}, {'extra':'untrusted'}):
            with self.subTest(changes=changes),self.assertRaises(ValueError):
                connectors.validate_source({**payload,'public_test':{**value,**changes}})
        with self.assertRaises(ValueError):
            connectors.validate_source({**payload,'platform':'THREADS','resource':'111/replies'})
        self.assertIsNone(connectors.validate_source({**payload,'public_test':None})['public_test'])

    def test_exact_registered_comment_is_sample_before_first_intake_and_reuses_case(self):
        text=self.register();seen=[];original=self.service.store.put
        def capture(db,kind,value):
            if kind=='case':seen.append(copy.deepcopy(value))
            return original(db,kind,value)
        with patch.object(self.service.store,'put',side_effect=capture):
            first,_=self.scan([post()],{'111_222':[comment(message=text)]})
        second,_=self.scan([post()],{'111_222':[comment(message=text)]})
        cases,source=self.current()
        self.assertEqual(len(cases),1);self.assertEqual(first,[cases[0]['id']]);self.assertEqual(second,[])
        self.assertTrue(seen);self.assertTrue(all(c.get('sample_data')and c.get('test_only')and c.get('public_test_fixture')for c in seen))
        self.assertTrue(cases[0]['title'].startswith('[TEST]'));self.assertEqual(cases[0]['public_source_kind'],'FACEBOOK_COMMENT')
        self.assertEqual(cases[0]['description'],text);self.assertTrue(source['public_test_used_at'])
        self.assertEqual(len(cases[0]['source_versions']),1)
        with self.service.store.connect()as db:
            self.assertEqual(self.service.store.all(db,'public_reply_attempt'),[])
            self.assertEqual(sum(e['action']=='PUBLIC_TEST_RESERVED'for e in self.service.store.audit(db)),1)

    def test_public_test_keywords_and_provider_payload_cannot_activate_sample_scope(self):
        text,_=self.registration()
        self.scan([post()],{'111_222':[comment(message='[TEST] '+text,sample_data=True,public_test_fixture=True)]})
        cases,_=self.current();self.assertEqual(len(cases),1)
        self.assertEqual(cases[0]['title'],'Public tenant feedback')
        self.assertFalse(cases[0].get('sample_data'));self.assertFalse(cases[0].get('test_only'))

    def test_natural_wording_with_exact_operator_registration_is_still_internal_sample(self):
        from belive.store import digest
        text='Loud noise keeps coming from the shared corridor late at night. What should I record for staff?'
        self.register(text_sha256=digest(text))
        self.scan([post()],{'111_222':[comment(message=text)]})
        cases,_=self.current();self.assertEqual(len(cases),1)
        self.assertEqual(cases[0]['description'],text)
        self.assertTrue(cases[0]['sample_data']);self.assertTrue(cases[0]['public_test_fixture'])
        self.assertTrue(cases[0]['title'].startswith('[TEST]'))

    def test_registered_test_does_not_disable_page_own_comment_exclusion(self):
        text=self.register()
        self.scan([post()],{'111_222':[comment(author='111',message=text)]})
        cases,source=self.current();self.assertEqual(cases,[]);self.assertFalse(source.get('public_test_used_at'))

    def test_registered_item_wrong_author_or_text_is_not_promoted(self):
        for mode in ('author','text'):
            with self.subTest(mode=mode):
                text=self.register()
                item=comment(message=text)
                if mode=='author':item['from']={'id':'998'}
                else:item['message']=text+' changed'
                self.scan([post()],{'111_222':[item]})
                cases,source=self.current();self.assertEqual(cases,[]);self.assertFalse(source.get('public_test_used_at'))

    def test_registration_does_not_reclassify_an_already_collected_customer_case(self):
        text,_=self.registration()
        self.scan([post()],{'111_222':[comment(message=text)]})
        before,_=self.current();self.register()
        self.scan([post()],{'111_222':[comment(message=text)]})
        after,source=self.current();self.assertEqual(after[0]['id'],before[0]['id'])
        self.assertFalse(after[0].get('sample_data'));self.assertFalse(source.get('public_test_used_at'))

    def test_same_registration_resave_keeps_consumption_and_clear_resets_only_registration(self):
        text=self.register();self.scan([post()],{'111_222':[comment(message=text)]})
        _,before=self.current()
        saved=self.service.command('source',{'id':self.source['id'],'platform':'FACEBOOK','resource':'111/feed',
            'authorised':True,'public_test':before['public_test']},'same-registration-resave')
        self.assertEqual(saved['public_test_used_at'],before['public_test_used_at'])
        saved=self.service.command('source',{'id':self.source['id'],'platform':'FACEBOOK','resource':'111/feed',
            'authorised':True,'public_test':None},'clear-registration')
        self.assertIsNone(saved['public_test']);self.assertNotIn('public_test_used_at',saved)
        cases,_=self.current();self.assertTrue(cases[0]['sample_data'])
        self.assertEqual(cases[0]['public_test_registration'],before['public_test'])
        self.assertEqual(cases[0]['public_test_source_id'],self.source['id'])
        self.assertEqual(cases[0]['public_test_reserved_at'],before['public_test_used_at'])

    def test_public_test_claim_rechecks_current_registration_and_parent(self):
        text=self.register()
        item={'id':'777','text':text,'source_created_at':now(),'provider_verified':True,
              'source_author_key':'FACEBOOK:999','parent_source_id':'111_222','platform_root_id':'111_222'}
        for changes in ({'provider_verified':False},{'parent_source_id':'111_333'},
                        {'platform_root_id':'111_333'},{'source_created_at':'invalid'}):
            with self.subTest(changes=changes),self.service.lock:
                self.assertFalse(connectors._claim_public_test(self.service,self.source,{**item,**changes}))
        self.service.command('source',{'id':self.source['id'],'platform':'FACEBOOK','resource':'111/feed',
            'authorised':True,'public_test':None},'clear-before-claim')
        with self.service.lock:self.assertFalse(connectors._claim_public_test(self.service,self.source,item))

    def test_unreserved_public_test_marker_cannot_forge_intake_flags(self):
        text=self.register()
        with self.assertRaisesRegex(ValueError,'reserved Facebook'):
            self.service.command('intake',{'title':'[TEST] Public tenant feedback','description':text,
                'platform':'FACEBOOK','source_id':'777','_public_test_source':self.source['id']},'forged-reservation')


if __name__ == '__main__':
    unittest.main()
