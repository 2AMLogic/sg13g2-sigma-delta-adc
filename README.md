# sg13g2-sigma-delta-adc

A switched-capacitor delta-sigma ADC on the [IHP SG13G2](https://github.com/IHP-GmbH/IHP-Open-PDK) open PDK,
designed by AI agents driving
[klayout-tools](https://github.com/2AMLogic/klayout-tools) and the open-source
flow — cocotb + Icarus and Yosys/OpenROAD on the digital side, xschem + ngspice
on the analog side.

It oversamples a differential analog input with a second-order switched-capacitor delta-sigma modulator and filters the 1-bit bitstream through a synthesizable digital `sinc³` decimation filter to produce 16-bit PCM samples. It is the IHP SG13G2 port of [`sky130-sigma-delta-adc`](https://github.com/2AMLogic/sky130-sigma-delta-adc) and [`gf180-sigma-delta-adc`](https://github.com/2AMLogic/gf180-sigma-delta-adc).

## Status

```
Area (measured, post-layout): not yet measured
Design stage: spec
```

<!-- The two fields above are correct as they stand for a repo where nothing is
     built yet, so there is nothing to fill in here — only to keep current. They
     are a fixed-location summary a chip-level integrator reads without parsing
     the prose below, so the keys, their spelling, and their order do not change.

     Area (measured, post-layout): the as-built area of a DRC-clean,
     LVS-matched layout, as a number with units (e.g. 1.059 mm²), taken from
     this repo's own committed measurement. Never a target, a plan, or an
     estimate — the ratified bound is the AREA row of the target-specification
     table below. Until a layout exists, the literal "not yet measured".

     Design stage: exactly one token, from this ladder, in order —
     spec | schematic-sim | layout-DRC-LVS-clean | extracted-verified | silicon
     — describing what this repo has produced and recorded evidence for, never
     what it is aiming at. One token; not a range, not a hedge, not prose. -->

**Nominal schematic verification is in progress (issue #3).** The modulator uses
stage-two gain boosters, phase-one DAC acquisition and complementary reset
common-mode servos. The revised stage-one input and DAC use separate top plates.
At TT, 27 °C and 1.20 V, both driven clock gaps exceed 1 ns. The 8 kHz
input-acquisition and 1 kHz small-step settling checks exceed their budgets.
Fresh positive and negative 0.50 D captures from this circuit pass the signed sinc³ RTL replay.
The [nominal measurements](sim/modulator-nominal/records/20261231-094854-2e816d3.md) and [additional sweeps](sim/modulator-nominal/records/20261231-095919-143a812.md) cover 9 of the 12 continuous cases.
PVT and rail sequencing (#9), noise and mismatch (#10), and SNDR, dynamic range
and power (#11) remain open.

**What exists:** a second-order modulator netlist (`design/`), a `sinc³` decimator (`rtl/`) with a cocotb regression driven by an ideal modulator model (`verification/`), a [routed `sg13g2_stdcell` implementation of that decimator](flow/records/20270102-160252-30fccce.md) (`flow/`), and an SG13G2 SPICE harness with a wiring smoke test (`sim/`).

**Analog design**

- **Modulator supply.** The design uses 1.2 V `sg13_lv` devices and `cap_cmim` sampling capacitors. Scaled integrator states fit the LV swing budget and the first-stage plates occupy an estimated 0.020 mm². [DR-0001](spec/decision-records/DR-0001-modulator-supply-and-ktc.md) compares switch drive, sampling noise and gate stress across the LV and HV domains.
- **Sub-blocks.** The latch comes from [`sg13g2-comparator`](https://github.com/2AMLogic/sg13g2-comparator). The amplifiers are local: the loop needs about 93 dB of gain, more than [`sg13g2-opamp`](https://github.com/2AMLogic/sg13g2-opamp)'s two-stage OTA is built for. References and bias are ideal sources so far.
- **Mixed-signal layout.** Waits for transient `SNDR` verification across thermal noise, clock jitter, and capacitor mismatch.

## Built agent-native

Every specification, decision record, testbench, and line of documentation in
this repo is produced by AI agents working from a ratified spec and an
append-only evidence trail — not human-authored work that agents merely
assisted with. Verification is the product: every claim traces to a recorded
result. Where the agents hit friction with the open-source tooling — most often
[klayout-tools](https://github.com/2AMLogic/klayout-tools) — that friction gets
filed as a public issue against the tool itself, so the fix benefits everyone
using IHP SG13G2, not just this repo.

## Target specification (partially ratified on merge, issue #1)

The [full specification](spec/target-spec.md) defines the interface, corners
and acceptance tests. Only rows marked Ratified are ratified. Proposed rows are
design inputs awaiting circuit or layout evidence. Stretch figures are future
goals outside the current sizing decision.

| Parameter | Target | Stretch | Status |
|---|---|---|---|
| Supplies (`VDDA` modulator / `VDDD` decimator) | 1.20 V nominal, 1.08–1.32 V each, common ground. `sg13_lv` analog devices and `sg13g2_stdcell` digital logic | — | Proposed |
| References and common mode | `VREFP = 0.75 VDDA`, `VREFN = 0.25 VDDA`, `VCM = 0.50 VDDA` | — | Proposed |
| Differential full-scale input range | Sine peak ±0.25 VDDA, nominally ±0.300 V (0.600 Vpp). At least 2.28 dB overload margin before integrator clipping | — | Proposed |
| Modulator clock (`f_s`) & oversampling ratio (`OSR`) | 4.096 MHz, 0–8 kHz band, bandwidth OSR 256. Decimate by 128 for 32 kS/s | — | Ratified |
| PCM output | Signed 16-bit words, unity DC gain, +16384 at positive full-scale input. Sinc³ gain at 8 kHz is −2.736 dB | — | Ratified |
| In-band `SNDR` / `ENOB` (1 kHz, −3 dBFS, 8 kHz BW) | `SNDR ≥ 74 dB` (`ENOB ≥ 12.0 bits`) across PVT including `kT/C` thermal noise | `SNDR ≥ 84 dB` (`13.7 bits`) | Proposed |
| Dynamic range (`8 kHz` BW) | ≥ 78 dB | ≥ 86 dB | Proposed |
| Total active power (modulator, references, clocks and decimator, TT, 27 °C, nominal rails) | ≤ 3.5 mW | ≤ 2.0 mW | Proposed |
| Area | ≤ 0.45 mm² for the complete routed macro | ≤ 0.28 mm² | Proposed |

Issue #1 takes this target spec through review. A separate EE reviewer and a
separate market reviewer, neither the author of the PR or of the design, read
centrally pinned instructions and record their reviews against the PR's current
head; once every review that applies approves that head, the PR merges without
prior operator sign-off (the operator holds a 24-hour post-merge veto, and
nothing posts `2am/ratification` here). The review instructions are not stored
in this repo, and a new push to the PR starts the reviews over.

## Repo layout

```
design/        schematic netlist of the modulator
flow/          synthesis + place-and-route (Yosys, OpenROAD)
layout/        physical verification (DRC/LVS) + its tooling; artifact locations set by the adopted flow
measurements/  silicon characterization (empty until tape-out)
rtl/           Verilog sources
sim/           analog testbenches + PVT corner results
spec/          ratified spec + decision records
verification/  behavioral model checks and cocotb testbenches
```

## License

Apache License 2.0 — see [LICENSE](LICENSE).
