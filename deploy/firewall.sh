#!/usr/bin/env bash
set -euo pipefail
# Docker's iptables backend is required. Fail closed if unavailable.
iptables -w -S DOCKER-USER >/dev/null
iptables -w -N SWITCHBOT-EGRESS 2>/dev/null || true
iptables -w -F SWITCHBOT-EGRESS
iptables -w -A SWITCHBOT-EGRESS -d 192.168.40.43 -p tcp --dport 1883 -j RETURN
iptables -w -A SWITCHBOT-EGRESS -j DROP
iptables -w -C DOCKER-USER -i br-switchbot -j SWITCHBOT-EGRESS 2>/dev/null ||
  iptables -w -I DOCKER-USER 1 -i br-switchbot -j SWITCHBOT-EGRESS
iptables -w -C INPUT -i br-switchbot -j DROP 2>/dev/null ||
  iptables -w -I INPUT 1 -i br-switchbot -j DROP
ip6tables -w -C INPUT -i br-switchbot -j DROP 2>/dev/null ||
  ip6tables -w -I INPUT 1 -i br-switchbot -j DROP
ip6tables -w -C FORWARD -i br-switchbot -j DROP 2>/dev/null ||
  ip6tables -w -I FORWARD 1 -i br-switchbot -j DROP
