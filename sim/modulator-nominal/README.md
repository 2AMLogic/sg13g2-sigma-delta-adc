# Nominal modulator simulation

The nominal target is 4.096 MHz, MOS TT, typical MIM and resistors, 27 °C
and 1.20 V. The first record, `20261230-222418-b615a77`,
predates the small-step, held-charge and loaded-range checks below. Its analog
pass table is superseded by the [corrected measurements](records/20261231-001853-711e54b.md).
Subsequent [tight settling and startup diagnostics](records/20261231-022429-6e84a92.md)
led to the [complementary-reset schematic](records/20261231-023109-6b72203.md).
Those exploratory range and reversal results need tighter confirmation and the complete sweep campaign. The first record's two circuit bitstreams remain available for RTL replay, but predate the current netlist.
The [1 MHz forced-settling bench](records/20261231-033912-58c28ec.md) is a slow-clock diagnostic and does not demonstrate the bounds at 4.096 MHz.
The [clock startup record](records/20261231-055255-69a2a61.md) reproduces the
4.096 MHz non-overlap measurement with the input applied during reset.

The [split-plate nominal record](records/20261231-094854-2e816d3.md) covers 20/20 loaded forced phases and 7/12 complete continuous sweeps on the revised netlist. At +0.65 D and 8 kHz the input acquisition error reached 15.66–24.98 ppm against a 10 ppm limit. The tight 1 kHz clock-82 stop measured 18.33 ppm dynamic and 389.53 ppm finite-gain error on a −100.69 µV stage-two demand. The fresh ±0.50 D circuit streams pass the signed RTL replay.
The [additional continuous sweeps](records/20261231-095919-143a812.md) cover 0.25 D at 8 kHz and 0.50 D at 8 kHz, bringing the total to 9/12 cases.

| Bench | Measurement |
|---|---|
| `clock` | Non-overlap at the driven switch gates and time-integrated VDD current. The inputs start at 0.60 V and ramp to 0.65/0.55 V at 20–21 ns, during reset. |
| `settle_{16..25}_p{1,2}` | Twenty independent 4.096 MHz histories. Each retains the comparator load and extends the indicated final phase for the 400 ns reference. |
| `stop_{p,m}{25,31}`, `stop_sin1k_65_82` | Closed-loop ±0.65 D DC and +0.65 D peak sine histories. Only the final phase two is extended, on the indicated zero-based clock. |
| `range_{p,m}` | Monotonic walk from reset with ±0.65 D input, opposite DAC polarity, both stages loaded, switched CMFB and the physical comparator on stage two |
| `static`, `static2` | Diagnostic DC gain of each amplifier with continuous common-mode feedback |
| `dc_*`, `sin8k_*`, `sin1k_*` | Closed-loop DC and sine trajectories at 0.25, 0.50 and 0.65 D, with pin extrema through startup and operation |

## Measurements

For each integration test the dynamic tail is the difference between the output
at 110 and 400 ns after the measured `p2e` rising midpoint. Both the dynamic
and finite-gain errors are divided by that transfer's demanded step. The
acquisition check uses the full step on the respective sampling capacitor.

Acquisition has two scores. The tail compares each capacitor at 110 and 400 ns.
The source score compares the phase-one capacitor at 110 ns with the commanded
input, the selected reference, or the loaded stage-one output, so a missing or
attenuated charge cannot set its own reference. Sweeps apply the same source
comparison to every scored held charge. The sweep reads the loaded stage-one
output 0.25 ns after the falling source edge and verifies that both top-plate
transistors are still driven on. At +0.65 ns it verifies both are off. For
a sine the reference spans the commanded input during that opening interval.
The scorer reports the largest possible error and the minimum consistent
with that interval. A pass requires the entire interval to fit the budget.
A demonstrated excess fails. An interval spanning the limit leaves the check incomplete.
At +4.5 ns it reads all four capacitor voltages and the eight phase controls,
before the bottom plates disconnect. The [paired baseline prefixes](records/20261231-074730-72306ed.md)
quantify the original shared-plate error at two tolerances. On the revised
circuit the [1 kHz prefixes and 8 kHz high-slope fixture](records/20261231-082705-93efdee.md)
identify input acquisition excesses and record the default-grid transient failures.
That diagnostic used the minimum distance to the aperture. Reproduce its
numbers at its recorded analysis commit (`93efdee`). Current sweep summaries
include this distance in `acq_input1_min_ppm` and the upper bound in
`acq_input1_ppm`.

