#!/usr/bin/env bash
# Mother station installer for Debian 12 or later and Raspberry Pi OS (Bookworm or later).
# The setup port (--setup-if) also needs NetworkManager; a computer with a single Ethernet port uses --setup-if none.
#
#   sudo bash deploy/install.sh --address 192.168.0.10
#
# Options:
#   --address IP        address of the Pi on the home network (reserve it in your router). Required.
#   --lan-if IF         interface connected to the home network (default: wlan0)
#   --setup-if IF       Ethernet port used to set up blank Mothers (default: eth0); "none" to skip
#   --data DIR          take over the data folder of another station (mother-station.db, password), e.g. one
#                       moved from a Mac; stop that station first. Refused if this station already has data
#   --import DIR        import data from the 2026 prototype (mother.db, applications.json)
#   --library DIR       folder with your own sound/animation library (see docs/library.md)
#   --port N            the Mothers' port, plain HTTP (default: 80; Mothers call port 80 unless told otherwise)
#   --https-port N      web interface in https on this port, e.g. 443 (the browser's microphone needs it)
#   --rfxcom PORT       RFXCOM RFXtrx433 receiver for 433 MHz sensors (Oregon, OWL): "auto" or its device,
#                       e.g. /dev/ttyUSB0. Gives the service access to USB serial ports only
set -euo pipefail

ADDRESS=""; LAN_IF="wlan0"; SETUP_IF="eth0"; IMPORT=""; LIBRARY=""; PORT=80; HTTPS_PORT=0; DATA_FROM=""; RFXCOM=""
SETUP_NET="192.168.50"; SETUP_IP="$SETUP_NET.1"
APP=/opt/mother-station; DATA=/var/lib/mother-station; CONF=/etc/mother-station; USER_NAME=mother-station
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

step() { printf '\n\033[1m▸ %s\033[0m\n' "$*"; }
ok()   { printf '  \033[32m✓\033[0m %s\n' "$*"; }
warn() { printf '  \033[33m!\033[0m %s\n' "$*"; }
die()  { printf '\n\033[31m✗ %s\033[0m\n' "$*" >&2; exit 1; }

while [[ $# -gt 0 ]]; do
  case "$1" in
    --address)  ADDRESS="$2"; shift 2 ;;
    --lan-if)   LAN_IF="$2"; shift 2 ;;
    --setup-if) SETUP_IF="$2"; shift 2 ;;
    --import)   IMPORT="$2"; shift 2 ;;
    --data)     DATA_FROM="$2"; shift 2 ;;
    --library)  LIBRARY="$2"; shift 2 ;;
    --rfxcom)   RFXCOM="$2"; shift 2 ;;
    --port)     PORT="$2"; shift 2 ;;
    --https-port) HTTPS_PORT="$2"; shift 2 ;;
    -h|--help)  sed -n '2,18p' "$0"; exit 0 ;;
    *) die "unknown option: $1" ;;
  esac
done

[[ $EUID -eq 0 ]] || die "run with sudo"
[[ -n "$ADDRESS" ]] || die "--address is required (the Pi's address on your home network)"
[[ "$ADDRESS" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]] || die "--address must be an IPv4 address"
[[ -f "$SRC/mother_station/__init__.py" ]] || die "run this script from the mother-station folder"
ip link show "$LAN_IF" >/dev/null 2>&1 || die "interface $LAN_IF not found (see: ip link)"
if [[ "$SETUP_IF" != none ]]; then
  ip link show "$SETUP_IF" >/dev/null 2>&1 || die "interface $SETUP_IF not found (or use --setup-if none)"
  if grep -q "dev $SETUP_IF " <<<"$(ip route show default)"; then
    die "$SETUP_IF carries the default route: connect the Pi to your home network over $LAN_IF, not $SETUP_IF"
  fi
