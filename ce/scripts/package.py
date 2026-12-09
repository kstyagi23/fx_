"""Package only explicitly listed native build artifacts and public documents."""

import argparse
import hashlib
import json
from pathlib import Path
import platform
import zipfile


ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--build-dir", type=Path, default=ROOT / "target" / "release")
    parser.add_argument("--output", type=Path, default=ROOT / "artifacts")
    args = parser.parse_args()
    system = platform.system()
    names = {
        "Windows": ["ce.exe", "ce_ffi.dll", "ce_ffi.dll.lib"],
        "Linux": ["ce", "libce_ffi.so"],
        "Darwin": ["ce", "libce_ffi.dylib"],
    }
    selected = names[system]
    files = {}
    for index, name in enumerate(selected):
        path = args.build_dir / name
        if path.is_file():
            files[name] = path
        elif index < 2:
            raise RuntimeError(f"required build artifact is missing: {name}")
    for name in ("LICENSE", "NOTICE", ".env.example"):
        files[name] = ROOT / name
    files["include/ce.h"] = ROOT / "include" / "ce.h"
    files["docs/BASELINE.md"] = ROOT / "docs" / "BASELINE.md"
    files["docs/HOST_API.md"] = ROOT / "docs" / "HOST_API.md"
    files["docs/MODELS.md"] = ROOT / "docs" / "MODELS.md"
    files["docs/COMPACTION.md"] = ROOT / "docs" / "COMPACTION.md"
    files["docs/source-snapshot.json"] = ROOT / "docs" / "source-snapshot.json"
    files["reports/verification/README.md"] = ROOT / "reports" / "verification" / "README.md"
    files["reports/verification/model-check.json"] = ROOT / "reports" / "verification" / "model-check.json"
    files["reports/verification/compaction-model-check.json"] = ROOT / "reports" / "verification" / "compaction-model-check.json"
    manifest = {
        "product": "c[e]",
        "version": "0.1.0",
        "os": system,
        "architecture": platform.machine(),
        "files": [
            {"path": name, "bytes": path.stat().st_size,
             "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
            for name, path in files.items()
        ],
    }
    executable = "ce.exe" if system == "Windows" else "ce"
    readme = (
        "c[e] 0.1.0 desktop baseline\n\n"
        "Create a .env file using .env.example and configure your model.\n"
        "Supply its context window in tokens; see docs/MODELS.md for reasoning and API settings.\n"
        f"Run: ./{executable} ask --env-file .env \"Complete this task.\"\n"
        f"Help: ./{executable} --help\n\n"
        "The C embedding interface is in include/ce.h and docs/HOST_API.md.\n"
        "Development and port-coverage details are in docs/BASELINE.md.\n"
        "This package contains no credentials or model weights.\n"
    )
    args.output.mkdir(parents=True, exist_ok=True)
    destination = args.output / f"ce-0.1.0-{system.lower()}-{platform.machine().lower()}.zip"
    if destination.exists():
        raise RuntimeError("output archive already exists; choose a new output directory")
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, path in files.items():
            archive.write(path, name)
        archive.writestr("README.txt", readme)
        archive.writestr("manifest.json", json.dumps(manifest, indent=2))
    manifest["archive"] = destination.name
    manifest["archive_bytes"] = destination.stat().st_size
    manifest["archive_sha256"] = hashlib.sha256(destination.read_bytes()).hexdigest()
    (args.output / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(json.dumps({key: value for key, value in manifest.items() if key != "files"}))


if __name__ == "__main__":
    main()
