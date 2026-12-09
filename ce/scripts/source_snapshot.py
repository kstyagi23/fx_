"""Record content hashes identifying the source archive used by the Rust port."""

import argparse
import hashlib
import json
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, default=Path("../core_libfx_source"))
    parser.add_argument("--output", type=Path, default=Path("docs/source-snapshot.json"))
    args = parser.parse_args()
    source = args.source.resolve()
    paths = [
        *source.glob("src/**/*.zig"),
        *source.glob("sdk/*.js"),
        source / "build.zig",
        source / "build.zig.zon",
        source / "LICENSE",
        source / "RULES.md",
    ]
    files = []
    aggregate = hashlib.sha256()
    for path in sorted(paths):
        relative = path.relative_to(source).as_posix()
        content = path.read_bytes()
        checksum = hashlib.sha256(content).hexdigest()
        files.append({"path": relative, "bytes": len(content), "sha256": checksum})
        aggregate.update(relative.encode() + b"\0" + checksum.encode() + b"\n")
    record = {
        "source_directory": source.name,
        "origin": "https://github.com/vercel-labs/fx",
        "archive_has_git_history": (source / ".git").exists(),
        "manifest_sha256": aggregate.hexdigest(),
        "file_count": len(files),
        "files": files,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: value for key, value in record.items() if key != "files"}))


if __name__ == "__main__":
    main()
