"""The published SOLIDWORKS 2024 and 2026 M1 Python references (probe/results/csharp/m1/sw2024/reference and
sw2026/reference) and their publisher (probe/csharp/m1_references.py): each folder verifies offline as its own edition,
export makes it again byte for byte, each record is the evidence ``parts_qualification.py compare`` takes, the 2024 set
keeps the bytes it was independently checked with, the two editions cannot be mixed, and every privacy and validity
check refuses what it is there to refuse. No COM, no SolidWorks, no service."""

import copy
import gzip
import hashlib
import importlib.util
import json
import os
import shutil
import sys

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROBE = os.path.join(REPO, "probe", "csharp")
RESULTS = os.path.join(REPO, "probe", "results", "csharp", "m1")
PUBLISHED = os.path.join(RESULTS, "sw2024", "reference")
PUBLISHED_2026 = os.path.join(RESULTS, "sw2026", "reference")
SETS = {"2024": (PUBLISHED, "32.5.0", "SOLIDWORKS 2024"), "2026": (PUBLISHED_2026, "34.0.0", "SOLIDWORKS 2026")}
YEARS = sorted(SETS)


def _load(name, file):
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, os.path.join(PROBE, file))
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


mr = _load("m1_references", "m1_references.py")
pq = mr.pq


def _record(name, folder=PUBLISHED):
    with open(os.path.join(folder, f"{name}.json.gz"), "rb") as handle:
        return json.loads(gzip.decompress(handle.read()).decode("utf-8"))


