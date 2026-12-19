import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock
from journal import Journal
from test_journal import Lock, record


class DeliveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_failed_ack_is_retried(self):
        with tempfile.TemporaryDirectory() as directory:
            confirm = Mock(side_effect=RuntimeError("offline"))
            emit = Mock()
            journal = Journal(Path(directory)/"journal.db",
                              {"keypad_key_id": 108, "fingerprints": {"11": "Test"}},
                              emit, confirm)
            try:
                await journal.consume(Lock([record(1)]), None)
                with self.assertRaises(RuntimeError):
                    await journal.consume(Lock([record(2), record(1)]), None)
                self.assertEqual(journal.db.execute("SELECT COUNT(*) FROM seen").fetchone()[0], 1)
                confirm.side_effect = None
                await journal.consume(Lock([record(2), record(1)]), None)
                await journal.consume(Lock([record(2), record(1)]), None)
                self.assertEqual(confirm.call_count, 2)
                self.assertEqual(journal.db.execute("SELECT COUNT(*) FROM seen").fetchone()[0], 2)
            finally:
                journal.db.close()
