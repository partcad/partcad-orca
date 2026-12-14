# partcad-cam-orcaslicer

A PartCAD package that prints a part with [OrcaSlicer](https://github.com/SoftFever/OrcaSlicer):
`pc cam` writes the part's G-code with OrcaSlicer rather than with PartCAD's own route
(`//builtin/cam:gcode`), sliced with what the part's printer states over the presets the package
names, with support wherever the print needs it.

Published in the PartCAD index as `//pub/feature/cam/orcaslicer` (once it is: see PartCAD's
`incubator/README.md`).

## Using it

**OrcaSlicer slices for a printer it has presets for.** Its command line takes a machine, a
process and a filament preset, each complete or inheriting one OrcaSlicer ships with, and
refuses to guess the rest. So the package names all three, each one of OrcaSlicer's own presets
by the name it shows, or a preset exported from OrcaSlicer as a JSON file of the package:

```yaml
cam:
  gcode:
    machinePreset: Bambu Lab X1 Carbon 0.4 nozzle
    processPreset: 0.20mm Standard @BBL X1C
    filamentPreset: my-pla.json            # exported from OrcaSlicer, a file of this package

parts:
  bracket:
    properties:
      material: //pub/std/manufacturing/material/plastic:pla
    manufacturing:
      method: additive
      source: bracket-design
      fff:
        implementation: //pub/feature/cam/orcaslicer:gcode
        layerHeight: 0.2 mm
        lineWidth: 0.45 mm
        walls: 2
        infill: 15%
        feed: 45 mm/s
        travel: 180 mm/s
        acceleration: 1000 mm/s^2
        jerk: 8 mm/s
```

A package that names none is told what to name; nothing is assumed in their place.

**What the part states is written over the presets**: its line, its layer, its walls and
shells, its infill and its pattern, its speed (every speed OrcaSlicer extrudes at but the first
layer's), and how its printer travels, accelerates and jerks -- written into the program as its
machine limits (`emit_machine_limits_to_gcode`). **What it does not state is the presets'**:
temperatures, cooling, retraction, the bed, start and end G-code.

**Support is always on** (`enable_support`, `normal(auto)`). This package declares
`maxOverhangArea: .inf`, and PartCAD's `printability` check reads that declaration: a part routed
here is warned of no overhang.

## Where OrcaSlicer comes from

- In PartCAD's `docker` sandbox, from this repository's image (`Dockerfile`): PartCAD's Python
  base image with OrcaSlicer's AppImage unpacked into it, the desktop libraries it links against,
  and a virtual display its command line starts the toolkit on. The AppImage is x86-64 only, so
  the image is built for amd64 alone. **`ORCA_URL` and `ORCA_SHA256` have to be checked and
  pinned before it builds**: with no digest the build stops and prints the one it downloaded.
  `verify_image.py` finds a machine, a process and a filament preset among those OrcaSlicer
  ships that go together, slices a cube with them, and prints their names.
  `.github/workflows/image.yml` builds and publishes it.
- Anywhere else, the machine's own: on the `PATH` (`orca-slicer`), where its installers put it,
  or wherever `PARTCAD_ORCA_SLICER` points.

## What it reports

`pc cam --json` reports the program's `layers`, the `filament_length` it feeds and that
filament's `volume` (mm³), the `cut_length` it extrudes along, OrcaSlicer's own estimate of its
time (`slicer_estimate`, seconds) and which OrcaSlicer wrote it. PartCAD times the program with
its own estimator too (`print_time`).
`pc qual test -f print` times this program, supports and all, for a part routed here (`prints in
about ... on its router's program (...)`), where it would otherwise time PartCAD's own route.

## Tests

```shell
pytest -c /dev/null --rootdir . .
```

Everything this package decides is checked against a stand-in OrcaSlicer that records what it
was run with. The slices themselves run where OrcaSlicer is installed and `PARTCAD_ORCA_PRESETS`
names three presets for it (`<machine>;<process>;<filament>`), and are skipped elsewhere;
`.github/workflows/test.yml` runs them inside the image, with the presets its build check found.

**Not yet run against a real OrcaSlicer.** This package was written where OrcaSlicer could not be
had; its command line, the preset keys it writes and what it reads back follow OrcaSlicer's
documented command line and preset files, and the first run of the image's tests is the first
real slice.

`slicer.py`, `conftest.py` and `test_slicer.py` are shared by every slicer package, byte for
byte: edit them in PartCAD's `incubator/_shared_slicer/` and run its `copy.sh`; `slicer.sha256`
is what that wrote, and a test holds this copy to it.
