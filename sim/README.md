# sim

Testbenches and PVT corner results (ngspice). `harness/` is the generic
sim-harness core (see `harness/README.md`), configured here for IHP SG13G2.

| Path | Contents |
|---|---|
| `pdk.json` | SG13G2 model libraries (`cornerMOSlv.lib`, `cornerCAP.lib`) and required OSDI binaries |
| `toolchain.json` | Pinned IHP-Open-PDK `0.3.0`, ngspice ≥ 46 |
| `smoke-switch-cap/` | Transient smoke: `sg13_lv_nmos` switch charging a `cap_cmim`, with its records |
| `modulator-nominal/` | Nominal-tuple schematic smoke of the modulator, with its records |
| `deckcheck.py` | 45-tuple deck-composition selftest (no PDK, no simulator) |
| `tests/` | Harness tests against a fixture PDK (no PDK, no simulator) |

## Corners

| Process | MOS section | MIM section |
|---|---|---|
| `tt` | `mos_tt` | `cap_typ` |
| `ff` | `mos_ff` | `cap_bcs` (low C) |
| `ss` | `mos_ss` | `cap_wcs` (high C) |
| `fs` | `mos_fs` | `cap_typ` |
| `sf` | `mos_sf` | `cap_typ` |

Temperatures are −40/27/125 °C; supply is 1.2 V ± 10 % (`sg13_lv`). The
modulator supply domain is still issue #1's decision.

## Without a PDK

From `sim/`:

```
python3 -m unittest discover -s tests -v
python3 -m deckcheck                # 45/45 tuples; exit 0
python3 -m deckcheck --sabotage     # forced-typical fixture; exit 1
```

## With the PDK

Point the harness at IHP-Open-PDK v0.3.0 with the OSDI binaries built, either
through `SG13G2_PDK_PATH=/path/to/ihp-sg13g2`, through `PDK_ROOT`, or from a
standard location such as `~/share/pdk`. From `sim/`:

```
# smoke: one point (tt, 27 C, 1.2 V), nothing recorded
python3 -m harness.cli run smoke-switch-cap --no-write
# smoke, writing an evidence record
python3 -m harness.cli run smoke-switch-cap --subset-reason "wiring smoke: tt, 27 C, 1.2 V only"
# corner-switching negative control: 10 ngspice runs (5 corners, normal and sabotaged)
python3 -m harness.cli selftest smoke-switch-cap --corners mos
```

The `selftest` command is a multi-corner grid run by local ngspice processes.
On a shared dispatch host, do not run it (see the host rules).
