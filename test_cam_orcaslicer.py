#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""OrcaSlicer as a printed part's route: the presets it is handed, and what comes back.

Everything this package decides -- the presets, flattened down what they
inherit, and what the part writes over them, the command line, what is read
back -- is checked against a stand-in OrcaSlicer that records what it was run
with and writes a small program, and against a few presets laid out as
OrcaSlicer ships its own. The
slices themselves are OrcaSlicer's, run where it is installed (PARTCAD_ORCA_SLICER,
the PATH, or this package's image), with presets named by PARTCAD_ORCA_PRESETS
('<machine>;<process>;<filament>'), and skipped where it is not.
"""

import json
import os
import re
import stat
import sys

import cam_orcaslicer as orca
import pytest
import slicer

REQUEST = {
    "machine": "fff",
    "layerHeight": 0.2,
    "lineWidth": 0.45,
    "nozzle": 0.4,
    "filament": 1.75,
    "walls": 2,
    "topLayers": 5,
    "bottomLayers": 4,
    "infill": 0.15,
    "infillPattern": "rectilinear",
    "feed": 2700.0,
    "travel": 10800.0,
    "acceleration": 1000.0,
    "jerk": 480.0,
    "tool_axis_vector": [0.0, 0.0, -1.0],
}

# Presets named by OrcaSlicer's own names, as a package would.
NAMED = {
    "machinePreset": "MyMarlin 0.4 nozzle",
    "processPreset": "0.20mm Standard @MyMarlin",
    "filamentPreset": "My Generic PLA",
}


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data))


def _profiles(resources):
    """OrcaSlicer's 'resources', as small as two vendors and its filament library, each laid out as it ships them."""
    profiles = resources / "profiles"
    vendors = {
        "MyVendor": {
            "machine": [
                {"name": "fdm_machine_common", "instantiation": "false", "machine_start_gcode": "G28",
                 "printable_area": ["0x0", "200x0", "200x200", "0x200"], "nozzle_diameter": ["0.4"]},
                {"name": "MyMarlin 0.4 nozzle", "inherits": "fdm_machine_common", "instantiation": "true",
                 "printable_area": ["0x0", "220x0", "220x220", "0x220"]},
            ],
            "process": [
                {"name": "fdm_process_common", "instantiation": "false", "layer_height": "0.3", "wall_loops": "3",
                 "ironing_type": "no ironing"},
                {"name": "0.20mm Standard @MyMarlin", "inherits": "fdm_process_common", "instantiation": "true",
                 "layer_height": "0.2", "compatible_printers": ["MyMarlin 0.4 nozzle"]},
            ],
            "filament": [
                {"name": "fdm_filament_common", "instantiation": "false", "nozzle_temperature": ["210"],
                 "filament_diameter": ["2.85"]},
                {"name": "My Generic PLA", "inherits": "fdm_filament_common", "instantiation": "true",
                 "nozzle_temperature": ["215"], "filament_diameter": ["1.75"]},
            ],
        },
        "OtherVendor": {
            "process": [
                {"name": "fdm_process_common", "instantiation": "false", "wall_loops": "9"},
                {"name": "0.20mm @Other", "inherits": "fdm_process_common", "instantiation": "true"},
            ],
        },
        "OrcaFilamentLibrary": {
            "filament": [
                {"name": "fdm_filament_pet", "instantiation": "false", "nozzle_temperature": ["240"]},
                {"name": "Generic PETG @System", "inherits": "fdm_filament_pet", "instantiation": "true"},
            ],
        },
    }  # fmt: skip
    for vendor, kinds in vendors.items():
        index = {"name": vendor}
        for kind, presets in kinds.items():
            index[kind + "_list"] = []
            for preset in presets:
                sub_path = "%s/%s.json" % (kind, preset["name"])
                index[kind + "_list"].append({"name": preset["name"], "sub_path": sub_path})
                _write(profiles / vendor / sub_path, dict(preset, type=kind, **{"from": "system"}))
        _write(profiles / (vendor + ".json"), index)
    return resources


