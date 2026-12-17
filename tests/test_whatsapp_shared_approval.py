"""WhatsApp honours local approval changes before shared memory catches up."""
import unittest
from unittest.mock import patch
import test_whatsapp_learning_revalidation as fixtures
from belive import whatsapp as wa,repository_memory as memory,shared_memory


class SharedApprovalTests(unittest.TestCase):
    setUp=fixtures.WhatsAppLearningRevalidationTests.setUp
    tearDown=fixtures.WhatsAppLearningRevalidationTests.tearDown
    command=fixtures.WhatsAppLearningRevalidationTests.command
    rows=fixtures.WhatsAppLearningRevalidationTests.rows
    tip=fixtures.WhatsAppLearningRevalidationTests.tip
    experience=fixtures.WhatsAppLearningRevalidationTests.experience
    correct=fixtures.WhatsAppLearningRevalidationTests.correct
    queue=fixtures.WhatsAppLearningRevalidationTests.queue
    assert_stale=fixtures.WhatsAppLearningRevalidationTests.assert_stale
    question=fixtures.WhatsAppLearningRevalidationTests.question

    def share(self):
        memory.configure(self.s)
        self.paused=patch('belive.shared_memory.sync',return_value={'status':'ONLINE'})
        self.paused.start();self.addCleanup(self.paused.stop)

    def test_local_tip_revocation_excluded_before_memory_sync(self):
        tip=self.tip();self.share()
        self.command('reply_learning_action',id=tip['id'],revision=tip['revision'],action='revoke')
        with self.s.store.connect() as db:
            cached=shared_memory.records(self.s,db,'tip')[0]
            self.assertTrue(cached['enabled'])
        _,out=self.queue()
        self.assertEqual(self.reply.call_args.args[1]['reviewed_writing_tips'],[])
        self.assertEqual(out['learning_provided']['tip_ids'],[])

    def test_queued_shared_experience_cannot_send_after_local_rejection(self):
        lesson=self.experience();self.share();_,out=self.queue()
        self.assertIn('experience:SHARED-'+lesson['id'],out['local_learning_versions'])
        self.command('feedback',id=lesson['case_id'],verdict='REJECTED')
        self.assert_stale(out)

    def test_queued_shared_tip_cannot_send_after_local_revocation(self):
        tip=self.tip();self.share();_,out=self.queue()
        self.command('reply_learning_action',id=tip['id'],revision=tip['revision'],action='revoke')
        self.assert_stale(out)

    def test_old_shared_experience_is_not_supplied_after_local_correction(self):
        lesson=self.experience();self.share()
        self.correct(lesson['case_id'],'Describe the visible display; do not open the washer.')
        _,out=self.queue()
        self.assertEqual(out['learning_provided']['experience_ids'],[])

    def test_unchanged_shared_learning_can_be_delivered_without_looping(self):
        tip=self.tip();lesson=self.experience();self.share();_,out=self.queue()
        self.assertEqual(set(out['local_learning_versions']),{'tip:SHARED-'+tip['id'],'experience:SHARED-'+lesson['id']})
        self.assertEqual(wa.deliver(self.s,out['id'])['status'],'SIMULATED')
        self.net.assert_not_called()

    def test_restored_experience_uses_new_approval_and_keeps_old_id_revoked(self):
        lesson=self.experience();self.share()
        self.command('feedback',id=lesson['case_id'],verdict='REJECTED')
        shared_memory.sync(self.s)  # paused: also exercise the local guard before sync
        _,withdrawn=self.queue()
        self.assertEqual(withdrawn['learning_provided']['experience_ids'],[])
        restored=self.correct(lesson['case_id'],lesson['text'])
        self.paused.stop()
        shared_memory.sync(self.s)
        _,out=self.queue()
        supplied=self.reply.call_args.args[1]['approved_experiences']
        self.assertEqual([x['id'] for x in supplied],['SHARED-'+restored['id']])
        self.assertEqual(supplied[0]['answer'],lesson['text'])
        self.assertEqual(out['learning_provided']['experience_ids'],['SHARED-'+restored['id']])
        self.assertNotIn('experience:SHARED-'+lesson['id'],out['local_learning_versions'])
        # Merely supplying a lesson must never manufacture a usage citation.
        self.assertEqual(out['experience_ids'],[])


if __name__=='__main__':unittest.main()
