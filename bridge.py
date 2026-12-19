"""Local telemetry runtime; provisioning is deliberately separate."""
import argparse
import asyncio
import json
import logging
import os
import signal
from pathlib import Path

from ble_worker import Monitor
from journal import Journal
from mqtt_output import Output


async def run(config):
    credentials = json.loads(Path(config["credentials_file"]).read_text())
    for key in ("lock_mac", "keypad_mac"):
        if credentials[key] != config[key].upper():
            raise ValueError("Provisioned device does not match configuration")
    output = Output(config["mqtt"])

    def emit(key, value):
        try:
            output.emit(key, value)
        except RuntimeError:
            if key != "arrival_detected":
                raise
            logging.warning("Fast arrival event unavailable; journal remains independent")

    journal = Journal(config["state_file"], credentials, emit, output.confirmed_event)
    monitor = Monitor(credentials, emit, config.get("journal_delay_seconds", 3))
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)
    output.start()
    worker = asyncio.create_task(monitor.run(journal.consume))
    stopper = asyncio.create_task(stop.wait())
    try:
        done, _ = await asyncio.wait((worker, stopper), return_when=asyncio.FIRST_COMPLETED)
        if worker in done:
            worker.result()
    finally:
        worker.cancel()
        stopper.cancel()
        await asyncio.gather(worker, stopper, return_exceptions=True)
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
