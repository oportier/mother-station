# Installing Mother station

*[Version française](INSTALL.fr.md)*

This guide covers **Raspberry Pi** (recommended), **Linux**, **macOS** and **Windows**. It also explains
how to move your Mother over to the station and how to fix the most common problems.

## 1. Before you start

### What you need

| | |
|---|---|
| **A Sen.se Mother** | and her Motion Cookies |
| **A computer that is always on** | the Mother stays connected to the station: if the computer shuts down or sleeps, she loses her station. A Raspberry Pi is ideal (low power, silent). |
| **Python 3.9 or later** | nothing else: Mother station only uses Python's standard library |
| *Optional:* the **cryptography** module | only for encrypted automatic backups to mother-hub (`sudo apt install python3-cryptography` on Raspberry Pi OS, `python3 -m pip install cryptography` elsewhere); installed by `deploy/install.sh` |
| **The same local network** | the computer and the Mother must be on the same router (Wi-Fi or cable for the computer, Ethernet cable for the Mother) |
| **A fixed IP address** for the computer | reserve it in your router ("static DHCP lease" or "address reservation"). The Mother remembers her server's address: if it changes, she can no longer find the station. |
| **Port 80 free** | a Mother always calls port 80 of her server |
| **A web browser** | for the dashboard, on the computer, a tablet or a phone on the same network |

### Which machine?

| Machine | For | Notes |
|---|---|---|
| **Raspberry Pi** (3, 4, 5 or Zero 2 W) | **everyday use** | automatic installation (a service that starts by itself), Ethernet port to set up a new or reset Mother |
| **Linux** (Debian, Ubuntu…) | a server or mini PC that is always on | same installer as the Pi, without the setup port |
| **macOS** | trying it out, development | the computer must not go to sleep |
| **Windows** | trying it out | not tested by the project yet: feedback welcome |

### Get Mother station

With git:

```bash
git clone https://github.com/oportier/mother-station.git
cd mother-station
```

Without git, download the repository's ZIP archive ("Code" then "Download ZIP" on GitHub), unzip it and
open a terminal in the `mother-station` folder.

### Get the sounds and animations (recommended)