def test_a_preset_is_flattened_down_the_chain_its_vendor_ships(tmp_path):
    profiles = orca.Profiles(str(_profiles(tmp_path / "resources") / "profiles"))
    machine, vendor = profiles.flatten("machine", {"inherits": "MyMarlin 0.4 nozzle"})
    assert vendor == "MyVendor"
    # The nearest preset's word over its ancestors', and theirs where it says nothing.
    assert machine["printable_area"] == ["0x0", "220x0", "220x220", "0x220"]
    assert (machine["machine_start_gcode"], machine["nozzle_diameter"]) == ("G28", ["0.4"])


def test_the_vendor_s_own_preset_is_the_one_inherited_where_two_vendors_share_a_name(tmp_path):
    profiles = orca.Profiles(str(_profiles(tmp_path / "resources") / "profiles"))
    mine, _ = profiles.flatten("process", {"inherits": "0.20mm Standard @MyMarlin"}, "MyVendor")
    theirs, vendor = profiles.flatten("process", {"inherits": "0.20mm @Other"})
    assert (mine["wall_loops"], mine["layer_height"], mine["ironing_type"]) == ("3", "0.2", "no ironing")
    assert (theirs["wall_loops"], vendor) == ("9", "OtherVendor")


def test_a_filament_may_come_from_orcaslicer_s_library(tmp_path):
    profiles = orca.Profiles(str(_profiles(tmp_path / "resources") / "profiles"))
    filament, _ = profiles.flatten("filament", {"inherits": "Generic PETG @System"}, "MyVendor")
    assert filament["nozzle_temperature"] == ["240"]


def test_a_preset_orcaslicer_does_not_ship_is_refused_by_name(tmp_path):
    profiles = orca.Profiles(str(_profiles(tmp_path / "resources") / "profiles"))
    with pytest.raises(ValueError, match="OrcaSlicer has no process preset '0.20mm Nothing'"):
        profiles.flatten("process", {"inherits": "0.20mm Nothing"})


def test_orcaslicer_s_presets_are_found_where_it_is_or_where_they_are_named(tmp_path, monkeypatch):
    resources = _profiles(tmp_path / "app" / "resources")
    monkeypatch.delenv(orca.RESOURCES_ENV, raising=False)
    executable = tmp_path / "app" / "orca-slicer"
    executable.write_text("")
    assert orca.resources(str(executable)) == str(resources)
    monkeypatch.setenv(orca.RESOURCES_ENV, str(resources))
    assert orca.resources() == str(resources)
    monkeypatch.setenv(orca.RESOURCES_ENV, str(tmp_path))
    with pytest.raises(slicer.SlicerMissing, match="OrcaSlicer's presets are not found"):
        orca.resources()


def test_what_the_part_states_is_written_over_the_presets_as_orcaslicer_spells_it():
    said = orca.overrides(slicer.Job(REQUEST))
    machine, process, filament = said["machine"], said["process"], said["filament"]
    assert process["layer_height"] == process["initial_layer_print_height"] == "0.2"
    assert machine["nozzle_diameter"] == ["0.4"] and filament["filament_diameter"] == ["1.75"]
    assert all(process[key] == "0.45" for key in orca.WIDTHS)
    assert (process["wall_loops"], process["top_shell_layers"], process["bottom_shell_layers"]) == ("2", "5", "4")
    assert (process["sparse_infill_density"], process["sparse_infill_pattern"]) == ("15%", "zig-zag")
    assert all(process[key] == "45" for key in orca.SPEEDS) and process["travel_speed"] == "180"
    assert all(process[key] == "1000" for key in orca.ACCELERATIONS)
    assert all(machine[key] == ["1000", "1000"] for key in orca.MACHINE_ACCELERATIONS)
    assert machine["machine_max_jerk_x"] == ["8", "8"] and all(process[key] == "8" for key in orca.JERKS)
    assert machine["emit_machine_limits_to_gcode"] == "1"
    assert (process["enable_support"], process["support_type"]) == ("1", "normal(auto)")


def test_what_the_part_does_not_state_is_the_presets_and_support_is_always_on():
    assert orca.overrides(slicer.Job({"machine": "fff"})) == {
        "machine": {},
        "process": {"enable_support": "1", "support_type": "normal(auto)"},
        "filament": {},
    }


