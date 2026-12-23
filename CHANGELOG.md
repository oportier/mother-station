# Changelog

## 0.1.0 (unreleased)

First version, written from scratch.

- Web interface in https on a second port (`https_port`, e.g. 443; `install.sh --https-port 443`), for the browser's microphone ("My messages"). The Mothers stay on plain HTTP on `port` (websocket and library); a browser opening the plain port is sent to https. Without `tls_cert`/`tls_key`, the station makes its own self-signed certificate in `data_dir/tls/` for its name, `localhost` and its addresses (made again when they change; python3-cryptography, or openssl); its SHA-256 fingerprint is written in the log. The session cookie is `Secure` in https. 7 tests
- Barometer App, forecasting: the Zambretti method (as on weather consoles) gives a forecast from the sea-level pressure and its 3-hour trend, shown as a pictogram (sunny, partly cloudy, cloudy, rain, stormy) with a sentence ("Fairly fine, improving"), the sea-level pressure and a trend arrow; the forecast byte of Oregon weather stations is stored and shown beside it when the sensor sends one. Settings: the home's altitude, found from the town's name at Open-Meteo by the browser when asked (only the name leaves; it can be corrected), and the floor. New "Storm likely" alert when the pressure falls 6 hPa or more in 3 hours. Humidity and Barometer tiles have their 24-hour curve, and the history shows humidity, pressure or power. Each radio sensor only offers the Apps of the measures it sends
- 433 MHz radio sensors through an RFXCOM RFXtrx433(E) receiver (`rfxcom_port` setting, `install.sh --rfxcom auto`): Oregon thermometers and weather stations (THN132N, BTHGN129…) and OWL energy meters show in "Search for a Cookie" with their measures, and become station objects once added ("Radio sensor", 433 MHz tag). New Apps for them: Humidity (comfort range 30–70 %), Barometer (pressure and 3-hour trend) and Electricity (power now, kWh since midnight); Temperature and Fridge work on them too. Movement Apps are offered to Cookies only, the measure Apps to sensors only. The receiver is reopened every 30 s when unplugged; a sensor's measures are stored at most every 2 minutes (1 minute for energy)
- Outages greyed out in the charts (tile and history): periods when the station was stopped, or heard no Mother, are recorded (and read back once from the station log), as data may be missing there; hovering a grey zone gives its dates
- Mother drawer reorganised: her look beside her drawing, then full-width bands for "Sounds" (with "My messages") and "Alarms"
- "Starting · 12/31" state of the Mother while she downloads her sounds after a library update: "Play", "Stop" and the alarm test are greyed out, and the station refuses sounds until she has them all
- "My messages": "Import a file" (wav, mp3, m4a…, converted by the browser, cut at 15 s; works without https) and a button to download each message as WAV
- "My messages": a message shows "On the Mother" only once the Mother has downloaded her whole library (followed file by file, "Sync: 12 / 31 files"), "Syncing" until then, with a notice when it is done. "Play" and "Stop" are greyed out while the Mother is disconnected
- Custom sound names are limited to 12 characters: a 15-character name stopped the Mother in the middle of her library download
- Notices (toasts) now show above an open dialog or drawer; they used to stay hidden behind it
- "My messages" in the Mother's drawer: record a message with the microphone (15 s at most; https or localhost), listen to it, keep it, then "Send to the Mother". The browser converts it to the Mother's format (WAV 16 kHz, mono, 16-bit), trims the silences and levels it; sent messages then appear in every sound list (alarms, alerts)
- The mouth no longer turns red again after a sound played from the dashboard in night mode (or with a chosen mouth colour): the light is sent again once the sound is over. The station log now records library downloads and unknown paths
- Experimental: custom sounds. WAV files (16 kHz, mono, 16-bit) put in `<data_dir>/sounds` are published to the Mother with the `sound_library` command: the station offers a new library version with all the original sounds plus the custom ones, asks the Mother to reconnect, then lets them be played like the others; `remove` takes one out again
- Dashboard: the Mother is now a one-line summary (night mode, volume, next alarm); her settings (eyes, mouth, night mode, volume, sounds, alarms) open in a drawer on the right
- Cookie mode tag ("Object", "Pedometer" or "Unknown") on each Cookie in "My things" and in its settings, read from its latest movement (gestures sent live, or a summary every 5 minutes)
- Moving a station to another computer: `deploy/pack.sh` packs the program, the data and the sound library; `install.sh --data` takes the data over. The installer now names Debian 12 or later as supported
- Coffee App: a coffee is detected from the machine's vibrations (4 or more of 15 s or longer within a minute, measured on a bean machine), "Coffee detected" alert with a sound of your choice or none, water tank (10 coffees by default) and bean hopper (15 coffees by default) counters set in the App, "Out of water" and "Out of beans" alerts, "Water filled" and "Beans filled" buttons on the tile (`coffee_refill` command)
- "Coming back" alert (Presence App): the place is chosen per App, home, office or a place named in a text field ("Léa est de retour à l'atelier"); the Presence tile follows that place ("Paul est au bureau", "n'est pas au bureau")
- Only the Cookies added on purpose ("Search for a Cookie" in My things: shake it, then Add) are followed by the station; others in range (a neighbour's, another station's) are ignored and nothing about them is stored. "Remove from the station" in a Cookie's settings. Schema 4: unnamed Cookies without any App, heard before, are forgotten
- Walk App (Cookie in activity mode): steps, distance and active time per day from the 5-minute summaries, daily goal chosen at install (10,000 by default), calibration and step length in the App settings, week chart with totals, "goal reached" alert with the `walk` sound
- Door: 7-day dial in the history (one ring per day, openings, presence at home from the Presence Apps), tile and alert "door opened while nobody is home" (allowed in night mode)
- mother-hub: the station is identified by its Mother (`station.mother`, one Mother per station); pairing a new installation with the same Mother takes the station over with its backups; check-in is a single `PUT /api/station`
- A Mother connection lost with the network (Mac leaving the Wi-Fi, `Errno 49`) is a plain disconnection, not an error trace
- A connection silent for 5 minutes is closed, and a Mother that reconnects replaces her previous (half-open) connection
- Mother protocol (firmware 414): login, registration, state, libraries, time, events
- Dashboard with Cookie applications, history charts, the Mother's look, sounds and alarms
- Installations: an application installed on a Cookie is one dashboard tile, in the Cookie's colour, with its own title, Cookie, alert thresholds and destinations, and pause (each application once per Cookie); the version-2 data migrates automatically
- Alerts page: general alerts (Mother, batteries, silent Cookies) set station-wide, a summary of each installation's alerts
- mother-hub's address is a setting (`hub_url` in `config.toml`), shown but not typed in the interface
- One Mother per station: another Mother is refused, "Set up a Mother" only shows while none is installed, "Remove this Mother" in her settings; in mother-hub the station and its Mother take the Mother's name from the station
- mother-hub over https only (certificate always verified; `hub_ca_file` to trust mother-hub's development certificate; plain http only with `hub_allow_http`, on the local network)
- Backup page (Administration): download the configuration as JSON, restore it (events kept)
- mother-hub link: pairing with a one-time key and a confirmation on the station, check-in every 15 minutes, unlink; encrypted automatic backups every night (PBKDF2-SHA256 + AES-256-GCM, the passphrase never leaves the station, optional `cryptography` module)
- `serve --port` and `--host` (before environment variables and `config.toml`), dashboard address in the log, clear message when the port is taken; `simulate` uses the station's port by default
- Installation guide `INSTALL.md` / `INSTALL.fr.md`: requirements and steps for Raspberry Pi, Linux, macOS and Windows, moving a Mother to the station, common problems
- Sound ids `ah`, `hum` and `mmm`, the names the Mother knows (checked on a real Mother); the library files keep their original names `ahh.wav`, `um.wav`, `mm.wav`
- Sounds: library folders per version (as in the original package), 🎧 listen in the browser (sounds, alarms, alerts), a sound chosen per alert, played by the Mother and by the browser; browser alerts shown in the page when system notifications are unavailable (http); optional `config.toml` in the working folder
- "My things" view, Mother setup page, console
- Password-protected interface, French and English
- Simulated Mother for development, test suite
- Raspberry Pi installer with a setup port for blank Mothers
- Import of the 2026 prototype data
