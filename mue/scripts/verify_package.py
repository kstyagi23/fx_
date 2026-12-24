"""Check a newly packaged native build against its checkout and test it offline."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import posixpath
import re
import subprocess
import sys
import tempfile
from urllib.parse import unquote, urlsplit
from zipfile import ZipFile

from package import ROOT, VERSION, package_files


def check_links(folder, names):
    guides = {name: (folder / name).read_text(encoding="utf8") for name in names if name.endswith(".md")}
    anchors = {name: {re.sub(r"[^\w -]", "", title.lower().strip()).replace(" ", "-")
                      for title in re.findall(r"^#{1,6} (.+)", text, re.M)}
               for name, text in guides.items()}
    checked = 0
    for name, text in guides.items():
        # Markdown link labels can wrap across lines in the source.
        for link in re.findall(r"\[[^\[\]]*\]\(([^)\n]+)\)", text):
            url = urlsplit(link)
            if url.scheme or url.netloc:
                continue
            path = posixpath.join(posixpath.dirname(name), unquote(url.path)) if url.path else name
            target = posixpath.normpath(path)
            if target not in names or (url.fragment and unquote(url.fragment) not in anchors.get(target, set())):
                raise ValueError(f"broken internal link: {name} -> {link}")
            checked += 1
    return checked


def check_report(name, data):
    """Catch accidental inclusion of local paths, private fields or full model transcripts."""
    if not name.startswith(("reports/slm-wide/", "reports/slm-lfm3/")) or not name.endswith(".json"):
        return
    text = data.decode("utf8")
    for pattern in (r"\b[a-z]:[\\/]+|/(?:home|Users)/", r"\bBearer\s+|-----BEGIN [A-Z ]*PRIVATE KEY",
                    r'"(?:api_key|access_token|authorization|messages|reasoning|reasoning_content|response_items|'
                    r'environment|run_file)"\s*:'):
        if re.search(pattern, text, re.I):
            raise ValueError(f"review private fields before packaging: {name}")


def verify_archive(output, build, folder):
    files = package_files(build)
    system = platform.system()
    arch = platform.machine()
    path = output / f"mue-{VERSION}-{system.lower()}-{arch.lower()}.zip"
    manifest = json.loads((output / "manifest.json").read_bytes())
    archive_hash = sha256(path.read_bytes()).hexdigest()
    if (manifest.pop("archive"), manifest.pop("archive_bytes"), manifest.pop("archive_sha256")) != (
            path.name, path.stat().st_size, archive_hash):
        raise ValueError("archive identity disagrees with the external manifest")
    with ZipFile(path) as package:
        if sorted(package.namelist()) != sorted([*files, "manifest.json"]):
            raise ValueError("archive must contain exactly one copy of each listed file")
        rows = []
        # Use the checkout's names, sizes and bytes. Execute only after all
        # files, including the scripts and native library, have matched.
        for name, source in files.items():
            data = source.read_bytes() if isinstance(source, Path) else source
            if package.getinfo(name).file_size != len(data) or package.read(name) != data:
                raise ValueError(f"package differs from the checkout or native build: {name}")
            rows.append(dict(path=name, bytes=len(data), sha256=sha256(data).hexdigest()))
            check_report(name, data)
            target = folder / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            if name in ("mue", "ce"):
                target.chmod(0o755)
        expected = dict(product="μe", version=VERSION, os=system, architecture=arch, files=rows)
        if manifest != expected or package.read("manifest.json") != json.dumps(expected, indent=2).encode():
            raise ValueError("manifest entries disagree with the packaged bytes")
    return dict(archive_sha256=archive_hash, files=len(files), links=check_links(folder, files))


def c_symbols(folder):
    """Require both public v1 headers, including the compatibility and control entry points."""
    operations = ("abi_version", "create", "apply", "status", "output", "free")
    for header, prefixes in (("ce.h", ("ce_",)), ("mue.h", ("mue_", "mue_control_"))):
        declarations = (folder / "include" / header).read_text(encoding="utf8")
        for prefix in prefixes:
            for operation in operations:
                name = prefix + operation
                if not re.search(rf"\b{name}\s*\([^;]*\);", declarations):
                    raise ValueError(f"missing C declaration in {header}: {name}")
                yield name


def check_write_paths(binary, folder):
    """Exercise the extracted CLI on small files outside the packaged payload."""
    with tempfile.TemporaryDirectory(dir=folder) as work:
        root = Path(work)
        source = root / "source.txt"
        source.write_bytes(b"original")
        args = [binary, "tool", "--slm", "--tools", "write_file", "--write-path", "out/result.txt",
                "write_file", "-"]
        for path in ("source.txt", "out/result.txt"):
            request = json.dumps({"path": path, "content": "checked"}).encode()
            run = subprocess.run(args, cwd=root, input=request, capture_output=True, timeout=15)
            if path == "source.txt":
                if run.returncode == 0 or b"write_denied" not in run.stderr or source.read_bytes() != b"original":
                    raise ValueError("packaged CLI did not refuse an unlisted destination")
            elif run.returncode or (root / path).read_bytes() != b"checked":
                raise ValueError("packaged CLI failed to write the allowed file")


def smoke_test(folder):
    suffix = ".exe" if os.name == "nt" else ""
    for name in ("mue", "ce"):
        binary = folder / (name + suffix)
        if name == "ce" and not binary.exists():
            continue
        version = subprocess.check_output([binary, "--version"], cwd=folder, timeout=15).decode().strip()
        if version != f"mue {VERSION} (native Rust, ABI 1)":
            raise ValueError(f"wrong packaged version: {name}")
        check_write_paths(binary, folder)
    # Let the child release the loaded library before removing the directory
    # on Windows. The archive and every member have already matched the build.
    library = {"Windows": "mue_ffi.dll", "Darwin": "libmue_ffi.dylib", "Linux": "libmue_ffi.so"}[platform.system()]
    probe = ("import ctypes, sys\n"
             "lib = ctypes.CDLL(sys.argv[1])\n"
             "for symbol in sys.argv[2:]: getattr(lib, symbol)\n"
             "print(lib.mue_abi_version(), lib.mue_control_abi_version(), lib.ce_abi_version())")
    versions = subprocess.check_output([sys.executable, "-I", "-c", probe, folder / library, *c_symbols(folder)],
                                       cwd=folder, timeout=15)
    if versions.split() != [b"1", b"1", b"1"]:
        raise ValueError("wrong packaged C ABI version")
    for example in (folder / "examples" / "flows").glob("*.json"):
        result = subprocess.check_output([folder / ("mue" + suffix), "flow", "validate", example],
                                         cwd=folder, timeout=15)
        if json.loads(result)["valid"] is not True:
            raise ValueError(f"invalid packaged Flow: {example.name}")
    for script in ("test_slm_benchmark.py", "test_slm_wide.py"):
        subprocess.run([sys.executable, "-E", "-B", "-X", "utf8", f"scripts/{script}", "-q"],
                       cwd=folder, check=True, timeout=120)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--build-dir", type=Path, default=ROOT / "target" / "release")
    args = parser.parse_args()
    approved = Path(tempfile.gettempdir()) / "opencode"
    with tempfile.TemporaryDirectory(prefix="mue-package-", dir=approved if approved.is_dir() else None) as temp:
        folder = Path(temp).resolve()
        result = verify_archive(args.output, args.build_dir, folder)
        smoke_test(folder)
        print(json.dumps(result))


if __name__ == "__main__":
    main()