def test_a_preset_is_orcaslicer_s_by_name_or_an_exported_file_of_the_package(tmp_path):
    (tmp_path / "mine.json").write_text(json.dumps({"inherits": "Some Printer 0.4 nozzle", "bed_temperature": ["60"]}))
    assert orca.preset({"machinePreset": "MyMarlin 0.4 nozzle"}, "machine") == {"inherits": "MyMarlin 0.4 nozzle"}
    request = {"package_dir": str(tmp_path), "machinePreset": "mine.json"}
    assert orca.preset(request, "machine") == {"inherits": "Some Printer 0.4 nozzle", "bed_temperature": ["60"]}
    with pytest.raises(ValueError, match="outside the part's package"):
        orca.preset({"package_dir": str(tmp_path), "machinePreset": "../x.json"}, "machine")
    with pytest.raises(ValueError, match="names no file"):
        orca.preset({"package_dir": str(tmp_path), "machinePreset": "missing.json"}, "machine")


def test_a_package_that_names_no_preset_is_told_what_to_name():
    said = orca.process("/nowhere.gcode", dict(REQUEST, wrapped=None))
    assert said["success"] is False
    assert said["exception"].startswith(
        "OrcaSlicer slices for a printer it has presets for, and the package names no machine preset ('machinePreset')"
    )


def _named(request):
    return {kind: orca.preset(request, kind) for kind in orca.KINDS}


def test_the_presets_are_the_package_s_flattened_with_the_part_s_settings_over_them(tmp_path):
    profiles = orca.Profiles(str(_profiles(tmp_path / "resources") / "profiles"))
    handed = orca.presets(_named(NAMED), slicer.Job(REQUEST), profiles)
    machine, process, filament = handed["machine"], handed["process"], handed["filament"]
    assert (machine["type"], machine["from"], machine["name"]) == ("machine", "User", "PartCAD machine")
    # What it is, for OrcaSlicer, is the preset of its own it was flattened from.
    assert machine["inherits"] == "MyMarlin 0.4 nozzle"
    assert machine["printable_area"][1] == "220x0" and machine["machine_start_gcode"] == "G28"
    assert machine["nozzle_diameter"] == ["0.4"] and machine["emit_machine_limits_to_gcode"] == "1"
    # The part's word over the preset's; the preset's where the part says nothing.
    assert (process["layer_height"], process["wall_loops"], process["ironing_type"]) == ("0.2", "2", "no ironing")
    assert process["compatible_printers"] == ["MyMarlin 0.4 nozzle"]
    assert (filament["nozzle_temperature"], filament["filament_diameter"]) == (["215"], ["1.75"])


def test_an_exported_preset_is_flattened_too_and_one_that_inherits_nothing_is_its_own_printer(tmp_path):
    profiles = orca.Profiles(str(_profiles(tmp_path / "resources") / "profiles"))
    package = tmp_path / "package"
    _write(package / "process.json", {"inherits": "0.20mm Standard @MyMarlin", "ironing_type": "top"})
    _write(package / "machine.json", {"name": "My own printer", "printable_area": ["0x0", "180x0", "180x180", "0x180"]})
    request = dict(NAMED, package_dir=str(package), processPreset="process.json", machinePreset="machine.json")
    handed = orca.presets(_named(request), slicer.Job({"machine": "fff"}), profiles)
    assert handed["process"]["ironing_type"] == "top" and handed["process"]["wall_loops"] == "3"
    assert handed["machine"]["inherits"] == "My own printer"
    assert handed["process"]["compatible_printers"] == ["My own printer"]


def test_orcaslicer_s_estimate_is_read_in_seconds():
    assert orca.estimate("; estimated printing time (normal mode) = 1h 2m 3s\n") == 3723.0
    assert orca.estimate("; model printing time: 10m 2s; total estimated time: 10m 15s\n") == 615.0
    assert orca.estimate("G1 X0\n") is None


FAKE = r'''#!{python}
"""A stand-in OrcaSlicer: records how it was run, and writes a two-layer program where it was told."""
import json, os, sys
argv = sys.argv[1:]
out = argv[argv.index("--outputdir") + 1]
machine, process = argv[argv.index("--load-settings") + 1].split(";")
filament = argv[argv.index("--load-filaments") + 1]
record = {{"argv": argv, "machine": json.load(open(machine)), "process": json.load(open(process)),
           "filament": json.load(open(filament))}}
json.dump(record, open(os.environ["FAKE_RECORD"], "w"))
open(os.path.join(out, "plate_1.gcode"), "w").write(
    "; generated by OrcaSlicer 2.3.1 on 2026-12-14 at 10:00:00\n"
    "; estimated printing time (normal mode) = 5m 21s\nM83\nG1 Z0.2\nG1 X0 Y0\nG1 X10 Y0 E1\nG1 Z0.4\nG1 X0 Y0 E1\n"
    "; filament_diameter = 1.75\n")
'''


