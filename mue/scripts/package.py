"""Package only explicitly listed native build artifacts and public documents."""

import argparse
import hashlib
import json
from pathlib import Path
import platform
import re
import tomllib
import zipfile

from slm_reports import PUBLISHED


ROOT = Path(__file__).resolve().parents[1]
VERSION = tomllib.loads((ROOT / "Cargo.toml").read_text(encoding="utf-8"))["workspace"]["package"]["version"]


def archive_guide(path):
    """Leave source-only references readable outside a Git checkout."""
    text = path.read_text(encoding="utf-8")
    return re.sub(
        r"\[([^\]\n]+)\]\(((?:\.\./)+\.github/workflows/mue-desktop\.yml|"
        r"reports/domains-[\w.-]+/README\.md|crates/mue-runtime/examples/embedded\.rs)\)",
        lambda match: f"{match[1]} (source checkout: `{match[2]}`)",
        text,
    ).encode("utf-8")


def package_files(build_dir):
    """Select the complete payload from a trusted checkout and its native build."""
    system = platform.system()
    names = {
        "Windows": ["mue.exe", "mue_ffi.dll", "mue_ffi.dll.lib"],
        "Linux": ["mue", "libmue_ffi.so"],
        "Darwin": ["mue", "libmue_ffi.dylib"],
    }
    selected = names[system]
    selected += ["ce.exe" if system == "Windows" else "ce"]
    files = {}
    for index, name in enumerate(selected):
        path = build_dir / name
        if path.is_file():
            files[name] = path
        elif index < 2:
            raise RuntimeError(f"required build artifact is missing: {name}")
    for name in ("LICENSE", "NOTICE", ".env.example"):
        files[name] = ROOT / name
    for name in ("README.md", "usage.md", "reports/verification/README.md"):
        files[name] = archive_guide(ROOT / name)
    files["include/ce.h"] = ROOT / "include" / "ce.h"
    files["include/mue.h"] = ROOT / "include" / "mue.h"
    files["docs/BASELINE.md"] = ROOT / "docs" / "BASELINE.md"
    files["docs/HOST_API.md"] = ROOT / "docs" / "HOST_API.md"
    files["docs/MODELS.md"] = ROOT / "docs" / "MODELS.md"
    files["docs/COMPACTION.md"] = ROOT / "docs" / "COMPACTION.md"
    files["docs/MIGRATION.md"] = ROOT / "docs" / "MIGRATION.md"
    for name in ("RUNS", "SWARM", "FLOWS", "GIT_WORKFLOWS", "WORKBENCH", "CONTROL_API", "RECOVERY", "ACCEPTANCE", "SKILLS_MCP"):
        files[f"docs/{name}.md"] = ROOT / "docs" / f"{name}.md"
    for name in ("checkpoints.json", "finish.json", "ledger.json", "verify-and-publish.json"):
        files[f"examples/flows/{name}"] = ROOT / "examples" / "flows" / name
    files["examples/git-policy.json"] = ROOT / "examples/git-policy.json"
    for name in ("recovery-profile", "calculate", "acceptance"):
        files[f"examples/{name}.json"] = ROOT / "examples" / f"{name}.json"
    for name in (
        "skills/code-review/SKILL.md", "skills/code-review/references/checklist.md",
        "slm/charges.json", "slm/check-invoice.json", "slm/check-code.json",
        "slm/stock.csv", "slm/check-stock.json",
        "slm/ledger.csv", "slm/check-ledger.json", "slm/check-ledger-id.json", "slm/check-net.json",
        "slm/c-api-guide.md",
        "mcp/echo/config.json", "mcp/echo/server.py",
        "toolkits/arithmetic/manifest.json", "toolkits/arithmetic/toolkit.py",
    ):
        files[f"examples/{name}"] = ROOT / "examples" / name
    for name in ("benchmark_slm.py", "benchmark_slm_invoice.py", "benchmark_slm_context.py",
                 "benchmark_slm_lookup.py", "slm_lookup.py",
                 "benchmark_slm_tasks.py", "slm_tasks.py", "slm_reports.py",
                 "test_slm_benchmark.py", "test_slm_wide.py", "requirements.txt"):
        files[f"scripts/{name}"] = ROOT / "scripts" / name
    # Old TLC logs predate the path filter in tests/tla/check.py. Apply it
    # only to the published copies, keeping the original reports intact.
    for name in ("model-check.json", "compaction-model-check.json"):
        key = f"reports/verification/{name}"
        files[key] = re.sub(rb"jar:file:[^!\r\n]+\.jar!", b"jar:file:<tlc-jar>!", (ROOT / key).read_bytes())
    files["reports/native-0.2.0/README.md"] = ROOT / "reports/native-0.2.0/README.md"
    files["reports/native-0.2.0/results.json"] = ROOT / "reports/native-0.2.0/results.json"
    # Publish only the named synthetic runs. Other local observations in this
    # directory may contain private inputs or saved conversations.
    for name in (
        "README.md", "model-check.json", "baseline-process.json", "final-process.json",
        "baseline-4k.json", "baseline-4k-seed17.json",
        "baseline-extra-4k.json", "baseline-extra-4k-seed17.json",
        "first-pass-debug-4k.json", "thinking-debug-4k.json",
        "release-slm-4k.json", "release-slm-16k.json", "release-extra-4k.json", "release-extra-16k.json",
        "final-compat-4k.json", "final-native-4k.json", "final-native-16k.json",
        "final-native-4k-no-thinking.json", "final-slm-4k-thinking.json",
        "final-slm-4k.json", "final-slm-4k-seed17.json", "final-slm-16k.json",
        "final-extra-4k.json", "final-extra-4k-seed17.json", "final-extra-16k.json",
        "final-readonly-4k.json", "final-readonly-16k.json",
        "invoice-runs.json", "invoice-narrow.json", "invoice-explicit.json", "invoice-status.json",
        "invoice-compact-debug.json", "invoice-brief-debug.json",
        "package-process.json", "baseline-process-repeat.json", "package-process-repeat.json",
        "package-invoice.json", "package-invoice-checkout.json",
        "package-slm-4k.json", "package-slm-4k-seed17.json", "package-slm-16k.json",
        "package-extra-4k.json", "package-extra-4k-seed17.json", "package-extra-16k.json",
        "package-readonly-4k.json", "package-readonly-16k.json",
    ):
        files[f"reports/slm-lfm3/{name}"] = ROOT / "reports/slm-lfm3" / name
    files["reports/slm-wide/README.md"] = ROOT / "reports/slm-wide/README.md"
    for stem in PUBLISHED:
        key = f"reports/slm-wide/{stem}.json"
        files[key] = ROOT / key
    executable = "mue.exe" if system == "Windows" else "mue"
    readme = (
        f"μe {VERSION} native agent\n\n"
        f'For local Ollama with LFM3 installed: ./{executable} ask --ollama lfm3:latest --slm --ephemeral --tools none "Hello"\n'
        "For a configured endpoint, create a .env file using .env.example.\n"
        "Supply its context window in tokens; see docs/MODELS.md for reasoning and API settings.\n"
        f"Run: ./{executable} ask --env-file .env \"Complete this task.\"\n"
        f"Help: ./{executable} --help\n\n"
        "Start with README.md and the complete usage.md guide.\n"
        "See reports/slm-lfm3/README.md for the local model evaluation and failed cases.\n"
        "See reports/slm-wide/README.md for large files, harder tasks and recommended settings.\n"
        "The C embedding interface is in include/mue.h and docs/HOST_API.md.\n"
        "Optional Agent Skills and MCP clients are documented in docs/SKILLS_MCP.md.\n"
        "Architecture contracts are in docs/BASELINE.md.\n"
        "This package contains no credentials or model weights.\n"
    )
    files["README.txt"] = readme.encode("utf-8")
    return files


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--build-dir", type=Path, default=ROOT / "target" / "release")
    parser.add_argument("--output", type=Path, default=ROOT / "artifacts")
    args = parser.parse_args()
    system = platform.system()
    files = package_files(args.build_dir)
    manifest = {"product": "μe", "version": VERSION, "os": system,
                "architecture": platform.machine(), "files": []}
    for name, source in files.items():
        data = source.read_bytes() if isinstance(source, Path) else source
        manifest["files"].append({"path": name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()})
    args.output.mkdir(parents=True, exist_ok=True)
    destination = args.output / f"mue-{VERSION}-{system.lower()}-{platform.machine().lower()}.zip"
    manifest_path = args.output / "manifest.json"
    if destination.exists() or manifest_path.exists():
        raise RuntimeError("output archive or manifest already exists; choose a new output directory")
    with zipfile.ZipFile(destination, "x", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, source in files.items():
            if isinstance(source, Path):
                archive.write(source, name)
            else:
                archive.writestr(name, source)
        archive.writestr("manifest.json", json.dumps(manifest, indent=2))
    manifest["archive"] = destination.name
    manifest["archive_bytes"] = destination.stat().st_size
    manifest["archive_sha256"] = hashlib.sha256(destination.read_bytes()).hexdigest()
    with manifest_path.open("x", encoding="utf-8") as output:
        json.dump(manifest, output, indent=2)
    print(json.dumps({key: value for key, value in manifest.items() if key != "files"}))


if __name__ == "__main__":
    main()
