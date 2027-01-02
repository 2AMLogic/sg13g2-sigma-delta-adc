# flow

Synthesis and place-and-route recipes (Yosys, OpenROAD), driven through klt.

## Decimator (`rtl/sinc3_decimator.v`)

```
.venv/bin/python flow/run.py      # run everything, append records/<id>/
python3 flow/run.py --check       # judge the committed records; needs no tools
python3 -m unittest flow.test_run -v  # test the record checks without a PDK
```

`run.py` needs the `.venv` of [`verification/`](../verification/README.md),
IHP-Open-PDK 0.3.0, `openroad`, `yosys`, Icarus 13 and `uvx`. It takes `klt`
from the pin in [`layout/toolchain.json`](../layout/toolchain.json) and runs,
in order:

| Step | Input |
|---|---|
| Synthesis on `sg13g2_stdcell`, slow corner | `request-synthesize.json` |
| Place-and-route with the `sg13g2` power preset | `request-par.json` |
| Control: the same route with no `power` block | `request-par-nopower.json` |
| STA and SDF at the three 1.2 V corners, extracted parasitics | `request-sta.json` |
| Extraction, LVS, ERC, curated `sg13g2` DRC | `request-lvs.json`, `erc-spec.json` |
| Control: ERC with an n-well tie that cannot exist | generated from `erc-spec.json` |
| cocotb regression on the RTL, the synthesized netlist (zero delay) and the routed netlist (slow and fast SDF) | `request-sim-*.json` |
| Switching activity at the SNDR stimulus, then average power | `power_bench.v`, `request-sim-activity.json`, `request-power.json` |
| Controls: power with an idle input, and with the engine's default activity | same |

The runner stages each record in `flow/build/` and publishes it only after
`--check` passes. The extraction report must identify the same GDS checked
by DRC and ERC and the same gate SPICE used by LVS. The checker compares
hashes of the uncompressed files. Each STA corner must report complete
constraints, including I/O delays. The routed cell area must be finite,
positive and no larger than the core.

The checker compares each simulation's DUT and SDF hashes
with the synthesis, routing and timing evidence. It also checks the clock,
routed parasitics, power library and VCD hashes for the tone and idle runs.
The annotated nets plus clock nets must cover the signal count reported by
SPEF annotation. OpenROAD 26Q4 also counts VDD and VSS in its activity total.
The PDK name and version come from the route report. If klt has no install
digest, `summary.json` records `install_sha256` as `null`.

**Constraints.** The clock is 4.096 MHz (244.140625 ns). These boundary values
are assumptions until the modulator and the macro's output are designed: inputs
arrive 1.0 to 122.07 ns (half a clock) after the clock edge with a 0.5 ns slew,
outputs must be valid half a clock before the next edge, and each output
drives 50 fF. No clock uncertainty or derate is applied.

**Latest record:** [20270102-160252-30fccce](records/20270102-160252-30fccce.md). It claims no row of the
[target specification](../spec/target-spec.md).

## Structural power delivery (T1 item 11)

**Every `klt place-and-route` request in this directory carries a `power`
block, except the negative control `request-par-nopower.json`, and every
digital claim built on one is gated on three reads, not one.** Without `request.power`, `klt place-and-route` still reaches
`target_stage: "route"` and reports `status: "ok"` having run no `tapcell`,
no `global_connect`, no `pdngen` and no filler placement — the routed DEF
has no `SPECIALNETS` section at all, and gate-level LVS still reports
`match`, because a signal-only compare has nothing to say about power. That
is the exact shape `sky130-fpga#41` and `sky130-usb2-phy#59` shipped with.

**`power.row_rail.emitted: true` in a response is not evidence of a PDN
either.** It is a `sky130_fd_sc_hd`-only routing-obstruction fallback
(klayout-tools issue #1442): a real, drawn row-rail shape that keeps the
router from treating a standard cell's own `VPWR`/`VGND` rail as open space
even when `request.power` was omitted entirely. It draws no strap grid, runs
no `tapcell`, and inserts no filler — `emitted: true` only means the
fallback fired, never that a PDN exists.

The three gates, and where each is read:

1. **`power.pdn: true`** in the P&R response with `power.placed.status:
   "complete"`, and either a named tapcell master or **`power.tapless: true`**.
   `sg13g2_stdcell` is tapless: its cells carry their own well and substrate
   ties, so the `sg13g2` preset reports `tapcell_master: null` and
   `endcap_master: null`. The tap evidence is then gate 3's `missing_tie`
   check, which counts only if the ERC spec declares both ties.
2. **`power_connectivity.status: "match"`** in a `klt lvs` response — which
   requires `reference.form: "gate-level-verilog"`, the only reference form
   for which `klt lvs` runs the power/ground half of the compare at all.
   Gate on **both** `status` and `power_connectivity.status`; the exit code
   reflects the signal verdict only.
3. **A `klt erc` supply read** declaring `power_net`/`ground_net` as
   `"kind": "supply"` over every strap layer, and the well and substrate
   ties, reporting one electrical island per supply and zero `missing_tie`.

`request-par.json` gets its grid from `"power": {"preset": "sg13g2"}`: Metal1
rails on the cell rows, with TopMetal1 and TopMetal2 straps. `erc-spec.json`
declares both supplies, the n-well tie to VDD and the substrate tie to VSS.
`run.py` applies all three gates and requires the route without a `power` block
to fail gate 1.
