# Mother station

*[Version française](README.fr.md)*

Bring your **Sen.se Mother** and her **Motion Cookies** back to life, at home, without the defunct
Sen.se cloud.

Mother station is a small server for a Raspberry Pi (or any computer with Python 3.9+). The Mother
connects to it instead of `in.sen.se`; you get a dashboard on your home network.

- Live Cookie cards: room temperature, fridge, door, medication, plants, coffee, activity,
  intrusion alarm, presence, watched object
- History charts (24 h, 7 days, 30 days)
- The Mother's look: eye colour, mouth colour or off, night mode, volume
- Sounds and alarms, with repeat days
- Alerts (fridge opened or too warm, low battery, silent Cookie, medication, plants, intrusion…) sent to the Mother's eyes, the dashboard, the browser or your phone (ntfy)
- Setting up a new or factory-reset Mother, from the Pi's Ethernet port
- French and English interface, password-protected
- Configuration backup (file), link with mother-hub and end-to-end encrypted automatic backups
  (optional `cryptography` module)
- No required dependency beyond Python's standard library

> Mother station is an independent project, not affiliated with or endorsed by Sen.se.
> "Mother" and "Sen.se" are trademarks of their owners.

## Quick start (any computer)

Full guide, with the requirements for Raspberry Pi, Linux, macOS and Windows: [INSTALL.md](INSTALL.md).

```bash
git clone https://github.com/oportier/mother-station.git
cd mother-station
python3 -m mother_station passwd                  # choose the web interface password
python3 -m mother_station serve --port 8080       # then open http://localhost:8080/
```

No Mother at hand? Run a simulated one with four Cookies in another terminal:

```bash
python3 -m mother_station simulate --port 8080 --speed 10
```

A real Mother calls port 80: run the station without `--port` (port 80 by default, `sudo` if the system
requires it), or install it on a Raspberry Pi. The port can also be set in `config.toml` (`port = 8080`):
see [INSTALL.md](INSTALL.md).

## Raspberry Pi

Tested target: Raspberry Pi OS Bookworm, Pi connected to your router over Wi-Fi (`wlan0`), its
Ethernet port (`eth0`) free for setting up Mothers.

```bash
git clone https://github.com/oportier/mother-station.git
cd mother-station
sudo bash deploy/install.sh --address 192.168.0.10
```

`--address` is the Pi's address on your home network: reserve it in your router. The installer
creates a `mother-station` service, a settings file `/etc/mother-station/config.toml`, and asks for
the web interface password.

Options: `--import DIR` (data from the 2026 prototype), `--library DIR` (your own sound library; [docs/library.md](docs/library.md)
shows how to download the original one), `--setup-if none` (no setup port), `--lan-if`, `--port`.
Uninstall: `sudo bash deploy/uninstall.sh` (add `--purge` to delete the data).

### Moving a Mother to the station

- **A Mother already using another server** keeps the address she stored. Give the station that
  address (reserve the same IP for the Pi), or let the old server send the new one first.
- **A new or factory-reset Mother**: plug her into the Pi's Ethernet port and open `/setup`. The
  station answers her `in.sen.se` lookup, gives her its home address, and she is ready to move to
  your router.

## Settings

`config.toml` (or `MOTHER_STATION_<NAME>` environment variables):

| key | default | |
|---|---|---|
| `host` / `port` | `0.0.0.0` / `80` | where the server listens |
| `public_address` | *(empty)* | address Mothers must remember; empty = do not change it |
| `data_dir` | `./data` | database, password, log |
| `library_dir` | *(none)* | sound/animation library for reset Mothers |
| `setup_network_prefix` / `setup_address` | `192.168.50.` / `192.168.50.1` | setup network |
| `default_language` | `fr` | `fr` or `en` |

## Development

```bash
python3 -m unittest discover -s tests -v
```

Layout: `mother_station/` (protocol, store, hub, apps, server, simulator), `mother_station/web/`
(interface), `deploy/` (Raspberry Pi), `docs/` ([protocol](docs/protocol.md),
[library](docs/library.md), [cloud link draft](docs/cloud-api.md)).

## Security

- The web interface needs a password. Keep the station on your home network: **do not open a port
  on your router**. For remote access use a VPN such as Tailscale or WireGuard.
- The Mother itself speaks unencrypted WebSocket and cannot authenticate the server: this is how the
  hardware works.

## Acknowledgements

The protocol was understood from our own network captures, with the help of earlier public work by
the [Nabaztag forum](https://nabaztag.forumactif.fr/t15361-free-mother) community (notably carlo64's 2018
[freemother](https://github.com/ccarlo64/freemother) project). Mother station does not
reuse that project's code.

## Licence

[MIT](LICENSE). Icons: [Lucide](https://lucide.dev) (ISC), see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
