# Long Night evidence format

Write UTF-8 JSON Lines. Each line contains one JSON object. The header
comes first, followed by ordered event objects and one result footer.
Object keys must be unique. Each record has exactly the fields listed below.

## Header

| Field | Value |
| --- | --- |
| `type` | `"header"` |
| `format` | `"longnight-evidence/1"` |
| `run_id` | Nonempty string, unique for each process run |
| `case` | `"table"`, `"wrap"`, `"none"` or `"fixed"` (an alias for `"none"`) |
| `scenario` | Nonempty scenario name |
| `seed` | Unsigned 64-bit integer |
| `code_sha`, `prereg_sha` | Full lowercase hex Git IDs, 40 or 64 characters |
| `guest_uname` | Nonempty guest OS identity string |
| `qemu_cmd` | Nonempty command string or a JSON array of argument strings |
| `started_utc` | UTC timestamp, such as `2026-12-10T18:00:00Z` |

Use the code revision for `code_sha` and the last commit that changed the
pre-registration for `prereg_sha`. Keep credentials out of the command.
Failure days use the test program's virtual clock. Public logs carry
wall-clock start metadata (`started_utc`, and run ids that carry a time).

## Events

| Field | Value |
| --- | --- |
| `type` | `"event"` |
| `seq` | Nonnegative integer that strictly increases within a log |
| `vns` | Nonnegative virtual nanoseconds since start. It can stay equal or increase. |
| `member`, `tid` | Nonnegative logical member and thread slots |
| `kind` | Nonempty event name |
| `detail` | JSON object |

Event names include `park`, `release`, `read`, `alarm_add`, `alarm_free`,
`table_used`, `fail`, `restart`, `uncovered` and `void`. A `table_used`
detail has integer `used` and `capacity`. Capacity is positive, and used
ranges from zero through capacity. A `fail` detail has a nonempty string
`reason`. Use logical slots and stable details across repeated runs. Keep
wall-clock times, host and guest process IDs, and private timing fields out
of all events, including their details.

warpd writes reserved `void` and `uncovered` events under member slot
4294967295, which no member ever gets. The runner can append a reserved
`void` event and a `VOID` footer to an unfinished log. An `uncovered` detail names the
member and thread slots it saw. A program under test cannot write a reserved
kind: warpd logs such a line as `out` with the raw text.

warpd reads event details as UTF-8 and canonicalizes valid JSON details,
so, for example, a `\uXXXX` escape and the literal character it names log
the same. A line that
is not valid UTF-8 (including one cut at the 4000-byte limit inside a
character) is logged as `out` with `{"hex": "<the line's bytes>"}`. The
verifier rejects a string that holds an unpaired surrogate escape. The verifier rejects
a log where `void` or `uncovered` sits under any other slot, or where any
other kind sits under slot 4294967295.

## Footer

| Field | Value |
| --- | --- |
| `type` | `"result"` |
| `outcome` | `"FAIL_DETECTED"`, `"NO_FAILURE"` or `"VOID"` |
| `failure_vns` | First `fail` event time for `FAIL_DETECTED`, null for the other outcomes |
| `events` | Number of event records |
| `normalized_sha256` | Lowercase 64-character hex digest |

A `void` event requires a `VOID` footer, and so does an `uncovered` event.
An `uncovered` event means the sampler observed a real kernel timeout: the
wait may have run on real time while virtual time stood still, so the run
cannot be trusted. A run can also record `VOID` in the footer alone if
it could not write an event. For the fixed run, write a final
event at or after the required horizon to record how long the run lasted.

## Determinism hash

1. Read only the event objects in their original order.
2. Sort object keys at every level. Remove spaces between JSON tokens.
3. Encode non-ASCII characters with JSON escapes and use lowercase hex.
   In Python, use `json.dumps(event, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)`.
4. Join the encoded events with a single LF between each pair. Omit a final LF.
5. Hash those bytes with SHA-256. For zero events, hash zero bytes.

Header data such as the wall-clock start and run ID stays outside the hash.
Use integer event payloads for numeric fields shared with the guest so
different number serializers produce the same bytes.

## Verify a run or a set

```sh
python3 tools/verify_evidence.py path/to/run.jsonl
python3 tools/verify_evidence.py --counted --runs evidence/counted-3/runs.json evidence/counted-3/table/*.jsonl
python3 tools/verify_evidence.py --counted --no-receipts evidence/counted/table/*.jsonl
python3 tools/verify_evidence.py --prereg
python3 tools/verify_evidence.py --coverage docs/coverage.json
python3 tools/verify_evidence.py --forecast evidence/forecast-on-target/runs.json
```

A completed verification ends with one line, `verdict: PASS` or
`verdict: FAIL`, which matches its exit status. A command-line usage error
stops before any check, with exit status 2. Each case line counts every attempt for that
case: a log that fails a check is `rejected`, and an attempt the receipts
record but the command line leaves out is `recorded but not given`; either
makes the case line FAIL. Before any of that, every receipt must name a log
whose own header has the receipt's case.

A single log can pass its individual rule. Counted and multi-log checks
require five distinct runs per included case. Each run must
pass its window or duration check. Each case must have one shared hash.
`VOID` counts against the case and gives a failing exit status. Verify the
on-target forecast runs with `--forecast`, separately from the counted cases.

