"""BLE telemetry only. No lock operations."""
import asyncio
import logging
import time

from bleak import BleakScanner
from sbble.devices.locks.lock_base import parse_lock2
from sbble.devices.locks.lock_ultra import LockUltra
from sbble.devices.keypads.keypad_base import parse_keypad

LOG = logging.getLogger(__name__)
UUID = "0000fd3d-0000-1000-8000-00805f9b34fb"
COMPANY = 0x0969


class Monitor:
    def __init__(self, credentials, emit, journal_delay=3, journal_poll_interval=1800):
        self.credentials = credentials
        self.emit = emit
        self.delay = journal_delay
        self.poll_interval = journal_poll_interval
        self.pending = asyncio.Event()
        self.device = None
        self.status = None
        self.counter = None
        self.last_lock_diagnostic = None
        self.last_ble = {}
        self.last = {}
        self.trigger_at = None
        self.last_arrival = float("-inf")
        self.last_keypad_activity = float("-inf")

    def state(self, name, value):
        if value is not None and self.last.get(name) != value:
            self.last[name] = value
            self.emit(name, value)

    def advertisement(self, device, adv):
        address = device.address.upper()
        service = adv.service_data.get(UUID)
        manufacturer = adv.manufacturer_data.get(COMPANY)
        try:
            if address == self.credentials["lock_mac"]:
                if self.device is None:
                    self.pending.set()
                self.device = device
                data = parse_lock2(service, manufacturer)
                if not data:
                    return
                status = data["status"].name
                self.last_ble["lock"] = time.monotonic()
                previous = self.status
                self.status = status
                diagnostic = (status, data.get("action_source"), data.get("sequence_number"))
                if diagnostic != self.last_lock_diagnostic:
                    LOG.info("BLE lock observed_at=%.3f status=%s source=%s sequence=%s rssi=%s",
                             time.time(), *diagnostic, adv.rssi)
                    self.last_lock_diagnostic = diagnostic
                self.state("lock_status", status)
                self.state("lock_battery", data.get("battery"))
                now = time.monotonic()
                if (previous is not None and previous != status
                        and data.get("action_source") == 2
                        and (status == "UNLOCKING" or
                             (status == "UNLOCKED" and previous != "UNLOCKING"))
                        and now - self.last_arrival > 5):
                    self.last_arrival = now
                    observed_at = time.time()
                    self.emit("arrival_detected", {"event_type": "keypad_unlock",
                                                   "observed_at": observed_at,
                                                   "status": status})
                    LOG.info("Arrival emitted observed_at=%.3f status=%s emit_returned_at=%.3f",
                             observed_at, status, time.time())
            elif address == self.credentials["keypad_mac"]:
                data = parse_keypad(service, manufacturer)
                self.state("keypad_battery", data.get("battery"))
                counter = data.get("event_counter")
                if counter is None:
                    return
                if self.counter != counter:
                    LOG.info("BLE keypad observed_at=%.3f counter=%s->%s rssi=%s",
                             time.time(), self.counter, counter, adv.rssi)
                if self.counter is not None and self.counter != counter:
                    now = time.monotonic()
                    if now - self.last_keypad_activity > 5:
                        self.last_keypad_activity = now
                        self.emit("keypad_activity", {"event_type": "keypad_activity",
                                  "observed_at": time.time(), "counter": counter})
                    if not self.pending.is_set():
                        self.trigger_at = time.monotonic()
                    self.pending.set()
                self.counter = counter
                self.last_ble['keypad'] = time.monotonic()
        except (ValueError, KeyError, IndexError, TypeError):
            LOG.warning("Invalid BLE advertisement")

    async def journal(self, consume):
        while True:
            try:
                await asyncio.wait_for(self.pending.wait(), timeout=self.poll_interval)
            except TimeoutError:
                self.trigger_at = None
            await asyncio.sleep(self.delay)
            self.pending.clear()
            started = self.trigger_at
            self.trigger_at = None
            try:
                if self.device is None:
                    raise RuntimeError("Lock not observed")
                lock = LockUltra(self.device, key_id=self.credentials["key_id"],
                                 encryption_key=self.credentials["encryption_key"])
                lock.sync_clock_on_connect = False
                lock.refresh_on_sequence = False
                await consume(lock, started)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                # Never expose arbitrary upstream exception text.
                safe_messages = {
                    "Lock not observed",
                    "Empty journal read; retry without advancing state",
                    "MQTT unavailable",
                    "MQTT publish rejected",
                    "MQTT acknowledgment timeout",
                }
                reason = str(exc) if type(exc) is RuntimeError and str(exc) in safe_messages else type(exc).__name__
                LOG.warning("Journal read failed: %s; retrying in 10s", reason)
                if self.trigger_at is None:
                    self.trigger_at = started
                await asyncio.sleep(10)
                self.pending.set()

    async def run(self, consume):
        async with BleakScanner(self.advertisement):
            if consume is None:
                await asyncio.Future()
            else:
                await self.journal(consume)
