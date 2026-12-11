# Failure-day forecast calibration

## Seed split

- Development: ward-seeded scenario seeds 10000 through 10199, inclusive.
- Earlier calibration: the original ward-seeded seeds 0 through 199, inclusive.
  Run the selected method once on these seeds, after freezing it.
  These are the same seeds that measured the previous method's 86.5% coverage,
  so this is their second use: the earlier result told us the old method failed,
  and the new method was then built and tuned only on the development seeds.
- Use occupancy through virtual day 20 and 10,000 resamples per forecast.
  Seed the bootstrap with the scenario seed (CLI base seed zero).
- Count a hit when the model's first capacity crossing lies within the
  inclusive interval. The pass band in [PREREG.md](PREREG.md) is 93% to 97%.

## Diagnosis on the development seeds

The calibration script below reproduces the selected method. The other table
rows and diagnostic figures are development notes, not reproducible from committed code.

The original interval covered 174 of 200 runs. It ended before the true
failure day 19 times and started after it 7 times. The point forecast
was 0.0457 days early on average, with an error standard deviation of
0.2719 days.

| Change to the original forecast | Hits / 200 | Mean width (days) |
| --- | ---: | ---: |
| Original 48-hour blocks with line refit | 174 | 0.876690 |
| Keep the fitted line fixed | 0 | 0.000000 |
| Double the block to 96 hours | 162 | 0.789045 |
| Halve the block to 24 hours | 175 | 0.895898 |
| Set block length at the first absolute residual autocorrelation below 2 / sqrt(n) | 169 | 0.820230 |
| Omit the first 12 hours from the fit and resampling pool | 175 | 0.908877 |
| Replace the nonlinear crossing with its first-order approximation | 174 | 0.876697 |
| Reflect the resampled crossing errors around the point forecast | 175 | 0.876731 |
| Add one independent future residual to each refitted crossing | 175 | 0.909906 |
| Scale each refit's error by its own standard error, 48-hour blocks | 188 | 1.267014 |
| Scale fit error and future noise together, 48-hour blocks | 186 | 1.228011 |
| Scale fit error, then add future noise separately, 48-hour blocks | <!-- n:forecast_development_block_hits -->190<!-- /n --> | <!-- n:forecast_development_mean_width -->1.292463<!-- /n --> |

The original code already refits both line coefficients in every draw.
Keeping them fixed removed the interval. The mean residual correlation
was 0.906 at lag 1 hour, 0.272 at lag 8, -0.071 at lag 12, and -0.038 at
lag 48. The correlation rule chose 11.38 hours on average. The reference
model adds permanent alarms at a constant rate and retires extra alarms
after 12 hours. The measurements give little reason to lengthen the block.

The mean within-seed residual variance was 1.187 alarms squared in hours
0 through 11, 2.147 in hours 12 through 245, and 2.053 in hours 246 through
480. Dropping startup moved the mean point error to 0.0335 days late and
balanced the two miss counts (13 intervals ended early and 12 started
late), with one extra hit. That change affects startup bias and spread
together.
The crossing approximation and the extra future residual changed
coverage little. The main gap was the spread of the refitted crossings:
the original mean half-width was 1.61 times the observed point error
standard deviation, compared with 1.96 for a centered normal 95%
interval. That comparison is a scale check on the development set.

## Selected method

Keep the day-20 line fit, 48-hour moving blocks, and 10,000 seeded
resamples. This is still the block bootstrap specified in PREREG.

1. Refit the line for each draw. Measure the change in fitted occupancy
   at the original line's crossing hour.
2. Divide that change by the draw's standard error. Estimate this error
   from the contributions of whole residual blocks. Multiply by the
   original sample's standard error to restore the occupancy scale.
3. Subtract an independent sampled future residual from the adjusted
   fit error. Divide by the fitted growth rate to convert occupancy error
   to time. Add the 2.5th and 97.5th percentiles to the point forecast.

The time conversion uses a first-order approximation. The future
residual treats occupancy noise near failure as drawn from the same
distribution as the fitting window. The validation covers the planted
`ward-seeded` host model at day 20. Short inputs with fewer than three
full blocks, or zero estimated error from the observed blocks, use the
original percentile interval. Exact linear growth gives a point interval.

On the development set, the selected interval covered <!-- n:forecast_development_block_hits -->190<!-- /n -->
of <!-- n:forecast_development_runs -->200<!-- /n --> runs (<!-- n:forecast_development_block_coverage -->95.0%<!-- /n -->).
The mean width was <!-- n:forecast_development_mean_width -->1.292463<!-- /n --> days.
The iid control covered <!-- n:forecast_development_iid_hits -->81<!-- /n --> of <!-- n:forecast_development_runs -->200<!-- /n --> runs.
Run the small development regression with
`LONGNIGHT_SLOW_TESTS=1 python3 -m unittest discover -s tests/host`.

## Earlier host calibration on reused seeds

From the repository root, run `python3 tools/forecast_evidence.py` to reproduce both seed sets.
The [calibration record](../evidence/forecast/calibration.json) stores the settings,
the results and the commit that last changed the forecast inputs.

- Moving-block coverage was <!-- n:forecast_final_block_hits -->187<!-- /n --> of <!-- n:forecast_final_runs -->200<!-- /n --> (<!-- n:forecast_final_block_coverage -->93.5%<!-- /n -->).
- The Wilson 95% interval was <!-- n:forecast_final_wilson_low -->89.20%<!-- /n --> to <!-- n:forecast_final_wilson_high -->96.16%<!-- /n -->.
- The mean interval width was <!-- n:forecast_final_mean_width -->1.325637<!-- /n --> days.
- The iid control covered <!-- n:forecast_final_iid_hits -->82<!-- /n --> of <!-- n:forecast_final_runs -->200<!-- /n --> (<!-- n:forecast_final_iid_coverage -->41.0%<!-- /n -->).

The observed coverage passed the 93% to 97% gate. The Wilson interval
extends below 93%. This result applies to the planted host model.
Individual log forecasts carry an uncalibrated label.

## 2026-12-11 fresh host calibration

The forecast **remains uncalibrated**. The original workload met the observed coverage band. The workload with longer-lived transient alarms fell below it, so the combined pass rule failed.

| Host workload | Seeds, inclusive | Hits | Coverage | Wilson 95% interval | Gate |
| --- | --- | ---: | ---: | ---: | --- |
| `ward-seeded`, 12-hour transient lifetime | 4186273000 to 4186273199 | 190 / 200 | 95.0% | 91.04% to 97.26% | Pass |
| `ward-seeded-lifetime-24h`, 24-hour transient lifetime | 4186274000 to 4186274199 | 184 / 200 | 92.0% | 87.40% to 95.02% | Below band |

The [registered protocol](PREREG.md#2026-12-11-fresh-host-forecast-calibration-stated-before-it-runs) required 93% to 97% observed coverage in each workload. It fixed both seed ranges before the run. All 400 forecasts returned valid results. The run used only the host model. The 24-hour workload changes one model setting and has no guest run.

The [raw results](../evidence/forecast-fresh-2026-12-11/results.json) record the protocol commit, settings, and each seed's estimate, bounds and true failure day. The [runner](forecast-calibration-2026-12-11.py) refuses to overwrite those results. The process exited 1 because the overall gate failed.
