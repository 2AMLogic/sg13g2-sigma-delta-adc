# SG13G2 delta-sigma ADC target specification

**Status: partially ratified**

Only the rows marked Ratified below (Rates and PCM scale) are ratified. Every other row is Proposed:
it is a design input for #3, and it is not a ratified bound until the evidence listed under
[Ratification](#ratification) exists.

The macro converts a balanced differential input to signed 16-bit PCM. Two switched-capacitor
integrators and a 1-bit feedback DAC run at 4.096 MHz. A third-order sinc decimator delivers one
word every 128 clocks. The targets below apply to the complete signal path.
[DR-0001](decision-records/DR-0001-modulator-supply-and-ktc.md) derives the analog limits.

## Electrical interface and sample rates

| Quantity | Design target | Status |
|---|---|---|
| Supplies | SG13G2 thin-oxide LV analog devices and 1.2 V digital standard cells. VDDA and VDDD are each 1.20 V nominal, 1.08–1.32 V at the macro, with a common ground. | Proposed |
| References and common mode | Ratiometric targets VREFP = 0.75 VDDA, VREFN = 0.25 VDDA and VCM = 0.50 VDDA (0.90, 0.30 and 0.60 V nominal). The 1-bit DAC applies either polarity of the differential span D = VREFP − VREFN = 0.50 VDDA. | Proposed |
| Input range | v = VINP − VINN, with VINP/N = VCM ± v/2. Define 0 dBFS as a sine with peak **A = 0.50 D = 0.25 VDDA**. Nominally v ranges from −0.300 to +0.300 V (0.600 Vpp differential, 0.212 V RMS sine). Each input pin moves between 0.450 and 0.750 V. A ranges from 0.270 to 0.330 V over supply. | Proposed |
| Overload before integrator clipping | Each stage must remain in its characterized linear range through 0.65 D peak at every PVT point. This gives at least 20 log₁₀(0.65/0.50) = **2.28 dB** above rated full scale. At 1.08 V, test through 0.351 V differential peak, including both polarities. Monitor each OTA output through acquisition, transfer and startup. | Proposed |
| Rates | Signal band 0–8 kHz, modulator clock 4.096 MHz. Bandwidth-defined OSR = 4.096 MHz / (2 × 8 kHz) = **256**. Decimation factor R = 128 yields **32 kS/s**, output Nyquist frequency 16 kHz. | Ratified |
| PCM scale | Map bit 1 to +1 and bit 0 to −1. Normalize the sinc³ to unity DC gain, multiply by 32768, round to nearest with ties upward and saturate to signed 16 bits. A normalized mean of +0.5 gives code +16384. This scale leaves room to observe overload above the analog 0 dBFS point. | Ratified |

The original draft in issue #1 called 128 the OSR and listed 16 kS/s. We retain the clock, band
and factor of 128. The 16 kS/s figure is the minimum Nyquist sampling rate for the signal band.
The draft stretch OSR of 256 follows directly from the bandwidth definition. The third-order CIC
uses differential delay M = 1 at the word rate and magnitude `|sin(πRf/f_s)/(R sin(πf/f_s))|³`.
Its gain is −0.042 dB at 1 kHz and −2.736 dB at 8 kHz. The delivered band includes that droop.
The [decimator interface](../rtl/README.md) defines the word timing and valid strobe.

## Performance and acceptance

The Target column gives the acceptance limits, all still Proposed. Stretch figures are future goals
outside this ratification and the sizing in DR-0001. The sampling budget supports the 74 dB SNDR and 78 dB
dynamic range targets. The stretch figures require a separate noise and distortion budget.

| Quantity | Target | Stretch | Measurement | Status |
|---|---:|---:|---|---|
| In-band SNDR | ≥74 dB | ≥84 dB | At each PVT point, 1 kHz at −3 dBFS (0.708 A peak). Also report the peak from an amplitude sweep. ENOB by (SNDR − 1.76)/6.02 is 12.0 bits at target and about 13.7 at stretch, without amplitude correction. | Proposed |
| Dynamic range | ≥78 dB | ≥86 dB | Ratio of the 0 dBFS sine RMS at the measured 1 kHz gain to RMS output in 0–8 kHz with both inputs tied to VCM. Include idle tones and thermal noise. | Proposed |
| Combined active power | ≤3.5 mW | ≤2.0 mW | Sum average supply power for the modulator, on-macro reference/clock circuitry and running decimator at TT, 27 °C, nominal rails and the SNDR stimulus. | Proposed |
| Macro area | ≤0.45 mm² | ≤0.28 mm² | Measure the bounding area of the DRC-clean, LVS-matched macro including analog devices, MIM arrays, routed digital logic and their interconnect. | Proposed |

Use TT/SS/FF/SF/FS MOS, low/typical/high MIM density, −40/27/125 °C and min/nominal/max supplies.
Vary the two supplies independently. Include capacitor-ratio mismatch, switch injection, finite OTA
gain and slew, reference noise, sampled thermal noise and clock jitter in converter qualification.
Record assumptions, actual corners, mismatch samples and noise seeds.

Score settled, valid PCM from the implemented decimator. Record startup discard and use a coherent
1 kHz capture of at least 1,024 words in multiples of 32. Remove the mean, apply a periodic Hann window and integrate
one-sided power above DC through 8 kHz with the window's power normalization. For SNDR, take the
fundamental bin and its two neighbors as signal and count every other in-band bin, including
harmonics and aliases, in the denominator. Retain all in-band bins for the quiet-input dynamic-range
run. Verify sampled noise against DR-0001 with a noise-disabled control.

Issue #2 covers the harness and the [digital regression](../verification/README.md). Issue #3
covers the loaded circuit, both integrator swings, terminal stresses, noisy end-to-end performance
and combined active power. The area target requires a post-layout measurement.

## Ratification

An EE reviewer and a market reviewer must each record approval of the same PR head using the
centrally pinned instructions. They must be distinct, and neither may have authored the PR or the
design. A new head requires both reviews again. The rows marked Ratified are ratified on merge of the
approved head. Proposed rows and DR-0001 stay proposed after that merge. The operator may veto within
24 hours after merge. [Repository ratification procedure](../CLAUDE.md)

A later PR may ratify a Proposed row once a committed testbench and record show the following.

| Proposed row | Evidence needed |
|---|---|
| Supplies; References and common mode | Pinned-PDK bench with independent supply extremes: loaded references, common mode and device stresses through switching and rail sequencing. |
| Input range; Overload before integrator clipping | DC and in-band sweeps through rated range and overload across PVT: switch acquisition, both OTA outputs and end-of-phase errors. |
| In-band SNDR | The specified tone scored through the noisy converter and implemented decimator across the declared corners. |
| Dynamic range | Measured 1 kHz gain and quiet-input PCM power through 8 kHz at each required corner, including idle tones and folded noise. |
| Combined active power | Average current on both rails at the specified TT stimulus, including references, clock drivers and the running decimator. |
| Macro area | Bounding box of the DRC-clean, LVS-matched macro. |

DR-0001 additionally needs seeded capacitor-mismatch runs, with a deterministic control, that
establish coverage of the ±1% ratio envelope against a stated acceptance criterion.
