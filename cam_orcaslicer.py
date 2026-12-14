#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""OrcaSlicer as the route a printed part is printed with (see this package's `partcad.yaml`).

PartCAD hands it a printed part's design and its printer -- the `fff:` subsection
of the part's `manufacturing:`, already numbers (see `slicer.Job`) -- and it
hands back the G-code OrcaSlicer writes for them:

    the design  --  slicer.write_mesh  -->  model.stl
    the printer --  presets()          -->  machine.json, process.json and
                                            filament.json: the package's presets,
                                            flattened, with what the part states
                                            over them
    orca-slicer --slice 0              -->  the route

**OrcaSlicer slices for a printer it has presets for.** Its command line takes a
machine, a process and a filament preset, and refuses to guess the rest -- so the
package names all three ('machinePreset:', 'processPreset:', 'filamentPreset:'):
the name of one of OrcaSlicer's own presets, or a preset exported from it as a
JSON file in the part's package. What the part states is written over them; what
it does not -- the temperatures, cooling, retraction, the bed, the start and end
G-code -- is theirs. Nothing is assumed here in their place, and a package that
names none is told what to name.

**Nor does its command line read what a preset inherits.** Each of OrcaSlicer's
own presets states a few settings and inherits the rest down a chain of the
vendor's (`fdm_machine_common` and the like), which the application resolves
and the command line does not: a preset that only inherits slices with
OrcaSlicer's built-in defaults. So every preset is flattened here, down its
chain, from the vendor's profiles OrcaSlicer ships (`Profiles`); and the process
preset is told it suits the machine's (`compatible_printers`), which is the one
thing the command line checks of them.

