"""Build a Gear Generator SW-Agent extension from reviewed Windows binaries."""

import argparse
import ctypes
import errno
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
PREVIEW = ROOT / "extension"
MANIFEST = ROOT / "csharp/GearGenerator.Worker/extension.json"
REVIEWED_TOOLS = {"gear_describe", "gear_solve_pair", "gear_box_check", "gear_kinematics", "gear_box"}
CAD_EFFECTS = {
    "gear_make": "edits-open-document",
    "gear_save": "writes-new-files",
    "gear_discard": "edits-open-document",
    "gear_job": "read-only",
    "gear_assembly": "edits-open-document",
    "gear_place": "edits-open-document",
    "gear_mesh": "edits-open-document",
    "gear_check": "edits-open-document",
}
CAD_DEPENDENCIES = ("GearGenerator.Assembly.dll", "GearGenerator.Worker.dll", "GearGenerator.Locators.dll")


def json_bytes(value):
    return (json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")


def request(ident, method, params):
    return {"jsonrpc": "2.0", "id": ident, "method": method, "params": params}


def routed(ident, session, arguments, manifest):
    return request(ident, "tools/call", {
        "name": "gear_box",
        "arguments": arguments,
        "_meta": {"sw-agent/call": {
            "sessionLabel": session,
            "client": "Gear Generator offline package check",
            "caller": {"kind": "windows", "distro": None},
            "extension": {"id": manifest["id"], "version": manifest["version"]},
            "deadline": "2099-12-01T00:00:00Z",
        }},
    })


def frontend_catalogue(exe, command, manifest, *, cwd=None):
    protocol = "2025-11-25"  # SW-Agent ExtensionFrontendProcess.InitializeAsync
    messages = [
        request(1, "initialize", {"protocolVersion": protocol, "capabilities": {},
                                  "clientInfo": {"name": "sw-agent-offline-package-check", "version": "1"}}),
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        request(2, "tools/list", {}),
        routed(3, "s-000000000001", {"action": "load", "box": {"name": "Offline session proof"}}, manifest),
        routed(4, "s-000000000002", {"action": "get"}, manifest),
        routed(5, "s-000000000001", {"action": "get"}, manifest),
        routed(6, "s-000000000001", {"action": "grant", "grant": "0" * 64}, manifest),
        request(7, "tools/call", {"name": "gear_box", "arguments": {"action": "get"}}),
    ]
    transcript = "".join(json.dumps(message, allow_nan=False) + "\n" for message in messages).encode("utf-8")
    completed = subprocess.run(command, cwd=cwd or exe.parent, input=transcript,
                               capture_output=True, timeout=60, check=True)
    replies = [json.loads(line) for line in completed.stdout.splitlines()]
    if [reply.get("id") for reply in replies] != list(range(1, 8)):
        raise ValueError("The front end returned unexpected JSON-RPC replies.")
    if replies[0].get("result", {}).get("protocolVersion") != protocol:
        raise ValueError("The front end did not negotiate the bridge protocol.")

    catalogue = replies[1]["result"]
    for reply, box_name in zip(replies[2:5], ("Offline session proof", None, "Offline session proof")):
        outcome = reply["result"]["structuredContent"]
        box = outcome["box"]
        found = box.get("name") if box is not None else None
        if not outcome["ok"] or found != box_name or "grantHeld" in outcome:
            raise ValueError("The front end did not isolate its routed design sessions.")
    if replies[5].get("error", {}).get("code") != -32602:
        raise ValueError("The front end accepted a standing grant in installed mode.")
    if replies[6].get("error", {}).get("code") != -32602:
        raise ValueError("The front end accepted a tool call without the routed session label.")
    return catalogue


def package(frontend, worker, license_file, output_dir, *, cad=False, notices=None):
    manifest = json.loads(MANIFEST.read_bytes())
    manifest.update(json.loads((PREVIEW / ("cad.json" if cad else "preview.json")).read_bytes()))
    worker_manifest = manifest["worker"]
    entrypoint, *args = manifest["frontend"]["command"]
    frontend_bytes = frontend.read_bytes()
    if not frontend_bytes.startswith(b"MZ"):
        raise ValueError("The frontend input must be the Windows executable from build.bat mcp.")
    if cad:
        cap_path = args[-1]
        cap_bytes = (PREVIEW / "capabilities.json").read_bytes()
        capabilities = json.loads(cap_bytes)
        if set(capabilities["workerEntries"]) != {entry["name"] for entry in worker_manifest["entries"]}:
            raise ValueError("The CAD capabilities and worker manifest declare different entries.")
        with TemporaryDirectory() as directory:
            stage = Path(directory)
            executable = stage / entrypoint
            executable.parent.mkdir()
            executable.write_bytes(frontend_bytes)
            (stage / cap_path).write_bytes(cap_bytes)
            catalogue = frontend_catalogue(executable, [str(executable), *args], manifest, cwd=stage)
        source_args = [*args[:-1], str(PREVIEW / "capabilities.json")]
    else:
        worker_manifest["entries"] = [entry for entry in worker_manifest["entries"] if entry["name"] == "part.read"]
        if len(worker_manifest["entries"]) != 1 or worker_manifest["entries"][0]["effects"] != ["read-only"]:
            raise ValueError("The M1 manifest must declare one read-only part.read entry.")
        catalogue = frontend_catalogue(frontend, [str(frontend), *args], manifest)
        source_args = args
    if frontend.read_bytes() != frontend_bytes:
        raise ValueError("The executable changed during the stdio check.")
    source = subprocess.run([sys.executable, str(ROOT / "mcp_main.py"), *source_args, "--tools"],
                            cwd=ROOT, capture_output=True, timeout=10, check=True)
    if catalogue != json.loads(source.stdout):
        raise ValueError("The executable's stdio catalogue differs from this source tree. Rebuild it first.")
    tools = catalogue["tools"]
    expected = {name: (False, "read-only") for name in REVIEWED_TOOLS}
    if cad:
        expected.update({name: (True, effect) for name, effect in CAD_EFFECTS.items()})
    actual = {tool["name"]: (tool["_meta"]["sw-agent/needsSolidWorks"], tool["_meta"]["sw-agent/effects"])
              for tool in tools}
    if len(tools) != len(expected) or actual != expected:
        raise ValueError("The executable does not offer exactly the reviewed tools and effects.")

    license_bytes = license_file.read_bytes()
    if not license_bytes.strip():
        raise ValueError("The package requires a nonempty license or private validation notice.")
    assembly = worker_manifest["assembly"]
    files = {
        "extension.json": json_bytes(manifest),
        "tools.json": json_bytes(catalogue),
        "README.md": (PREVIEW / ("CAD-README.md" if cad else "README.md")).read_bytes(),
        "LICENSE": license_bytes,
        manifest["skill"]: (PREVIEW / ("CAD-SKILL.md" if cad else "SKILL.md")).read_bytes(),
        entrypoint: frontend_bytes,
        assembly: (worker / Path(assembly).name).read_bytes(),
        "worker/GearGenerator.Jobs.dll": (worker / "GearGenerator.Jobs.dll").read_bytes(),
    }
    if cad:
        files[cap_path] = cap_bytes
        for dependency in CAD_DEPENDENCIES:
            files[f"worker/{dependency}"] = (worker / dependency).read_bytes()
        if notices is not None:
            files["frontend/THIRD-PARTY-NOTICES.txt"] = notices.read_bytes()
    files["package.json"] = json_bytes({
        "files": [{"path": path, "sha256": sha256(data).hexdigest()} for path, data in sorted(files.items())],
    })

    name = f"{manifest['id']}-{manifest['version']}"
    archive = output_dir / name / f"{name}.swext.zip"
    return archive, publish_archive(archive, files)


def publish_archive(archive, files):
    """Prepare and verify both files before publishing the directory in one operation."""
    destination = archive.parent
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent, prefix=f".{destination.name}.") as directory:
        stage = Path(directory)
        staged_archive = stage / archive.name
        staged_checksum = stage / (archive.name + ".sha256")
        with ZipFile(staged_archive, "w") as zip_file:
            for path, data in sorted(files.items()):
                zip_file.writestr(ZipInfo(path), data, compress_type=ZIP_DEFLATED, compresslevel=9)
        with ZipFile(staged_archive) as zip_file:
            if zip_file.namelist() != sorted(files) or zip_file.testzip() is not None:
                raise ValueError("The staged ZIP did not pass its inventory and CRC checks.")
        digest = sha256(staged_archive.read_bytes()).hexdigest()
        sidecar = f"{digest}  {archive.name}\n".encode("ascii")
        staged_checksum.write_bytes(sidecar)
        if staged_checksum.read_bytes() != sidecar:
            raise ValueError("The staged checksum did not match the archive.")
        publish_directory(stage, destination)
        return digest


