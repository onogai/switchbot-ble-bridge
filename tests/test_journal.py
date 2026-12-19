import tempfile
import unittest
from pathlib import Path
from journal import Journal


class Lock:
    def __init__(self, records):
        self.records = records

    async def get_log_records(self, **kwargs):
        return self.records


def record(timestamp, kind="unlocked"):
    return {"timestamp": timestamp, "sequence": 0, "type": kind,
            "credential": "fingerprint", "credential_id": 11,
            "source_code": 15, "key_id": 108, "success": True}


class JournalTests(unittest.IsolatedAsyncioTestCase):
    async def test_baseline_and_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "journal.db"
            credentials = {"keypad_key_id": 108, "fingerprints": {"11": "Test user"}}
            events = []
            emit = lambda k, v: events.append((k, v))
            journal = Journal(path, credentials, emit)
            await journal.consume(Lock([record(1)]), None)
            self.assertEqual(events, [])
            records = [record(3, "latch_released"), record(2), record(1)]
            await journal.consume(Lock(records), None)
            self.assertEqual([k for k, v in events], ["arrival_identified", "last_user"])
            journal.db.close()
            journal = Journal(path, credentials, emit)
            await journal.consume(Lock(records), None)
            self.assertEqual(len(events), 2)
            journal.db.close()

    async def test_empty_does_not_initialize(self):
        with tempfile.TemporaryDirectory() as directory:
            journal = Journal(Path(directory) / "journal.db", {}, lambda *args: None)
            with self.assertRaises(RuntimeError):
                await journal.consume(Lock([]), None)
            self.assertIsNone(journal.db.execute("SELECT 1 FROM meta").fetchone())
            journal.db.close()