fi
if [[ -n "$DATA_FROM" ]]; then
  [[ -f "$DATA_FROM/mother-station.db" ]] || die "--data: no mother-station.db in $DATA_FROM"
  [[ -z "$IMPORT" ]] || die "--data and --import cannot be used together"
fi
PY_OK="$(python3 -c 'import sys; print(sys.version_info >= (3, 9))' 2>/dev/null || echo False)"
[[ "$PY_OK" == True ]] || die "Python 3.9 or later is required"

step "Packages"
NEED=(python3 python3-cryptography)   # cryptography: encrypted backups to mother-hub
[[ "$SETUP_IF" != none ]] && NEED+=(dnsmasq nftables)
apt-get update -qq || warn "apt-get update reported a problem (often a third-party repository): installing with the package lists already known"
DEBIAN_FRONTEND=noninteractive apt-get install -y -qq "${NEED[@]}" >/dev/null
ok "${NEED[*]}"

step "Service account and folders"
id "$USER_NAME" >/dev/null 2>&1 || useradd --system --home-dir "$DATA" --shell /usr/sbin/nologin "$USER_NAME"
install -d -m 755 "$APP" "$CONF"
install -d -m 750 -o "$USER_NAME" -g "$USER_NAME" "$DATA"
rm -rf "$APP/mother_station"
cp -R "$SRC/mother_station" "$APP/"
find "$APP" -name __pycache__ -prune -exec rm -rf {} +
chmod -R a+rX "$APP"
ok "program in $APP, data in $DATA"

if [[ -n "$DATA_FROM" ]]; then
  step "Data taken over from $DATA_FROM"
  [[ -f "$DATA/mother-station.db" ]] && die "this station already has data in $DATA: move it away first"
  systemctl stop mother-station 2>/dev/null || true
  for f in mother-station.db mother-station.db-wal mother-station.db-shm password; do
    [[ -f "$DATA_FROM/$f" ]] && install -m 600 -o "$USER_NAME" -g "$USER_NAME" "$DATA_FROM/$f" "$DATA/$f"
  done
  [[ -f "$DATA/password" ]] && ok "database and web password copied" || ok "database copied (set a password: see the end)"
  if [[ -d "$DATA_FROM/sounds" ]]; then
    install -d -m 750 -o "$USER_NAME" -g "$USER_NAME" "$DATA/sounds"
    find "$DATA_FROM/sounds" -maxdepth 1 -type f -name '*.wav' -exec install -m 640 -o "$USER_NAME" -g "$USER_NAME" {} "$DATA/sounds/" \;
    ok "my messages copied ($(find "$DATA/sounds" -maxdepth 1 -name '*.wav' | wc -l) sound(s))"
  fi
fi

LIBRARY_LINE='library_dir = ""'
if [[ -n "$LIBRARY" ]]; then
  [[ -d "$LIBRARY/sound" && -d "$LIBRARY/animation" ]] || die "--library: expected sound/ and animation/ folders in $LIBRARY"
  rm -rf "$DATA/library"; cp -R "$LIBRARY" "$DATA/library"; chown -R "$USER_NAME:" "$DATA/library"
  LIBRARY_LINE="library_dir = \"$DATA/library\""
  ok "library copied"
fi

step "Settings ($CONF/config.toml)"
if [[ ! -f "$CONF/config.toml" ]]; then
  cat > "$CONF/config.toml" <<EOF
# Mother station settings. After a change: sudo systemctl restart mother-station
host = "0.0.0.0"
port = $PORT
# Web interface in https on this port (0: none). The Mothers stay on plain HTTP on the port above.
https_port = $HTTPS_PORT
# Address Mothers must remember (the Pi on your home network)
public_address = "$ADDRESS"
data_dir = "$DATA"
$LIBRARY_LINE
setup_network_prefix = "$SETUP_NET."
setup_address = "$SETUP_IP"
default_language = "fr"
# Address of mother-hub (link and encrypted backups), e.g. "https://hub.example.com"
# hub_url = ""
# 433 MHz sensors through an RFXCOM receiver: "auto" or its device (also: sudo bash deploy/install.sh --rfxcom auto …)
# rfxcom_port = "auto"
EOF
  ok "written"
