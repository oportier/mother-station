#!/usr/bin/env bash
# Remove Mother station from a Raspberry Pi. Data in /var/lib/mother-station is kept unless --purge.
set -euo pipefail
[[ $EUID -eq 0 ]] || { echo "run with sudo" >&2; exit 1; }
PURGE=no; [[ "${1:-}" == --purge ]] && PURGE=yes

systemctl disable --now mother-station mother-station-network 2>/dev/null || true
rm -f /etc/systemd/system/mother-station.service /etc/systemd/system/mother-station-network.service
systemctl daemon-reload
nft delete table ip mother_station 2>/dev/null || true
rm -f /etc/dnsmasq.d/mother-station.conf /etc/sysctl.d/90-mother-station.conf
systemctl restart dnsmasq 2>/dev/null || true
nmcli con delete mother-setup 2>/dev/null || true
rm -rf /opt/mother-station
if [[ $PURGE == yes ]]; then
  rm -rf /var/lib/mother-station /etc/mother-station
  userdel mother-station 2>/dev/null || true
  echo "Mother station removed, with its data."
else
  echo "Mother station removed. Data kept in /var/lib/mother-station and settings in /etc/mother-station."
fi
