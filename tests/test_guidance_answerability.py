"""Full enquiry answerability is distinct from unrelated unknown future facts."""
import unittest
from belive.whatsapp_triage import apply_policy


class GuidanceAnswerabilityTests(unittest.TestCase):
    def test_assessor_reads_the_same_approved_experience_as_the_reply_agent(self):
        from unittest.mock import patch
        from belive.whatsapp_triage import assess
        context={'conversation':[{'role':'CUSTOMER','text':'Where do I register?'}],
                 'approved_experiences':[{'id':'LESSON-1','question':'Where do I register?','answer':'At the confirmed service desk.'}]}
        result={'report_type':'ENQUIRY','category':'OTHER','severity':'LOW','summary':'Borrowing process enquiry.',
                'level_reason':'Current guidance answers the full procedure question.','uncertainty':False,
                'answerable_from_guidance':True,'answer_evidence_ids':['LESSON-1'],'evidence_index':0,'research':'NONE','search_query':''}
        with patch('belive.whatsapp_ai.ask',return_value=result) as ask:
            assess(None,context)
            self.assertEqual(ask.call_args.args[3]['approved_experiences'],context['approved_experiences'])

    def check(self,**changes):
        a={'report_type':'ENQUIRY','severity':'LOW','uncertainty':True,'requires_human':True,
           'level_reason':'Availability is not known.','evidence':'Where do I register?',
           'answerable_from_guidance':True,'answer_evidence_ids':['LESSON-1']}
        a.update(changes)
        d={'reply':'Register at the confirmed desk; stock is not confirmed.','handling':'ANSWER','needs_staff':False,
           'needs_maintenance':False,'sources_used':['LESSON-1'],'staff_question':'','handover_reply':'Checking with staff.'}
        c={'approved_experiences':[{'id':'LESSON-1'}],'sop':[]}
        return a,d,c

    def test_known_enquiry_can_answer_without_pretending_stock_is_known(self):
        a,d,c=self.check();a,d,kind,private=apply_policy(a,d,c,False)
        self.assertEqual(kind,'REVIEWED_GUIDANCE');self.assertIsNone(private)
        self.assertFalse(d['needs_staff']);self.assertFalse(a['requires_human'])
        self.assertIn('stock is not confirmed',d['reply'])

    def test_related_lesson_does_not_prove_current_availability(self):
        a,d,c=self.check(answerable_from_guidance=False,answer_evidence_ids=[])
        self.assertEqual(apply_policy(a,d,c,False)[2],'ACKNOWLEDGEMENT')

    def test_uncertain_physical_fault_keeps_staff_boundary(self):
        a,d,c=self.check(report_type='COMPLAINT',severity='MEDIUM')
        self.assertEqual(apply_policy(a,d,c,False)[2],'ACKNOWLEDGEMENT')

    def test_claimed_answerability_without_cited_evidence_does_not_unlock_reply(self):
        a,d,c=self.check(answer_evidence_ids=['OTHER'])
        self.assertEqual(apply_policy(a,d,c,False)[2],'ACKNOWLEDGEMENT')

    def test_explicit_staff_request_and_policy_conflicts_still_need_staff(self):
        for extra in ({'explicit_staff_requested':True},{'sop_lookup_uncertain':True}):
            a,d,c=self.check();c.update(extra)
            self.assertEqual(apply_policy(a,d,c,False)[2],'ACKNOWLEDGEMENT')


if __name__=='__main__':unittest.main()