Support is always on: this package declares `maxOverhangArea: .inf` -- it
supports whatever hangs -- and PartCAD's `printability` check judges a part's
overhangs by that declaration.
"""

import glob
import json
import os
import re
import shutil
import sys
import tempfile

# PartCAD runs this script by its path, not as a module of a package, and puts
# neither its directory nor the package's on 'sys.path': so the sibling below
# is found by putting this file's directory there.
sys.path.append(os.path.dirname(os.path.abspath(__file__)))
import slicer  # noqa: E402

# Where OrcaSlicer is looked for, and the variable that overrides it.
NAMES = ("orca-slicer", "OrcaSlicer", "orcaslicer")
DIRECTORIES = (
    "/opt/orcaslicer",
    "/opt/orcaslicer/bin",
    "/usr/bin",
    "/usr/local/bin",
    "/Applications/OrcaSlicer.app/Contents/MacOS",
    "C:\\Program Files\\OrcaSlicer",
)
ENV = "PARTCAD_ORCA_SLICER"
# Where OrcaSlicer's own presets are: the 'resources' directory holding 'profiles'.
RESOURCES_ENV = "PARTCAD_ORCA_RESOURCES"
RESOURCES = (
    "/opt/orcaslicer/resources",
    "/usr/share/OrcaSlicer/resources",
    "/Applications/OrcaSlicer.app/Contents/Resources",
    "C:\\Program Files\\OrcaSlicer\\resources",
)
# The vendor whose filaments every printer's presets may inherit.
LIBRARY = "OrcaFilamentLibrary"
ADVICE = (
    "Run where a container runtime is available, which gets the image this package's 'dockerImage:' names, "
    "with OrcaSlicer in it; or install OrcaSlicer here (https://github.com/OrcaSlicer/OrcaSlicer), or point %s "
    "at its executable." % ENV
)

# The three presets OrcaSlicer slices with, as its files call their type, and
# the request key naming each ('machine' and 'filament' are PartCAD's own: the
# machine a part is made on, and the filament's diameter).
KINDS = ("machine", "process", "filament")
KEYS = {kind: kind + "Preset" for kind in KINDS}

# PartCAD's infill patterns, as OrcaSlicer's presets spell them ('zig-zag' is
# what it shows as "Rectilinear"). A pattern PartCAD's own route does not draw
# is handed over as written.
PATTERNS = {"rectilinear": "zig-zag", "grid": "grid", "lines": "line", "concentric": "concentric"}

WIDTHS = (
    "line_width",
    "initial_layer_line_width",
    "outer_wall_line_width",
    "inner_wall_line_width",
    "top_surface_line_width",
    "sparse_infill_line_width",
    "internal_solid_infill_line_width",
    "support_line_width",
)
SPEEDS = (
    "outer_wall_speed",
    "inner_wall_speed",
    "small_perimeter_speed",
    "sparse_infill_speed",
    "internal_solid_infill_speed",
    "top_surface_speed",
    "gap_infill_speed",
    "support_speed",
    "support_interface_speed",
    "bridge_speed",
    "ironing_speed",
)
ACCELERATIONS = (
    "default_acceleration",
    "outer_wall_acceleration",
    "inner_wall_acceleration",
    "top_surface_acceleration",
    "sparse_infill_acceleration",
    "internal_solid_infill_acceleration",
    "travel_acceleration",
)
JERKS = ("default_jerk", "outer_wall_jerk", "inner_wall_jerk", "infill_jerk", "top_surface_jerk", "travel_jerk")
# The machine's limits, which its presets keep as a list: normal, then stealth.
MACHINE_ACCELERATIONS = (
    "machine_max_acceleration_extruding",
    "machine_max_acceleration_retracting",
    "machine_max_acceleration_travel",
    "machine_max_acceleration_x",
    "machine_max_acceleration_y",
)


def _text(value) -> str:
    if isinstance(value, float):
        return ("%.6f" % value).rstrip("0").rstrip(".")
    return str(value)


def overrides(job: slicer.Job) -> dict:
    """What the part states, as OrcaSlicer's preset keys, by preset: '{machine: {...}, process: {...}, filament: {...}}'.

    Every value is text, as OrcaSlicer's presets hold them, and a machine's
    limits a list of two (normal and stealth). Support is always on.
    """
    machine, process, filament = {}, {}, {}
    if job.layer_height is not None:
        process["layer_height"] = _text(job.layer_height)
        process["initial_layer_print_height"] = _text(job.layer_height)
    if job.nozzle is not None:
        machine["nozzle_diameter"] = [_text(job.nozzle)]
    if job.filament is not None:
        filament["filament_diameter"] = [_text(job.filament)]
    if job.line_width is not None:
        for key in WIDTHS:
            process[key] = _text(job.line_width)
    if job.walls is not None:
        process["wall_loops"] = str(job.walls)
    if job.top_layers is not None:
        process["top_shell_layers"] = str(job.top_layers)
    if job.bottom_layers is not None:
        process["bottom_shell_layers"] = str(job.bottom_layers)
    if job.infill is not None:
        process["sparse_infill_density"] = "%s%%" % _text(job.infill * 100.0)
    if job.pattern is not None:
        process["sparse_infill_pattern"] = PATTERNS.get(job.pattern, job.pattern)
    if job.speed is not None:
        for key in SPEEDS:
            process[key] = _text(job.speed)
    if job.travel is not None:
        process["travel_speed"] = _text(job.travel)
        fastest = _text(max(job.travel, job.speed or 0.0))
        machine["machine_max_speed_x"] = [fastest, fastest]
        machine["machine_max_speed_y"] = [fastest, fastest]
    if job.acceleration is not None:
        for key in ACCELERATIONS:
            process[key] = _text(job.acceleration)
        for key in MACHINE_ACCELERATIONS:
            machine[key] = [_text(job.acceleration), _text(job.acceleration)]
    if job.jerk is not None:
        for key in JERKS:
            process[key] = _text(job.jerk)
        machine["machine_max_jerk_x"] = [_text(job.jerk), _text(job.jerk)]
        machine["machine_max_jerk_y"] = [_text(job.jerk), _text(job.jerk)]
    if job.acceleration is not None or job.jerk is not None or job.travel is not None:
        # Written into the program, so the printer runs it at the limits it
        # was sliced and timed at.
        machine["emit_machine_limits_to_gcode"] = "1"
    # What 'maxOverhangArea: .inf' promises.
    process["enable_support"] = "1"
    process["support_type"] = "normal(auto)"
    return {"machine": machine, "process": process, "filament": filament}


def preset(request: dict, kind: str) -> dict:
    """The package's preset of this kind: an exported JSON file of the part's package, or one of OrcaSlicer's by name.

    Raises:
        ValueError: the package names none, or names a file that is not there
            or not in its package.
    """
    key = KEYS[kind]
    named = request.get(key)
    if isinstance(named, dict) and "path" in named:
        named = named["path"]
    if not named:
        raise ValueError(
            "OrcaSlicer slices for a printer it has presets for, and the package names no %s preset ('%s'): name "
            "all three in its 'cam: gcode:' section -- 'machinePreset:', 'processPreset:' and 'filamentPreset:' -- "
            "each one of OrcaSlicer's own presets by name, or a preset exported from OrcaSlicer as a JSON file of "
            "the package" % (kind, key)
        )
    named = str(named)
    if named.endswith(".json"):
        package = request.get("package_dir") or os.getcwd()
        path = os.path.abspath(os.path.join(package, named))
        root = os.path.abspath(package)
        if os.path.commonpath([root, path]) != root:
            raise ValueError("'%s' names a file outside the part's package: %s" % (key, named))
        if not os.path.isfile(path):
            raise ValueError("'%s' names no file: %s" % (key, path))
        with open(path, encoding="utf-8") as f:
            found = json.load(f)
        if not isinstance(found, dict):
            raise ValueError("'%s' is not an OrcaSlicer preset: %s" % (key, path))
        return found
    return {"inherits": named}


def resources(executable=None) -> str:
    """The directory holding OrcaSlicer's 'profiles': PARTCAD_ORCA_RESOURCES, beside its executable, or where it installs."""
    named = os.environ.get(RESOURCES_ENV)
    if named:
        candidates = [named]
    else:
        candidates = []
        if executable:
            here = os.path.dirname(os.path.realpath(executable))
            candidates += [os.path.join(here, "resources"), os.path.join(here, "..", "resources")]
            candidates += [os.path.join(here, "..", "Resources")]
        candidates += list(RESOURCES)
    for directory in candidates:
        if os.path.isdir(os.path.join(directory, "profiles")):
            return os.path.abspath(directory)
    raise slicer.SlicerMissing(
        "OrcaSlicer's presets are not found: no 'profiles' in %s. %s"
        % ((RESOURCES_ENV + "=" + named) if named else ", ".join(candidates), ADVICE)
    )