`--prereg` checks Git ancestry in the current branch's full history. The
commit that created `docs/PREREG.md` must strictly precede every commit that
added evidence, and every later commit may only append to it: at each commit,
merges included, each parent's file must be an exact prefix of the commit's.
A change is recorded by appending a dated section. The check needs at least
one committed addition.

The coverage register is an object with a `code_sha` and a `wrappers` array.
Give each row a `status` of `COVERED` or `UNCOVERED`. A covered row needs
`green_log`, `red_mutant_log` and `static_hit`, each a path to an existing file
inside the repository. Paths resolve from the repository root. The tool reads
all three and fails the row unless:

- each file names the row's wrapper;
- the green transcript shows guest exit 0, exactly one `PASS <wrapper>` line
  and one `wraptest exit 0` line, run with `libwarp/libwarp.so`;
- the red transcript shows guest exit 0, exactly one `FAIL <wrapper>` line and
  one `wraptest exit 1` line, run with that wrapper's mutant library;
- the static file says the library exports the wrapper, the mutant does not,
  and wraptest imports it;
- all three name the register's `code_sha`, the same wraptest, and (for the
  two runs) the same warpd, and the library hashes the runs used are the ones
  the static check read.

`tests/guest/coverage.py` judges each arm with the same function
(`coverage_arm`), so the harness cannot write `as expected` for a transcript
this check would refuse.

## Runner receipts, and what the verifier proves

`engine/run_counted.py` records each attempt, VOID ones included, as a
receipt in the set's `runs.json` (format `longnight-receipt/3`; `evidence/counted-2/` is the pinned format 1 set). A receipt records the SHA-256 of
the whole pulled log (header included), the run id, case, code SHA and guest
uname, the SHA-256 of each binary pushed (each pulled back from the guest
and re-hashed before the runs), and the warpd and ventd exit statuses.
Use `--runs` with that file to check receipts, or `--no-receipts` to check
historical logs alone. Each log must then match its
receipt byte for byte, and its header and footer must agree with it. Every
attempt the file records for a case being checked must be given, VOID ones
included, so a run cannot be dropped from the count by leaving its file out.
Each receipt must hash all four binaries (warp-run, warpd, libwarp.so,
ventd) and the QEMU command in the header, and the runs of one case must
share the binary hashes, the code SHA, the guest uname and the QEMU command.
A format 3 receipt also records ventd's whole command line, which must equal
the one `scenarios/runs/counted.json` defines (`--defect` and `--period-ms`
once each, then only `--days` with at most 36,525); the runner builds it the
same way and refuses any other ventd option. It also records the exact
warp-run and warpd arguments `run1.sh` launched with and whether warpd's
reader self-test passed. They must be exactly `warpd --runmask 8 --admit-only
<pid> --exit-when-empty` (run1.sh then adds `--log <log> --header <header>`
for the run's own files) and `warp-run --lib <dir>/libwarp.so --member 0
--events --one-thread`, with no flag added or repeated, where `<dir>` is the
batch folder named for the commit (`/tmp/ln/batch-<sha[:12]>-<12 hex>`)
that holds the hashed binaries and is the same for every run of a case, and
the self-test must have passed. Format 2 receipts (no launch record) are refused. Format 1
receipts (`evidence/counted-2/`) record none of this, and the verifier says
so; that set predates `--admit-only`, `--one-thread` and the self-test.
Format 1 is accepted only for that one file, pinned by its SHA-256 in
`tools/verify_evidence.py`; any other receipt file labelled format 1 fails. The
first set, `evidence/counted/`, was made before receipts existed: verify it
with `--no-receipts`, which checks the logs alone and says so.

A run counts only if warpd exited 0 and ventd exited with the status its
case requires (3 for `table` and `wrap`, failure detected; 0 for `none`,
horizon reached). The runner reads both from one status line that run1.sh
prints for that run's log, and also needs the guest command to exit 0 and
the pulled log to verify and not be `VOID`. It records the run as `VOID`
otherwise, with the reason; a smoke run is recorded as `SMOKE` and never
counts. The verifier applies the exit rule to the receipt. Format 3 requires
`guest_rc: 0`; format 2 is refused.

ventd reports a failure at the first wake after it happens, so the logged
day depends on the wake period. The windows assume one wake per virtual
minute, which lands on every virtual hour and day boundary. The runner
refuses any other period for a counted set, and the verifier fails a receipt
whose `period_ms` is not 60000. The period is the runner's record; the log
itself does not carry it.

What a passing check shows:

- Each log is internally consistent: schema, order, the event digest, the
  footer, the window or duration rule, one hash per case, and five distinct
  runs per case for counted and multi-log checks.
- The log bytes are the bytes the runner pulled and recorded, and the run
  id, case, code SHA and guest named in the header are the ones the runner
  recorded for that file.
- In a counted log, every event comes from member slot 0 or from warpd.

What it does not show:

- There is no signing key. Whoever can edit the repository can rewrite a log
  and its receipt together, so a receipt binds the log to the runner's record,
  not to the guest. Re-run the same case from the named revision and compare
  the normalized event hash. A match shows repeatability. The receipt itself
  is unsigned.
- The code SHA and binary hashes are what the runner read on the host. The
  verifier cannot see the guest, so it takes them as recorded.

