"""Per-source consent checks with temporary records only. No platform requests."""
import secrets
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock

from belive.service import Service


class SimpleSourcePreferences(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.service = Service(Path(temp.name) / 'isolated.db', Mock())
        self.target = {'platform': 'FACEBOOK', 'resource': '432/feed', 'authorised': True}
        self.saved = self.save(self.target, lookback_days=7)
        self.target['id'] = self.saved['id']

    def save(self, target, **fields):
        return self.service.command('source', {**target, **fields, '_actor': 'fixture-admin'}, secrets.token_hex(12))

    def enable(self, target, **fields):
        return self.save(target, auto_reply_simple=True, confirm_auto_reply=True, **fields)

    def assert_off(self, record):
        self.assertIs(record['auto_reply_simple'], False)
        self.assertNotIn('auto_reply_since', record)

    def test_sources_start_off_and_consent_is_specific_to_the_saved_resource(self):
        self.assert_off(self.saved)
        for platform, resource in [('GOOGLE', 'accounts/1/locations/2'), ('THREADS', '222/threads'),
                                   ('FACEBOOK', '123_456/comments'), ('THREADS', '321/replies')]:
            target = {'platform': platform, 'resource': resource, 'authorised': True}
            with self.subTest(platform=platform, resource=resource):
                with self.assertRaises(ValueError):
                    self.enable(target)
                saved = self.save(target)
                self.assert_off(saved)
                enabled = self.enable(dict(target, id=saved['id']))
                self.assertTrue(enabled['auto_reply_simple'])
                self.assertIsNotNone(datetime.fromisoformat(enabled['auto_reply_since']).tzinfo)
                with self.service.store.connect() as db:
                    self.assert_off(self.service.store.get(db, 'source', self.saved['id']))

    def test_unconfirmed_stale_and_non_boolean_changes_fail(self):
        for requested, confirmation in [(True, False), (True, 1), (True, 'true'), ('yes', True), (1, True)]:
            with self.subTest(requested=requested, confirmation=confirmation), self.assertRaises(ValueError):
                self.save(self.target, auto_reply_simple=requested, confirm_auto_reply=confirmation)
        with self.assertRaises(ValueError):
            self.enable(dict(self.target, resource='987/feed'))
        with self.assertRaises(ValueError):
            self.enable(dict(self.target, id='stale'))
        with self.service.store.connect() as db:
            self.assert_off(self.service.store.get(db, 'source', self.saved['id']))

    def test_saving_lookback_preserves_boundary_disabling_clears_it(self):
        enabled = self.enable(self.target, auto_reply_since='2000-01-01')
        self.assertEqual(enabled['lookback_days'], 7)
        self.assertNotEqual(enabled['auto_reply_since'], '2000-01-01')
        updated = self.save(self.target, lookback_days=90)
        self.assertTrue(updated['auto_reply_simple'])
        self.assertEqual(updated['auto_reply_since'], enabled['auto_reply_since'])
        self.assert_off(self.save(self.target, auto_reply_simple=False))
        with self.service.store.connect() as db:
            events = [row[0] for row in db.execute(
                "SELECT action FROM events WHERE entity=? AND action LIKE 'SIMPLE_AUTO_REPLY_%' ORDER BY id",
                (self.saved['id'],))]
        self.assertEqual(events, ['SIMPLE_AUTO_REPLY_ENABLED', 'SIMPLE_AUTO_REPLY_DISABLED'])

    def test_pause_resume_and_rebinding_never_restore_automatic_posting(self):
        self.enable(self.target)
        self.assert_off(self.save(self.target, enabled=False))
        with self.assertRaises(ValueError):
            self.enable(self.target)
        self.assert_off(self.save(self.target, enabled=True))
        self.enable(self.target)
        self.assert_off(self.save(self.target, resource='989/feed'))
