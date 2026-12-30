# rtl

## `sinc3_decimator.v`

Synthesizable third-order CIC (sinc³) decimator, ratio 128, 1-bit in, signed
16-bit PCM out.

**Provenance:** local design, written for this repository (issue #2). It is the
textbook Hogenauer CIC (three integrators, three combs, modulo arithmetic). No
RTL was copied. The GF180 and SKY130 sibling repos were read as references;
their filters are order-4 CIC plus FIR and are a different design.

**Arithmetic:** `din` 1/0 means +1/−1. The CIC gain is 128³ = 2²¹ on a 22-bit
modular datapath. The output is `round(value × 32768)`, round half up,
saturated to [−32768, 32767], so all ones reads +32767 and all zeros −32768.

**Timing:** synchronous active-high reset, equivalent to a history of zeros
(−1.0). `din_valid` qualifies input bits. `dout_valid` is high for one clock,
the clock after every 128th accepted bit. At a continuous 4.096 MHz that is
32 kS/s.

**Response:** with `x[n]` the accepted bits and `h` the convolution of three
128-long boxcars (382 taps), word `m` is `Σ h[k]·x[128(m+1) − 3 − k]`. The
integrators give two bits of delay.

**Settling:** after a change of input, at most three output words are
transient; the fourth word after the change depends only on the new input. This
also covers recovery from overload and the start-up after reset.

The converter's clock, ratio and output rate are decided in issue #1. This
block fixes the ratio at 128.