The clock bench interpolates each gate's threshold crossings. It merges the
NMOS and PMOS conduction intervals of each switch and reports the time that the
two phases, or the high and low DAC selectors, conduct together.

Let `e = V(inp) − V(inn)`. In the positive output half the integrating
capacitor's top plate sees the negative summing node. The integrating
capacitor and summing-node parasitic therefore contribute
`(1 + Cp/Ci)(e_before − e_final)` of differential output error.
During acquisition both sampling and DAC top plates start at common mode.
Connecting them to the summing nodes contributes `−(Cs + Cdac)e_final/Ci`.
The estimate uses the design allowance of 0.5 pF for Cp.

The sweep reads differential bottom-minus-top voltages across the four
sampling capacitors after the early top-plate switches have opened and while
the bottom plates are still driven. It checks both complementary gate drives
at each scored sample. Both DACs acquire the selected opposite reference in
phase one in the revised schematic, so the ideal increment is
`(Cs/Ci) Vsignal_held + (Cdac/Ci) Vdac_held`. The DAC term already contains the
selected reference. The output and latch bit
are read at the end of the same phase 2. The first 16 clocks are excluded from
transfer scoring. Each 1 kHz deck runs continuously for another 4,096 clocks.

The closed-loop stimulus starts at 0.600 V common mode and reaches the
commanded differential waveform during the 20–21 ns input ramp. The initial
condition selects a valid state of the precharged comparator's SR latch
(`dout=1`, `doutb=0`). ngspice releases it before the first clock edge.
The range walk applies its input and forced DAC polarity during reset, from
the same initial operating point for both polarities. The reset-only transistor
CM servos (PMOS input for the internal target and NMOS input for the output) establish the control voltages before the SC loop takes over. The forced settling bench
likewise applies its initial stimulus during reset.
The range walks stop crediting a polarity at its first failed transfer,
common-mode miss or loss of monotonicity. The reported symmetric range is the
smaller of the positive and negative extents. The bench uses a 70 ppm total
transfer screen (the sum of the acquisition, dynamic and finite-gain
allocations) and ±50 mV of common-mode error. For the overload sweeps it
compares the entire startup and running waveforms against that range, and
checks the largest loaded transfer residual against 70 ppm of a full step.
The individual 10 and 50 ppm OTA limits still use the demanded step.
For each stage, the recorder finds the smallest absolute held demand across
all nominal sweeps. Each limiting trajectory requires a stop at the same case
and clock, with the same previous and current DAC decisions and a signed demand
within 1% of the sweep value. A missing stop leaves that stage incomplete.

The recorder reads each verified deck's source frequency into `bench_fclk_hz`
in `provenance.json`. DC gain sweeps have a null frequency. The 4.096 MHz
bounds use measurements at that frequency, including nominal stopped transfers.
The forced-step table reports the clock read from the forced decks.
Historical 1 MHz measurements are diagnostic. A nominal excess fails its bound even if other required transfers
are still missing.

## Run and record

Use Python 3.11 or newer with the dependencies in `verification/requirements.txt`,
ngspice ≥46, Icarus, and the pinned SG13G2 installation with compiled OSDI
models. Set `PDK_ROOT` to the parent of `ihp-sg13g2`. From the repository root,
with Bash, the Python environment active and `W` an absolute scratch directory:

```sh
TB="$PWD/sim/modulator-nominal/testbench"
python "$TB/benches.py" "$W/staged"
python "$TB/decks.py" "$W/staged"

python "$TB/run_local.py" "$W/staged" "$W/bench" \
  clock static static2 settle_{16..25}_p{1,2} stop_{p,m}{25,31} stop_sin1k_65_82 range_{p,m}

# Short sweeps can run in parallel on the fleet.
mkdir -p "$W/sweep"
(cd "$W/staged" && klt sim short.request.json -o "$W/sweep/out-short" \
  --backend batch --wait-for-capacity 600 --report-out "$W/sweep/short.report.json")
cp "$W/staged/short.request.json" "$W/sweep/short.request.json"

# The continuous 1 kHz simulations need a host without the short-job time limit.
python "$TB/run_local.py" "$W/staged" "$W/sweep/out-long" sin1k_25 sin1k_50 sin1k_65
# Compare the same 48-clock acquisition prefixes at two solver precisions.
python "$TB/check_prefixes.py" stage "$W"
for mode in prefix tight; do
  python "$TB/run_local.py" "$W/$mode/staged" "$W/$mode/out" dc_p65 sin8k_65
done
python "$TB/check_prefixes.py" compare "$W"
python "$TB/make_record.py" "$W/bench" --sweep "$W/sweep" --prefixes "$W"
```