Mother station ships **no sounds**: the original files belong to their authors. A Mother that kept hers
does not need them; a **new or reset** Mother stays silent without them, and the dashboard cannot play
them. They are published by the [freemother](https://github.com/ccarlo64/freemother) project; download
them yourself, under your own responsibility, into the `mother-station` folder:

```bash
curl -L -o sound_e_animation.zip https://raw.githubusercontent.com/ccarlo64/freemother/d5ffdec4078525f90d4be4db868c2b4c1b7a1f9e/ver_11/sound_e_animation.zip
unzip sound_e_animation.zip
```

The `sound_e_animation` folder this creates is never sent to git. Checking the archive and details:
[docs/library.md](docs/library.md).

## 2. Raspberry Pi (recommended)

Tested target: **Raspberry Pi OS Bookworm** (Lite is enough), the Pi connected to the router over
**Wi-Fi** (`wlan0`). Its **Ethernet** port (`eth0`) stays free to set up new Mothers.

### 2.1 Prepare the Pi

1. With **Raspberry Pi Imager**, write Raspberry Pi OS Lite to the micro-SD card. In the Imager's
   settings, choose a name (e.g. `mother`), a user and password, your Wi-Fi, and enable **SSH**.
2. Start the Pi and find its address in your router's list of devices.
3. **Reserve that address** for the Pi in the router (e.g. `192.168.0.10`).
4. Connect to the Pi from your computer:

   ```bash
   ssh user@mother.local      # or ssh user@192.168.0.10
   sudo apt update && sudo apt install -y git
   ```

### 2.2 Install

```bash
git clone https://github.com/oportier/mother-station.git
cd mother-station
curl -L -o sound_e_animation.zip https://raw.githubusercontent.com/ccarlo64/freemother/d5ffdec4078525f90d4be4db868c2b4c1b7a1f9e/ver_11/sound_e_animation.zip
unzip sound_e_animation.zip
sudo bash deploy/install.sh --address 192.168.0.10 --library sound_e_animation
```

The installer:

- installs Python, `dnsmasq` and `nftables` if needed;
- copies the program to `/opt/mother-station` and keeps data in `/var/lib/mother-station`;
- writes the settings to `/etc/mother-station/config.toml`;
- copies the sounds and animations (`--library`) to `/var/lib/mother-station/library`;
- prepares the **setup port** on `eth0` (network `192.168.50.x`) for new Mothers;
- creates and starts the `mother-station` service, which starts again with the Pi;
- asks for the **password** of the web interface.

Useful options:

| Option | Purpose |
|---|---|
| `--address IP` | the Pi's address on your network (required) |
| `--lan-if IF` | interface connected to the router (default `wlan0`; `eth0` if the Pi uses a cable) |
| `--setup-if IF` | setup port for Mothers (default `eth0`); `none` to go without, required when the Pi reaches the router through `eth0` |
| `--library DIR` | your sound and animation library (see [docs/library.md](docs/library.md), which gives the command to download the original one) |
| `--data DIR` | take over the data of another station (see "Moving a station") |
| `--rfxcom PORT` | RFXCOM 433 MHz radio receiver: `auto` or its port (see "433 MHz radio sensors") |
| `--import DIR` | import data from the 2026 prototype (`mother.db`, `applications.json`) |
| `--port N` | the Mothers' port, plain HTTP (default 80; another port is given to the Mother with mother-rebirth: `--to ADDRESS:PORT`) |
| `--https-port N` | web interface in https on this port, e.g. 443 (see "Web interface in https") |

### 2.3 Day to day

```bash
sudo systemctl status mother-station          # service status
sudo journalctl -u mother-station -f          # live log
sudo systemctl restart mother-station         # after editing config.toml
```

**Update**: `cd mother-station && git pull && sudo bash deploy/install.sh --address 192.168.0.10`.
Your settings (`config.toml`), data and sound library are kept: no need to give `--library` or `--data`
again.

**Back up**: copy the `/var/lib/mother-station` folder (database and password).

**Uninstall**: `sudo bash deploy/uninstall.sh` (add `--purge` to delete the data too).

## 3. Linux (Debian, Ubuntu and derivatives)

The Pi installer works on any distribution with `apt` and `systemd`. Without a setup port,
NetworkManager is not needed:

```bash
ip -br addr                                   # find the interface connected to the router (eth0, enp3s0, wlan0…)
sudo bash deploy/install.sh --address 192.168.0.10 --lan-if enp3s0 --setup-if none --library sound_e_animation
```

Tested on an Ubuntu mini PC and on an Intel Compute Stick running Debian 13:

- **No SSH server** after a desktop installation: `sudo apt install -y openssh-server`, then connect from
  your computer (`ssh user@address`), where copy and paste work.
- **Wi-Fi only computer**: give its Wi-Fi interface (`--lan-if wlp2s0`, name shown by `ip -br addr`) and
  turn Wi-Fi power saving off, which makes the Mother's connection unstable. With NetworkManager:
  `nmcli connection modify "NETWORK_NAME" 802-11-wireless.powersave 2`.
- **A third-party repository in error** (`apt-get update` failing on a PPA) no longer stops the
  installation: it goes on with a warning.

On other distributions (Fedora, Arch…), run the station by hand (see the macOS section, the commands
are the same), or adapt `deploy/mother-station.service`: it allows port 80 without root
(`CAP_NET_BIND_SERVICE`).

If a firewall is active, open port 80 **to your local network only**, for example
`sudo ufw allow from 192.168.0.0/24 to any port 80 proto tcp`.

### Moving a station (from a Mac to a Pi or a mini PC)

1. Simplest: give the new computer **the same address** as the old one, reserved in the router; the
   Mother has nothing to learn. Otherwise, on the old computer, restart the station with the **new
   address** so the Mother remembers it (`MOTHER_STATION_PUBLIC_ADDRESS=192.168.0.20`), wait for her to
   reconnect, then **stop the station** (Ctrl+C) and do not start it again.
2. Pack the program, the data and the sound library:
   `bash deploy/pack.sh --data ./data --library ./sound_e_animation` (the personal messages of
   `data/sounds` go with the data)
3. Copy `mother-station-pack.tgz` to the new computer, then:
   ```bash
   tar -xzf mother-station-pack.tgz && cd mother-station
   sudo bash deploy/install.sh --address 192.168.0.20 --lan-if enp3s0 --setup-if none \
     --data pack/data --library pack/library
   ```
4. Plug the Mother into the router: she calls the new address directly. The web password, Cookies,
   Apps and history come along.

### 433 MHz radio sensors (RFXCOM receiver)

An RFXCOM RFXtrx433E receiver plugged into the station's USB lets it hear Oregon sensors (temperature, humidity, pressure) and OWL transmitters (power use). On Linux, when installing or updating:

```bash
sudo bash deploy/install.sh --address 192.168.0.10 … --rfxcom auto
```

`auto` finds the receiver; you can also give its port (`/dev/ttyUSB0`). The installer gives the service access to USB serial ports only. On a Mac, add `rfxcom_port = "/dev/cu.usbserial-…"` to `config.toml` (the name `ls /dev/cu.usbserial-*` gives), then restart the station.

Then: **My things › Search for a Cookie**. Sensors in range show there with their measures; "Add" makes one a station object, to which you give an App (Temperature, Humidity, Barometer, Electricity). An Oregon sensor changes its id when its batteries are changed: add it again.

## 4. macOS

### 4.1 Requirements

1. Open **Terminal** and check Python: `python3 --version` (3.9 or later). If it is missing, install it
   from [python.org](https://www.python.org/downloads/macos/), with [Homebrew](https://brew.sh)
   (`brew install python`) or with Apple's developer tools (`xcode-select --install`).
2. **Reserve the Mac's address** in your router (System Settings > Network shows it).
3. **Prevent sleep** while the station runs: System Settings > Lock Screen (or Energy Saver), or start
   the station with `caffeinate -s` (see below).

### 4.2 Settings

Create a `config.toml` file in the `mother-station` folder. The station reads it at startup, and git
ignores it:

```toml
# Local settings of Mother station
data_dir = "./data"
# Address Mothers must remember (the Mac's). Empty: the Mother keeps her own.
public_address = "192.168.0.10"
# Sounds and animations, downloaded as shown in section 1 (see docs/library.md)
library_dir = "./sound_e_animation"
```

### 4.3 Run

```bash
cd mother-station
python3 -m mother_station passwd          # once: password of the web interface
python3 -m mother_station serve           # Ctrl+C to stop
```

Then open `http://localhost/` on the Mac, or `http://192.168.0.10/` from another device.

- Since macOS 10.14, port 80 no longer needs administrator rights. If you get `Permission denied`,
  run `sudo python3 -m mother_station serve`.
- On the first run, macOS may ask to **allow incoming connections** for Python: accept, or the Mother
  will not reach the station.
- To keep the Mac awake while the station runs: `caffeinate -s python3 -m mother_station serve`.

## 5. Windows

> Mother station has not been tested on Windows yet. It only uses Python, so it should work; please
> report any problem.

### 5.1 Requirements

1. Install Python from [python.org](https://www.python.org/downloads/windows/) and tick
   **"Add python.exe to PATH"**. Check in PowerShell: `py --version` (3.9 or later).
2. **Reserve the PC's address** in your router (`ipconfig` shows the current IPv4 address).
3. Check that **port 80 is free**: `netstat -ano | findstr ":80 "` must show nothing in the `LISTENING`
   state. Otherwise another program uses it (IIS, Skype, a web server…): stop it.
4. Set **power options** so that the PC does not sleep (Settings > System > Power).

### 5.2 Settings and run

Create `config.toml` in the `mother-station` folder as for macOS (section 4.2), then in PowerShell:

```powershell
cd mother-station
py -m mother_station passwd          # once: password of the web interface
py -m mother_station serve           # Ctrl+C to stop
```

On the first run, **Windows Firewall** asks to allow Python: tick **Private networks** only. Then open
`http://localhost/`.

## 6. First start

1. Open the dashboard and sign in with your password.
2. No Mother plugged in yet? Try a **simulated Mother** with four Cookies, in a second terminal:

   ```bash
   python3 -m mother_station simulate --speed 10
   ```

3. Give your Mother and Cookies a nickname (My things), then install applications on your Cookies
   (Applications page).

### Choosing the port (development)

To develop or try it out, the station can listen on a port other than 80. A real Mother calls port 80
unless she was given another one with mother-rebirth (`--to ADDRESS:PORT`, verified with 8080); the
browser and the simulated Mother find the station on any port.

```bash
python3 -m mother_station serve --port 8080          # then http://localhost:8080/
python3 -m mother_station simulate --port 8080 --speed 10   # without --port: config.toml's, else 80
```

The port can be set in three places, the first one winning:

| Where | Example |
|---|---|
| command option | `serve --port 8080` (and `--host 127.0.0.1` to listen on this computer only) |
| environment variable | `MOTHER_STATION_PORT=8080` (Windows: `$env:MOTHER_STATION_PORT=8080`) |
| `config.toml` | `port = 8080` |

At startup, the log shows the dashboard address (`Dashboard: http://localhost:8080/`). If the port is
already taken, the station says so and stops. mother-hub uses port 8000 in development.

### Web interface in https (to record messages with the microphone)

Browsers only open the microphone on an https page (or on `http://localhost`). The station can serve
its interface in https on a second port, while the Mothers stay on plain HTTP on theirs (their firmware
knows no encryption). In `config.toml`:

```toml
port = 80          # the Mothers (HTTP)
https_port = 443   # the web interface (https)
```

Then `sudo systemctl restart mother-station` (or `--https-port 443` when installing).

- A browser opening `http://station/` is sent to `https://station/`; the Mothers are not affected.
- With nothing else set, the station makes its own certificate (in `data_dir/tls/`) for its name,
  `localhost` and its addresses; it is made again when the address changes. The browser warns once
  ("connection is not private"): accept it for this address. To check it is your station's, compare
  its SHA-256 fingerprint with the one in the log (`https certificate …, SHA-256 fingerprint …`).
- For a certificate trusted without warning (your own authority, or `tailscale cert` when the station
  is on Tailscale): `tls_cert = "/path/station.crt"` and `tls_key = "/path/station.key"`.
- Needs `python3-cryptography` (installed by `install.sh`) or the `openssl` command.

## 7. Moving your Mother to the station

A Mother remembers her server's address (`serverUrl`). Two cases:

- **Your Mother already uses a local server** (an earlier prototype, for example): give the station
  **the same IP address**. The Mother reconnects by herself. When `public_address` is set, the station
  then confirms that address to her.
- **Your Mother is new or has been reset**: she looks for `in.sen.se`, which no longer exists.
  - On a **Raspberry Pi** installed with its setup port: plug the Mother into the Pi's Ethernet port,
    open `http://<Pi address>/setup` and follow the steps. The station answers her lookup and gives her
    its address on your network. Then plug the Mother back into your router. `public_address` must be
    set (the installer does it with `--address`).
  - On **macOS or Linux without a setup port**, use [mother-rebirth](https://github.com/oportier/mother-rebirth),
    a small standalone program: plug the Mother into an Ethernet port of the computer (a USB-Ethernet
    adapter works), then run `sudo python3 mother_rebirth.py --to 192.168.0.10` with your station's
    address. It gives her that address, checks that she calls it, then tells you to plug her back into
    the router. A DNS setting in your router is not enough: the Mother queries Google's DNS (8.8.8.8)
    directly.
  - mother-rebirth also helps when the station **changes address** and the old one is gone: it reads off
    the cable the address the Mother calls and gives her the new one.

**Do not reset a Mother that works.** A reset Mother has lost her sounds and animations: the station
sends them back at her first connection (one to three minutes, "Starting" on the dashboard), **provided
it has a library** (`library_dir`, section 1); otherwise she stays silent.

## 8. Backup and mother-hub

Administration › **Backup**:

- **Download the configuration**: a JSON file with your settings (Cookies, Apps and alerts, alarms, the
  Mother's look). **Restore from a file** puts them back; the history is kept.
- **mother-hub**: its address is set in `config.toml` (`hub_url = "https://…"`), not typed in the
  interface. In mother-hub, "My stations › Link a station" shows a key; paste it here, check the
  account shown, then confirm. The station calls mother-hub (https), no port to open. "Unlink" here, or
  "Revoke" in mother-hub, ends the link.
- **https required** to mother-hub. The certificate is checked against the system's authorities. In
  development, mother-hub (Docker) makes its own certificate in `mother-hub/docker/certs/hub.crt`: give it
  to the station in `config.toml` (`hub_ca_file = "../mother-hub/docker/certs/hub.crt"`) and set
  `hub_url = "https://localhost:8443"`. Plain http is only accepted with `hub_allow_http = true`, on the local
  network.
- **Encrypted automatic backup**: choose a passphrase; every night the station encrypts its
  configuration and sends it to mother-hub, which cannot read it. To read it: "Decrypt and download" in
  mother-hub with the same passphrase, then "Restore from a file".

## 9. Common problems

| Symptom | What to check |
|---|---|
| `Address already in use` | another program uses port 80 (an earlier server, a web server). Stop it or change `port`. |
| `Permission denied` on port 80 | Linux: use the service (`install.sh`) or `sudo`. Older macOS: `sudo`. |
| `SyntaxError` or an error at startup | Python too old: check `python3 --version` (3.9 or later). |
| The Mother does not connect | same network? station's IP address unchanged? port 80 open in the firewall? Check the Console (Administration menu) and the log `data/mother-station.log`. |
| The Mother keeps disconnecting | the computer goes to sleep, or its IP address changed: reserve it in the router. |
| Cookies do not show up | shake them near the Mother; a Cookie with a flat battery or too far away stays silent. |
| No sound in the browser | click once in the page (a browser rule) and check `library_dir`. |
| Forgotten password | `python3 -m mother_station passwd`; on the Pi: `sudo -u mother-station env PYTHONPATH=/opt/mother-station python3 -m mother_station --config /etc/mother-station/config.toml passwd` |

## Security

- Keep the station **on your local network**: do not forward a port to it from the Internet. For
  remote access, use a VPN (Tailscale, WireGuard).
- The Mother talks without encryption and cannot check the server's identity: this is a limit of the
  hardware. Your local network must remain trusted.
