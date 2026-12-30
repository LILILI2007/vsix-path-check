from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest
import warnings
import zipfile

import vsix_path_check as check


class AuditTests(unittest.TestCase):
    def test_release_and_target(self):
        xml = self.manifest('<Identity Id="demo" Publisher="Example" Version="1.2.3"/>')
        doc = {"publisher": "Example", "name": "demo", "version": "1.2.3"}
        self.pack(json.dumps(doc).encode(), ("extension.vsixmanifest", xml))
        status, raw = self.cli("--expect-release", "Example.demo@1.2.3",
                               "--expect-target", "universal", "--json")
        self.assertEqual(status, 0)
        self.assertEqual(json.loads(raw), {"target": "universal", "checked": 7, "findings": []})
        status, raw = self.cli("--expect-release", "example.demo@1.2.4", "--json")
        self.assertEqual(status, 1)
        self.assertEqual([r["field"] for r in json.loads(raw)["findings"]],
                         ["package.json.publisher", "Identity.Publisher",
                          "package.json.version", "Identity.Version"])

    def test_release_drift(self):
        xml = self.manifest('<Identity Publisher="example" Id="private" Version="1.0.0"/>')
        doc = {"name": "demo", "version": 1}
        self.pack(json.dumps(doc).encode(), ("extension.vsixmanifest", xml))
        status, raw = self.cli("--expect-release", "example.demo@1.0.0", "--json")
        self.assertEqual(status, 1)
        self.assertNotIn("private", raw)
        self.assertEqual([r["field"] for r in json.loads(raw)["findings"]],
                         ["package.json.publisher", "Identity.Id", "package.json.version"])

    def test_release_input(self):
        for invalid in ("", "pub.name", "pub.name@v1", "pub.@1", "a.b@1/2", "a.b.c@2"):
            with self.assertRaises(ValueError):
                check.release_parts(invalid)
        self.assertEqual(check.release_parts("org-1.foo_bar@1.0.0-rc.2+3"),
                         ("org-1", "foo_bar", "1.0.0-rc.2+3"))

    def manifest(self, body):
        return ('<PackageManifest xmlns="http://schemas.microsoft.com/developer/vsx-schema/2011">'
                '<Metadata>' + body + '</Metadata></PackageManifest>')

    def test_target(self):
        self.pack({}, ("extension.vsixmanifest", self.manifest('<Identity TargetPlatform="linux-arm64"/>')))
        self.assertEqual(self.cli("--expect-target", "linux-arm64")[0], 0)
        status, text = self.cli("--expect-target", "linux-x64")
        self.assertEqual(status, 1)
        self.assertIn("expected linux-x64, got linux-arm64", text)

    def test_universal(self):
        self.pack({}, ("extension.vsixmanifest", self.manifest("<Identity/>")))
        self.assertEqual(self.cli("--expect-target", "universal")[0], 0)
        status, raw = self.cli("--expect-target", "web", "--json")
        self.assertEqual(status, 1)
        self.assertEqual(json.loads(raw), {"checked": 1, "target": "universal", "findings": [
            {"field": "Identity.TargetPlatform", "reason": "target-mismatch",
             "actual": "universal", "expected": "web"}]})

    def test_bad_target_metadata_is_opt_in(self):
        for text in ("<", "<PackageManifest/>", self.manifest("<Identity/><Identity/>"),
                     self.manifest('<Identity TargetPlatform=""/>'),
                     "<!DOCTYPE PackageManifest>" + self.manifest("<Identity/>"),
                     self.manifest("<Identity/>").encode("utf-16")):
            self.pack({}, ("extension.vsixmanifest", text))
            self.assertEqual(self.cli()[0], 0)
            self.assertEqual(self.cli("--expect-target", "web")[0], 2)

    def test_ambiguous_manifest(self):
        self.pack({})
        self.assertEqual(self.cli("--expect-target", "web")[0], 2)
        xml = self.manifest("<Identity/>")
        self.pack({}, ("extension.vsixmanifest", xml), ("Extension.vsixmanifest", xml))
        self.assertEqual(self.cli("--expect-target", "universal")[0], 2)

    def test_executable_modes(self):
        self.pack({})
        names = []
        with zipfile.ZipFile(self.path, "a") as archive:
            for mode in (0o100755, 0o700, 0o100644, 0o655, 0, 0o120777):
                names.append(f"bin/{mode:o}")
                info = zipfile.ZipInfo("extension/" + names[-1])
                info.create_system = 0
                info.external_attr = (mode << 16) | 32
                archive.writestr(info, b"fixture")
        result = check.audit(self.path, required_executables=names)
        self.assertEqual(result["checked"], 6)
        self.assertEqual(result["findings"], [
            {"field": f"executable[{i}]", "reason": "missing-owner-execute"}
            for i in (2, 3, 4)
        ] + [{"field": "executable[5]", "reason": "unsupported-entry"}])

    def test_executable_cli(self):
        self.pack({}, ("extension/bin/tool", b"data"), ("extension/bin/empty", b""))
        output = io.StringIO()
        with redirect_stdout(output):
            args = [str(self.path), "--json", "--show-paths", "--require-file", "bin/tool"]
            for path in ["bin/Tool", "bin/empty", "../tool", "missing"]:
                args.extend(["--require-executable", path])
            self.assertEqual(check.main(args), 1)
        report = json.loads(output.getvalue())
        self.assertEqual(report["checked"], 5)
        self.assertEqual([r["reason"] for r in report["findings"]],
                         ["case-mismatch", "empty", "nonportable-path", "missing"])
        self.assertEqual(report["findings"][0]["path"], "bin/Tool")

    def test_required_runtime(self):
        self.pack({}, ("extension/out/a.js", b"x"), ("extension/out/empty", b""))
        required = ["./out/a.js", "out/A.js", "out/empty", "private.js", "a/../out/a.js"]
        result = check.audit(self.path, required_files=required)
        self.assertEqual(result["checked"], 5)
        self.assertEqual(result["findings"], [
            {"field": "required[1]", "reason": "case-mismatch"},
            {"field": "required[2]", "reason": "empty"},
            {"field": "required[3]", "reason": "missing"},
            {"field": "required[4]", "reason": "nonportable-path"}])

    def test_required_cli(self):
        self.pack({"snippets": [{"path": "./missing.json"}]})
        output = io.StringIO()
        with redirect_stdout(output):
            status = check.main([str(self.path), "--require-file", "package.json",
                                 "--require-file", "out/entry.js", "--show-paths", "--json"])
        self.assertEqual(status, 1)
        report = json.loads(output.getvalue())
        self.assertEqual(report["checked"], 3)
        self.assertEqual([row["path"] for row in report["findings"]],
                         ["out/entry.js", "./missing.json"])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "test file.vsix"

    def pack(self, contributions, *files):
        with zipfile.ZipFile(self.path, "w", zipfile.ZIP_DEFLATED) as z:
            if contributions is not None:
                raw = (contributions if isinstance(contributions, bytes)
                       else json.dumps({"contributes": contributions}))
                z.writestr("extension/package.json", raw)
            for name, content in files:
                z.writestr(name, content)

    def cli(self, *args):
        out = io.StringIO()
        with redirect_stdout(out):
            code = check.main([str(self.path), *args])
        return code, out.getvalue()

    def test_missing(self):
        self.pack({"snippets": [{"path": "./private.json"}]}, ("private.json", "x"))
        code, text = self.cli("--json")
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(text), {"checked": 1, "findings": [
            {"field": "contributes.snippets[0].path", "reason": "missing"}]})

    def test_multiple(self):
        data = {name: [{"path": "./dir/./x"}] for name in check.PATH_GROUPS}
        data.update(languages=[dict(configuration="dir/x", icon=dict(light="dir/x", dark="dir/x"))],
                    commands={"icon": "dir/x"}, viewsContainers={"panel": [{"icon": "dir/x"}]},
                    jsonValidation=[dict(url="./dir/x"), dict(url="https://example.org/x")])
        self.pack(data, ("extension/dir/x", "data"))
        self.assertEqual(check.audit(self.path), {"checked": 11, "findings": []})

    def test_no_paths(self):
        self.pack({"commands": [{"icon": "$(rocket)"}, {}]})
        self.assertEqual(self.cli(), (0, "Checked 0 references, 0 findings\n"))

    def test_unsafe(self):
        for path in ("../x", "./../x", "C:/x", "a\\b", "/x", "a//b", "x/", "\x00x"):
            with self.subTest(path=path):
                self.pack({"grammars": [{"path": path}]})
                self.assertIn("nonportable-path", self.cli()[1])

    def test_bad_values(self):
        for path in (1, None, "", [], {}):
            self.pack({"themes": [{"path": path}]})
            self.assertIn("invalid-path", self.cli()[1])

    def test_duplicate(self):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            for other in ("x", "X"):
                self.pack({"commands": {"icon": "x"}}, ("extension/x", "x"),
                          ("extension/" + other, "y"))
                self.assertIn("ambiguous", self.cli()[1])

    def test_case(self):
        self.pack({"languages": [{"configuration": "X"}]}, ("extension/x", "data"))
        self.assertIn("case-mismatch", self.cli()[1])

    def test_empty(self):
        self.pack({"jsonValidation": {"url": "./x"}}, ("extension/x", ""))
        self.assertIn("empty", self.cli()[1])

    def test_link(self):
        link = zipfile.ZipInfo("extension/i")
        link.external_attr = 0o120777 << 16
        self.pack({"commands": [{"icon": "i"}]}, (link, "target"))
        self.assertIn("unsupported-entry", self.cli()[1])

    def test_escape(self):
        self.pack({"commands": [{"icon": "file\n\u001b"}]})
        self.assertIn(r'"file\n\u001b"', self.cli("--show-paths")[1])
        self.assertNotIn("file", self.cli()[1])

    def test_bad_manifest(self):
        for data in (None, b"[]", b"{", b"\xff", b'{"a":1,"a":2}', b" " * check.LIMIT + b"{}",
                     {"grammars": {}}, {"commands": [1]}):
            self.pack(data)
            self.assertEqual(self.cli("--json")[0], 2)

    def test_manifest_collision(self):
        self.pack({}, ("extension/Package.json", "{}"))
        self.assertEqual(self.cli()[0], 2)

    def test_bom(self):
        self.pack(b"\xef\xbb\xbf{}")
        self.assertEqual(self.cli()[0], 0)

    def theme(self, data, *files):
        self.pack({"iconThemes": [{"path": "./dir/t.json"}]},
                  ("extension/dir/t.json", json.dumps(data)), *files)

    def test_theme_relative(self):
        self.theme({"iconDefinitions": {"x": {"iconPath": "./../icons/git.svg"}}},
                   ("extension/icons/git.svg", "image"))
        self.assertEqual(self.cli("--theme-assets"), (0, "Checked 2 references, 0 findings\n"))

    def test_empty_placeholders(self):
        self.theme({"iconDefinitions": {"x": {"iconPath": "", "iconMaskPath": ""}}})
        self.assertEqual(self.cli("--theme-assets"), (0, "Checked 1 references, 0 findings\n"))

    def test_mask_only(self):
        self.theme({"iconDefinitions": {"x": {"iconPath": "", "iconMaskPath": "x.svg"}}})
        code, text = self.cli("--theme-assets")
        self.assertEqual(code, 1)
        self.assertIn("iconMaskPath missing", text)
        self.assertNotIn("invalid-path", text)

    def test_dual_images(self):
        self.theme({"iconDefinitions": {"x": {"iconPath": "a", "iconMaskPath": "b"}}},
                   ("extension/dir/a", "a"), ("extension/dir/b", "b"))
        self.assertEqual(self.cli("--theme-assets"), (0, "Checked 3 references, 0 findings\n"))

    def test_whitespace_path(self):
        self.theme({"iconDefinitions": {"x": {"iconPath": " "}}})
        self.assertIn("invalid-path", self.cli("--theme-assets")[1])

    def test_theme_escape(self):
        self.theme({"iconDefinitions": {"x": {"iconPath": "../../git.svg"}}},
                   ("git.svg", "outside"))
        self.assertIn("nonportable-path", self.cli("--theme-assets")[1])

    def test_theme_redacted(self):
        self.theme({"iconDefinitions": {"secret": {"iconPath": "private.svg"}}})
        self.assertEqual(self.cli()[0], 0)
        code, text = self.cli("--theme-assets")
        self.assertEqual(code, 1)
        self.assertNotIn("secret", text)
        self.assertNotIn("private", text)
        self.assertIn("iconDefinitions[0].iconPath missing", text)

    def test_font(self):
        self.pack({"productIconThemes": [{"path": "theme"}, {"path": "./theme"}]},
                  ("extension/theme", '{"fonts":[{"src":[{"path":"a"},{"path":"b"}]}]}'),
                  ("extension/a", "a"), ("extension/B", "b"))
        _, text = self.cli("--theme-assets")
        self.assertIn("fonts[0].src[1].path case-mismatch", text)
        self.assertIn("Checked 4 references, 1 findings", text)

    def test_bad_theme(self):
        self.theme({"iconDefinitions": []})
        self.assertEqual(self.cli("--theme-assets")[0], 2)

    def test_missing_theme(self):
        self.pack({"iconThemes": [{"path": "missing.json"}]})
        self.assertEqual(self.cli("--theme-assets")[0], 1)

    def test_unreadable(self):
        self.assertEqual(self.cli()[0], 2)
        self.path.write_bytes(b"not zip")
        self.assertEqual(self.cli()[0], 2)


if __name__ == "__main__":
    unittest.main()
