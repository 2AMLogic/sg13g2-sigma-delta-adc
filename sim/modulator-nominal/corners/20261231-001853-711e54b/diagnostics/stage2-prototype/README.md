# Stage-two prototype

This diagnostic schematic moves the first-stage DAC reference acquisition into
phase one, reducing the reference charge demanded during stage-two integration.
The second OTA uses differential gain boosters on its cascodes and longer
cascode devices. The first OTA and the comparator use their original devices.

Run each supplied deck next to this directory's `sd2_modulator.spice` with
`ngspice -b <deck>`. The archived output retains the final two transfers.
For stage one, the held DAC bottom-minus-top charge already includes its
selected reference. Stage two still applies the selected reference in phase two.

`observations.json` gives the individual clock results. The trial uses
reltol=1e-3 and a 4 ns maximum timestep. Confirmation at the main stopped
bench's tighter tolerance, both input polarities, stability, loaded range,
continuous sine sweeps and RTL replay remain open. The production schematic
and its measurements are identified in the parent record.
