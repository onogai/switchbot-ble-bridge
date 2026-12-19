"""Bounded journal polling with persistent record deduplication."""
import asyncio
import hashlib
import json
import logging
import sqlite3
import time

LOG = logging.getLogger(__name__)


class Journal:
    def __init__(self, path, credentials, emit, confirm=None):
        self.db = sqlite3.connect(path)
        self.db.execute("CREATE TABLE IF NOT EXISTS seen (id TEXT PRIMARY KEY)")
        self.db.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY)")
        self.db.commit()
        self.credentials = credentials
        self.emit = emit
        self.confirm = confirm

    @staticmethod
    def identity(record):
        return hashlib.sha256(json.dumps(record, sort_keys=True,
                                         default=str).encode()).hexdigest()

    async def consume(self, lock, started):
        initialized = self.db.execute(
            "SELECT 1 FROM meta WHERE key='initialized'"
        ).fetchone() is not None

        def overlaps(records):
            return any(self.db.execute("SELECT 1 FROM seen WHERE id=?",
                                       (self.identity(record),)).fetchone()
                       for record in records)

        # A small overlapping window avoids relying on the upstream cursor's
        # ambiguous completion status. Expand on a missing overlap.
        limit = 8 if initialized else 50
        began = time.monotonic()
        records = await lock.get_log_records(max_records=limit)
        if initialized and not overlaps(records):
            limit = 50
            records = await lock.get_log_records(max_records=limit)
        if not records:
            raise RuntimeError("Empty journal read; retry without advancing state")
        if initialized and not overlaps(records):
            LOG.warning("Journal has no known overlap; older unseen records may be missing")
        LOG.info("Journal read records=%d limit=%d elapsed_ms=%d",
                 len(records), limit, round((time.monotonic() - began) * 1000))
        for record in reversed(records):
            identity = self.identity(record)
            if self.db.execute("SELECT 1 FROM seen WHERE id=?", (identity,)).fetchone():
                continue
            if (initialized and record.get("type") == "unlocked"
                    and record.get("credential") == "fingerprint"
                    and record.get("key_id") == self.credentials["keypad_key_id"]
                    and record.get("source_code") == 15
                    and record.get("success") is not False):
                slot = str(record["credential_id"])
                name = self.credentials["fingerprints"].get(slot, "Unknown")
                latency = round((time.monotonic() - started) * 1000) if started is not None else None
                event = {"event_type": "fingerprint_unlock", "user": name,
                         "credential_id": slot, "timestamp": record["timestamp"],
                         "record_id": identity, "latency_ms": latency}
                if self.confirm is None:
                    self.emit("arrival_identified", event)
                else:
                    await asyncio.to_thread(self.confirm, "arrival_identified", event)
                self.emit("last_user", name)
                if latency is not None:
                    self.emit("identification_latency", latency)
            with self.db:
                self.db.execute("INSERT OR IGNORE INTO seen VALUES (?)", (identity,))
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO meta VALUES ('initialized')")
