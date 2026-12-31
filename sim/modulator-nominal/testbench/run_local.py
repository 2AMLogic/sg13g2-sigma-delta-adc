#!/usr/bin/env python3
"""Run staged decks in fresh unit directories and bind inputs and outputs to that run."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import decks as d

sys.path.insert(0, str(d.ROOT / "sim"))
from harness.pdk import find_pdk
from harness.toolchain import load_pins, parse_ngspice_major


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def validate_log(path):
    with path.open("rb") as log:
        for line in log:
            lower = line.lower()
            if (b"error:" in lower or b"simulation(s) aborted" in lower
                    or b"incomplete transient" in lower
                    or b"no. of data rows : 0" in lower):
                raise ValueError(f"{path.parent}: ngspice reported an incomplete or failed solve")


def require_ngspice(version, minimum, *, batch=False):
    """Accept local ngspice banners and the batch runner's bare major version."""
    major = None
    if isinstance(version, str):
        if batch and version.isdecimal():
            major = int(version)
        elif version.startswith("ngspice-"):
            major = parse_ngspice_major(version)
    if major is None or major < minimum:
        raise ValueError(f"expected ngspice >= {minimum}, found {version!r}")


def run(staged, root, name):
    banner = subprocess.check_output(["ngspice", "--version"], text=True)
    lines = (line.strip("* \t") for line in banner.splitlines())
    version = next((line for line in lines if line.startswith("ngspice-")), "unknown")
    require_ngspice(version, load_pins()["ngspice_min_major"])
    pdk = find_pdk()
    if pdk.version == "unknown" or pdk.variant != "ihp-sg13g2":
        raise ValueError("The nominal record needs a revision-stamped ihp-sg13g2 installation")
    unit = root / name
    unit.mkdir(parents=True)
    deck = f"{name}.spice"
    inputs = [d.NETLIST.name, deck]
    for filename in inputs:
        shutil.copyfile(staged / filename, unit / filename)
    hashes = {f: sha(unit / f) for f in inputs}
    env = dict(os.environ, PDK_ROOT=str(pdk.path.parent))
    with (unit / "stdout.bin").open("wb") as log:
        result = subprocess.run(["ngspice", "-b", deck], cwd=unit, env=env,
                                stdout=log, stderr=subprocess.STDOUT)
    result.check_returncode()
    validate_log(unit / "stdout.bin")
    outputs = ["samples.txt", "held.txt", "extrema.txt"] if name in d.CASES else [f"{name}.txt"]
    for filename in outputs:
        if not (unit / filename).stat().st_size:
            raise ValueError(f"{unit}: empty {filename}")
    if hashes != {f: sha(unit / f) for f in inputs}:
        raise ValueError(f"{unit}: inputs changed while ngspice ran")
    receipt = {"pdk_variant": pdk.variant, "pdk_version": pdk.version,
               "engine_version": version,
               "input_sha256": hashes,
               "output_sha256": {f: sha(unit / f) for f in outputs + ["stdout.bin"]}}
    (unit / "run.json").write_text(json.dumps(receipt, indent=2) + "\n")


if __name__ == "__main__":
    for name in sys.argv[3:]:
        run(Path(sys.argv[1]), Path(sys.argv[2]), name)