class Profiles:
    """The presets OrcaSlicer ships, by vendor, as each vendor's index ('<vendor>.json') lists them."""

    LISTS = {"machine": "machine_list", "process": "process_list", "filament": "filament_list"}

    def __init__(self, directory: str):
        self.directory = directory
        self.vendors = {}
        for index in sorted(glob.glob(os.path.join(directory, "*.json"))):
            vendor = os.path.basename(index)[: -len(".json")]
            try:
                with open(index, encoding="utf-8") as f:
                    data = json.load(f)
            except (OSError, ValueError):
                continue
            listed = {}
            for kind, key in self.LISTS.items():
                listed[kind] = {
                    entry["name"]: os.path.join(directory, vendor, entry["sub_path"])
                    for entry in data.get(key) or []
                    if isinstance(entry, dict) and entry.get("name") and entry.get("sub_path")
                }
            self.vendors[vendor] = listed

    def find(self, kind: str, name: str, vendor=None):
        """'(vendor, path)' of the preset: the vendor's own first, then the filament library's, then any vendor's."""
        order = [vendor, LIBRARY] + sorted(self.vendors)
        for candidate in order:
            path = (self.vendors.get(candidate) or {}).get(kind, {}).get(name)
            if path and os.path.isfile(path):
                return candidate, path
        return None, None

    def flatten(self, kind: str, preset: dict, vendor=None) -> tuple:
        """'(settings, vendor)': the preset with everything it inherits under it, the nearest ancestor's over the rest.

        Raises:
            ValueError: it inherits a preset OrcaSlicer does not ship.
        """
        chain, seen = [preset], set()
        parent = preset.get("inherits")
        while parent:
            if parent in seen:
                raise ValueError("OrcaSlicer's %s preset '%s' inherits itself" % (kind, parent))
            seen.add(parent)
            found, path = self.find(kind, parent, vendor)
            if not path:
                raise ValueError(
                    "OrcaSlicer has no %s preset '%s' among the presets it ships (%s)" % (kind, parent, self.directory)
                )
            vendor = vendor or found
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            chain.append(data)
            parent = data.get("inherits")
        done = {}
        for data in reversed(chain):
            done.update(data)
        return done, vendor


