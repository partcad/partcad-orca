#!/usr/bin/env python3
#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Whether this image can slice a part the way the route slices one.

Run at build time, so that an image which cannot is never published: a 10 mm
cube, written as the ASCII STL a slicer reads, sliced headless by the OrcaSlicer
this image carries, with a machine, a process and a filament preset of its own
that go together -- found among the presets it ships with, and printed, so that
the tests run in this image can name them (PARTCAD_ORCA_PRESETS).

As the route hands them over: each flattened down what it inherits (the command
line reads no preset's ancestors), and the process told it suits the machine.
"""

import glob
import json
import os
import re
import subprocess
import sys
import tempfile

CUBE = """solid cube
facet normal 0 0 -1
outer loop
vertex 0 0 0
vertex 10 10 0
vertex 10 0 0
endloop
endfacet
facet normal 0 0 -1
outer loop
vertex 0 0 0
vertex 0 10 0
vertex 10 10 0
endloop
endfacet
facet normal 0 0 1
outer loop
vertex 0 0 10
vertex 10 0 10
vertex 10 10 10
endloop
endfacet
facet normal 0 0 1
outer loop
vertex 0 0 10
vertex 10 10 10
vertex 0 10 10
endloop
endfacet
facet normal 0 -1 0
outer loop
vertex 0 0 0
vertex 10 0 0
vertex 10 0 10
endloop
endfacet
facet normal 0 -1 0
outer loop
vertex 0 0 0
vertex 10 0 10
vertex 0 0 10
endloop
endfacet
facet normal 0 1 0
outer loop
vertex 0 10 0
vertex 10 10 10
vertex 10 10 0
endloop
endfacet
facet normal 0 1 0
outer loop
vertex 0 10 0
vertex 0 10 10
vertex 10 10 10
endloop
endfacet
facet normal -1 0 0
outer loop
vertex 0 0 0
vertex 0 0 10
vertex 0 10 10
endloop
endfacet
facet normal -1 0 0
outer loop
vertex 0 0 0
vertex 0 10 10
vertex 0 10 0
endloop
endfacet
facet normal 1 0 0
outer loop
vertex 10 0 0
vertex 10 10 0
vertex 10 10 10
endloop
endfacet
facet normal 1 0 0
outer loop
vertex 10 0 0
vertex 10 10 10
vertex 10 0 10
endloop
endfacet
endsolid cube
"""


PROFILES = os.path.join(os.environ.get("PARTCAD_ORCA_RESOURCES", "/opt/orcaslicer/resources"), "profiles")
LISTS = {"machine": "machine_list", "process": "process_list", "filament": "filament_list"}


def _index():
    """'{vendor: {kind: {name: path}}}', from each vendor's index of the presets it ships."""
    found = {}
    for index in sorted(glob.glob(os.path.join(PROFILES, "*.json"))):
        vendor = os.path.basename(index)[: -len(".json")]
        try:
            with open(index, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            continue
        found[vendor] = {
            kind: {e["name"]: os.path.join(PROFILES, vendor, e["sub_path"]) for e in data.get(key) or []}
            for kind, key in LISTS.items()
        }
    return found


def _load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _flat(index, vendor, kind, name):
    """The preset with what it inherits under it: the vendor's own ancestors first, then the filament library's."""
    chain = []
    while name:
        path = next(
            (index[v][kind][name] for v in (vendor, "OrcaFilamentLibrary") if name in index.get(v, {}).get(kind, {})),
            None,
        )
        if path is None:
            raise KeyError("%s preset '%s' of %s inherits one nobody ships" % (kind, name, vendor))
        chain.append(_load(path))
        name = chain[-1].get("inherits")
    done = {}
    for data in reversed(chain):
        done.update(data)
    return done


def _choose(index):
    """A machine of OrcaSlicer's, with a process and a filament preset that go with it: '(vendor, names)'."""
    for vendor in sorted(index):
        presets = {kind: {n: _load(p) for n, p in index[vendor][kind].items()} for kind in LISTS}
        usable = {
            kind: sorted(n for n, d in found.items() if str(d.get("instantiation", "")).lower() == "true")
            for kind, found in presets.items()
        }
        for machine in usable["machine"]:
            process = next(
                (n for n in usable["process"] if machine in (presets["process"][n].get("compatible_printers") or [])),
                None,
            )
            filament = next(
                (
                    n
                    for n in usable["filament"]
                    if machine in (presets["filament"][n].get("compatible_printers") or [machine])
                ),
                None,
            )
            if process and filament:
                return vendor, (machine, process, filament)
    return None, None


def main() -> int:
    executable = os.environ.get("PARTCAD_ORCA_SLICER", "/usr/local/bin/orca-slicer")
    index = _index()
    vendor, names = _choose(index)
    if not names:
        print(
            "no machine among OrcaSlicer's presets (%s) has a process and a filament preset" % PROFILES, file=sys.stderr
        )
        return 1
    machine, process, filament = names
    with tempfile.TemporaryDirectory() as work:
        model = os.path.join(work, "cube.stl")
        with open(model, "w") as f:
            f.write(CUBE)
        files = []
        for kind, name in (("machine", machine), ("process", process), ("filament", filament)):
            preset = _flat(index, vendor, kind, name)
            preset.update({"type": kind, "from": "User", "name": "check " + kind, "inherits": name})
            if kind == "process":
                preset["compatible_printers"] = [machine]
                preset["compatible_printers_condition"] = ""
            path = os.path.join(work, kind + ".json")
            with open(path, "w") as f:
                json.dump(preset, f)
            files.append(path)
        out = os.path.join(work, "out")
        os.makedirs(out)
        argv = [
            executable,
            "--arrange",
            "1",
            "--slice",
            "0",
            "--load-settings",
            "%s;%s" % (files[0], files[1]),
            "--load-filaments",
            files[2],
            "--outputdir",
            out,
            model,
        ]
        done = subprocess.run(argv, capture_output=True, text=True, timeout=600)
        written = glob.glob(os.path.join(out, "*.gcode"))
        if done.returncode != 0 or not written:
            print("OrcaSlicer did not slice a cube:\n%s%s" % (done.stdout, done.stderr), file=sys.stderr)
            return 1
        with open(written[0], encoding="utf-8", errors="replace") as f:
            program = f.read()
        if not re.search(r"^; printer_model = \S", program, re.MULTILINE):
            print("OrcaSlicer sliced a cube for no printer: its presets were not read", file=sys.stderr)
            return 1
    print("OrcaSlicer slices, with PARTCAD_ORCA_PRESETS=%s;%s;%s" % (machine, process, filament))
    return 0


if __name__ == "__main__":
    sys.exit(main())