def publish_directory(stage, destination):
    """Move a complete stage atomically, refusing an existing path of any kind."""
    if os.name == "nt":
        os.rename(stage, destination)  # Windows uses MoveFileExW without MOVEFILE_REPLACE_EXISTING.
        return
    if sys.platform == "linux":
        rename = getattr(ctypes.CDLL(None, use_errno=True), "renameat2", None)
        if rename is not None:
            rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
            rename.restype = ctypes.c_int
            at_fdcwd, rename_noreplace = -100, 1
            if rename(at_fdcwd, os.fsencode(stage), at_fdcwd, os.fsencode(destination), rename_noreplace) == 0:
                return
            code = ctypes.get_errno()
            if code not in (errno.ENOSYS, errno.ENOTSUP, errno.EINVAL):
                raise OSError(code, os.strerror(code), destination)
    raise OSError(errno.ENOTSUP, "Atomic no-replace directory publication is unavailable. "
                  "Use a Windows path with Windows Python or an ext4 path with WSL Python.", destination)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--frontend", required=True, type=Path, help="gear-generator-mcp.exe from build.bat mcp")
    parser.add_argument("--worker", required=True, type=Path, help="reviewed worker build output")
    parser.add_argument("--license", required=True, type=Path, help="owner-supplied license or private fixture notice")
    parser.add_argument("--output", required=True, type=Path, help="directory for the ZIP and its SHA-256")
    parser.add_argument("--cad", action="store_true", help="include the qualified CAD catalogue and worker")
    parser.add_argument("--third-party-notices", type=Path, help="the notices for a distributable CAD frontend")
    args = parser.parse_args()
    try:
        archive, digest = package(args.frontend.resolve(), args.worker, args.license, args.output,
                                  cad=args.cad, notices=args.third_party_notices)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"Packaging failed. {exc}\n")
    print(f"{digest}  {archive}")


if __name__ == "__main__":
    main()