else
  warn "kept the existing file (edit it by hand if needed)"
fi
if [[ "$HTTPS_PORT" != 0 ]]; then
  if grep -q '^https_port' "$CONF/config.toml"; then
    sed -i "s|^https_port.*|https_port = $HTTPS_PORT|" "$CONF/config.toml"
  else
    printf '\n# Web interface in https on this port. The Mothers stay on plain HTTP on "port".\nhttps_port = %s\n' "$HTTPS_PORT" >> "$CONF/config.toml"
  fi
  ok "web interface in https on port $HTTPS_PORT"
fi
if [[ -n "$RFXCOM" ]]; then
  if grep -q '^rfxcom_port' "$CONF/config.toml"; then
    sed -i "s|^rfxcom_port.*|rfxcom_port = \"$RFXCOM\"|" "$CONF/config.toml"
  else
    printf '\n# 433 MHz sensors through an RFXCOM receiver\nrfxcom_port = "%s"\n' "$RFXCOM" >> "$CONF/config.toml"
  fi
  ok "RFXCOM receiver: $RFXCOM"
fi

if [[ -n "$IMPORT" ]]; then
  step "Import of prototype data"
  TMP_IMPORT="$DATA/legacy-import"
  rm -rf "$TMP_IMPORT"; install -d -o "$USER_NAME" "$TMP_IMPORT"
  for f in mother.db applications.json; do
    if [[ -f "$IMPORT/$f" ]]; then install -m 640 -o "$USER_NAME" "$IMPORT/$f" "$TMP_IMPORT/$f"; else warn "$f not found in $IMPORT"; fi
  done
  sudo -u "$USER_NAME" env PYTHONPATH="$APP" python3 -m mother_station --config "$CONF/config.toml" import-legacy "$TMP_IMPORT" \
    || warn "import failed"
  rm -rf "$TMP_IMPORT"
fi

if [[ "$SETUP_IF" != none ]]; then
  step "Setup port $SETUP_IF ($SETUP_IP)"
  command -v nmcli >/dev/null && systemctl is-active --quiet NetworkManager || die "NetworkManager is required"
  if grep -qx mother-setup <<<"$(nmcli -t -f NAME con show)"; then nmcli con delete mother-setup >/dev/null; fi
  nmcli con add type ethernet ifname "$SETUP_IF" con-name mother-setup \
    ipv4.method manual ipv4.addresses "$SETUP_IP/24" ipv4.never-default yes \
    ipv6.method disabled connection.autoconnect yes connection.autoconnect-priority 100 >/dev/null
  nmcli con up mother-setup >/dev/null 2>&1 || true   # comes up by itself once a cable is plugged
  ok "static address set"

  step "DHCP and DNS for Mothers being set up"
  cat > /etc/dnsmasq.d/mother-station.conf <<EOF
# Mother station: setup network on $SETUP_IF only
interface=$SETUP_IF
bind-dynamic
dhcp-range=$SETUP_NET.10,$SETUP_NET.100,255.255.255.0,12h
dhcp-option=option:router,$SETUP_IP
dhcp-option=option:dns-server,$SETUP_IP
# A Mother looks for this name: answer with the station
address=/in.sen.se/$SETUP_IP
no-resolv
server=1.1.1.1
server=9.9.9.9
EOF
  systemctl enable --quiet dnsmasq
  systemctl restart dnsmasq
  ok "dnsmasq running on $SETUP_IF"

  step "DNS redirection and Internet access for the setup port"
  cat > "$CONF/setup-network.nft" <<EOF