@pytest.fixture
def fake(tmp_path, monkeypatch):
    if sys.platform == "win32":
        pytest.skip("a script stands in for OrcaSlicer")
    pytest.importorskip("OCP")
    executable = tmp_path / "orca-slicer"
    executable.write_text(FAKE.format(python=sys.executable))
    executable.chmod(executable.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv(orca.ENV, str(executable))
    monkeypatch.setenv(orca.RESOURCES_ENV, str(_profiles(tmp_path / "resources")))
    monkeypatch.setenv("FAKE_RECORD", str(tmp_path / "record.json"))
    return tmp_path


def _box(x, y, z):
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox

    return BRepPrimAPI_MakeBox(float(x), float(y), float(z)).Shape()


def test_a_part_is_sliced_with_the_package_s_presets_and_what_it_states(fake):
    path = fake / "box.gcode"
    said = orca.process(str(path), dict(REQUEST, wrapped=_box(20, 20, 10), **NAMED))
    assert said["success"] is True, said.get("exception")
    record = json.loads((fake / "record.json").read_text())
    assert record["argv"][:4] == ["--arrange", "1", "--slice", "0"]
    assert record["machine"]["inherits"] == "MyMarlin 0.4 nozzle"
    assert record["machine"]["machine_start_gcode"] == "G28"
    assert record["process"]["wall_loops"] == "2" and record["process"]["enable_support"] == "1"
    assert record["process"]["compatible_printers"] == ["MyMarlin 0.4 nozzle"]
    assert record["filament"]["filament_diameter"] == ["1.75"]
    stats = said["stats"]
    assert (stats["layers"], stats["filament_length"], stats["cut_length"]) == (2, 2.0, 20.0)
    assert stats["slicer"] == "OrcaSlicer 2.3.1"
    assert stats["slicer_estimate"] == 321.0
    assert stats["volume"] == pytest.approx(2.0 * 3.14159265 * 0.875**2)


def test_an_exported_preset_keeps_what_the_part_does_not_state(fake, tmp_path):
    (tmp_path / "process.json").write_text(json.dumps({"inherits": "0.20mm Standard @MyMarlin", "ironing_type": "top"}))
    named = dict(NAMED, processPreset="process.json")
    request = dict(REQUEST, wrapped=_box(10, 10, 4), package_dir=str(tmp_path), **named)
    said = orca.process(str(fake / "box.gcode"), request)
    assert said["success"] is True, said.get("exception")
    process = json.loads((fake / "record.json").read_text())["process"]
    assert process["ironing_type"] == "top" and process["layer_height"] == "0.2"


def _installed():
    try:
        slicer.find(orca.NAMES, orca.DIRECTORIES, orca.ENV)
        return bool(os.environ.get("PARTCAD_ORCA_PRESETS"))
    except slicer.SlicerMissing:
        return False


@pytest.mark.skipif(not _installed(), reason="OrcaSlicer, or presets for it (PARTCAD_ORCA_PRESETS), are not here")
def test_orcaslicer_slices_a_part(tmp_path):
    pytest.importorskip("OCP")
    machine, process, filament = os.environ["PARTCAD_ORCA_PRESETS"].split(";")
    path = tmp_path / "box.gcode"
    named = {"machinePreset": machine, "processPreset": process, "filamentPreset": filament}
    request = dict(REQUEST, wrapped=_box(20, 20, 10), **named)
    said = orca.process(str(path), request)
    assert said["success"] is True, said.get("exception")
    assert said["stats"]["layers"] == 50
    program = path.read_text()
    assert re.search(r"^G1 .*E[0-9.]+", program, re.MULTILINE)
    # Sliced for the printer the presets describe, not on OrcaSlicer's built-in defaults.
    found = re.search(r"^; printer_model = (.+)$", program, re.MULTILINE)
    assert found and found.group(1).strip(), "the program names no printer model"
