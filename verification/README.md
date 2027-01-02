# verification

cocotb + Icarus regression for `rtl/sinc3_decimator.v`. It needs no PDK.

## Reproduce CI

Requires Icarus Verilog and Python 3.10–3.13 (cocotb 2.0.1 does not build on
3.14). From the repository root:

```
python3.12 -m venv .venv            # or: uv venv --python 3.12 .venv
.venv/bin/pip install -r verification/requirements.txt   # or: uv pip install -p .venv/bin/python -r ...
(cd sim && ../.venv/bin/python -m unittest discover -s tests -v && ../.venv/bin/python -m deckcheck)
.venv/bin/python -m unittest discover -s verification -v
(cd verification/decimator && ../../.venv/bin/python -m unittest test_scorer -v)
.venv/bin/python verification/run.py
```

`run.py` writes the spectral report to `verification/build/spectrum.json`.
With `PCM_DUMP=<file>` set, the tests also append each captured word list to
that file. [`flow/run.py`](../flow/README.md) uses this to run the same four
tests on the gate-level netlists and compare the words with the RTL's.

## What is checked

- `decimator/model.py` is the reference: a direct FIR convolution with the
  sinc³ impulse response, plus an ideal second-order modulator.
- Every clock: `dout_valid` is high exactly after each 128th accepted bit,
  including with idle cycles between bits.
- DC steps (0, +0.5, −0.5 of full scale) match the reference codes.
- All-ones and all-zeros overload saturate without wrapping and recover to an
  in-range input within three output words.
- A flipped bit or a missing word fails the comparison.

## Spectral regression

| Item | Value |
|---|---|
| Stimulus | 1046.875 Hz (bin 67), −6 dBFS, ideal second-order modulator at 4.096 MHz |
| Output rate / bandwidth | 32 kS/s / 8 kHz |
| Startup discard / capture | 16 / 2048 words |
| Window | periodic Hann; tone ±3 bins and DC bins 0–3 excluded |
| Clean SNDR bound | 94.35 ± 0.5 dB, the reference model's own score |
| Injection check | −60 dB third harmonic at the modulator input; score within 0.3 dB of the value predicted from the clean score and the sinc³ droop |

These numbers characterize the **behavioral** chain only. The modulator is
ideal: no `kT/C` noise, charge injection, OTA gain or slew, jitter or mismatch.
They are not evidence for the ADC's `SNDR`/`ENOB` spec rows. Transistor-level
performance is issue #3.

## Circuit bitstream replay

`replay_circuit.py` feeds the bits recorded by
[`sim/modulator-nominal`](../sim/modulator-nominal/README.md) (one positive and
one negative DC input, +/-0.50 D) into the RTL with cocotb + Icarus.

| Item | Value |
|---|---|
| Latch sampling point | `dout` read 239 ns after the source-clock rise, at the end of phase 2; the latch strobed on `p1` at the start of that clock. 1 means +1, 0 means -1 |
| Startup discard at the modulator | The reset is released 2 us after time 0; bits start with the next whole clock (clock 9) |
| Decimator reset | Synchronous reset for three clocks, released before the first accepted bit |
| Accepted bits | One per modulator clock, no gaps: 1091 bits, 8 words |
| Filter startup discard | 3 words |

The test requires `dout_valid` after exactly each 128th accepted bit, every word
equal to the FIR reference on the same bits, and settled words within 500 codes
of +/-16384 with the sign of the input. Replay checks the simulated netlist
digest, archived schematic and digests of both bitstreams before invoking
Icarus. A passing replay requires the expected cocotb test to execute and
complete all checks. The checks also run under `PYTHONOPTIMIZE=1`.
Default replay and CI use the [current ±0.50 D captures](../sim/modulator-nominal/records/20261231-094854-2e816d3.md). Both streams passed the exact signed FIR comparison and valid timing. The settled means were +16383.6 and -16383.6 codes. The largest individual error was 3 codes for both polarities.

## DR-0001 model replay

The root-level tests check the status of both records and replay the
[supply decision](../spec/decision-records/DR-0001-modulator-supply-and-ktc.md)
against the [committed results](dr0001-model.json). This separate stimulus
uses the decision's capacitor ratios, a −3 dBFS sine and the target spec's
three-bin signal measurement. The test checks the ideal PCM convention and
the RTL reference on the same bits. It requires only Python and NumPy.
