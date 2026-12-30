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

**Just opened, specification phase.** Nothing is designed yet, nothing has been
taped out, and nothing has been measured.

**What exists:** a `sinc³` decimator (`rtl/`) with a cocotb regression driven by an ideal modulator model (`verification/`), and an SG13G2 SPICE harness with a wiring smoke test (`sim/`).

**What does not exist yet:** no modulator schematic, no modulator testbench, and no layout.

**Not being built yet, and what it waits on:**

- **Analog modulator supply domain (`1.2 V` LV vs `3.3 V` HV).** `gf180-sigma-delta-adc` runs its switched-capacitor integrators at 3.3 V with 2.0 fF/µm² MIM capacitors, while SG13G2 offers 1.2 V `sg13_lv` and 3.3 V `sg13_hv` CMOS alongside 1.5 fF/µm² `cap_cmim`. Issue #1 weighs `kT/C` sampling capacitor area against signal swing, switch bootstrapping, and HV gate-stress limits.
- **Sub-blocks.** Reuses [`sg13g2-opamp`](https://github.com/2AMLogic/sg13g2-opamp), [`sg13g2-comparator`](https://github.com/2AMLogic/sg13g2-comparator), and [`sg13g2-bandgap`](https://github.com/2AMLogic/sg13g2-bandgap) where their supply domain and GBW fit the chosen modulator rail.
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

## Target specification (DRAFT — engineering to ratify, see issue #1)

| Parameter | Target | Stretch |
|---|---|---|
| Supplies (`VDDA` modulator / `VDDD` decimator) | OPEN. `VDDD`: 1.2 V ± 10 % (`sg13g2_stdcell`); `VDDA`: 3.0–3.3 V `sg13_hv` vs 1.2 V `sg13_lv` decided in issue #1 | — |
| Modulator clock (`f_s`) & oversampling ratio (`OSR`) | `f_s = 4.096 MHz`, `OSR = 128` (`16 kS/s` Nyquist output rate, `8 kHz` signal bandwidth) | `OSR = 256` |
| Peak `SNDR` / `ENOB` (`f_in = 1 kHz`, `-3 dBFS`, `8 kHz` BW) | `SNDR ≥ 74 dB` (`ENOB ≥ 12.0 bits`) across PVT including `kT/C` thermal noise | `SNDR ≥ 84 dB` (`13.7 bits`) |
| Dynamic range (`8 kHz` BW) | ≥ 78 dB | ≥ 86 dB |
| Differential full-scale input range | OPEN. Scaled to the chosen `VDDA` reference rails with ≥ 2 dB overload margin before integrator clipping | — |
| Total active power (modulator + `sinc³` decimator, `tt`, 27 °C) | ≤ 3.5 mW | ≤ 2.0 mW |
| Macro area (modulator `cap_cmim` array + routed `sinc³` decimator) | ≤ 0.45 mm² (accounting for SG13G2 1.5 fF/µm² MIM density) | ≤ 0.28 mm² |

Issue #1 takes this target spec through review. A separate EE reviewer and a
separate market reviewer, neither the author of the PR or of the design, read
centrally pinned instructions and record their reviews against the PR's current
head; once every review that applies approves that head, the PR merges without
prior operator sign-off (the operator holds a 24-hour post-merge veto, and
nothing posts `2am/ratification` here). The review instructions are not stored
in this repo, and a new push to the PR starts the reviews over.

## Repo layout

```
design/        schematics (xschem)
flow/          synthesis + place-and-route (Yosys, OpenROAD)
layout/        physical verification (DRC/LVS) + its tooling; artifact locations set by the adopted flow
measurements/  silicon characterization (empty until tape-out)
rtl/           Verilog sources
sim/           analog testbenches + PVT corner results
spec/          ratified spec + decision records
verification/  cocotb testbenches
```

## License

Apache License 2.0 — see [LICENSE](LICENSE).
