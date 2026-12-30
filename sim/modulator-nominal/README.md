# modulator-nominal

Schematic smoke of [`design/sd2_modulator.spice`](../../design/README.md) at one
tuple: MOS `mos_tt`, MIM `cap_typ`, resistor `res_typ`, 27 C,
VDDA = VDDD = 1.20 V, 4.096 MHz. Records are append-only:
`records/<id>.md` with raw evidence in `corners/<id>/`.

| Bench | Deck source | What it measures |
|---|---|---|
| `settle` | `testbench/benches.py` | Loop with a 1 us source clock and a forced DAC sequence: acquisition, settling, finite-gain and transfer errors |
| `clock` | `testbench/benches.py` | Full modulator at 4.096 MHz: non-overlap at the switch gates |
| `static` | `testbench/benches.py` | DC gain of the amplifier against differential output, for the linear range. A DC sweep with ideal continuous CMFB, not the switched loop |
| `dc_*`, `sin8k_*`, `sin1k_*_s0..s7` | `testbench/decks.py` | Full modulator: DC at +/-0.25, 0.50, 0.65 D; 8 kHz sines; one 1 kHz period per amplitude as eight 45-degree segments, each run from reset |

The 1 kHz period is segmented because one run does not fit the fleet's one-hour
job ceiling. The segments cover every input value and slope of the period, but
they are not one continuous capture.

These benches use their own deck composition, not `sim/harness/`: the harness
runs a PVT grid of one testbench, and this smoke is one tuple with many stimuli.

## Replay

Needs IHP-Open-PDK 0.3.0 with OSDI binaries, ngspice >= 46, Python with NumPy,
and cocotb + Icarus (see [verification](../../verification/README.md)). From this
directory's `testbench/`, with `$W` a scratch directory:

```
python3 benches.py $W/bench
python3 decks.py   $W/sweep

# the three single-point benches, one at a time
(cd $W/bench && for n in static clock settle; do ngspice -b $n.spice > $n.log 2>&1; done)

# the 33 sweep decks go to the batch fleet; do not loop them locally
cd $W/sweep
for r in short k25 k50 k65; do
  klt sim $r.request.json -o out-$r --backend batch --wait-for-capacity 600 \
    --report-out $r.report.json
done

python3 <this testbench dir>/make_record.py $W/bench $W/sweep
```

`bench` decks read `$PDK_ROOT`, which must hold `ihp-sg13g2/`. The settling
bench takes about 6 minutes and each batch job 13 to 30 minutes.

Replaying only the recorded bits through the RTL needs no PDK:

```
python3 verification/replay_circuit.py                 # newest record
python3 verification/replay_circuit.py sim/modulator-nominal/corners/<id>
```
