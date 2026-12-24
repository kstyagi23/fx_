"""Check recovery/supervision invariants and require every planted defect to fail."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import urllib.request


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
JAR_URL = "https://github.com/tlaplus/tlaplus/releases/download/v1.8.0/tla2tools.jar"
JAR_SHA256 = "28db9aefb82351b746c3d87cfab58a9c82ae704ebcc9ee7544b79e68462d6f1b"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--jar", type=Path, default=ROOT / "artifacts" / "tools" / "tla2tools-1.8.0.jar")
    parser.add_argument("--download", action="store_true")
    parser.add_argument("--output", type=Path, default=ROOT / "reports" / "verification" / "model-check.json")
    args = parser.parse_args()
    if not args.jar.is_file():
        if not args.download:
            parser.error("provide --jar or use --download for the checksum-pinned TLC release")
        args.jar.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(JAR_URL, timeout=60) as response:
            content = response.read(8 * 1024 * 1024)
        if hashlib.sha256(content).hexdigest() != JAR_SHA256:
            raise RuntimeError("TLC download checksum mismatch")
        args.jar.write_bytes(content)
    if hashlib.sha256(args.jar.read_bytes()).hexdigest() != JAR_SHA256:
        raise RuntimeError("TLC jar checksum mismatch")
    results = []
    cases = [
        ("correct", None, "EffectRecovery"),
        ("mutant-replay", "NoAutomaticWriteReplay", "EffectRecovery"),
        ("mutant-barrier", "NoEffectBeforeBarrier", "EffectRecovery"),
        ("supervision", None, "Supervision"),
        ("mutant-depth", "MaxDepth", "Supervision"),
        ("mutant-dedup", "OneActivation", "Supervision"),
        ("mutant-gate", "VerifiedPublication", "Supervision"),
        ("mutant-owner", "OneWriter", "Supervision"),
        ("delivery", None, "Delivery"),
        ("mutant-waiver", "RequiredCompletion", "Delivery"),
        ("mutant-report", "RequiredReport", "Delivery"),
    ]
    models = list(dict.fromkeys(model + ".tla" for _, _, model in cases))
    with tempfile.TemporaryDirectory(prefix="mue-tla-") as temporary:
        work = Path(temporary)
        for filename in models:
            shutil.copyfile(HERE / filename, work / filename)
        for name, invariant, model in cases:
            shutil.copyfile(HERE / f"{name}.cfg", work / f"{name}.cfg")
            process = subprocess.run(
                ["java", "-XX:+UseParallelGC", "-cp", str(args.jar.resolve()), "tlc2.TLC",
                  "-workers", "1", "-config", f"{name}.cfg", f"{model}.tla"],
                cwd=work, capture_output=True, text=True, encoding="utf-8", timeout=60,
            )
            output = process.stdout + process.stderr
            # Java prints slash-separated jar:file: URIs even on Windows.
            # The checksum below identifies the jar independently of its path.
            output = re.sub(r"jar:file:[^!\r\n]+\.jar!", "jar:file:<tlc-jar>!", output)
            output = output.replace(str(work), "<model-workdir>")
            output = output.replace(str(ROOT), "<project>")
            output = output.replace(str(Path.home()), "<home>")
            if invariant is None:
                passed = process.returncode == 0 and "No error has been found" in output
            else:
                passed = process.returncode != 0 and re.search(
                    rf"Invariant {invariant} is violated", output
                ) is not None
            record = {"case": name, "passed": passed, "expected_violation": invariant, "output": output}
            results.append(record)
            print(json.dumps({key: value for key, value in record.items() if key != "output"}))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps({
        "models": models,
        "tlc_version": "1.8.0",
        "jar_sha256": JAR_SHA256,
        "scope": "Abstract effect recovery, four-level delegation, event deduplication, revision-bound publication, quiescent ownership transfer, required completion and report selection. Runtime coverage is supplied by executable and Rust tests; these models do not prove the whole implementation.",
        "cases": results,
    }, indent=2), encoding="utf-8")
    return 0 if all(result["passed"] for result in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
