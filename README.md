# SwitchBot BLE Bridge

Read-only Home Assistant telemetry for SwitchBot Lock Ultra and Keypad Touch using BLE and MQTT. No command topics or inbound API.

## Security boundary

The BLE key is a full device credential, not a read-only credential. Isolate the runtime from Home Assistant and untrusted workloads. Provisioning is separate and requires internet; runtime does not. Use a dedicated OS identity, server-local configuration (0600), and a broker-enforced publish-only ACL. Do not expose Bluetooth D-Bus or credentials to HA. Never log decrypted protocol payloads.

## Development

Python 3.12+, BlueZ. Upstream sbble is pinned to KifKick/ha-switchbot-ble commit 45a87645f085849c81c863cc081d7de549abe972. For the initial prototype use the existing upstream checkout; vendoring and license review follow before packaging.

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
git clone https://github.com/KifKick/ha-switchbot-ble.git upstream
git -C upstream checkout --detach 45a87645f085849c81c863cc081d7de549abe972
mkdir -p upstream-standalone
cp -a upstream/custom_components/ha_switchbot_ble/sbble upstream-standalone/
export PYTHONPATH="$PWD/upstream-standalone"
```

Prototype implementation is in progress. No production deployment yet.
