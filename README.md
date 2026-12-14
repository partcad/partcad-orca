# partcad-cam-orcaslicer

A PartCAD package that prints a part with [OrcaSlicer](https://github.com/OrcaSlicer/OrcaSlicer):
`pc cam` writes the part's G-code with OrcaSlicer rather than with PartCAD's own route
(`//builtin/cam:gcode`), sliced with what the part's printer states over the presets the package
names, with support wherever the print needs it.

Published in the PartCAD index as `//pub/feature/cam/orcaslicer` (once it is: see PartCAD's
`incubator/README.md`).

## Using it

**OrcaSlicer slices for a printer it has presets for.** Its command line takes a machine, a
process and a filament preset, and refuses to guess the rest. So the package names all three,
each one of OrcaSlicer's own presets by the name it shows, or a preset exported from OrcaSlicer
as a JSON file of the package:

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

**Every preset is flattened before OrcaSlicer reads it.** Each of OrcaSlicer's own presets states
a few settings and inherits the rest down a chain of its vendor's (`fdm_machine_common` and the
like); the application resolves that chain and its command line does not, so a preset that only
names what it inherits slices on OrcaSlicer's built-in defaults -- with no bed, which it then
refuses. This package flattens each one, an exported preset that inherits one of OrcaSlicer's
included, from the vendor profiles OrcaSlicer ships (the vendor's own ancestors first, then
OrcaSlicer's filament library), and tells the process preset it suits the machine's, which is the
one thing the command line checks of them.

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
  the image is built for amd64 alone; and it is Ubuntu 24.04's build, which needs glibc 2.38 and
  GCC 13's libstdc++, so the image is built on the Python 3.11 base, which is Debian trixie, and
  refuses an older one. The download is held to `ORCA_SHA256`.
  `verify_image.py` finds a machine, a process and a filament preset among those OrcaSlicer
  ships that go together, slices a cube with them, and prints their names.
  `.github/workflows/image.yml` builds and publishes it.
- Anywhere else, the machine's own: on the `PATH` (`orca-slicer`), where its installers put it,
  or wherever `PARTCAD_ORCA_SLICER` points; and its presets beside it, where its installers put
  them, or wherever `PARTCAD_ORCA_RESOURCES` (the directory holding `profiles`) points.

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

The real slices have been run against OrcaSlicer 2.3.1 from its AppImage, on a virtual display:
with the presets the build check finds and with Prusa's MK3S presets.

`slicer.py`, `conftest.py` and `test_slicer.py` are shared by every slicer package, byte for
byte: edit them in PartCAD's `incubator/_shared_slicer/` and run its `copy.sh`; `slicer.sha256`
is what that wrote, and a test holds this copy to it.