def _write_index(folder, index):
    (folder / "index.json").write_text(json.dumps(index, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


@pytest.fixture(scope="module")
def helical():
    return _record("helical"), pq.load_fixture("helical")


@pytest.fixture(scope="module")
def helical_2026():
    return _record("helical", PUBLISHED_2026), pq.load_fixture("helical")


@pytest.fixture(scope="module")
def extracted_sets(tmp_path_factory):
    out = {}
    for year in YEARS:
        folder = tmp_path_factory.mktemp(f"extracted{year}")
        assert mr.extract(SETS[year][0], str(folder)) == []
        out[year] = folder
    return out


@pytest.fixture(scope="module")
def extracted(extracted_sets):
    return extracted_sets["2024"]


# -- the published folders --------------------------------------------------------------------------------------------


@pytest.mark.parametrize("year", YEARS)
def test_the_published_folder_verifies(year):
    folder, revision, _ = SETS[year]
    assert mr.verify(folder) == []
    assert mr.verify(folder, revision=revision) == []
    assert os.path.normpath(mr.EDITIONS[year]["folder"]) == os.path.normpath(folder)


@pytest.mark.parametrize("year", YEARS)
def test_the_index_lists_the_nine_on_its_edition_and_says_how_to_verify(year):
    folder, revision, edition = SETS[year]
    index, _ = pq.load_file(os.path.join(folder, "index.json"))
    assert index["schema"] == "gear-generator/m1-reference-set" and index["schemaVersion"] == 1
    assert index["solidworks"] == {"revision": revision, "edition": edition}
    assert f"on SolidWorks {year}, each measured" in index["about"]
    assert {k: v for k, v in index.items() if k != "references"} == mr.index_head(revision)
    assert [e["fixture"] for e in index["references"]] == list(mr.FIXTURES)
    assert len(mr.FIXTURES) == 9 and "layout_line_axis" not in mr.FIXTURES
    for e in index["references"]:
        assert e["source"]["scrubChanged"] is False
        assert e["source"]["sha256"] == e["file"]["json"]["sha256"]
        assert e["edit"]["made"] and e["edit"]["rebuilt"] and e["edit"]["valueRead"] == float(e["edit"]["to"])
        assert e["baseline"]["volumeMm3"] != e["edit"]["after"]["volumeMm3"]
    titles = [e["document"]["title"] for e in index["references"]]
    assert sorted(titles) == sorted(f"Part{i}" for i in range(1, 10))


def test_the_2026_set_records_the_preference_suppressed_and_restored():
    """2024's dimension-input preference was already off; 2026's was on, so its builds turned it off and back."""
    index, _ = pq.load_file(os.path.join(PUBLISHED_2026, "index.json"))
    assert all(e["preference"] == {"before": True, "after": True} for e in index["references"])
    for name in mr.FIXTURES:
        build = _record(name, PUBLISHED_2026)["callLog"]["phases"]["build"]
        assert [build[0]["member"], build[0]["args"], build[0]["result"]] == ["GetUserPreferenceToggle", [10], True]
        assert [build[1]["member"], build[1]["args"]] == ["SetUserPreferenceToggle", [10, False]]
        assert [build[-1]["member"], build[-1]["args"]] == ["SetUserPreferenceToggle", [10, True]]
        first_dimension = next(i for i, e in enumerate(build) if e["member"] == "AddDimension2")
        assert 1 < first_dimension < len(build) - 1, name


# The 2024 set was published and independently checked before 2026 was added; these are its bytes then. The plain
# evidence's sha256 is zlib-independent; index.json pins the compressed files' sha256 and sizes as well.
SW2024_INDEX_SHA256 = "90a87a85f2f0fa996b19212483a3803c81ddc027b7d8fedaad4c9d3427c6eee5"
SW2024_README_SHA256 = "a349bda6f554eb586651fbc285979438d25686d9d7ff6f52bcea6bc12d7d8fad"
SW2024_EVIDENCE_SHA256 = {
    "spur_involute": "e71d472e58717817968be90e065e85d333078bdc0d504ef240b2e10fde902305",
    "spur_arcs": "794ab589dff5195dc07445cd25ee13dbd0fd94aa3f7dd71e21f935cd56703973",
    "spur_shifted": "33c7b8f5d305afeb0d18c4bfb15b5d250d41c90a433b1909987ec6d0e96406ed",
    "helical": "9b581e6068f5afd16dbb468fd799f6b39098f59f7d2355d079eec57430f73a28",
    "herringbone_grooved": "1d8341aeeff088007c1577edda121d648d89a7ef06557aac607cc70163995d26",
    "ring_internal": "a93873603e3c1262478f41c199834deb0e941deae560cbe7e6cf39d389a1c821",
    "bevel": "856d6c0ff0669f7f8a6fc9fb8f4f8a158c1e054b613efaadfd789941afdcd08b",
    "crown": "e8acef09d75084342ec22a98da1db78a41716bf3cf033ab57a7432f9768f7910",
    "printed_dflat": "89f851bece15ef5a36df3935bb44317b542d4a10cab14e940fe367c296a62c31",
}


def _sha_text(path):
    # A checkout with core.autocrlf may hand the text files back with CRLF; they were published with LF.
    with open(path, "rb") as handle:
        return hashlib.sha256(handle.read().replace(b"\r\n", b"\n")).hexdigest()


def test_the_2024_set_keeps_its_independently_checked_bytes():
    assert _sha_text(os.path.join(PUBLISHED, "index.json")) == SW2024_INDEX_SHA256
    assert _sha_text(os.path.join(PUBLISHED, "README.md")) == SW2024_README_SHA256
    for name, sha in SW2024_EVIDENCE_SHA256.items():
        with open(os.path.join(PUBLISHED, f"{name}.json.gz"), "rb") as handle:
            assert hashlib.sha256(gzip.decompress(handle.read())).hexdigest() == sha, name


def test_the_two_sets_share_no_record():
    for name in mr.FIXTURES:
        a, b = _record(name), _record(name, PUBLISHED_2026)
        assert a["solidworks"]["revision"] == "32.5.0" and b["solidworks"]["revision"] == "34.0.0"
        assert a["fixture"] == b["fixture"] and a["plan"] == b["plan"], name
        assert a["createdAt"] != b["createdAt"], name


@pytest.mark.parametrize("year", YEARS)
def test_export_makes_the_folder_again_byte_for_byte(year, extracted_sets, tmp_path):
    folder = SETS[year][0]
    out = tmp_path / "again"
    assert mr.export(str(extracted_sets[year]), str(out)) == []
    assert sorted(os.listdir(out)) == sorted(n for n in os.listdir(folder) if n != "README.md")
    for name in os.listdir(out):
        with open(out / name, "rb") as mine, open(os.path.join(folder, name), "rb") as theirs:
            mine_bytes, their_bytes = mine.read(), theirs.read()
        if name == "index.json":
            # A checkout with core.autocrlf may hand the text file back with CRLF; the .json.gz files are binary.
            their_bytes = their_bytes.replace(b"\r\n", b"\n")
        assert mine_bytes == their_bytes, name
    shutil.copy(os.path.join(folder, "README.md"), out / "README.md")
    assert mr.verify(str(out)) == []


def test_export_never_writes_over_a_file_and_writes_nothing_when_refused(extracted, tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    (out / "index.json").write_text("{}")
    problems = mr.export(str(extracted), str(out))
    assert problems and all("exists" in p for p in problems)
    assert sorted(os.listdir(out)) == ["index.json"]

    eight = tmp_path / "eight"
    shutil.copytree(extracted, eight)
    os.remove(eight / "crown.json")
    refused = tmp_path / "refused"
    assert "crown: no record" in mr.export(str(eight), str(refused))
    assert not refused.exists()

    twice = tmp_path / "twice"
    shutil.copytree(extracted, twice)
    shutil.copy(twice / "bevel.json", twice / "bevel-again.json")
    assert "bevel: more than one record" in mr.export(str(twice), str(tmp_path / "x"))


def test_export_refuses_records_of_two_editions_or_of_an_unpublished_one(extracted_sets, tmp_path):
    mixed = tmp_path / "mixed"
    shutil.copytree(extracted_sets["2026"], mixed)
    shutil.copy(extracted_sets["2024"] / "crown.json", mixed / "crown.json")
    problems = mr.export(str(mixed), str(tmp_path / "out-mixed"))
    assert problems and "do not all carry one SolidWorks revision (32.5.0, 34.0.0)" in problems[0]
    assert not (tmp_path / "out-mixed").exists()

    # Told the edition, the stray record is refused by its revision and nothing is written.
    problems = mr.export(str(mixed), str(tmp_path / "out-told"), revision="34.0.0")
    assert "crown: the SolidWorks revision is not 34.0.0" in problems
    assert not (tmp_path / "out-told").exists()

    # A whole 2026 set exported as 2024 is refused record by record.
    problems = mr.export(str(extracted_sets["2026"]), str(tmp_path / "out-wrong"), revision="32.5.0")
    assert all(f"{n}: the SolidWorks revision is not 32.5.0" in problems for n in mr.FIXTURES)
    assert not (tmp_path / "out-wrong").exists()

    other = tmp_path / "other"
    shutil.copytree(extracted_sets["2026"], other)
    for name in mr.FIXTURES:
        data, _ = pq.load_file(str(other / f"{name}.json"))
        data["solidworks"]["revision"] = "33.0.0"
        (other / f"{name}.json").write_bytes(mr._text(data))  # noqa: SLF001
    problems = mr.export(str(other), str(tmp_path / "out-other"))
    assert problems and "no reference set is published for SolidWorks revision '33.0.0'" in problems[0]
    assert mr.export(str(other), str(tmp_path / "out-other"), revision="33.0.0")
    assert not (tmp_path / "out-other").exists()

    empty = tmp_path / "empty"
    empty.mkdir()
    assert "no records" in mr.export(str(empty), str(tmp_path / "out-empty"))[0]
    assert not (tmp_path / "out-empty").exists()


@pytest.mark.parametrize("year", YEARS)
def test_each_extracted_record_is_what_compare_takes_as_python_evidence(year, extracted_sets):
    """Each record goes into ``compare_evidence`` as it stands. Given as both sides (a plumbing check, not an
    equivalence: the C# side's own contract is not met by a Python record), every measurement check and the whole
    call-log alignment can be made on the published content, and each passes."""
    diffs = {"schema": pq.DIFFERENCES_SCHEMA, "schemaVersion": pq.SCHEMA_VERSION, "rules": []}
    for name in mr.FIXTURES:
        data, _ = pq.load_file(str(extracted_sets[year] / f"{name}.json"))
        assert data["solidworks"]["revision"] == SETS[year][1]
        assert pq.evidence_problems(data, pq.PYTHON) == [], name
        report = pq.compare_evidence(data, copy.deepcopy(data), diffs)
        assert report["evidenceProblems"]["python"] == [], name
        assert report["evidenceProblems"]["differences"] == [], name
        assert report["fixture"] == name
        checks = {c["id"]: c["ok"] for c in report["checks"]}
        assert [k for k, ok in checks.items() if ok is False] == [], name
        assert [k for k, ok in checks.items() if ok is None] == ["csharp-read-consistency"], name
        for key in ("baseline-equations", "baseline-features", "baseline-volume", "edit-equations", "edit-features",
                    "edit-volume", "edit-changed-geometry", "call-log"):
            assert checks[key] is True, (name, key)
        assert report["callLog"]["aligned"] == len(data["callLog"]["phases"]["build"])
        assert set(data["callLog"]["phases"]) == {"build", "readback", "edit", "editread"}
        for m in (data["baseline"]["measurements"], data["edit"]["measurements"]):
            assert set(pq.MEASUREMENTS) <= set(m)
            assert all({"text", "value"} == set(r) for r in m["equations"])
            assert all({"name", "type"} == set(r) for r in m["features"])


@pytest.mark.parametrize("year", YEARS)
def test_the_readme_holds_every_table_row_and_verify_notices_one_gone(year, tmp_path):
    folder = SETS[year][0]
    index, _ = pq.load_file(os.path.join(folder, "index.json"))
    readme = open(os.path.join(folder, "README.md"), encoding="utf-8").read()
    rows = [r for r in mr.tables(index) if r]
    assert rows and all(r in readme.splitlines() for r in rows)
    assert f"SOLIDWORKS {year} (revision {SETS[year][1]})" in " ".join(readme.split())
    copy_dir = tmp_path / "pub"
    shutil.copytree(folder, copy_dir)
    (copy_dir / "README.md").write_text(readme.replace(rows[-1] + "\n", ""), encoding="utf-8")
    assert any("lacks the table row" in p for p in mr.verify(str(copy_dir)))


# -- the command line --------------------------------------------------------------------------------------------------


def test_verify_with_no_folder_checks_both_published_sets(capsys):
    assert mr.main(["verify"]) == mr.EXIT_OK
    out = capsys.readouterr().out
    assert "verify 2024: ok" in out and "verify 2026: ok" in out and out.rstrip().endswith("verify: ok")
    for year in YEARS:
        assert mr.main(["verify", "--edition", year]) == mr.EXIT_OK
        assert mr.main(["verify", SETS[year][0]]) == mr.EXIT_OK
        assert mr.main(["verify", SETS[year][0], "--edition", year]) == mr.EXIT_OK
    capsys.readouterr()
    assert mr.main(["verify", PUBLISHED, "--edition", "2026"]) == mr.EXIT_FAILED
    assert "revision is not 34.0.0" in capsys.readouterr().out
    assert mr.main(["verify", "--edition", "2025"]) == mr.EXIT_USAGE


def test_table_and_extract_default_to_2024_and_take_an_edition(capsys, tmp_path):
    for args, folder in ((["table"], PUBLISHED), (["table", "--edition", "2026"], PUBLISHED_2026),
                         (["table", PUBLISHED_2026], PUBLISHED_2026)):
        assert mr.main(args) == mr.EXIT_OK
        index, _ = pq.load_file(os.path.join(folder, "index.json"))
        assert capsys.readouterr().out.splitlines() == mr.tables(index)
    assert mr.main(["extract", "--out", str(tmp_path / "a")]) == mr.EXIT_OK
    assert mr.main(["extract", "--edition", "2026", "--out", str(tmp_path / "b")]) == mr.EXIT_OK
    for name in mr.FIXTURES:
        assert pq.load_file(str(tmp_path / "a" / f"{name}.json"))[0]["solidworks"]["revision"] == "32.5.0"
        assert pq.load_file(str(tmp_path / "b" / f"{name}.json"))[0]["solidworks"]["revision"] == "34.0.0"


# -- tampering with the folder ----------------------------------------------------------------------------------------


@pytest.fixture(params=YEARS)
def copy_of_published(request, tmp_path):
    out = tmp_path / "pub"
    shutil.copytree(SETS[request.param][0], out)
    return out


def test_a_changed_compressed_file_is_found(copy_of_published):
    data = _record("spur_arcs", str(copy_of_published))
    data["baseline"]["measurements"]["volumeMm3"] += 1.0
    (copy_of_published / "spur_arcs.json.gz").write_bytes(mr._gzip(mr._text(data)))  # noqa: SLF001
    problems = mr.verify(str(copy_of_published))
    assert any("spur_arcs: the compressed file's sha256" in p for p in problems)
    assert any("spur_arcs: the evidence's sha256" in p for p in problems)
    assert any("spur_arcs: index entry 'baseline'" in p for p in problems)


def test_an_index_that_does_not_match_its_record_is_found(copy_of_published):
    path = copy_of_published / "index.json"
    index = json.loads(path.read_text(encoding="utf-8"))
    index["references"][3]["edit"]["valueRead"] = 41.0
    _write_index(copy_of_published, index)
    assert any("helical: index entry 'edit'" in p for p in mr.verify(str(copy_of_published)))


def test_an_extra_or_missing_file_is_found(copy_of_published):
    (copy_of_published / "notes.txt").write_text("x")
    os.remove(copy_of_published / "crown.json.gz")
    problems = mr.verify(str(copy_of_published))
    assert any("notes.txt" in p for p in problems)
    assert any("missing crown.json.gz" in p for p in problems)


def test_a_record_of_the_other_edition_is_found(tmp_path):
    """The 2024 helical record and its index entry put into a copy of the 2026 set: the folder's hashes all agree, so
    only the revision can tell, and it does."""
    out = tmp_path / "pub"
    shutil.copytree(PUBLISHED_2026, out)
    shutil.copy(os.path.join(PUBLISHED, "helical.json.gz"), out / "helical.json.gz")
    index = json.loads((out / "index.json").read_text(encoding="utf-8"))
    old, _ = pq.load_file(os.path.join(PUBLISHED, "index.json"))
    index["references"][3] = old["references"][3]
    _write_index(out, index)
    problems = mr.verify(str(out))
    assert "helical: the SolidWorks revision is not 34.0.0" in problems
    assert not any("sha256" in p for p in problems)


def test_an_index_claiming_the_other_edition_is_found(tmp_path):
    out = tmp_path / "pub"
    shutil.copytree(PUBLISHED, out)
    index = json.loads((out / "index.json").read_text(encoding="utf-8"))
    index["solidworks"] = {"revision": "34.0.0", "edition": "SOLIDWORKS 2026"}
    _write_index(out, index)
    problems = mr.verify(str(out))  # taken at its word: every record then fails its revision
    assert all(f"{n}: the SolidWorks revision is not 34.0.0" in problems for n in mr.FIXTURES)
    assert mr.verify(str(out), revision="32.5.0") == ["index.json's header is not this module's"]


def test_an_index_naming_no_published_edition_is_refused(tmp_path):
    out = tmp_path / "pub"
    shutil.copytree(PUBLISHED_2026, out)
    index = json.loads((out / "index.json").read_text(encoding="utf-8"))
    for value in ({"revision": "33.0.0", "edition": "SOLIDWORKS 2025"}, None):
        index["solidworks"] = value
        _write_index(out, index)
        problems = mr.verify(str(out))
        assert len(problems) == 1 and "names no SolidWorks revision a reference set is published for" in problems[0]
    with pytest.raises(ValueError):
        mr.index_head("33.0.0")


def test_the_2024_header_is_the_one_it_was_published_with():
    head = mr.index_head("32.5.0")
    assert head == mr.index_head()
    assert head["about"] == ("The Python desktop path's reference builds of the nine M1 gear fixtures on SolidWorks "
                             "2024, each measured after the build and after its tooth-count edit, published whole as "
                             "comparison inputs for the C# library's builds of the same jobs (PLAN-MCP §2.7 guards 1 "
                             "and 4).")
    other = mr.index_head("34.0.0")
    assert {k for k in head if head[k] != other[k]} == {"about", "solidworks"}
    assert other["about"] == head["about"].replace("SolidWorks 2024", "SolidWorks 2026")


# -- each record's validity -------------------------------------------------------------------------------------------


def test_the_published_record_passes(helical, helical_2026):
    data, fixture = helical
    assert mr.record_problems(data, fixture) == []
    data, fixture = helical_2026
    assert mr.record_problems(data, fixture, "34.0.0") == []
    assert "the SolidWorks revision is not 32.5.0" in mr.record_problems(data, fixture)


@pytest.mark.parametrize("change, found", [
    (lambda d: d["solidworks"].update(revision="34.0.0"), "revision is not 32.5.0"),
    (lambda d: d["provenance"].update(kind="m0-reference"), "m1-reference"),
    (lambda d: d["fixture"].update(jobSha256="0" * 64), "fixture.jobSha256"),
    (lambda d: d["plan"].update(opCount=1), "the plan is not the committed fixture's"),
    (lambda d: d["spec"]["gear"].update(teeth="26"), "the spec is not"),
    (lambda d: d["edit"].update(valueRead=39.0), "did not read back as set"),
    (lambda d: d["edit"].update(to="41"), "not the fixture's default edit"),
    (lambda d: d["edit"]["measurements"].update(volumeMm3=d["baseline"]["measurements"]["volumeMm3"]),
     "volume did not change"),
    (lambda d: d["baseline"]["measurements"]["sketches"][0].update(status=2), "not every planned sketch"),
    (lambda d: d["edit"]["measurements"].update(bodies=2), "not one body"),
    (lambda d: d["baseline"]["measurements"]["equations"][1].update(value=99.0), "did not read as the job expects"),
    (lambda d: d["edit"]["measurements"]["equations"].pop(), "equation count changed"),
    (lambda d: d["callLog"]["phases"]["edit"].clear(), "edit's put of the equation"),
])
def test_a_record_that_is_not_genuine_or_not_measured_is_refused(helical, change, found):
    data, fixture = helical
    bad = copy.deepcopy(data)
    change(bad)
    assert any(found in p for p in mr.record_problems(bad, fixture)), found


@pytest.mark.parametrize("change, found", [
    (lambda d: d["solidworks"].update(revision="32.5.0"), "revision is not 34.0.0"),
    (lambda d: d["edit"].update(valueRead=39.0), "did not read back as set"),
    (lambda d: d["baseline"]["measurements"]["sketches"][0].update(status=2), "not every planned sketch"),
    (lambda d: d["edit"]["measurements"]["equations"].pop(), "equation count changed"),
])
def test_a_2026_record_that_is_not_genuine_or_not_measured_is_refused(helical_2026, change, found):
    data, fixture = helical_2026
    bad = copy.deepcopy(data)
    change(bad)
    assert any(found in p for p in mr.record_problems(bad, fixture, "34.0.0")), found


# -- privacy -----------------------------------------------------------------------------------------------------------


def _put_result(d, value):
    d["callLog"]["phases"]["readback"][0]["result"] = value


PRIVATE_CHANGES = [
    lambda d: _put_result(d, "C:\\Users\\someone\\Documents\\bracket.SLDPRT"),
    lambda d: _put_result(d, "/mnt/c/Users/someone/x"),
    lambda d: _put_result(d, "someone@example.com"),
    lambda d: _put_result(d, "S-1-5-21-1004336348-1177238915-682003330-1001"),
    lambda d: _put_result(d, "document:" + "0123456789abcdef" * 2),
    lambda d: _put_result(d, "state:9f3a"),
    lambda d: _put_result(d, "DESKTOP-4KQ7Z2M"),
    lambda d: _put_result(d, "%LOCALAPPDATA% is AppData\\Local"),
    lambda d: d["host"].update(pid=71234),
    lambda d: d["swAgent"].update(grant="g-123"),
    lambda d: d["swAgent"].update(sessionLabel="someone's session"),
    lambda d: d["host"].update(machineName="BUILD-BOX"),
    lambda d: d.update(document=dict(d["document"], title="Gearbox Housing")),
    lambda d: d["host"].update(openDocumentsBefore=1, changes=[{"title": "<user document 1>"}]),
    lambda d: d.update(leftOpen=["Part12"]),
    lambda d: d["callLog"]["phases"]["readback"].append(
        dict(d["callLog"]["phases"]["readback"][-1], member="GetTitle", result="Customer Assembly", error=None)),
    lambda d: d["callLog"]["phases"]["readback"].append(
        dict(d["callLog"]["phases"]["readback"][-1], member="GetPathName", result="bracket.SLDPRT", error=None)),
    lambda d: d["callLog"]["phases"]["build"][2].update(result={"path": "template.prtdot", "ext": ".prtdot"}),
]


@pytest.mark.parametrize("change", PRIVATE_CHANGES)
def test_anything_private_is_refused(helical, change):
    data, fixture = helical
    bad = copy.deepcopy(data)
    change(bad)
    assert mr.privacy_problems(bad), "privacy check let it through"
    assert any(p.startswith("privacy:") for p in mr.record_problems(bad, fixture))


@pytest.mark.parametrize("change", PRIVATE_CHANGES)
def test_anything_private_is_refused_in_a_2026_record(helical_2026, change):
    data, fixture = helical_2026
    bad = copy.deepcopy(data)
    change(bad)
    assert mr.privacy_problems(bad), "privacy check let it through"
    assert any(p.startswith("privacy:") for p in mr.record_problems(bad, fixture, "34.0.0"))


@pytest.mark.parametrize("year", YEARS)
def test_the_published_records_and_index_hold_nothing_private(year):
    folder = SETS[year][0]
    index, _ = pq.load_file(os.path.join(folder, "index.json"))
    assert mr.privacy_problems_of_index(index) == []
    for name in mr.FIXTURES:
        assert mr.privacy_problems(_record(name, folder)) == [], name
    for name in os.listdir(folder):
        assert name in {"index.json", "README.md"} or (name.endswith(".json.gz") and name[:-8] in mr.FIXTURES)
    readme = open(os.path.join(folder, "README.md"), encoding="utf-8").read()
    assert mr.privacy_problems_of_index({"readme": readme}) == []
