# Stage-two prototype at the stopped-bench tolerance

Diagnostic only. This is not a nominal record, and `design/sd2_modulator.spice`
is unchanged. The netlist is `../sd2_modulator.spice` (SHA-256
`42e7b6ec...4245b`). The decks are the current `loaded.py` stopped and range
decks (reltol=1e-5) run against it on the batch fleet, ngspice 47, job
`klt-sim-e1464ce75b2d`. `*.unit.json` are the per-unit reports with deck and
input digests. The fleet report does not state the PDK revision.

## Results

| Case | Stage-two step | Dynamic (limit 10 ppm) | Finite gain (limit 50 ppm) |
|---|---:|---:|---:|
| stop_m25 | -1.667 mV | 6.18 ppm | 21.1 ppm |
| stop_m31 | +2.082 mV | 5.28 ppm | 7.9 ppm |
| stop_p25 | no data | - | - |
| stop_p31 | no data | - | - |

`stop_p25` and `stop_p31` found no initial operating point: ngspice printed
`nan` node voltages and zero data rows, yet exited 0, so the fleet marked them
`pass` with the output missing. They are failures.

Loaded range walks (70 ppm transfer, 0.6 V +/- 50 mV common mode):

- Stage two passes both polarities to 0.994 V.
- Stage one, positive walk, passes to 0.619 V.
- Stage one, negative walk, fails on the first step: common mode is 0.479 V on
  clock 16 and stays below 0.550 V through clock 19. The demonstrated two-sided
  range is therefore zero.

## Scoring

The prototype's held stage-one DAC charge already includes the selected
reference, which `loaded.trace` adds again. `score.py <dir>` removes that term
for stage one; `<dir>` holds `out/<case>/<case>.txt`. `observations.json` is its
output. Stopped traces are archived gzipped. The range traces (about 12 MB each
compressed) are not archived; rerun the decks to regenerate them.

## Still open

Positive-polarity convergence, the stage-one common mode, full-period sine and
DC sweeps, pin extrema and RTL replay.
