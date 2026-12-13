import io
import hashlib
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import zipfile
from compare_artifacts import jar_entries, report_jar_differences, OWN_POM
from prepare_release import classify, bump, discover, determine_version, reconcile, plan


def jar(entries, reverse=False, date=(2020, 1, 1, 0, 0, 0)):
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        for name, data in (reversed(entries) if reverse else entries):
            archive.writestr(zipfile.ZipInfo(name, date), data)
    return output.getvalue()


class ReleaseTests(unittest.TestCase):
    def test_archive_metadata(self):
        entries = [("example.class", b"runtime"), ("resource", b"data")]
        self.assertEqual(jar_entries(jar(entries)),
                         jar_entries(jar(entries, True, (2025, 1, 1, 0, 0, 0))))

    def test_runtime_change(self):
        self.assertNotEqual(jar_entries(jar([("example.class", b"old")])),
                            jar_entries(jar([("example.class", b"new")])))

    def test_own_pom_only(self):
        self.assertEqual(jar_entries(jar([(OWN_POM, b"old")])),
                         jar_entries(jar([(OWN_POM, b"new")])))
        self.assertNotEqual(jar_entries(jar([("META-INF/maven/io.netty/x/pom.xml", b"old")])),
                            jar_entries(jar([("META-INF/maven/io.netty/x/pom.xml", b"new")])))

    def test_jar_diagnostics(self):
        before = jar([("META-INF/MANIFEST.MF", b"Created-By: old\n"),
                      ("removed.class", b"old"), ("changed.class", b"old"),
                      (OWN_POM, b"old")])
        after = jar([("META-INF/MANIFEST.MF", b"Created-By: new\n"),
                     ("added.class", b"new"), ("changed.class", b"new"),
                     (OWN_POM, b"new")])
        lines = []
        report_jar_differences("x.jar", before, after, emit=lines.append)
        result = "\n".join(lines)
        self.assertIn("Added: x.jar!/added.class", result)
        self.assertIn("Removed: x.jar!/removed.class", result)
        self.assertIn("Modified: x.jar!/changed.class", result)
        self.assertIn("-Created-By: old", result)
        self.assertIn("+Created-By: new", result)
        self.assertNotIn(OWN_POM, result)
        self.assertIn("1 added, 1 removed, 2 modified", result)

    def test_release_intent(self):
        self.assertEqual(classify(["deps(deps): update Netty", "ci: update runner"])[0], 1)
        self.assertEqual(classify(["fix: repair", "feat: add option"])[0], 2)
        self.assertEqual(classify(["feat!: break API"])[0], 3)
        self.assertEqual(classify(["fix: repair\n\nBREAKING CHANGE: old API removed"])[0], 3)
        self.assertEqual(bump("0.1.0", 1), "0.1.1")
        self.assertEqual(bump("0.1.0", 3), "1.0.0")

    def test_bundle_integrity(self):
        verifier = Path(__file__).with_name("verify_release_bundle.sh")
        sha = "a" * 40
        name = "logstash-input-elasticsearch_compat-0.1.1-java.gem"
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp)
            (bundle / "source.sha").write_text(sha + "\n")
            files = {name: b"test gem", "bom.json": b"{}"}
            for filename, data in files.items():
                (bundle / filename).write_bytes(data)
            (bundle / "SHA256SUMS").write_text("".join(
                f"{hashlib.sha256(data).hexdigest()}  {filename}\n"
                for filename, data in files.items()))
            def verify(commit=sha, version="0.1.1"):
                return subprocess.run(["bash", str(verifier), tmp, commit, version],
                                      capture_output=True).returncode
            self.assertEqual(verify(), 0)
            self.assertNotEqual(verify("b" * 40), 0)
            self.assertNotEqual(verify(version="0.1.2"), 0)
            (bundle / name).write_bytes(b"modified")
            self.assertNotEqual(verify(), 0)

    @patch("prepare_release.Path")
    @patch("prepare_release.tag_exists", return_value=False)
    def test_version_policy_without_tag(self, tag_exists, path):
        path.return_value.read_text.return_value = "0.1.0\n"
        self.assertEqual(determine_version("")[::2], ("0.1.0", "initial"))
        self.assertEqual(determine_version("0.1.0")[::2], ("1.0.0", "missing-tag"))
        path.return_value.read_text.return_value = "2.4.7\n"
        self.assertEqual(determine_version("2.4.7")[::2], ("3.0.0", "missing-tag"))

    @patch("prepare_release.Path")
    @patch("prepare_release.tag_exists", return_value=True)
    @patch("prepare_release.validate_tag", return_value="v0.1.0")
    @patch("prepare_release.subprocess.check_output", return_value="fix: repair\0")
    def test_tagged_version_policy(self, log, validate, tag_exists, path):
        path.return_value.read_text.return_value = "0.1.0\n"
        self.assertEqual(determine_version("0.1.0")[::2], ("0.1.1", "conventional"))
        validate.assert_called_once_with("0.1.0")

    @patch("prepare_release.Path")
    @patch("prepare_release.published", return_value="0.1.0")
    @patch("prepare_release.output")
    @patch("prepare_release.tag_exists")
    def test_discovery_does_not_read_tags(self, tag_exists, output, published, path):
        path.return_value.read_text.return_value = "0.1.0\n"
        discover()
        output.assert_called_once_with(current="0.1.0", published="0.1.0")
        tag_exists.assert_not_called()

    @patch("prepare_release.Path")
    @patch("prepare_release.published", return_value="0.1.0")
    @patch("prepare_release.output")
    @patch("prepare_release.tag_exists", return_value=False)
    def test_untagged_publication_needs_no_recovery(self, tag_exists, output, published, path):
        path.return_value.read_text.return_value = "0.1.0\n"
        reconcile()
        output.assert_called_once_with(action="none")

    @patch("prepare_release.Path")
    @patch("prepare_release.published", return_value="0.1.0")
    @patch("prepare_release.output")
    @patch("prepare_release.tag_exists", return_value=True)
    @patch("prepare_release.validate_tag", return_value="v0.1.1")
    def test_retry_pending_release(self, validate, tag_exists, output, published, path):
        path.return_value.read_text.return_value = "0.1.1\n"
        reconcile()
        output.assert_called_once_with(action="retry", version="0.1.1", tag="v0.1.1")

    @patch("prepare_release.determine_version", return_value=("0.1.0", [], "initial"))
    @patch("prepare_release.tag_exists", return_value=True)
    @patch("prepare_release.output")
    def test_initial_pending_tag(self, output, tag_exists, determine):
        plan("")
        output.assert_called_once_with(action="pending", version="0.1.0", policy="initial")

    def test_block_ambiguous(self):
        for commits in (["docs: update"], ["fix: repair", "unclassified"]):
            with self.assertRaises(ValueError):
                classify(commits)


if __name__ == "__main__":
    unittest.main()
