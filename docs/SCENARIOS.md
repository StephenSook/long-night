# Long Night scenarios

These scenarios model `ventd`, our development test program. The table and
wrap defects are planted. The reference model emits scenario-level events.
Guest logs can also contain clock and scheduler events.

| Scenario | Case | Exact rule |
| --- | --- | --- |
| `ward-quiet` | `table` | Add <!-- n:permanent_alarms_per_hour -->1<!-- /n --> permanent alarm per virtual hour and never free it. The table reaches <!-- n:table_capacity -->4,096<!-- /n --> slots at hour <!-- n:table_hour -->4,096<!-- /n -->, day <!-- n:table_day_4 -->170.6667<!-- /n -->. |
| `wrap` | `wrap` | Read a signed <!-- n:wrap_counter_bits -->32<!-- /n -->-bit counter of <!-- n:tick_ms -->10<!-- /n --> ms ticks. It becomes negative at tick <!-- n:wrap_ticks -->2,147,483,648<!-- /n -->, day <!-- n:wrap_day_4 -->248.5513<!-- /n -->. |
| `fixed` | `none` | Add one alarm per hour and free it at once. Continue through day <!-- n:fixed_days -->3,652<!-- /n -->. |
| `ward-seeded` | `table` | Add the same permanent alarms as `ward-quiet`. Add and later free extra alarms according to the seed. Stop at the first full table. |

The ward models emit an empty `table_used` at time zero. Virtual hour one
starts at one elapsed hour. Within each hour, do these steps at that hour's
timestamp.

1. For `ward-seeded`, take one PRNG draw. Other scenarios take zero draws.
2. Free all transient alarms due at this hour, in creation order.
3. Add the permanent alarm. In `fixed`, free it immediately.
4. In `ward-seeded`, if the table still has a free slot and the draw modulo
   <!-- n:transient_draw_modulus -->4<!-- /n --> equals zero, add one transient alarm.
   Free it at the start of this hour plus
   <!-- n:transient_lifetime_hours -->12<!-- /n --> hours if the run is still active.
5. Emit `table_used`. If the planted table case is now full, emit `fail`
   with reason `"table"` and end the run.

Assign an alarm ID in increasing order, starting at one. Each `alarm_add`
and `alarm_free` detail contains the integer `id` and Boolean `transient`.
Every live alarm occupies one slot. The seeded case can fill a few hours
earlier than the quiet case. Use the seeded case for forecasting, with its
own exact failure time. Use `ward-quiet` for the counted table window.

The wrap model emits `read` at tick zero, at the last positive signed tick,
and at the first negative tick. The detail contains the signed integer
`tick`. At the first negative tick, emit `fail` with reason `"wrap"`.
The model jumps between these checkpoints. The C implementation can form
the wrapped value with unsigned arithmetic and a defined signed conversion.

## SplitMix64 draws

Use the exact unsigned 64-bit seed as the initial state. Use zero when no
seed is supplied. Each draw advances the state once before mixing it.
All additions and multiplications wrap modulo 2^64. Right shifts are logical.

```text
state = state + 0x9e3779b97f4a7c15
z = state
z = (z XOR (z >> 30)) * 0xbf58476d1ce4e5b9
z = (z XOR (z >> 27)) * 0x94d049bb133111eb
return z XOR (z >> 31)
```

The first ten draws for each test seed follow in order. Hex values are
padded to 16 digits.

```text
seed 0
e220a8397b1dcdaf 6e789e6aa1b965f4 06c45d188009454f f88bb8a8724c81ec 1b39896a51a8749b
53cb9f0c747ea2ea 2c829abe1f4532e1 c584133ac916ab3c 3ee5789041c98ac3 f3b8488c368cb0a6
seed 1
910a2dec89025cc1 beeb8da1658eec67 f893a2eefb32555e 71c18690ee42c90b 71bb54d8d101b5b9
c34d0bff90150280 e099ec6cd7363ca5 85e7bb0f12278575 491718de357e3da8 cb435c8e74616796
seed 18446744073709551615
e4d971771b652c20 e99ff867dbf682c9 382ff84cb27281e9 6d1db36ccba982d2 b4a0472e578069ae
d31dadbda438bb33 f14f2cf802083fa5 405da438a39e8064 c4fea708156e0c84 031e50fe7bbd6e1c
```

```sh
python3 host/refmodel.py ward-quiet
python3 host/refmodel.py ward-seeded --seed 1 --events > /tmp/ward-model.jsonl
python3 host/forecast.py /tmp/ward-model.jsonl
python3 host/forecast.py --calibrate
```

Each ward time is an exact multiple of a virtual hour. Each wrap time is
an exact multiple of a tick. The reference CLI prints a failure day to six
decimal places or `NO_FAILURE`.

The forecaster fits a straight line to occupancy through the cutoff day.
It samples overlapping residual blocks with replacement, refits the line,
and takes the 2.5th and 97.5th percentiles of the capacity crossing from
10,000 draws. The block duration is 48 virtual hours at the observed sample
rate. Calibration walks scenario seeds 0 through 199 with a cutoff of day 20.
The bootstrap RNG starts at the CLI seed plus the scenario seed. The iid
control draws individual residuals and uses the same fit and seed rule.
The default block calibration fell below the pre-registered band. The
forecast CLI labels its interval uncalibrated. Run calibration again to
see the measured coverage and the iid control. An out-of-band block
calibration prints `UNCALIBRATED` and exits with status 1.

Run `python3 tools/numbers.py --list` for the available publication values.
To guard a number, surround it with the opening comment `&lt;!-- n:key --&gt;`
and the closing comment `&lt;!-- /n --&gt;`. The number between them must match
the tool's output exactly.
