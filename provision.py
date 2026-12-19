"""Provision locally; never print or persist account credentials."""
import argparse
import asyncio
import getpass
import json
import os
import re
import tempfile
from pathlib import Path

import aiohttp
from sbble.core.cloud import Account


def normalize_mac(value):
    raw = value.replace(":", "").replace("-", "").upper()
    if not re.fullmatch(r"[0-9A-F]{12}", raw):
        raise ValueError("Invalid MAC address")
    return ":".join(raw[i:i+2] for i in range(0, 12, 2))


def write_private(path, data):
    path = Path(path)
    fd, temporary = tempfile.mkstemp(prefix=".provision-", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as stream:
            json.dump(data, stream, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


async def provision(config):
    lock = normalize_mac(config["lock_mac"])
    keypad = normalize_mac(config["keypad_mac"])
    async with aiohttp.ClientSession() as session:
        account = await Account.login(
            session, input("SwitchBot email: "), getpass.getpass("SwitchBot password: ")
        )
        key = await account.encryption_key(lock)
        if not re.fullmatch(r"[0-9a-fA-F]{2}", key["key_id"]) or not re.fullmatch(
            r"[0-9a-fA-F]{32}", key["encryption_key"]
        ):
            raise ValueError("Invalid device key format")
        paired = await account.paired_keypads(lock)
        ids = [i for i, mac in paired.items() if normalize_mac(mac) == keypad]
        if len(ids) != 1:
            raise ValueError("Configured keypad pairing not uniquely identified")
        fingerprints = {}
        for item in await account.keypad_keys(keypad, "fingerprint"):
            slot = str(int(item["id"]))
            name = item["name"]
            if not isinstance(name, str) or not name.strip() or slot in fingerprints:
                raise ValueError("Invalid or duplicate fingerprint entry")
            fingerprints[slot] = name
        return {
            "lock_mac": lock, "keypad_mac": keypad,
            "key_id": key["key_id"], "encryption_key": key["encryption_key"],
            "keypad_key_id": ids[0], "fingerprints": fingerprints,
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--replace", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    try:
        config = json.loads(args.config.read_text())
        output = Path(config["credentials_file"])
        if output.exists() and not args.replace:
            parser.error("Credentials already exist; use --replace explicitly")
        data = asyncio.run(provision(config))
        write_private(output, data)
    except Exception as exc:
        # API exception messages may contain sensitive response data.
        parser.exit(1, f"Provisioning failed ({type(exc).__name__}); no credentials printed.\n")
    print(f"Provisioned {len(data['fingerprints'])} fingerprint slots. Credentials saved locally.")


if __name__ == "__main__":
    main()
