# Long Night panel protocol v1

`lnbridge` listens on guest port 8080. QEMU forwards it to
`http://127.0.0.1:8091` on the Mac (another guest may use another port).
The public site opens on replay and never sends F. A local live panel can
also send `POST /swap-fixed` to request the fixed build for the next start.

## GET /events

Return HTTP 200 with `Content-Type: text/event-stream; charset=utf-8`,
`Cache-Control: no-store` and `Access-Control-Allow-Origin: *`.
The panel sends no credentials. Flush each frame without buffering.

Each frame has one `event:` line, one `data:` line with a UTF-8 JSON
object, and a blank line. Use LF or CRLF. SSE comment lines are allowed.
A frame is at most 16 KiB. There are no SSE IDs and no resume cursor.

```text
event: hello
data: {"v":1,"boot_id":"guest-boot-7","guest_uname":"QNX example\n"}

event: heartbeat
data: {"v":1}

```

Every object includes `v: 1`. The table lists the fields in addition to
`v`. Fields are required unless marked optional. Integers fit in the
nonnegative JavaScript safe integer range. Text is UTF-8.

| Event | JSON fields |
| --- | --- |
| `hello` | `boot_id`: nonempty string, stable for one bench (a new bench gets a new id, even on the same guest boot). `guest_uname`: verbatim output of guest `uname -a`, including any trailing newline. |
| `breath` | `twin`: `"rt"` or `"aged"`. `seq`: increasing sample integer for that process lifetime. `virtual_ms` for aged or `real_ms` for rt: elapsed application-clock milliseconds since process start, integer. `value`: finite sample amplitude from 0 to 1. |
| `twin` | `twin`: `"rt"` or `"aged"`. `state`: `"ALIVE"`, `"STOPPED"` or `"RESTARTING"`. `pid`: positive integer or null when unavailable. `restarts`: integer, counted per twin since the bench started. `exe_sha256`: lowercase 12-character prefix of that twin's executable SHA-256, or null when unavailable. |
| `fault` | `twin`: `"rt"` or `"aged"`. `defect`: `"table"` or `"wrap"`. `virtual_day`: finite nonnegative number from the recorded failure instant. `receipt_sha256`: normalized event hash from the result footer as 64 lowercase hexadecimal characters, or null while unavailable. Optional `forecast_interval`: `[lower_day, upper_day]`, an ordered pair of finite nonnegative bounds from the forecast for this run. |
| `date` | `guest_date`: verbatim output of `busybox date` in the guest (the QNX 8.0 image has no `date` binary; busybox carries the applet), including any trailing newline. Send every 5 seconds. |
| `watchdog` | `state`: `"UP"` or `"DOWN"`. |
| `heartbeat` | No additional live fields. Send every 400 ms even when the twins are quiet. |

Send `hello` first and exactly once per connection. Then send the current
twin states, latest fault if it exists, date and watchdog state when available.
Follow these with new observations in order. Send STOPPED before reporting
a restart. Report the new PID and incremented restart count when the process
returns. The other twin keeps its own sequence and restart count. Retain
the latest fault across a twin restart. Send the fault again with the hash
when the result footer becomes available.

On a live bench, `receipt_sha256` carries the run's normalized event hash
from warpd's result footer (`normalized_sha256`), the same hash a replay
carries. The bridge sends the fault first with null, then again with the hash once
warpd has written the footer. `forecast_interval` is present only when the
forecast (the bridge's helper running `host/forecast.py` on that run's own
samples up to virtual day 20) finished while the run's log still had no
fail line. The interval is nominal and uncalibrated; a noise-free fill gives
an interval of zero width.

Take the failure instant from the JSONL `fail` event's `vns` and its
`defect` from `detail.reason`. JSONL uses `longnight-evidence/1`. The
separate runner receipt can use `longnight-receipt/1`. Its `log_sha256`
and `normalized_sha256` cover different data. The first hashes the whole
log. The second hashes the normalized events and is the value sent in
`receipt_sha256`. The counted clean control uses `none` with both
defects off. The separate restart experiment can run `ventd-fixed`.

## GET /snapshot.json

Return HTTP 200 with `Content-Type: application/json`, the same CORS and
cache headers, and this object. The fields hold the same payload objects
as the SSE frames. Values come from the current observation; use null for
any missing object. Order `twins` by rt then aged when both are available.

```json
{
  "v": 1,
  "hello": {"v": 1, "boot_id": "guest-boot-7", "guest_uname": "QNX example\n"},
  "twins": [],
  "fault": null,
  "date": null,
  "watchdog": null
}
```

## POST /swap-fixed (the F key)