table ip mother_station
delete table ip mother_station
table ip mother_station {
  chain prerouting {
    type nat hook prerouting priority dstnat; policy accept;
    # Mothers query 8.8.8.8 directly: send their DNS queries to dnsmasq
    iifname "$SETUP_IF" udp dport 53 redirect to :53
    iifname "$SETUP_IF" tcp dport 53 redirect to :53
  }
  chain postrouting {
    type nat hook postrouting priority srcnat; policy accept;
    ip saddr $SETUP_NET.0/24 oifname "$LAN_IF" masquerade
  }
}
EOF
  echo "net.ipv4.ip_forward=1" > /etc/sysctl.d/90-mother-station.conf
  sysctl -q --system
  cat > /etc/systemd/system/mother-station-network.service <<EOF
[Unit]
Description=Mother station setup network (DNS redirection, NAT)
After=network-pre.target
Wants=network-pre.target

[Service]
Type=oneshot
ExecStart=/usr/sbin/nft -f $CONF/setup-network.nft
RemainAfterExit=yes

[Install]
WantedBy=multi-user.target
EOF
  ok "rules ready"
fi

step "Service"
install -m 644 "$SRC/deploy/mother-station.service" /etc/systemd/system/mother-station.service
if [[ -n "$RFXCOM" ]] || grep -q '^rfxcom_port *= *"[^"]' "$CONF/config.toml"; then
  # the service sees no device (PrivateDevices): open the USB serial ports only, for the RFXCOM receiver
  usermod -aG dialout "$USER_NAME"
  install -d /etc/systemd/system/mother-station.service.d
  cat > /etc/systemd/system/mother-station.service.d/rfxcom.conf <<EOF
[Service]
PrivateDevices=no
DevicePolicy=closed
DeviceAllow=char-ttyUSB rw
DeviceAllow=char-ttyACM rw
SupplementaryGroups=dialout
EOF
  ok "access to the RFXCOM receiver"
  ls /dev/serial/by-id/ 2>/dev/null | grep -qi rfx && ok "receiver plugged in" || warn "no RFXCOM receiver seen: plug it in (the station looks for it every 30 s)"
fi
systemctl daemon-reload
UNITS=(mother-station)
[[ "$SETUP_IF" != none ]] && UNITS=(mother-station-network mother-station)
systemctl enable --quiet "${UNITS[@]}"
systemctl restart "${UNITS[@]}"
sleep 2
systemctl is-active --quiet mother-station && ok "running" || warn "not running: sudo journalctl -u mother-station -n 50"

if [[ ! -s "$DATA/password" ]]; then
  step "Password of the web interface"
  if [[ -t 0 ]]; then
    sudo -u "$USER_NAME" env PYTHONPATH="$APP" python3 -m mother_station --config "$CONF/config.toml" passwd || warn "no password set"
  else
    warn "set it later: sudo -u $USER_NAME env PYTHONPATH=$APP python3 -m mother_station --config $CONF/config.toml passwd"
  fi
fi

if [[ "$SETUP_IF" == none ]]; then
  SETUP_LINE=" • New Mother: this computer has no setup port (--setup-if none); Mothers already set up just connect."
else
  SETUP_LINE=" • New Mother: plug her into the $SETUP_IF port of this computer and follow /setup."
fi
if [[ "$HTTPS_PORT" != 0 ]]; then
  WEB="https://$ADDRESS"; [[ "$HTTPS_PORT" == 443 ]] || WEB="$WEB:$HTTPS_PORT"
  SETUP_LINE="$SETUP_LINE
 • https: the browser warns once about the station's own certificate; its fingerprint is in the log."
else
  WEB="http://$ADDRESS"; [[ "$PORT" == 80 ]] || WEB="$WEB:$PORT"
fi
cat <<EOF

=============================================================================
 Mother station is installed.

   Dashboard        $WEB/        (or ${WEB/$ADDRESS/$(hostname).local}/)
   Set up a Mother  $WEB/setup

 • Reserve $ADDRESS for this computer in your router (fixed DHCP lease).
$SETUP_LINE
 • Log: sudo journalctl -u mother-station -f    Settings: $CONF/config.toml
=============================================================================
EOF
