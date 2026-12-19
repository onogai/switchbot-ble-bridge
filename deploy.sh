#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
umask 077
src="${1:-$HOME/.config/switchbot-bridge/config.json}"
if [[ $EUID == 0 ]]; then echo "Run as your regular user with sudo access"; exit 1; fi
if pgrep -f '(^|/)[p]ython([0-9.]*)? ([^ ]*/)?bridge\.py( |$)' >/dev/null; then
  echo "Stop the existing foreground bridge before migration."; exit 1
fi
sudo apt-get install -y xdg-dbus-proxy
if ! getent group 10001 >/dev/null; then
  sudo groupadd --system --gid 10001 switchbot-bridge
fi
if ! getent passwd 10001 >/dev/null; then
  sudo useradd --system --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin switchbot-bridge
fi
if [[ $(id -u switchbot-bridge) != 10001 || $(id -g switchbot-bridge) != 10001 ]]; then
  echo "Unexpected service account UID/GID"; exit 1
fi
sudo mkdir -p config state
sudo chmod 700 config state
sudo python3 - "$src" "$PWD" <<'PY'
import json, os, shutil, sqlite3, sys
from pathlib import Path
src, root = map(Path, sys.argv[1:])
config = root / "config/config.json"
if not config.exists():
    c = json.loads(src.read_text())
    if c["mqtt"]["host"] != "192.168.40.43" or c["mqtt"].get("port",1883) != 1883:
        raise SystemExit("Unexpected broker; review firewall configuration")
    shutil.copyfile(c["credentials_file"], root / "config/credentials.json")
    old = Path(c["state_file"])
    new = root / "state/journal.db"
    if old.exists() and not new.exists():
        with sqlite3.connect(old) as a, sqlite3.connect(new) as b:
            a.backup(b)
    c.update(credentials_file="/config/credentials.json", state_file="/state/journal.db",
             health_file="/tmp/bridge-health")
    config.write_text(json.dumps(c, indent=2))
for folder in (root/"config", root/"state"):
    os.chown(folder,10001,10001)
    os.chmod(folder,0o700)
    for p in folder.iterdir():
        os.chown(p,10001,10001)
        os.chmod(p,0o600)
PY
sudo install -m 0644 deploy/dbus-proxy.service /etc/systemd/system/switchbot-dbus.service
sudo systemctl daemon-reload
sudo systemctl enable --now switchbot-dbus.service
sudo docker compose pull
sudo docker compose create
if [[ ${SKIP_FIREWALL:-0} != 1 ]]; then
  sudo bash deploy/firewall.sh
else
  echo "Firewall setup deferred (SKIP_FIREWALL=1)."
fi
sudo docker compose up -d
sudo docker compose ps
