# The Mother protocol

This page describes what we observed between a Sen.se Mother (firmware 414) and a server. It is
interoperability documentation, written from our own captures and tests. Points that are still
hypotheses are marked as such.

## Network

- On power-up the Mother gets an address by DHCP, then resolves `in.sen.se` **by querying 8.8.8.8
  directly** (the DNS server from DHCP is ignored). It also resolves `pool.ntp.org` the same way.
- It opens a TCP connection to port 80 and sends a WebSocket upgrade:
  `GET /websocket`, `Host: in.sen.se`, `Sec-WebSocket-Version: 8`, always the same key.
- Its own frames are text frames, **masked with an all-zero key**, and always use the 16-bit length
  form (`81 FE LL LL 00 00 00 00 …`), even for short messages. It reads standard unmasked server frames.
- The Mother exposes no listening port.
- Once a server has sent `serverUrl` in a `state` message, the Mother **stores it** and connects to
  that address directly after a reboot, without the `in.sen.se` lookup. A host name works too.

## Messages

All messages are JSON objects with `resource`, `method` and usually `body`. Messages from the server
that target a Mother carry `"type": "gateway"` and `"auth": "<serial>"`. The serial is `MO` followed
by the MAC address without separators (`MO0004A3FF1234`).

| # | Mother sends | Server answers |
|---|---|---|
| 1 | `auth` post, body `{"serial", "firmware"}` | `login` **get**, body `{"token": "<32 chars>"}` |
| 2 | `login` post, body `{"encToken": "<40 hex>"}` | `login` post, body `{"status": 200}` |
| 3 | `registration` get | the plain text `Asking for registration state`, then `registration` post, body `1` |
| 4 | `planning` get, then `state` get | `state` post (see below) |
| 5 | `library/resident` get, body `{"version"}` | `library/resident` post, body `{"version": 103, "collection": [...]}` |
| 6 | `library/sound` get, body `{"version"}` | `library/sound` post, body `{"version": 102, "collection": [...]}` |
| 7 | `time` get (repeated, keep-alive) | `time` post, body = Unix time in seconds. **Without an answer the Mother disconnects.** |
| 8 | `events` post, body = list of events | `"\n"` for each presence event with value `1` |

Notes:
- The token used by the station (`hn3m…lpbn`) is a value known to work. The station does not check
  `encToken` (probably a hash of the token with a device secret). Whether any token works is untested.
- Without an answer to `auth`, the Mother waits about 93 s, closes, and retries 9 s later.

### `state`

```json
{"resource": "state", "method": "post", "type": "gateway", "auth": "MO…",
 "body": {"stateFrequency": 180, "smileLed": "255,0,0", "leftLed": "0,255,0", "rightLed": "0,255,0",
          "rfPower": 100, "maxConn": 24, "soundLevel": 30, "serverUrl": "192.168.0.10", "serverPort": 80}}
```

- `leftLed` / `rightLed`: eye colours `"R,G,B"` (0–255), applied immediately. A partial `state`
  with only some keys is accepted.
- `smileLed` is **ignored**: the mouth is driven by the Mother's idle animation (red smile).
- `soundLevel`: global volume, 0–100.
- `serverUrl` / `serverPort`: stored in non-volatile memory (see Network). Untested: a port other than 80.
- Seen in the firmware but untested: `temperatureOffset`, `temperatureFrequency`.

### Libraries (sounds and animations)

A Mother that already holds its files asks with versions 103 / 102: answer with an empty collection.
A factory-reset Mother asks with version `"0"`: the collection lists files to download over HTTP:

```json
{"url": "192.168.50.1:80/library/sound/wakeup.wav", "flash": 1, "id": "wakeup"}
```

The URL has no scheme. Sounds are WAV, 16 kHz, mono. Animations are JSON. See [library.md](library.md).

### Animations (server → Mother)

```json
{"resource": "animation", "method": "post", "type": "gateway", "auth": "MO…",
 "body": [{"type": "light", "repetition": 0, "probability": 100,
           "sequence": [{"leftEye": "0,255,0", "rightEye": "0,255,0", "smile": "0,0,0",
                         "transition": "fade", "transitionDuration": 1000, "finalDuration": 900000}]}]}
```

- A long `light` animation is the only way found to change or switch off the mouth. It must be
  re-sent before it ends (the station re-sends every 14 minutes and at each reconnection).
- Colours must be explicit: the firmware's "configured colour" placeholder turns the LEDs off when it
  comes from the server.
- `type: "sound"` plays a stored sound: `{"soundId": "wakeup", "soundLevel": 60, ...}`, `repetition` = repeats.
  (Playback on a real Mother is still to be confirmed.)
- Body `"stop"` stops the current animation.
- `mute` with body `1` / `0` exists (seen, little tested).

## Events

```json
{"node": "1A2B3C4D", "feed_type": 5, "signal": "-60", "value": "7113"}
```

| feed_type | meaning | value |
|---|---|---|
| 1 | presence / ping (about every 60 s) | `1` or `2` (meaning of 2 unknown); answer `"\n"` to `1` |
| 2 | battery | millivolts (`3207` = 3.21 V) |
| 3 | movement | `a,b,c`: `a` intensity, `b` always 2, `c` around 1000 (gravity in mg?) |
| 4 | shock / opening | number |
| 5 | temperature | hundredths of °F (`7113` = 71.13 °F = 21.7 °C) |
| 6 | Mother activity | |
| 99 | system | `258`, `1545`, `77x,1` (Cookie firmware?), `512`, `Nb Cookie : N` (no node) |

- `signal` is the radio level in dBm.
- Timestamps sent by Cookies are unreliable: use the reception time.
- The name printed on a Cookie is **not** transmitted; only its 8-hex-digit identifier is.
- Cookies sleep when still and wake on movement. Pedometer mode is not available yet
  (hypothesis: it needs a `profile` sent to the Cookie).

## Things to avoid

- A long press on the Mother's touch area: the firmware contains `#Factory Reset`.
