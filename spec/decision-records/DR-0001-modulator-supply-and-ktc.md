# DR-0001 — Modulator supply, swing and sampling-noise budget

**Status: proposed**

This record states design inputs and sizing assumptions, including the ±1% capacitor-ratio envelope.
Merging it does not ratify them. The [target specification](../target-spec.md#ratification) lists the
evidence still needed.

## Supply decision

Use 1.2 V `sg13_lv_nmos` and `sg13_lv_pmos` devices, complementary transmission gates driven between
ground and VDDA, and separate, nominally equal `cap_cmim` input and DAC sampling capacitors. All
analog clock drivers use VDDA. The clocks stay within the local rails in steady state. The table
compares both domains at the same fractions of supply, temperature, bandwidth and fraction of the
SNDR budget. The capacitance calculation follows below.

| At the lowest operating rail | Selected LV (1.08–1.32 V) | HV alternative (3.0–3.3 V) |
|---|---:|---:|
| Rated differential sine peak, VDDA/4 | 0.270 V | 0.750 V |
| Gate-to-channel drive at midrail before threshold/body effect | 0.54 V | 1.50 V |
| First-stage sampling floor per capacitor at 125 °C | 1.223 pF | 0.159 pF |
| Corresponding plate area at minimum MIM density, rounded up | 906 µm² | 118 µm² |

HV gives the OTA more swing and the switch more drive. A rail-clocked HV driver can see the entire
3.3 V across its gate oxide. IHP specifies a 3.3 V maximum gate-source voltage at **27 °C** with
gate length **≥0.6 µm for HV NMOS, ≥0.5 µm for HV PMOS**. A 3.3 V clock consumes that allowance
before overshoot. Operation over temperature would need separate HV reliability evidence and a 1.2 V
digital interface. [IHP SG13G2 process specification rev. 1.2, pp. 4, 7–10, 13 (PDK
v0.3.0)](https://github.com/IHP-GmbH/IHP-Open-PDK/blob/v0.3.0/ihp-sg13g2/libs.doc/doc/SG13G2_os_process_spec.pdf)

The v0.3.0 HV MOS model also sets warning thresholds of 3.0 V for GS/GD/GB/DS and 1.6 V for DB/SB. A
conventional 3.3 V inverter can reach 3.3 V gate-source when on and 3.3 V drain-body when off. The
LV choice with scaled integrator states meets the voltage budget below and its sampling plates fit
the area target. Its critical checks are switch resistance at low supply and OTA linear swing. [IHP
HV model
parameters](https://github.com/IHP-GmbH/IHP-Open-PDK/blob/v0.3.0/ihp-sg13g2/libs.tech/ngspice/models/sg13g2_moshv_parm.lib#L189-L191)

## Integrator clipping

Let u = (VINP − VINN)/D, D = VREFP − VREFN = VDDA/2, and x1, x2 be the **differential** integrator
outputs in units of D. Relative to each stage’s integrating capacitor, take stage 1 input and DAC
ratios b = a = 1/8 and stage 2 interstage and DAC ratios c = 1/2 and d = 1/8. With both states
initially zero, at each clock take y = +1 if x2 ≥ 0 and −1 otherwise. Both updates use the old
states.

To replay the sweep and PCM checks, install NumPy as listed in
[`verification/requirements.txt`](../../verification/requirements.txt) and run
`python3 -B verification/test_dr0001.py` from the repository root. The [testbench](../../verification/test_dr0001.py)
checks the [model record](../../verification/dr0001-model.json), including the SHA-256 hashes of
the testbench, FIR reference and scorer.

```text
x1_next = x1 + b*u  − a*y
x2_next = x2 + c*x1 − d*y
```

This two-delay, two-feedback loop has unity nominal DC gain from u to mean y. Budget a loaded linear
range of ±0.60 D differential in **each** OTA, or 0.35–0.65 VDDA per pin about VCM. Sweep the input
through ±0.65 D (rated peak ±0.50 D). The table gives upper bounds rounded up from an ideal-state
calculation, including startup.

| Input peak | Largest abs(x1) | Largest abs(x2) |
|---|---:|---:|
| −3 dBFS | 0.301 | 0.217 |
| 0 dBFS | 0.346 | 0.272 |
| +2.28 dBFS | 0.392 | 0.378 |

To reproduce each row, multiply 0.50 by 10^(−3/20), use 0.50, or use 0.65 respectively. At each
amplitude run both DC polarities and 1 and 8 kHz sines starting at 0°, 90° and 270°. Run 65,536
clocks per case at 4.096 MHz. Round u to the nearest multiple of 2⁻²⁴ (ties to even) and use exact
rational state updates. Sweep the nominal ratios and all 16 combinations of independently scaling b,
a, c and d by 0.99 or 1.01. This ±1% envelope is a matching target. Uniform MIM density changes
cancel from the ratios.

At 1.08 V the largest modeled excursions through overload are ≤0.212 and ≤0.205 V differential peak
versus the required ±0.324 V linear range. The ideal cases clear the 2.28 dB **input** overload
target. The circuit test must sweep intermediate amplitudes, DC levels and in-band tones over PVT
and mismatch. Check both pins of both OTAs for linear charge transfer, settled steps and common-mode
control. The actual clipping threshold depends on the loaded OTAs and switch timing.

For the PCM cross-check, use the nominal loop, a −3 dBFS 1 kHz sine starting at zero and the same
input quantization. Discard 1,024 words and score the next 8,192 per the target specification.
The original ideal calculation resets all CIC states to zero, strobes after every 128th bit with
no pipeline delay and rounds ties to even. At 1.08 V this gives 0.13451 V RMS fundamental and
3.68 µV RMS in-band residual (91.26 dB). The [RTL reference](../../verification/decimator/model.py)
uses two clocks of delay and rounds ties upward. On the same bits it gives 0.13451 V RMS fundamental
and 3.49 µV RMS residual (91.71 dB). Both results include only ideal loop quantization and PCM
rounding. Circuit SNDR requires the noise and distortion tests below.

## Sampling capacitors

At 1.08 V, the −3 dBFS tone is 0.270 × 10^(−3/20) / √2 = 0.13516 V RMS differential. Express PCM
noise in input volts using the measured DC conversion gain. The nominal sinc³ gain at 1 kHz is
0.99519, so the 74 dB SNDR limit allows 0.13516 × 0.99519 / 10^(74/20) = **26.84 µV RMS** total
in-band noise and distortion. The 78 dB quiet-input limit is **23.92 µV RMS** using the
corresponding full-scale sine. Allocate **12 µV RMS** to sampling the first-stage input and DAC.
This leaves 24.0 µV RMS of uncorrelated residual at the SNDR tone and 20.7 µV RMS at quiet input.
Coherent errors must be combined at the waveform level.

For each sampling event, assume independent white kT/C noise on each side. Equal input and DAC
capacitors contribute four samples of variance kT/C per clock. Referring the DAC contribution
through a/b, use a variance factor F = 4.1, rounding up 2[1 + (1.01/0.99)²]. C is the **minimum
realized capacitance per side per sampling path**. For sizing, assume unity sampled-noise transfer
to the normalized bitstream. One length-R normalized boxcar reduces white variance by R. The two
further unit-sum boxcars cannot increase total variance, and downsampling a stationary sequence
preserves it. Charging the *whole output band* to the 8 kHz allocation gives the conservative
decimator factor 1/128. Actual switched-noise gain, correlation and aliasing must be checked in the
implemented loop.

```text
T = 398.15 K       k = 1.380649 × 10⁻²³ J/K       R = 128
Cmin = F k T / (R × (12 × 10⁻⁶ V)²) = 1.223 pF
Amin = Cmin / (1.35 fF/µm²) = 906 µm² per capacitor (rounded up)
```

IHP gives MIM area density 1.35 / 1.50 / 1.65 fF/µm² (min/typ/max). Choose **1,000 µm² per sampling
plate**, giving 1.50 pF nominal, 1.35 pF at low density and ≤11.43 µV RMS by this budget. Four
sampling plates occupy 0.004 mm². The two 8× integrating capacitors bring the first-stage plate
subtotal to 0.020 mm². This is a plate estimate excluding fringe, dummies, contacts, spacing, the
second stage and other macro circuitry. Verify realized C, matching and noise over temperature after
extraction. Under the HV comparison the allowed sampling noise scales to 12 × 0.750/0.270 = 33.33 µV
RMS and Cmin scales by (0.270/0.750)². [IHP process specification rev. 1.2, §2.12, p.
13](https://github.com/IHP-GmbH/IHP-Open-PDK/blob/v0.3.0/ihp-sg13g2/libs.doc/doc/SG13G2_os_process_spec.pdf#page=13)

Transfer-phase and OTA noise, second-stage sampling, reference noise, jitter, quantization, PCM
rounding and distortion share the remainder. Qualify the allocation by enabling the first-stage
sampled sources alone, measuring in-band PCM variance, then running the complete noisy converter at
the actual signal gain.

The 84 dB SNDR and 86 dB dynamic range stretch goals would allow only **8.49 µV** and **9.52 µV**
RMS respectively at 1.08 V, using the same signal levels and gain. Both allowances fall below
the conservative 11.43 µV sampling bound. Even with a tighter white-noise estimate of 7.34 µV
through 8 kHz, the remaining uncorrelated allowances would be about 4.26 µV and 6.06 µV RMS.
These goals need a new allocation for all noise and distortion sources. This decision sizes the
plates for the 74/78 dB targets.

To reproduce the tighter estimate, integrate the squared sinc³ magnitude over the input Nyquist
band, retaining all frequencies that fold into ±8 kHz at 32 kS/s. With f in Hz, the variance
factor is the integral of |H(f)|² from −2.048 to +2.048 MHz where
|f − 32000 × round(f/32000)| ≤ 8000, divided by 4.096 MHz. This yields 0.003229. Multiplying
F k T / C by that factor and taking the square root gives 7.34 µV at C = 1.35 pF.

## Switch acquisition and OTA settling

Each phase has half of 1/4.096 MHz, or 122.07 ns. Budget 12 ns per phase for clock edges and
non-overlap. During acquisition require a 10 ppm residual for a full step in 110 ns. For a single RC
pole, (Rsource + Ron) Cload ≤ 110 ns / ln(10⁵) = **9.55 ns**. At 1.65 pF that allows 5.79 kΩ
including source impedance. Parasitic or parallel capacitance reduces that resistance budget. Check
the whole input range at SS, minimum rail and both temperature extremes, including the midrail
handoff between NMOS and PMOS.

During integration reserve a further 10 ns for large-signal slewing, leaving **100 ns** for linear
settling. For both OTAs require a loaded feedback factor β ≥ 0.50 including sampling and parasitic
capacitances. Use 10 ppm of the demanded step for the dynamic tail and 50 ppm for finite-loop-gain
error. These coefficient-error budgets are below the 200 ppm RMS ratio corresponding to 74 dB. Their
effect on distortion and integrator leakage is tested end to end.

| Loaded OTA quantity | Derivation | Across-PVT requirement |
|---|---|---|
| Gain-bandwidth product (GBW) | exp(−2π β GBW × 100 ns) ≤ 10⁻⁵ gives GBW ≥36.65 MHz at β = 0.50 | **≥40 MHz** for each OTA |
| Open-loop DC gain A₀ | 1/(1 + β A₀) ≤ 50 × 10⁻⁶ gives A₀ ≥39,998 V/V or 92.04 dB | **≥93 dB** for each OTA |

The GBW estimate assumes a dominant pole. Measure loaded return ratio and closed-loop steps over the
full linear output window, with extracted load and the worst direction of DAC reversal. Check the
actual end-of-phase error, including slew, extra poles, ringing and common-mode settling. Slow
reference or switch acquisition consumes the same phase time.

## Terminal-voltage budget

IHP specifies LV NMOS and PMOS gate-source magnitude ≤1.65 V **at 125 °C**. The published HV length
and temperature conditions above preclude substituting a generic 3.3 V limit. The process-control
drain breakdown tests in §§2.1–2.5 have their own geometries and bias conditions. Continuous drain,
well and junction operation must use the applicable PDK reliability rules. [IHP process
specification rev. 1.2, §§2.1–2.5 and attachment
A](https://github.com/IHP-GmbH/IHP-Open-PDK/blob/v0.3.0/ihp-sg13g2/libs.doc/doc/SG13G2_os_process_spec.pdf#page=7)

For the selected LV devices the v0.3.0 PSP model sets **1.60 V** for each of the GS, GD, GB, DS, DB
and SB warning thresholds. Apply this stricter bound to all six magnitudes at every design corner,
including either orientation of a pass gate. The LV deck defaults `SWSOA` to zero, so compute
terminal differences from waveforms even when the simulator emits no warning. [IHP LV model
parameters](https://github.com/IHP-GmbH/IHP-Open-PDK/blob/v0.3.0/ihp-sg13g2/libs.tech/ngspice/models/sg13g2_moslv_parm.lib#L185-L187),
[LV model
switch](https://github.com/IHP-GmbH/IHP-Open-PDK/blob/v0.3.0/ihp-sg13g2/libs.tech/ngspice/models/sg13g2_moslv_mod.lib#L1)

Let S = VDDA, with NMOS bodies at ground and PMOS wells at S. The values below use the high-rail
corner S = 1.32 V. During sampling, top plates are near VCM and bottom plates sample the input,
reference or previous stage. During transfer the driven plates return to VCM. Sequence through VCM
so that, while an opposite plate floats, its drive moves by at most 0.25 S from VCM. Capacitive
translation can then take a plate initially at VCM into [0.25 S, 0.75 S]. Allow an additional 50 mV
per node for feedthrough, clock overshoot and common-mode error.

| Phase or device | Expected terminal envelope | Worst magnitude at high rail |
|---|---|---|
| Sample, input transmission gate | At +2.28 dBFS either signal pin lies in [0.3375 S, 0.6625 S]. Gate at 0 or S. | Settled abs(VGS), abs(VGD) ≤0.875 V. |
| Sample DAC/interstage, transfer, hold and reset | Reference, linear OTA outputs, VCM and nominal translated plates all lie within [0.25 S, 0.75 S]. Grade both DAC polarities, including off switches. | Settled abs(VGS), abs(VGD) ≤0.990 V and abs(VDS) ≤0.660 V. |
| Switch edges and non-overlap | Gates in [−0.05, S + 0.05] V and signal diffusions in [0.25 S − 0.05, 0.75 S + 0.05] V (S in volts). | abs(VGS), abs(VGD) ≤1.090 V, abs(VDS) ≤0.760 V, abs(VGB) ≤1.370 V. Signal diffusions remain between their well rails even at low supply. |
| OTA internals, clock drivers, comparator, reset logic and LV domain crossings | Rail-to-rail nodes on either supply may differ by 1.32 V steady state. With 50 mV excursion at both endpoints, budget **1.42 V** between any two terminals. | The six terminal differences retain **≥0.18 V** to the LV model thresholds. Gate-source headroom to the process value at 125 °C is ≥0.23 V. |

For #3, record signed VGS, VGD, VDS, VGB, VSB and VDB extrema by device, phase, time and corner,
plus junction currents. Include non-overlap, feedthrough, reset release, overload, DAC reversals,
independent supply extremes and startup/shutdown with clocks isolated until both rails are valid.
Check PMOS polarity, well bias and junction injection against the applicable device rules. Verify
the assumed floating-plate excursion and 50 mV transient allowance directly. These calculated
envelopes are limits for schematic and extracted waveforms. Reliability sign-off also needs the
device limits applicable to the chosen geometry, temperature and duty cycle.
