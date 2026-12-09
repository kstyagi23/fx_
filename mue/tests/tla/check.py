"""Check effect-recovery invariants and require both planted bugs to fail."""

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
        ("correct", None),
        ("mutant-replay", "NoAutomaticWriteReplay"),
        ("mutant-barrier", "NoEffectBeforeBarrier"),
    ]
    with tempfile.TemporaryDirectory(prefix="ce-tla-") as temporary:
        work = Path(temporary)
        shutil.copyfile(HERE / "EffectRecovery.tla", work / "EffectRecovery.tla")
        for name, invariant in cases:
            shutil.copyfile(HERE / f"{name}.cfg", work / f"{name}.cfg")
            process = subprocess.run(
                ["java", "-XX:+UseParallelGC", "-cp", str(args.jar.resolve()), "tlc2.TLC",
                 "-workers", "1", "-config", f"{name}.cfg", "EffectRecovery.tla"],
                cwd=work, capture_output=True, text=True, encoding="utf-8", timeout=60,
            )
            output = process.stdout + process.stderr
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
        "model": "EffectRecovery.tla",
        "tlc_version": "1.8.0",
        "jar_sha256": JAR_SHA256,
        "scope": "Abstract write-ahead effect boundary and non-idempotent recovery policy; runtime coverage is supplied by core and desktop tests.",
        "cases": results,
    }, indent=2), encoding="utf-8")
    return 0 if all(result["passed"] for result in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
