# Station ↔ cloud service link (draft v0)

Status: **draft**, not implemented. Mother station works fully without any cloud service. This page
defines how a station may, if its owner chooses, connect to an online service that offers extra
features (remote access, notifications, scenarios, AI, voice).

## Principles

1. **Local first.** Every local feature keeps working when the link is off or the service is down.
2. **Opt-in, per feature.** The owner turns on each service. The station only sends what that
   service needs. Raw history stays on the station unless the owner chooses otherwise.
3. **Outbound only.** The station opens the connection (WebSocket over TLS). No port is opened on the
   home router.
4. **Whitelisted commands.** The service can only ask for the commands listed below, the same ones the
   local interface uses. No raw protocol messages, no code, no file access.
5. **Revocable.** The owner can unpair the station at any time, from either side.

## Pairing

1. In the station's interface, the owner chooses "Connect to a service" and enters the service URL.
2. The station shows a short code (or QR code) valid for 10 minutes.
3. The owner enters it in their account on the service. The service returns a **station token**
   (random, 256 bits) that the station stores in its data folder.
4. Each connection authenticates with that token. The service stores only its hash.

## Connection

`wss://<service>/station/v0`, header `Authorization: Bearer <station token>`.
Messages are JSON objects `{"type": ..., "id": ..., ...}`. Either side may close; the station
reconnects with exponential backoff (5 s to 10 min).

## Station → service

| type | sent when | content |
|---|---|---|
| `hello` | on connect | station version, enabled services, list of cookies (id, app, names if shared) |
| `event` | for enabled services only | `{node, kind, value, ts}`, where `kind` is a derived event (`opened`, `temperature`, `battery_low`, `silent`…), not raw frames |
| `status` | on request or change | Mother connected, look, alarms |
| `result` | answer to a command | `{id, ok, error?}` |

## Service → station

| type | content |
|---|---|
| `command` | `{id, name, args}` with `name` in: `set_eyes`, `set_mouth`, `set_night`, `set_volume`, `play_sound`, `stop`, `test_alarm`, `set_alarms`, `set_cookie` |
| `notify` | a message to display on the local dashboard |

Commands are checked by the station exactly as local ones (same validation, same limits).

## Open questions

- Hosted mode (a Mother connecting to the service directly, without a station) uses the Mother
  protocol itself, which is unencrypted; it is out of scope for this document.
- Rate limits, audit log of remote commands visible on the station.
