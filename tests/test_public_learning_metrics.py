"""Snapshot counters distinguish supplied drafts, observed reuse and public outcomes."""
import unittest

import test_public_learning as fixtures


class PublicLearningMetricsTests(unittest.TestCase):
    setUp = fixtures.PublicLearningTests.setUp
    command = fixtures.PublicLearningTests.command
    make_case = fixtures.PublicLearningTests.make_case
    save = fixtures.PublicLearningTests.save
    saved = fixtures.PublicLearningTests.saved
    lesson = fixtures.PublicLearningTests.lesson
    tip = fixtures.PublicLearningTests.tip
    generate = fixtures.PublicLearningTests.generate
    prepare = fixtures.PublicLearningTests.prepare

    def approved_tip(self):
        return self.tip(reply_id='SOURCE-REPLY', feedback_id='SOURCE-FEEDBACK',
                        customer_feedback='A reviewed communication concern.', signal=False)

    def metrics(self, identifier):
        snapshot = self.service.snapshot()
        return next(item for item in snapshot['reply_learning'] if item['id'] == identifier)

    def post(self, identifier, platform, receipt, tip_id, status='POSTED', used=True):
        value = {'id': identifier, 'case_id': self.case['id'], 'result': {
            'status': status, 'platform': platform, 'receipt_id': receipt,
            'learning_provided': {'writing_tip_ids': [tip_id]},
            'learning_used': {'writing_tip_ids': [tip_id] if used else []}}}
        with self.service.store.connect() as db:
            self.service.store.put(db, 'public_reply_attempt', value)

    def test_provided_draft_without_observed_use_or_confirmed_send_is_not_counted_as_use(self):
        tip = self.approved_tip()
        self.review_uses = False
        self.prepare()
        for index, status in enumerate(('PENDING', 'SENDING', 'FAILED', 'UNKNOWN')):
            self.post('ATTEMPT-' + str(index), 'FACEBOOK', '80009', tip['id'], status)
        self.post('POSTED-NO-USE', 'FACEBOOK', '80010', tip['id'], used=False)
        item = self.metrics(tip['id'])
        self.assertEqual(item['public_draft_provided_count'], 1)
        self.assertEqual(item['public_draft_used_count'], 0)
        self.assertEqual(item['public_posted_used_count'], 0)
        self.assertEqual(item['provided_count'], 0)

    def test_reviewed_draft_use_does_not_claim_it_was_posted(self):
        tip = self.approved_tip()
        self.prepare()
        item = self.metrics(tip['id'])
        self.assertEqual(item['public_draft_provided_count'], 1)
        self.assertEqual(item['public_draft_used_count'], 1)
        self.assertEqual(item['public_posted_used_count'], 0)
        self.assertEqual(item['negative_after_use'], 0)

    def test_public_receipts_are_deduplicated_within_platform_not_across_platforms(self):
        tip = self.approved_tip()
        self.post('FACEBOOK-FIRST', 'FACEBOOK', '80009', tip['id'])
        self.post('FACEBOOK-DUPLICATE', 'FACEBOOK', '80009', 'SHARED-' + tip['id'])
        self.post('THREADS-SAME-NUMBER', 'THREADS', '80009', tip['id'])
        self.assertEqual(self.metrics(tip['id'])['public_posted_used_count'], 2)

    def test_shared_and_local_tip_ids_join_the_exact_later_reply_reactions(self):
        tip = self.approved_tip()
        with self.service.store.connect() as db:
            for index, identifier in enumerate((tip['id'], 'SHARED-' + tip['id'])):
                reply = 'PUBLIC-REPLY:FACEBOOK:' + str(80009 + index)
                self.service.store.put(db, 'reply_tip_usage', {
                    'id': 'USE-' + str(index), 'case_id': self.case['id'],
                    'reply_id': reply, 'tip_ids': [identifier], 'at': '2030-01-01'})
                self.service.store.put(db, 'reply_learning', {
                    'id': 'REACTION-' + str(index), 'case_id': self.case['id'],
                    'reply_id': reply, 'status': 'OBSERVED', 'approved': False,
                    'signal': True, 'reaction': 'DISSATISFIED'})
            # A different reply must not become a third negative outcome.
            self.service.store.put(db, 'reply_learning', {
                'id': 'UNRELATED-REACTION', 'case_id': self.case['id'],
                'reply_id': 'PUBLIC-REPLY:FACEBOOK:99999', 'status': 'OBSERVED',
                'approved': False, 'signal': True, 'reaction': 'DISSATISFIED'})
        item = self.metrics(tip['id'])
        self.assertEqual(item['provided_count'], 2)
        self.assertEqual(item['support_provided_count'], 0)
        self.assertEqual(item['negative_after_use'], 2)
        self.assertEqual(item['positive_after_use'], 0)
        self.assertEqual(item['latest_case'], self.case['id'])


if __name__ == '__main__':
    unittest.main()