def presets(named: dict, job: slicer.Job, profiles: Profiles) -> dict:
    """The three presets OrcaSlicer is handed: the package's, flattened, with what the part states written over them.

    'named' is each kind's preset as `preset` read it. The machine's system
    name -- the preset of OrcaSlicer's it is, or inherits from -- is what its
    'inherits' says, and the process is told it suits that machine.
    """
    said = overrides(job)
    done, vendor, system = {}, None, {}
    for kind in KINDS:
        own = named[kind]
        loaded, found = profiles.flatten(kind, own, vendor)
        if kind == "machine":
            vendor = found
        system[kind] = own.get("inherits") or own.get("name") or "PartCAD %s" % kind
        loaded.update(said[kind])
        loaded["type"] = kind
        loaded["from"] = "User"
        loaded["name"] = "PartCAD %s" % kind
        loaded["inherits"] = system[kind]
        done[kind] = loaded
    # What OrcaSlicer's command line holds a process to: being for the machine's preset.
    done["process"]["compatible_printers"] = [system["machine"]]
    done["process"]["compatible_printers_condition"] = ""
    return done


_TIME = re.compile(r"(\d+)\s*([dhms])")


def estimate(text: str):
    """OrcaSlicer's own estimate of the program's time, in seconds; None where it wrote none."""
    for pattern in (
        r"^; estimated printing time \(normal mode\) = (.+)$",
        r"total estimated time: ([^;\n]+)",
        r"model printing time: ([^;\n]+)",
    ):
        found = re.search(pattern, text, re.MULTILINE)
        if found:
            seconds = {"d": 86400, "h": 3600, "m": 60, "s": 1}
            return float(sum(int(amount) * seconds[unit] for amount, unit in _TIME.findall(found.group(1))))
    return None


def version(text: str):
    found = re.search(r"generated by (OrcaSlicer[^ \n]* [^ \n]+)", text[:600])
    return found.group(1) if found else "OrcaSlicer"


def process(path, request):
    """Write the G-code OrcaSlicer slices the part into, and say what it came to.

    Returns:
        `slicer.answer`: 'stats' with the program's 'layers', 'filament_length'
        and 'cut_length' read off its moves, the filament's 'volume' (mm³),
        OrcaSlicer's own estimate of its time ('slicer_estimate', seconds) and
        which OrcaSlicer wrote it. PartCAD times it again with its own
        estimator, as it times every printer's route.
    """
    try:
        if str(request.get("machine") or "fff").lower() != "fff":
            raise ValueError("OrcaSlicer slices for a filament printer, not a '%s'" % request.get("machine"))
        job = slicer.Job(request)
        named = {kind: preset(request, kind) for kind in KINDS}
        executable = slicer.find(NAMES, DIRECTORIES, ENV, ADVICE)
        handed = presets(named, job, Profiles(os.path.join(resources(executable), "profiles")))
        with tempfile.TemporaryDirectory(prefix="partcad-orcaslicer-") as work:
            model = os.path.join(work, "model.stl")
            slicer.write_mesh(request["wrapped"], job.axis, model)
            files = {}
            for kind, loaded in handed.items():
                files[kind] = os.path.join(work, "%s.json" % kind)
                with open(files[kind], "w", encoding="utf-8") as f:
                    json.dump(loaded, f, indent=1, sort_keys=True)
            out = os.path.join(work, "out")
            os.makedirs(out)
            argv = [
                executable,
                "--arrange",
                "1",
                "--slice",
                "0",
                "--load-settings",
                "%s;%s" % (files["machine"], files["process"]),
                "--load-filaments",
                files["filament"],
                "--outputdir",
                out,
                model,
            ]
            done = slicer.run(argv, cwd=work)
            written = sorted(glob.glob(os.path.join(out, "*.gcode")))
            if not written:
                raise slicer.SlicerFailed("OrcaSlicer finished and wrote no program: %s" % slicer.tail(done.stdout))
            shutil.move(written[0], path)
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read()
        stats = {"machine": "fff", "operation": "print"}
        stats.update(slicer.program_stats(path))
        diameter = job.filament
        if diameter is None:
            found = re.search(r"^; filament_diameter = ([0-9.]+)", text, re.MULTILINE)
            diameter = float(found.group(1)) if found else None
        volume = slicer.filament_volume(stats["filament_length"], diameter)
        if volume is not None:
            stats["volume"] = volume
        stats["slicer"] = version(text)
        stats["slicer_estimate"] = estimate(text)
        return slicer.answer(stats)
    except Exception as e:  # one part's failure must not stop a run over a package
        return slicer.refusal(e)
