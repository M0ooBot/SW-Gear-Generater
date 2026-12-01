"""The live tools' capabilities record (mcp/live_config.py): nothing is qualified without one, a record that does not
say what it covers and on what evidence is refused, and every gear is classed by its form, flank and options exactly
as qualification is judged. No SolidWorks, no SW-Agent."""

from __future__ import annotations

import json

import pytest

from gear_generator.gears import kind_for
from gear_generator.mcp import live_config, tools

BASE = {"schema": live_config.SCHEMA, "schemaVersion": 1}
SPUR_PART = {"form": "spur", "flanks": ["involute"], "options": [], "revisions": ["34.0.0"], "evidence": "run 1"}


def record(**changes):
    data = dict(BASE, parts=[dict(SPUR_PART)])
    data.update(changes)
    return data


def classed(**fields):
    args = {"module": 2, "teeth": 30, "faceWidthMm": 10, "process": "machined", **fields}
    spec = tools.gear_spec(args)
    kind = kind_for(spec)
    return live_config.classify(spec, kind.recipe_for(spec), kind.derive(spec))


def test_the_default_qualifies_nothing_and_lists_the_worker_entries():
    assert live_config.DEFAULT.parts == ()
    assert live_config.DEFAULT.summary() == {"source": "built-in default: no part form qualified", "parts": [],
                                             "workerEntries": ["part.build", "part.read"]}
    assert live_config.load(None, environ={}) is live_config.DEFAULT


def test_a_record_is_read_from_the_path_or_the_environment(tmp_path):
    path = tmp_path / "caps.json"
    path.write_text(json.dumps(record(service={"name": "gear-generator", "waitSeconds": 30})), encoding="utf-8")
    caps = live_config.load(None, environ={live_config.ENVIRONMENT: str(path)})
    assert caps.parts[0].form == "spur" and caps.service.wait_seconds == 30 and caps.source == "caps.json"
    assert live_config.load(str(path), environ={}).parts == caps.parts
    with pytest.raises(live_config.CapabilityError, match="cannot be read"):
        live_config.load(str(tmp_path / "missing.json"), environ={})
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(live_config.CapabilityError, match="not JSON"):
        live_config.load(str(path), environ={})


@pytest.mark.parametrize("data, words", [
    ({"schema": "other", "schemaVersion": 1}, "not a gear-generator/mcp-live-capabilities record"),
    (dict(BASE, schemaVersion=2), "version 2"),
    (record(extra=1), "does not read: extra"),
    (record(parts=[dict(SPUR_PART, evidence="")]), "evidence"),
    (record(parts=[{k: v for k, v in SPUR_PART.items() if k != "evidence"}]), "evidence"),
    (record(parts=[dict(SPUR_PART, revisions=[])]), "at least one SolidWorks revision"),
    (record(parts=[dict(SPUR_PART, form="worm")]), "form is 'worm'"),
    (record(parts=[dict(SPUR_PART), dict(SPUR_PART)]), "listed twice"),
    (record(parts=[dict(SPUR_PART, options=["colour"])]), "colour"),
    (record(parts=[dict(SPUR_PART, flanks=["cycloid"])]), "cycloid"),
    (record(parts=[dict(SPUR_PART, form="bevel", flanks=["arcs"])]), "one flank form"),
    (record(service={"waitSeconds": 9999}), "waitSeconds"),
    (record(service={"name": ""}), "service.name"),
    (record(workerEntries=["part.read"]), "does not list part.build"),
])
def test_a_record_that_does_not_say_what_it_covers_is_refused(data, words):
    with pytest.raises(live_config.CapabilityError, match=words.replace("(", r"\(").replace(")", r"\)")):
        live_config.parse(data)


@pytest.mark.parametrize("fields, form, flank, options", [
    ({}, "spur", "involute", ()),
    ({"boreMm": 10}, "spur", "involute", ("bore",)),
    ({"flank": "arcs"}, "spur", "arcs", ()),
    ({"profileShift": 0.2}, "spur", "involute", ("shift",)),
    ({"process": "printed", "boreMm": 8, "drive": "D", "flatMm": 7}, "spur", "involute", ("printed", "dflat", "bore")),
    ({"kind": "helical", "helixAngleDeg": 15}, "helical", "involute", ()),
    ({"kind": "herringbone", "helixAngleDeg": 25, "grooveMm": 4, "faceWidthMm": 30}, "herringbone", "involute",
     ("groove",)),
    ({"side": "internal", "teeth": 60}, "ring", "involute", ()),
    ({"side": "internal", "teeth": 60, "kind": "helical", "helixAngleDeg": 15}, "helical_ring", "involute", ()),
    ({"kind": "bevel", "teeth": 20, "mateTeeth": 40, "module": 3, "faceWidthMm": 15}, "bevel", "involute", ()),
    ({"kind": "bevel", "teeth": 40, "mateTeeth": 20, "shaftAngleDeg": 120, "module": 1.5, "faceWidthMm": 8},
     "crown", "involute", ()),                                   # the M1 crown fixture's gear: δ = 90°
])
def test_each_gear_is_classed_by_form_flank_and_options(fields, form, flank, options):
    gear = classed(**fields)
    assert (gear.form, gear.flank, gear.options) == (form, flank, options)


def test_coverage_names_exactly_what_is_missing():
    caps = live_config.parse(record(parts=[dict(SPUR_PART, options=["bore"])]), "caps.json")
    entry, why = live_config.coverage(caps, classed(boreMm=10))
    assert entry is not None and why == ""
    entry, why = live_config.coverage(caps, classed(boreMm=10, profileShift=0.3))
    assert entry is None and "does not cover shift" in why and "(caps.json)" in why
    entry, why = live_config.coverage(caps, classed(flank="arcs"))
    assert entry is None and "with involute flanks only" in why
    entry, why = live_config.coverage(caps, classed(side="internal", teeth=60))
    assert entry is None and "the ring form" in why and "qualified forms: spur" in why
