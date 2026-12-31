"""Verify run-time receipts before admitting measurements to a nominal record."""

import hashlib
import json
import re

import benches
import decks as d
import loaded
from run_local import require_ngspice, sha
from harness.toolchain import load_pins

BENCH_DECKS = {"clock": benches.clock_deck,
               "static": benches.static_deck, "static2": lambda: benches.static_deck(2)}


def expected_deck(name):
    if name in benches.FORCED:
        return benches.settle_deck(name)
    if name in BENCH_DECKS:
        return BENCH_DECKS[name]()
    if name.startswith("stop_") or name in loaded.RANGES:
        return loaded.deck(name)
    return d.sweep_deck(name)


def clock_hz(deck):
    """Read the source period in seconds from a verified generated transient deck."""
    if deck.stem in ("static", "static2"):
        return None  # DC sweep
    pulse = re.search(r"^Vclk clk (?:0|hold) pulse\(([^)]*)\)$", deck.read_text(), re.MULTILINE)
    if pulse is None:
        raise ValueError(f"{deck}: missing generated source clock")
    return 1 / float(pulse[1].split()[6])


def verify_hash(path, expected):
    if sha(path) != expected:
        raise ValueError(f"{path}: does not match run-time digest")


def verify_unit(unit, netlist, receipt, *, ngspice_min, batch=False, deck_text=None):
    name = unit.name
    try:
        require_ngspice(receipt.get("engine_version"), ngspice_min, batch=batch)
    except ValueError as exc:
        raise ValueError(f"{name}: {exc}") from exc
    deck = unit / f"{name}.spice"
    generated = expected_deck(name) if deck_text is None else deck_text
    expected_hash = hashlib.sha256(generated.encode()).hexdigest()
    verify_hash(deck, expected_hash)
    inputs = receipt["input_sha256"]
    if inputs.get(d.NETLIST.name) != netlist:
        raise ValueError(f"{name}: different simulated netlist")
    if batch:
        if (receipt["id"] != name or receipt["status"] != "pass" or receipt["exit_code"] != 0
                or receipt["deck_sha256"] != expected_hash
                or receipt["include_sha256"].get(d.NETLIST.name) != netlist):
            raise ValueError(f"{name}: failed or inconsistent batch unit")
    else:
        verify_hash(unit / d.NETLIST.name, netlist)
        verify_hash(deck, inputs[deck.name])
        verify_hash(unit / "stdout.bin", receipt["output_sha256"]["stdout.bin"])
    outputs = d.SWEEP_FILES if name in d.CASES else [f"{name}.txt"]
    for f in outputs:
        verify_hash(unit / f, receipt["output_sha256"][f])


def verify_runs(bench, sweep=None, *, partial_sweep=False):
    pins = load_pins()
    additional_stops = sorted(
        p.name for p in bench.glob("stop_*")
        if p.name not in loaded.REQUIRED_STOPS and (p/"run.json").is_file())
    names = [*BENCH_DECKS, *benches.FORCED, *loaded.REQUIRED_STOPS, *loaded.RANGES, *additional_stops]
    units = {name: bench/name for name in names}
    missing = []
    if sweep is None:
        # A diagnostic record can preserve completed observations as the rest
        # of a long campaign runs. The full record always requires every unit.
        missing = [name for name in (*loaded.REQUIRED_STOPS, *loaded.RANGES)
                   if not (units[name]/"run.json").is_file()]
        for name in missing:
            del units[name]
    reference = units["clock"] / d.NETLIST.name
    netlist = sha(reference)
    verify_hash(d.NETLIST, netlist)
    job = None
    versions, engines = set(), set()
    batch_units = {}
    if sweep is not None:
        for name in d.CASES:
            units[name] = sweep/("out-long" if name.startswith("sin1k") else "out-short")/name
        path = sweep/"short.report.json"
        if path.exists():
            report = json.loads(path.read_text())
            short = {name for name in d.CASES if not name.startswith("sin1k")}
            batch_units = {u["id"]: u for u in report["units"]}
            if (report["status"] != "pass" or report["passed"] != len(short)
                    or len(report["units"]) != len(short) or set(batch_units) != short):
                raise ValueError("short: incomplete batch report")
            remote = report["environment"]["remote"]
            pdk = remote["worker_environment"]["pdk"]
            if pdk["variant"] != "ihp-sg13g2":
                raise ValueError("short: unexpected worker PDK")
            versions.add(pdk["install"]["version"])
            job = remote["job_id"]
    if partial_sweep:
        # Preserve completed canonical decks from a longer campaign. Require
        # both RTL inputs, all analog benches, and every claimed unit's receipts.
        for name in d.CASES.keys() - {"dc_p50", "dc_m50"}:
            if name not in batch_units and not (units[name] / "run.json").exists():
                missing.append(name)
                del units[name]
    bench_clocks = {}
    sweep_grids = {}
    for name, unit in units.items():
        batch = name in batch_units
        if batch:
            receipt = batch_units[name]
        else:
            receipt = json.loads((unit/"run.json").read_text())
            if receipt["pdk_variant"] != "ihp-sg13g2":
                raise ValueError(f"{name}: unexpected local PDK")
            versions.add(receipt["pdk_version"])
        generated = None
        if name in d.CASES:
            # Regenerate the entire selected deck, including the unloaded
            # breakpoint source. Any change elsewhere still invalidates the run.
            refined = d.sweep_deck(name, refine_edges=True)
            use_refined = (unit/f"{name}.spice").read_text() == refined
            generated = refined if use_refined else d.sweep_deck(name)
            sweep_grids[name] = "refined clock edges" if use_refined else "default"
        verify_unit(unit, netlist, receipt, ngspice_min=pins["ngspice_min_major"], batch=batch,
                    deck_text=generated)
        bench_clocks[name] = clock_hz(unit/f"{name}.spice")
        engines.add(receipt["engine_version"])
    pin = pins["pdk_version"]
    if versions != {pin}:
        raise ValueError(f"Inconsistent or unpinned simulator PDK revisions: {versions}")
    return units, reference, {"netlist_sha256": netlist, "pdk_variant": "ihp-sg13g2",
                              "pdk_version": versions.pop(), "simulators": sorted(engines),
                              "batch_job": job, "sweep_time_grids": sweep_grids, "bench_fclk_hz": bench_clocks, "unmeasured_benches": sorted(missing)}
