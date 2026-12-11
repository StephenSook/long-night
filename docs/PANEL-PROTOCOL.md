# Long Night panel protocol v1

`lnbridge` listens on guest port 8080. QEMU forwards it to
`http://127.0.0.1:8091` on the Mac. Both endpoints are read-only GETs.
The panel never sends commands, settings or control data to the guest.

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

Take the failure instant from the JSONL `fail` event's `vns` and its
`defect` from `detail.reason`. JSONL uses `longnight-evidence/1`. The
separate runner receipt can use `longnight-receipt/1`. Its `log_sha256`
and `normalized_sha256` are hashes of log data. `receipt_sha256` identifies
the receipt artifact itself. The fixed case is called `none` or `fixed`
in evidence and has no planted fault to report.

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

## Replay

Every replay payload adds `mode: "REPLAY"`. A replay `hello` also adds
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
