"""Older issue evidence is scoped, and learning reuse is not inferred from retrieval."""
import unittest
from unittest.mock import patch
from belive import whatsapp_progress as progress,whatsapp as wa
from test_whatsapp_learning_revalidation import WhatsAppLearningRevalidationTests
from test_whatsapp import plan,fixture_assessment


class ProgressEvidenceTests(unittest.TestCase):
    def test_model_cannot_claim_an_unapproved_writing_tip(self):
        from belive.whatsapp_ai import reply
        draft={**plan(), 'handling':'ANSWER','decision_reason':'Safe phone check.',
               'writing_tip_ids_used':['unapproved-tip']}
        with patch('belive.whatsapp_ai.ask',return_value=draft):
            with self.assertRaisesRegex(ValueError,'Unknown reviewed writing tip'):
                reply(object(),{'reviewed_writing_tips':[{'id':'approved-tip','tip':'Avoid repeating tried checks.'}]})

    def test_empty_history_selector_is_not_a_support_failure(self):
        context={'earlier_turns':[]}
        self.assertEqual(progress.properties(context)['support_context_message_ids']['maxItems'],0)
        progress.apply(context,{'support_context_message_ids':['']})
        self.assertEqual(context['support_progress'],[])

    def test_archive_excludes_recent_and_internal_notes(self):
        old={'id':'old','direction':'CUSTOMER','text':'Test house QA, phone only; I tried reconnecting.'}
        new={'id':'new','direction':'CUSTOMER','text':'Still failing.'}
        private={'id':'private','direction':'STAFF_INTERNAL','text':'private note'}
        self.assertEqual([m['message_id'] for m in progress.archive([old,private,new],[new])],['old'])

    def test_selection_cannot_import_another_customer_or_fabricate_a_fact(self):
        context={'earlier_turns':[{'message_id':'ours','role':'CUSTOMER','text':'No model label available.'}]}
        with self.assertRaises(ValueError):progress.apply(context,{'support_context_message_ids':['other-customer']})

    def test_new_issue_drops_old_context_and_ai_suggestions_are_not_customer_facts(self):
        context={'earlier_turns':[{'message_id':'old','role':'AI','text':'Try reconnecting Wi-Fi.'}]}
        progress.apply(context,{'support_context_message_ids':[]})
        self.assertEqual(progress.learning_question('Can I pay rent online?',context),'Can I pay rent online?')
        self.assertNotIn('earlier_turns',context)


class ReuseEvidenceTests(unittest.TestCase):
    # Reuse an isolated fixture, never the production database or actual WhatsApp.
    setUp=WhatsAppLearningRevalidationTests.setUp
    tearDown=WhatsAppLearningRevalidationTests.tearDown
    command=WhatsAppLearningRevalidationTests.command
    rows=WhatsAppLearningRevalidationTests.rows
    tip=WhatsAppLearningRevalidationTests.tip
    experience=WhatsAppLearningRevalidationTests.experience
    correct=WhatsAppLearningRevalidationTests.correct
    queue=WhatsAppLearningRevalidationTests.queue
    question=WhatsAppLearningRevalidationTests.question

    def test_provided_is_not_counted_as_used(self):
        tip=self.tip();lesson=self.experience();_,out=self.queue()
        self.assertEqual(out['learning_provided']['experience_ids'],[lesson['id']])
        self.assertEqual(out['experience_ids'],[]);self.assertEqual(out['tip_ids'],[])
        wa.deliver(self.s,out['id'])
        self.assertEqual(self.rows('wa_learning_usage'),[])

    def test_private_assistance_is_not_claimed_as_customer_lesson_reuse(self):
        lesson=self.experience()
        self.assessor.side_effect=lambda s,c:{**fixture_assessment(s,c),'severity':'HIGH','requires_human':True,'complaint_level':'HIGH'}
        self.reply.return_value={**plan(),'sources_used':[lesson['id']]}
        _,out=self.queue()
        self.assertIsNotNone(out['staff_draft'])
        self.assertEqual(out['experience_ids'],[])
        self.assertEqual(out['draft_experience_ids'],[lesson['id']])

    def test_cited_approved_experience_and_tip_have_linked_simulated_receipt(self):
        tip=self.tip();lesson=self.experience()
        self.reply.return_value={**plan(),'sources_used':[lesson['id']],'writing_tip_ids_used':[tip['id']]}
        _,out=self.queue();wa.deliver(self.s,out['id'])
        usage=self.rows('wa_learning_usage')[0]
        self.assertEqual(usage['experience_ids'],[lesson['id']]);self.assertEqual(usage['tip_ids'],[tip['id']])
        self.assertEqual(usage['transport'],'SIMULATED');self.assertEqual(usage['outgoing_id'],out['id'])
        wa.deliver(self.s,out['id']);self.assertEqual(len(self.rows('wa_learning_usage')),1)
        from belive.store import now
        with self.s.store.connect() as db:
            complete_tip=self.s.store.get(db,'reply_learning',tip['id'])
            complete_tip['at']=now();self.s.store.put(db,'reply_learning',complete_tip)
        example=next(x for x in self.s.snapshot()['learning_experiences'] if x['id']==lesson['id'])
        self.assertEqual(example['whatsapp_simulated_count'],1)
        self.assertEqual(example['whatsapp_cited_count'],0)
        self.assertEqual(example['whatsapp_delivered_count'],0)

    def test_short_followup_can_retrieve_approved_experience_from_selected_old_customer_turn(self):
        lesson=self.experience()
        intake=self.command('wa_simulate',customer='history-qa',text=self.question)
        with self.s.store.connect() as db:
            original=self.s.store.all(db,'wa_message')[0]
            for turn in self.s.store.all(db,'wa_turn'):
                turn['status']='COMPLETE';self.s.store.put(db,'wa_turn',turn)
            for i in range(24):
                self.s.store.put(db,'wa_message',dict(id='older-chat-'+str(i),thread_id=intake['thread_id'],case_id=intake['case_id'],direction='AI',text='Unrelated intervening message.',kind='text',at='2030-01-01T00:00:'+str(i).zfill(2)+'+00:00'))
        def select(service,context):
            return {**fixture_assessment(service,context),'support_context_message_ids':[original['id']]}
        self.assessor.side_effect=select
        new=self.command('wa_simulate',customer='history-qa',text='What else should I include?')
        with patch('belive.whatsapp.deliver'):wa.process_thread(self.s,new['thread_id'])
        context=self.reply.call_args.args[1]
        self.assertEqual(context['support_progress'][0]['message_id'],original['id'])
        self.assertEqual(context['approved_experiences'][0]['id'],lesson['id'])


if __name__=='__main__':unittest.main()
