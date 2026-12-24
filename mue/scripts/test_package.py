"""Offline controls for native packaging. The synthetic payload is never executed."""

from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import package
import verify_package as verify


class PackageTests(unittest.TestCase):
    def setUp(self):
        approved = Path(tempfile.gettempdir()) / "opencode"
        temp = tempfile.TemporaryDirectory(dir=approved if approved.is_dir() else None)
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.output = self.root / "archive"
        self.payload = {"README.md": b"[Go](docs/test.md#start-here)\n", "docs/test.md": b"# Start here\n",
                        "scripts/tool.py": b"# public example\n"}
        for module in (package, verify):
            replaced = patch.object(module, "package_files", return_value=self.payload)
            replaced.start()
            self.addCleanup(replaced.stop)
        self.create()
        self.manifest = self.output / "manifest.json"
        self.info = json.loads(self.manifest.read_bytes())
        self.archive = self.output / self.info["archive"]

    def create(self):
        with patch.object(sys, "argv", ["package.py", "--output", str(self.output)]), redirect_stdout(StringIO()):
            package.main()

    def test_external_manifest_and_fresh_paths(self):
        result = verify.verify_archive(self.output, self.root, self.root / "verified")
        self.assertEqual(result, dict(files=3, links=1, archive_sha256=self.info["archive_sha256"]))
        with self.assertRaisesRegex(RuntimeError, "already exists"):
            self.create()
        self.assertEqual(sha256(self.archive.read_bytes()).hexdigest(), result["archive_sha256"])
        self.manifest.write_text(json.dumps(dict(self.info, archive_sha256="stale")), encoding="utf8")
        with self.assertRaisesRegex(ValueError, "archive identity"):
            verify.verify_archive(self.output, self.root, self.root / "unverified")

    def test_only_trusted_payload_bytes_reach_the_smoke_test(self):
        with ZipFile(self.archive) as archive:
            original = {name: archive.read(name) for name in archive.namelist()}
        for name, data, reason in [
            ("scripts/tool.py", b"# changed example\n", "differs from the checkout"),
            ("other.txt", b"unlisted", "exactly one copy"),
            ("manifest.json", b"{}", "manifest entries"),
        ]:
            with ZipFile(self.archive, "w") as archive:
                for path, raw in {**original, name: data}.items():
                    archive.writestr(path, raw)
            # Even when the archive digest matches, each entry still has to
            # agree with the independently selected checkout and native build.
            updated = dict(self.info, archive_bytes=self.archive.stat().st_size,
                           archive_sha256=sha256(self.archive.read_bytes()).hexdigest())
            self.manifest.write_text(json.dumps(updated), encoding="utf8")
            with (self.subTest(name=name),
                  patch.object(sys, "argv", ["verify_package.py", "--output", str(self.output)]),
                  patch.object(verify, "smoke_test") as smoke):
                with self.assertRaisesRegex(ValueError, reason):
                    verify.main()
                smoke.assert_not_called()

    def test_private_report_fields_and_broken_links(self):
        for directory in ("slm-wide", "slm-lfm3"):
            name = f"reports/{directory}/sample.json"
            verify.check_report(name, b'{"usage":{"reasoning_tokens":12}}')
            for sample in ({"messages": []}, {"api_key": "test"}, {"reasoning": "text"},
                           {"text": "Bearer sample"}, {"path": "/home/example"}, {"path": r"C:\example"}):
                with self.assertRaisesRegex(ValueError, "private fields"):
                    verify.check_report(name, json.dumps(sample).encode())
        for link in ("[Bad](#missing)", "[Wrapped\nlabel](missing.md)"):
            (self.root / "README.md").write_text(link + "\n", encoding="utf8")
            with self.assertRaisesRegex(ValueError, "broken internal link"):
                verify.check_links(self.root, {"README.md"})

    def test_headers_must_declare_both_handle_families_and_compatibility_functions(self):
        symbols = list(verify.c_symbols(verify.ROOT))
        self.assertEqual(len(symbols), 18)
        self.assertEqual(len(set(symbols)), 18)
        (self.root / "include").mkdir()
        for header in ("mue.h", "ce.h"):
            path = self.root / "include" / header
            raw = (verify.ROOT / "include" / header).read_bytes()
            path.write_bytes(raw)
        for name, header in (("mue_output", "mue.h"), ("mue_control_status", "mue.h"), ("ce_create", "ce.h")):
            path = self.root / "include" / header
            raw = path.read_bytes()
            path.write_bytes(raw.replace(name.encode() + b"(", b"other("))
            with self.assertRaisesRegex(ValueError, name):
                list(verify.c_symbols(self.root))
            path.write_bytes(raw)


if __name__ == "__main__":
    unittest.main()
