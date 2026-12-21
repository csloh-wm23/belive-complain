"""Same-source multilingual learning, future approval jobs and revocation boundaries."""
import unittest
from unittest.mock import patch
import test_whatsapp_learning_revalidation as fixtures
from belive import learning_languages as ll,shared_memory,repository_memory,whatsapp


class LearningLanguagesTests(unittest.TestCase):
    setUp=fixtures.WhatsAppLearningRevalidationTests.setUp
    tearDown=fixtures.WhatsAppLearningRevalidationTests.tearDown
    command=fixtures.WhatsAppLearningRevalidationTests.command
    rows=fixtures.WhatsAppLearningRevalidationTests.rows
    experience=fixtures.WhatsAppLearningRevalidationTests.experience
    correct=fixtures.WhatsAppLearningRevalidationTests.correct
    question=fixtures.WhatsAppLearningRevalidationTests.question

    def translations(self):
        return {'en':{'question':self.question,'answer':'Tell us which shared washer is affected and what its display shows.'},
                'ms':{'question':'Apakah maklumat yang perlu disertakan untuk melaporkan mesin basuh bersama?',
                      'answer':'Beritahu mesin basuh bersama yang terjejas dan paparan pada skrinnya.'},
                'zh':{'question':'报告公用洗衣机问题时需要提供什么资料？','answer':'请说明哪台公用洗衣机受到影响，以及屏幕显示的内容。'}}

    def translate(self,item,review=True):
        issues=[] if review else [{'language':'en','source_quote':'shared washer','translation_quote':'shared washer','explanation':'Fixture deliberately rejected for equivalence.'}]
        with patch('belive.whatsapp_ai.ask',side_effect=[self.translations(),{'issues':issues}]*2):
            return ll.execute(self.s,item['id'])

    def test_current_and_future_approvals_are_queued_once(self):
        old=self.experience();self.assertIn(old['id'],ll.pending(self.s))
        self.assertEqual(self.translate(old)['status'],'READY')
        self.assertNotIn(old['id'],ll.pending(self.s))
        newer=self.correct(old['case_id'],'Tell us which washer is affected and the exact display text.')
        self.assertIn(newer['id'],ll.pending(self.s))

    def test_all_languages_retrieve_one_approval_and_revocation_removes_them(self):
        item=self.experience();self.translate(item)
        with self.s.store.connect() as db:
            for variant in self.translations().values():
                _,lessons=whatsapp._approved_learning(self.s,db,variant['question'],simulated=True)
                self.assertEqual([x['id'] for x in lessons],[item['id']])
                self.assertEqual(set(lessons[0]['translations']),{'en','ms','zh'})
        self.command('feedback',id=item['case_id'],verdict='REJECTED')
        with self.s.store.connect() as db:
            for variant in self.translations().values():self.assertEqual(whatsapp._approved_learning(self.s,db,variant['question'],simulated=True)[1],[])

    def test_translation_rejection_retains_original_only(self):
        item=self.experience();self.assertEqual(self.translate(item,review=False)['status'],'NEEDS_REVIEW')
        with self.s.store.connect() as db:
            _,lessons=whatsapp._approved_learning(self.s,db,self.question,simulated=True)
            self.assertNotIn('translations',lessons[0])

    def test_revocation_during_review_cannot_publish_translation(self):
        item=self.experience()
        def ask(service,role,*args,**kwargs):
            if role.endswith('Review Agent'):
                self.command('feedback',id=item['case_id'],verdict='REJECTED')
                return {'issues':[]}
            return self.translations()
        with patch('belive.whatsapp_ai.ask',side_effect=ask):self.assertEqual(ll.execute(self.s,item['id'])['status'],'STALE')
        self.assertFalse(any(x['status']=='READY' for x in self.rows('learning_translation')))

    def test_shared_backup_contains_three_versions_without_source_case(self):
        item=self.experience();repository_memory.configure(self.s)
        self.assertEqual(self.translate(item)['status'],'READY')
        payload=repository_memory.payload(self.s)
        value=next(x['value'] for x in payload['records'] if x['key']=='experience:'+item['id'])
        self.assertTrue(ll.validate(value));self.assertNotIn('case_id',value)
        self.assertEqual(set(value['translations']),{'en','ms','zh'})
        self.command('feedback',id=item['case_id'],verdict='REJECTED');shared_memory.sync(self.s)
        with self.s.store.connect() as db:
            self.assertEqual(whatsapp._approved_learning(self.s,db,self.translations()['zh']['question'],simulated=True)[1],[])

    def test_source_change_rejects_old_translations(self):
        item={'question':self.question,'answer':'Tell us which shared washer is affected and what its display shows.','translations':self.translations()}
        item['translation_source_hash']=ll.source_hash(item);self.assertTrue(ll.validate(item))
        item['answer']='Different newly corrected guidance.'
        with self.assertRaises(ValueError):ll.validate(item)

    def test_unknown_topic_can_match_its_chinese_translation(self):
        from belive.relevance import match_score
        self.assertGreater(match_score('窗户铰链卡住了，怎样检查？','窗户铰链卡住了应该如何报修？'),0)
        self.assertEqual(match_score('灯泡坏了如何报修？','窗户铰链卡住了应该如何报修？'),0)

    def test_one_correction_is_reviewed_again_before_becoming_ready(self):
        item=self.experience()
        issue={'language':'en','source_quote':'shared washer','translation_quote':'shared washer','explanation':'Fixture correction required.'}
        with patch('belive.whatsapp_ai.ask',side_effect=[self.translations(),{'issues':[issue]},self.translations(),{'issues':[]}]) as ask:
            self.assertEqual(ll.execute(self.s,item['id'])['status'],'READY')
            self.assertIn('correction_feedback',ask.call_args_list[2].args[3])
        self.assertEqual(len(self.rows('learning_translation')[0]['review_history']),2)

    def test_unverifiable_review_never_approves_translations(self):
        item=self.experience()
        issue={'language':'en','source_quote':'invented source quotation','translation_quote':'shared washer','explanation':'Not grounded.'}
        with patch('belive.whatsapp_ai.ask',side_effect=[self.translations(),{'issues':[issue]}]):
            self.assertEqual(ll.execute(self.s,item['id'])['status'],'NEEDS_REVIEW')

    def test_background_scheduler_enriches_new_approvals(self):
        from dataclasses import replace
        from server import Tasks
        item=self.experience()
        self.s.settings=replace(self.s.settings,agent_engine='hermes',llm_api_key='fixture-only-not-a-real-key')
        self.s.ai.supports_experience_translations=True
        tasks=Tasks(self.s)
        with patch.object(tasks,'start',return_value=True) as start:
            self.assertTrue(tasks.pending_experience_translations())
            self.assertEqual(start.call_args.args[0],'experience-translations')
        self.assertIn(item['id'],ll.pending(self.s))

    def test_fictional_property_scope_cannot_match_real_or_other_demo_questions(self):
        from belive.relevance import match_score
        question='Where can I borrow a vacuum cleaner in DEMO-LEARN-01?'
        self.assertGreater(match_score('Where can I borrow a vacuum cleaner in DEMO-LEARN-01?',question),0)
        self.assertEqual(match_score('Where can I borrow a vacuum cleaner?',question),0)
        self.assertEqual(match_score('Where can I borrow a vacuum cleaner in DEMO-OTHER-02?',question),0)

    def test_translation_must_preserve_demo_scope(self):
        item={'question':'DEMO-LEARN-01 '+self.question,'answer':'Tell us which shared washer is affected and what its display shows.','translations':self.translations()}
        item['translation_source_hash']=ll.source_hash(item)
        with self.assertRaises(ValueError):ll.validate(item)


if __name__=='__main__':unittest.main()
