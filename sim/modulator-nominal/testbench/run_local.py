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


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def run(staged, root, name):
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
    version = subprocess.check_output(["ngspice", "--version"], text=True)
    env = dict(os.environ, PDK_ROOT=str(pdk.path.parent))
    with (unit / "stdout.bin").open("wb") as log:
        result = subprocess.run(["ngspice", "-b", deck], cwd=unit, env=env,
                                stdout=log, stderr=subprocess.STDOUT)
    result.check_returncode()
    with (unit / "stdout.bin").open("rb") as log:
        if any(b"error:" in line.lower() or b"simulation(s) aborted" in line.lower() for line in log):
            raise ValueError(f"{unit}: ngspice reported an error")
    outputs = ["samples.txt", "held.txt", "extrema.txt"] if name in d.CASES else [f"{name}.txt"]
    for filename in outputs:
        if not (unit / filename).stat().st_size:
            raise ValueError(f"{unit}: empty {filename}")
    if hashes != {f: sha(unit / f) for f in inputs}:
        raise ValueError(f"{unit}: inputs changed while ngspice ran")
    receipt = {"pdk_variant": pdk.variant, "pdk_version": pdk.version,
               "engine_version": version.splitlines()[1].strip("* "),
               "input_sha256": hashes,
               "output_sha256": {f: sha(unit / f) for f in outputs + ["stdout.bin"]}}
    (unit / "run.json").write_text(json.dumps(receipt, indent=2) + "\n")


if __name__ == "__main__":
    for name in sys.argv[3:]:
        run(Path(sys.argv[1]), Path(sys.argv[2]), name)
