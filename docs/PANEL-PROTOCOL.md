# Long Night panel protocol v1

`lnbridge` listens on guest port 8080. QEMU forwards it to
`http://127.0.0.1:8091` on the Mac (another guest may use another port).
The panel uses read-only GET requests. It does not send swap requests.
The test bench sends `POST /swap-fixed` automatically before the planted fault.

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
| `fault` | `twin`: `"rt"` or `"aged"`. `defect`: `"table"` or `"wrap"`. `virtual_day`: finite nonnegative number from the recorded failure instant. `receipt_sha256`: lowercase 64-character hash of the exact receipt artifact bytes, or null while unavailable. Optional `forecast_interval`: `[lower_day, upper_day]`, an ordered pair of finite nonnegative bounds from the forecast for this run. |
| `date` | `guest_date`: verbatim output of `busybox date` in the guest (the QNX 8.0 image has no `date` binary; busybox carries the applet), including any trailing newline. Send every 5 seconds. |
| `watchdog` | `state`: `"UP"` or `"DOWN"`. |
| `heartbeat` | No additional live fields. Send every 400 ms even when the twins are quiet. |

Send `hello` first and exactly once per connection. Then send the current
twin states, latest fault if it exists, date and watchdog state when available.
Follow these with new observations in order. Send STOPPED before reporting
a restart. Report the new PID and incremented restart count when the process
returns. The other twin keeps its own sequence and restart count. Retain
the latest fault across a twin restart. Send the fault again with the hash
when its receipt becomes available.

On a live bench, `receipt_sha256` carries the run's normalized event hash
from warpd's result footer (`normalized_sha256`), the same hash a replay
carries: the fault goes out first with null, then again with the hash once
warpd has written the footer. `forecast_interval` is present only when the
forecast (the bridge's helper running `host/forecast.py` on that run's own
samples up to virtual day 20) finished while the run's log still had no
fail line. The interval is nominal and uncalibrated; a noise-free fill gives
an interval of zero width.

Take the failure instant from the JSONL `fail` event's `vns` and its
`defect` from `detail.reason`. JSONL uses `longnight-evidence/1`. The
separate runner receipt can use `longnight-receipt/1`. Its `log_sha256`
and `normalized_sha256` are hashes of log data. `receipt_sha256` identifies
the receipt artifact itself. The counted clean control uses `none` with both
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

## POST /swap-fixed (automatic bench request)

A request with no body (`Content-Length` absent or 0). The bridge runs
`warpctl swap-fixed`, which asks warpd, from outside the aged group, to start
the aged copy's next run on the fixed build (ventd-fixed). Nothing reaches the
running aged copy: warpd records the choice and the bench's start script
reads it at the next start, whose one process warpd admits.

The request is refused with 403 unless both hold: it arrives through the
host's forward (QEMU user networking presents it from `10.0.2.2`), and its
`X-Swap-Token` header carries the bench's secret token. The bench makes a
fresh token for each run, keeps it on the Mac in a gitignored file and on the
guest in a root-only state folder (`/root/.ln-<bench folder name>`), and
removes both at teardown. The public panel only reads the stream.
A request with an `Origin` header is taken only from
`http://127.0.0.1` or `http://localhost` (any port). Any other origin gets
403. The error identifies a rejected host, origin or token.
One request runs at a time (another gets
409). The answer is JSON:
`{"v":1,"swap":"fixed","warpctl_exit":N,"message":"..."}` with HTTP 200 when
warpd recorded it (exit 0), 409 when warpd refused it (exit 1), and 503 when
no aged run is open to ask (exit 86). The stream keeps flowing meanwhile, and
no SSE frame reports the request: after the restart, the aged twin frame's
`exe_sha256` names the fixed build.

## Replay

The public panel plays back recorded live frames. Its earlier bench sent no
hash for the fault. The process states are recorded. The breath lines are
illustrative. The separate fixed-build bench recorded a hash and forecast.

Each mock replay payload adds `mode: "REPLAY"`. A replay `hello` also adds
`source_file`, the evidence file name, and `source_kind`, either
`"reference-model"` or `"qnx-guest-log"`. The replay snapshot also adds
`mode: "REPLAY"`. Preserve the log's `guest_uname`. In a replay fault,
`receipt_sha256` carries the verified normalized JSONL event hash. Display
it as a log hash. A mock may illustrate breaths and process transitions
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