The F control appears after a live `hello` on the current connection.
Both the page and the bridge must use loopback on the bench machine
(`localhost`, `127.0.0.1` or `[::1]`). A private network bridge can supply
a stream but never gets the token. Only the LIVE state enables the control.

The operator pastes the token from `.private/bench/swap-token` into the
password field. The operator then clicks "Run the fixed build (F)" or
leaves the field and presses F. The panel saves the token only in
`sessionStorage` under `longnight.swapToken`. It sends the token only in
`X-Swap-Token`, never in a URL. An empty field omits the header.

With `--wait-for-f SECONDS`, the bench waits for that press once both
copies are ALIVE. It stops waiting when warpd records the request, the
aged copy fails or the wait ends. In the default mode the bench sends
the request itself. The bench makes a fresh token for each run. It
removes the gitignored file on the Mac and the guest copy in the root-only
folder `/root/.ln-<bench folder name>` at teardown.

### CORS preflight

Before a cross-origin POST with `X-Swap-Token`, the browser asks permission
with `OPTIONS /swap-fixed`. This preflight carries no token and never runs
`warpctl`. The bridge returns 204 only through the host's forward, with
`Origin` set to `http://127.0.0.1` or `http://localhost` (any port) and
`Access-Control-Request-Method: POST`. The reply names the page's origin
in `Access-Control-Allow-Origin` (never `*`) and includes
`Access-Control-Allow-Methods: POST`, `Access-Control-Allow-Headers: X-Swap-Token`
and `Vary: Origin`. A failed preflight check returns 403 without CORS
headers. The browser then drops the POST. Other paths return 400 for OPTIONS.

### Request and answer

The POST has no body (`Content-Length` absent or 0). The bridge checks
the POST independently. It requires the host's forward (peer `10.0.2.2`
under QEMU user networking) and the current bench token. If present,
`Origin` must match the same origin rules as the preflight.

One request runs at a time. The bridge runs `warpctl swap-fixed` outside
the aged group. warpd records the choice without changing the running
copy. When SLM restarts the aged copy, the start script reads the choice
and launches `ventd-fixed`.

The bridge reports a completed command as
`{"v":1,"swap":"fixed","warpctl_exit":N,"message":"..."}`.
The panel substitutes the recorded day for X and the refusal reason for R.

| Bridge answer | Panel text |
| --- | --- |
| 200, exit 0 | Requested at virtual day X. The aged copy's next start runs the fixed build. |
| 403, token | Refused: no token, or a wrong one. |
| 403, peer | Refused: only this Mac's forward may press F. |
| 403, origin | Refused: this page may not press F. |
| 409, command in progress | Already requested. The bridge is still asking warpd. |
| 409, exit 1 | Refused by warpd: R. |
| 503, exit 86 | No aged run is open. Nothing was requested. |
| No reply or failed preflight | No answer from the bridge. |

After success, another press on the same connection sends nothing. The
panel says "Already requested. The aged copy's next start runs the fixed build."
The stream continues without a swap event. Once the aged twin is ALIVE
with a higher restart count, the panel compares its `exe_sha256` prefixes.
If both are known and differ, it says "Restarted on the fixed build.
SHA-256 prefix NEW, was OLD." The [recorded panel answers](../evidence/fkey-panel/twin-fkey-panel-20261212T030730Z/browser/answers.json)
show the refusals, the accepted request and the restart.

## Replay

The public panel plays back recorded live frames. By default it replays the
F-key bench (`evidence/fkey-panel/`), whose fault frame carries the run's
event hash and forecast. The earlier watchdog bench, still selectable, sent no
hash for the fault. The process states are recorded. The breath lines are
illustrative.

Each mock replay payload adds `mode: "REPLAY"`. A replay `hello` also adds
`source_file`, the evidence file name, and `source_kind`, either
`"reference-model"` or `"qnx-guest-log"`. The replay snapshot also adds
`mode: "REPLAY"`. Preserve the log's `guest_uname`. In a replay fault,
`receipt_sha256` carries the verified normalized JSONL event hash. Display
it as an event hash. A mock may illustrate breaths and process transitions
because the log has no record of these. A reference-model mock omits
`date` and `watchdog` because it has no guest observations to report.

## Link states

- CONNECTING lasts until a valid hello. A valid hello starts LIVE or REPLAY.
- STREAM LOST means 1500 ms have passed without body bytes, including
  before the first frame. Any received body bytes reset that timer.
- STREAM ERROR means a frame is malformed, out of order, or has an
  unsupported version. It stays latched until the panel opens a new
  connection. Later valid frames or a timeout cannot clear it.

All timing values describe the link or the test application's own clocks.
The protocol carries no QNX timing or performance numbers. It has no
fields for latency, wake cost or rate.