For a sweep that aborts at the delayed gate transition, regenerate the decks
with `python "$TB/decks.py" "$W/refined" --refine-edges` and run the affected
unit in a fresh output directory. An unloaded periodic PWL source requests
0.1 ns integration breakpoints around the delayed rising and falling edges.
Both profiles use the same circuit, sources, integration method and tolerances.
The recorder verifies the entire generated deck and identifies the time grid
of each completed sweep in `provenance.json`.

Each local unit runs in a fresh directory. Independent units may run in
parallel. The same local runner can populate `out-short` with the nine DC
and 8 kHz decks. For a bench-only record, use
`python "$TB/make_record.py" "$W/bench" --benches-only`. This records measured
failures and names unfinished stopped-clock or range benches. It requires the
clock, static and forced-step benches. Use `--partial-sweep "$W/sweep"`
to record completed canonical sweeps once both 1,100-clock RTL inputs and
all the fixed benches are available. Missing cases remain incomplete and the
command exits nonzero. The full recorder also requires paired acquisition
prefixes. It checks each scored source error at tight precision plus its
change from the sweep settings, in ppm of the smaller measured full step,
and reports differing latch decisions. All decisions from the initial
clock must match for a paired comparison because the integrators carry
earlier DAC charges into the scored window.

The recorder verifies the staged schematic, deck, output digests, PDK
revision and ngspice version against local run receipts or the batch worker report before publishing
under `records/` and `corners/`. `python verification/replay_circuit.py` replays
the circuit bits of the newest record simulated from the current netlist, and
fails when there are none. CI requires the current-netlist pair. The optional
`--allow-superseded` mode permits historical decimator-only regression. Replay verifies the
archived netlist against simulation provenance and checks each polarity against
`bitstreams.json`, which identifies the run, simulated netlist and digest of
each extracted stream. Historical replay requires the same record integrity.
If RTL replay fails, the recorder publishes the analog measurements, bitstreams,
and `replay.log`, reports the failure in the Markdown record, and exits nonzero.

The local runner checks the pinned ngspice version floor before simulation. It
rejects explicit simulation errors, zero data rows, missing
output files and truncated transients. The stopped transfer and sweep analysis
preserve the individual demanded-step denominator. Each sweep summary also
reports the signed demand, measured increment and DAC history for the largest
transfer residual. It also reports the smallest acquired-charge step and the smallest step in each DAC
reversal direction, with its clock number for follow-up stopped transfers.

An exploratory prefix can be generated by calling
`decks.sweep_deck(name, clocks=96)` and analyzed with
`analyze_sweeps.case(unit, count=96)`. The full-record verifier still requires
each complete generated sweep deck and its complete sequence of samples.

To regenerate a stopped transfer for a small step identified by a sweep,
use `loaded.deck("stop_sin1k_65_82")` (the case name and zero-based clock).
Run that deck with `run_local.py` alongside the fixed stopped benches. The
recorder includes additional completed stopped units whose decks match the
generator. Their clock history and stimulus phase match the corresponding
continuous sweep.

A same-grid stop reproduces a continuous sweep's circuit, reset, integration
method, timestep and clock edges through the selected transfer. For example,
regenerate the refined 8 kHz trajectory through clock 520 with:

```sh
python "$TB/benches.py" "$W/matched-staged" --sweep-stop sin8k_65 520 --refine-edges
python "$TB/run_local.py" "$W/matched-staged" "$W/matched-out" stop_sin8k_65_520
```

Omit `--refine-edges` for a default-grid trajectory. Read the stopped trace
with `loaded.trace(name, path)` and compare its signed held demand and both DAC
decisions to the continuous sweep. Record the same-grid diagnostic separately
from the higher-precision Gear stop used for nominal settling.
