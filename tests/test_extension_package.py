"""The ZIP and checksum must remain publishable after a staging or destination race failure."""

import importlib.util
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from threading import Barrier
from zipfile import ZipFile

import pytest

SPEC = importlib.util.spec_from_file_location(
    "package_extension", Path(__file__).resolve().parents[1] / "tools/package_extension.py"
)
package = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(package)


@pytest.mark.parametrize("existing", ["empty directory", "nonempty directory", "file"])
def test_publication_refuses_an_existing_destination(tmp_path, existing):
    destination = tmp_path / "preview"
    archive = destination / "preview.swext.zip"
    if existing == "file":
        destination.write_bytes(b"existing")
    else:
        destination.mkdir()
        if existing == "nonempty directory":
            archive.write_bytes(b"existing")

    with pytest.raises(FileExistsError):
        package.publish_archive(archive, {"README.md": b"preview"})
    assert list(tmp_path.iterdir()) == [destination]
    if existing == "file":
        assert destination.read_bytes() == b"existing"
    elif existing == "nonempty directory":
        assert list(destination.iterdir()) == [archive]
        assert archive.read_bytes() == b"existing"
    else:
        assert list(destination.iterdir()) == []


def test_simultaneous_publishers_leave_one_complete_pair(tmp_path, monkeypatch):
    archive = tmp_path / "preview" / "preview.swext.zip"
    checksum = archive.with_name(archive.name + ".sha256")
    publish = package.publish_directory
    ready = Barrier(2, timeout=10)

    def simultaneous(stage, destination):
        ready.wait()
        publish(stage, destination)

    def attempt(data):
        try:
            package.publish_archive(archive, {"README.md": data})
        except FileExistsError:
            return None
        return data

    monkeypatch.setattr(package, "publish_directory", simultaneous)
    with ThreadPoolExecutor(max_workers=2) as pool:
        winners = [result for result in pool.map(attempt, [b"first", b"second"]) if result is not None]
    assert len(winners) == 1
    assert list(tmp_path.iterdir()) == [archive.parent]
    assert sorted(archive.parent.iterdir()) == [archive, checksum]
    with ZipFile(archive) as packaged:
        assert packaged.read("README.md") == winners[0]
    assert checksum.read_text() == f"{sha256(archive.read_bytes()).hexdigest()}  {archive.name}\n"


def test_archive_read_failure_leaves_no_destination_or_staging_files(tmp_path, monkeypatch):
    archive = tmp_path / "preview" / "preview.swext.zip"

    def failed_read(_path):
        raise OSError("read failed")

    with monkeypatch.context() as patch:
        patch.setattr(Path, "read_bytes", failed_read)
        with pytest.raises(OSError, match="read failed"):
            package.publish_archive(archive, {"README.md": b"preview"})
    assert list(tmp_path.iterdir()) == []
    assert package.publish_archive(archive, {"README.md": b"preview"})
