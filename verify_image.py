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
"""

import glob
import json
import os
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


def _presets(kind):
    """Every preset of this kind OrcaSlicer ships that a user can pick: '(name, compatible printers)'."""
    found = []
    for path in glob.glob("/opt/orcaslicer/resources/profiles/*/%s/*.json" % kind):
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            continue
        if str(data.get("instantiation", "")).lower() == "true" and data.get("name"):
            found.append((data["name"], data.get("compatible_printers") or []))
    return sorted(found)


def main() -> int:
    executable = os.environ.get("PARTCAD_ORCA_SLICER", "/usr/local/bin/orca-slicer")
    machines = _presets("machine")
    for machine, _ in machines:
        process = next((name for name, printers in _presets("process") if machine in printers), None)
        filament = next((name for name, printers in _presets("filament") if machine in printers or not printers), None)
        if process and filament:
            break
    else:
        print("no machine among OrcaSlicer's %d has a process and a filament preset" % len(machines), file=sys.stderr)
        return 1
    with tempfile.TemporaryDirectory() as work:
        model = os.path.join(work, "cube.stl")
        with open(model, "w") as f:
            f.write(CUBE)
        files = []
        for kind, name in (("machine", machine), ("process", process), ("filament", filament)):
            path = os.path.join(work, kind + ".json")
            with open(path, "w") as f:
                json.dump({"type": kind, "from": "User", "name": "check " + kind, "inherits": name}, f)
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
    print("OrcaSlicer slices, with PARTCAD_ORCA_PRESETS=%s;%s;%s" % (machine, process, filament))
    return 0


if __name__ == "__main__":
    sys.exit(main())
