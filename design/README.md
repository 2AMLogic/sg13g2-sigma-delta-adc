# design

## `sd2_modulator.spice`

Transistor-level schematic netlist of the second-order switched-capacitor
delta-sigma modulator on SG13G2. It is hand-written as SPICE subcircuits, not
drawn in xschem. `gen_netlist.py` writes it so that the two differential halves
cannot drift apart; edit the generator, never the netlist
(`python3 design/gen_netlist.py --check`).

Devices: `sg13_lv_nmos`, `sg13_lv_pmos`, `cap_cmim`, `rppd`. Top cell:
`sd2_modulator vinp vinn vrefp vrefn vcm clk rst dout doutb vdd vss`
(`dout` = 1 means y = +1; `rst` high shorts the integrating capacitors).

| Subcircuit | Content |
|---|---|
| `clkgen` | Two-phase non-overlapping clock from `clk`, with early (`p1e`, `p2e`) falling edges for bottom-plate sampling |
| `tg_input`, `tg_track`, `tg_sw`, `tg_sample`, `tg_small` | Complementary transmission gates, L = 0.13 µm. The stage-one input bottom and top switches use 30/80 and 30/90 µm NMOS/PMOS widths. The other signal switches use 10/30 µm, the smaller phase-one top clamps 4/12 µm, and the common-mode feedback switches 1/2 µm. |
| `sd2_loop` | Both integrator stages, sampling and integrating capacitors, one-bit DAC |
| `ota`, `ota2` | Fully differential two-stage amplifiers. Both use folded-cascode PMOS input and cascoded PMOS common-source output with 2 pF Miller compensation and a 400 ohm `rppd` nulling resistor. Stage two adds differential cascode gain boosters and longer cascodes. |
| `sccmfb` | Switched-capacitor common-mode feedback, one per amplifier stage. The stage-one output loop uses 14 µm refresh capacitors. |
| `cm_reset`, `cm_reset_p` | Reset-only transistor servos initializing the output and internal common-mode feedback control nodes, respectively |
| `comparator` | StrongARM latch with SR hold |
| `bias` | Current mirrors from ideal references; ideal cascode gate voltages |

### Realized ratios

The unit capacitor is 15.81 um x 15.81 um (250 um2, 0.375 pF at 1.5 fF/um2);
every ratio is an integer multiple of identical units.

| Capacitor (per side) | Units | Nominal | Ratio to Ci |
|---|---:|---:|---:|
| Stage 1 input, `Cin` | 4 | 1.5 pF | b = 1/8 |
| Stage 1 DAC, `Cdac1` | 4 | 1.5 pF | a = 1/8 |
| Stage 1 integrating | 32 | 12 pF | |
| Stage 2 interstage, `Cs2` | 4 | 1.5 pF | c = 1/2 |
| Stage 2 DAC, `Cdac2` | 1 | 0.375 pF | d = 1/8 |
| Stage 2 integrating | 8 | 3 pF | |

This is the loop of [DR-0001](../spec/decision-records/DR-0001-modulator-supply-and-ktc.md):
`x1 += (u - y)/8`, `x2 += x1/2 - y/8`, in units of D = VREFP - VREFN.

### Phase timing

| Time in the 244.14 ns clock | Event |
|---|---|
| Source clock rises | `p1`, `p1e` rise. The latch strobes on `p1` and decides on the held stage-2 output. Both stages sample their signal and the opposite reference selected by the one-bit decision. |
| Source clock falls | `p1e` falls (top plates released), the delayed `p1` falls after the held charges settle, then the interlock enables `p2` and `p2e`. Both stages transfer the held signal and DAC charge; both lower DAC plates connect to VCM. |
| Next rise | The shorter phase-two delay releases its bottom plates and the interlock enables phase one. |

Stage one gives the input and DAC capacitors independent top plates. Each
samples against VCM in phase one and connects to the same summing node in
phase two. This prevents the moving input from redistributing charge onto
the DAC capacitor after the top switches open. The wider input switch pair
tracks the sine slew through the 100 Ω pin drivers. Its bottom-plate
transmission gate balances NMOS and PMOS conductance over the input swing.
The stage-one DAC clamp and the shared stage-two top-plate clamp use the
smaller 4/12 µm devices to limit charge injection.
The six inverters that delay the phase-one bottom-plate release use 1.3 µm
channels. The interphase delays and the phase-two release chain use 0.5 µm
channels.

### Assumptions

These are bench or netlist assumptions, not ratified values.

- VDDA = VDDD = 1.20 V, one common ground.
- VREFP = 0.9 V, VREFN = 0.3 V, VCM = 0.6 V, each an ideal source behind
  100 ohm with 100 pF at the macro pin. Inputs are ideal sources behind
  100 ohm. There is no on-macro reference buffer.
- Bias: ideal 20 uA, 20 uA, 25 uA and 100 uA current sources; ideal cascode
  gate voltages VDD - 0.75 V (PMOS) and 0.6 V (NMOS). No bias generator is
  designed.
- The reset pulse `rst` is supplied by the bench. The reset-only common-mode servos establish a DC control voltage for
  the otherwise floating SC feedback cap. The internal loop uses a PMOS
  detector to accommodate its higher target voltage; the output loop uses
  an NMOS detector. Their tail currents are disabled
  and their outputs disconnected when reset is released. The SC feedback
  loops then maintain common mode. The sweeps
  score transfers from clock 16, and the settling bench holds reset for 16
  clocks.
- Schematic only: no layout parasitics, noise or mismatch.

### Reused blocks

`comparator` is copied from
[sg13g2-comparator](https://github.com/2AMLogic/sg13g2-comparator)
`design/comparator.spice` at commit `33dc4de4d`, device lines unchanged
(redundant `ng=1 m=1` omitted). Its tail bias is a local diode at 100 uA. Its
offset and noise were not re-qualified here. All other subcircuits are local to
this repository. `rtl/sinc3_decimator.v` is used unchanged.

### Stage-two gain and reference acquisition

The stage-two cascodes use four matched differential auxiliary amplifiers,
one for each NMOS/PMOS cascode pair in the two transistor stages. Cross-coupled
mirror loads amplify the cascode source voltage difference. High-value
`rppd` resistors reference the gate common mode to the existing ideal cascode
bias voltages. The greater differential gain addresses the finite-gain
error on small cancellation transfers.

Both feedback capacitors now acquire the selected opposite reference in phase
one. The stage-one DAC capacitor previously switched to the reference in
phase two, overlapping that reference recovery with the stage-two settling
window. The same reference acquisition change is applied to stage two. The
capacitor ratios and ideal state-update equations above continue to apply.
The phase-two decoder is retained as a clock load in this measured revision.
