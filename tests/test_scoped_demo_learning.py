"""Real chats require operator enrolment as well as the exact fictional scope."""
import unittest
import test_whatsapp_learning_revalidation as fixtures
from belive import whatsapp

class ScopedDemoLearningTests(unittest.TestCase):
    setUp=fixtures.WhatsAppLearningRevalidationTests.setUp
    tearDown=fixtures.WhatsAppLearningRevalidationTests.tearDown
    command=fixtures.WhatsAppLearningRevalidationTests.command
    experience=fixtures.WhatsAppLearningRevalidationTests.experience
    correct=fixtures.WhatsAppLearningRevalidationTests.correct
    question='What details should I report about the washer at DEMO-LEARN-01?'

    def test_customer_marker_alone_never_grants_sample_access(self):
        self.experience()
        with self.s.store.connect() as db:
            self.assertEqual(whatsapp._approved_learning(self.s,db,self.question,simulated=False),( [], []))

    def test_operator_enrolment_only_unlocks_matching_scope_and_is_revalidated(self):
        lesson=self.experience()
        with self.s.store.connect() as db:
            tips,items=whatsapp._approved_learning(self.s,db,self.question,simulated=False,approved_demo_scopes=['DEMO-LEARN-01'])
            self.assertEqual([x['id'] for x in items],[lesson['id']])
            versions=whatsapp._local_learning_versions(tips,items)
            self.assertFalse(whatsapp._local_learning_stale(self.s,db,versions,simulated=False,approved_demo_scopes=['DEMO-LEARN-01']))
            self.assertTrue(whatsapp._local_learning_stale(self.s,db,versions,simulated=False))
            self.assertEqual(whatsapp._approved_learning(self.s,db,'What details should I report about the washer?',simulated=False,approved_demo_scopes=['DEMO-LEARN-01']),( [], []))
            self.assertEqual(whatsapp._approved_learning(self.s,db,self.question.replace('DEMO-LEARN-01','DEMO-OTHER-02'),simulated=False,approved_demo_scopes=['DEMO-LEARN-01']),( [], []))
