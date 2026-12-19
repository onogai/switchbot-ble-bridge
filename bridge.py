"""Local telemetry runtime; provisioning is deliberately separate."""
import argparse
import asyncio
import json
import logging
import os
import signal
import time
from pathlib import Path

from ble_worker import Monitor
from journal import Journal
from mqtt_output import Output


async def watchdog(monitor, output, config):
    timeout = float(config.get("ble_timeout_seconds", 300))
    if timeout < 60:
        raise ValueError("BLE timeout must be at least 60 seconds")
    started = time.monotonic()
    path = Path(config["health_file"]) if config.get("health_file") else None
    if path:
        path.unlink(missing_ok=True)
    while True:
        now = time.monotonic()
        ages = {name: now - monitor.last_ble.get(name, started)
                for name in ("lock", "keypad")}
        stale = [name for name, age in ages.items() if age > timeout]
        if stale:
            logging.error("BLE watchdog timeout: %s", ", ".join(stale))
            raise RuntimeError("BLE watchdog timeout")
        if path:
            healthy = len(monitor.last_ble) == 2 and output.client.is_connected()
            if healthy:
                path.touch()
            else:
                path.unlink(missing_ok=True)
        await asyncio.sleep(10)


async def run(config):
    credentials = (json.loads(Path(config["credentials_file"]).read_text())
                   if config.get("credentials_file") else
                   {key: config[key].upper() for key in ("lock_mac", "keypad_mac")})
    for key in ("lock_mac", "keypad_mac"):
        if credentials[key] != config[key].upper():
            raise ValueError("Provisioned device does not match configuration")
    output = Output(config["mqtt"])

    def emit(key, value):
        try:
            output.emit(key, value)
        except RuntimeError:
            if key not in ("arrival_detected", "keypad_activity"):
                raise
            logging.warning("Fast arrival event unavailable; journal remains independent")

    journal = (Journal(config["state_file"], credentials, emit, output.confirmed_event)
               if config.get("credentials_file") else None)
    poll_interval = float(config.get("journal_poll_interval_seconds", 1800))
    if not 60 <= poll_interval <= 86400:
        raise ValueError("Journal polling interval must be between 60 and 86400 seconds")
    monitor = Monitor(credentials, emit, config.get("journal_delay_seconds", 3),
                      journal_poll_interval=poll_interval)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)
    output.start()
    worker = asyncio.create_task(monitor.run(journal.consume if journal else None))
    stopper = asyncio.create_task(stop.wait())
    health = asyncio.create_task(watchdog(monitor, output, config))
    try:
        done, _ = await asyncio.wait((worker, stopper, health), return_when=asyncio.FIRST_COMPLETED)
        for task in (worker, health):
            if task in done:
                task.result()
    finally:
        worker.cancel()
        stopper.cancel()
        health.cancel()
        await asyncio.gather(worker, stopper, health, return_exceptions=True)
        if journal:
            journal.db.close()
        output.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True, type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("sbble").setLevel(logging.WARNING)
    try:
        asyncio.run(run(json.loads(args.config.read_text())))
    except Exception as exc:
        logging.error("Bridge stopped (%s)", type(exc).__name__)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
