import io
import hashlib
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import zipfile
from compare_artifacts import jar_entries, OWN_POM
from prepare_release import classify, bump, baseline, published_ref, LEGACY_CUTOFF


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

    @patch("prepare_release.tag_exists", return_value=False)
    @patch("prepare_release.git", return_value="0.1.0")
    @patch("prepare_release.subprocess.run")
    def test_legacy_reference(self, run, git, tag_exists):
        self.assertEqual(published_ref("0.1.0"), LEGACY_CUTOFF)
        run.assert_called_once_with(
            ["git", "merge-base", "--is-ancestor", LEGACY_CUTOFF, "HEAD"], check=True)
        with self.assertRaises(ValueError):
            published_ref("0.1.1")

    @patch("prepare_release.Path")
    @patch("prepare_release.published", return_value="0.1.0")
    @patch("prepare_release.published_ref", return_value=LEGACY_CUTOFF)
    @patch("prepare_release.output")
    @patch("prepare_release.api")
    def test_legacy_baseline_does_not_retry(self, api, output, ref, published, path):
        path.return_value.read_text.return_value = "0.1.0\n"
        baseline()
        output.assert_called_once_with(action="compare", version="0.1.0", tag=LEGACY_CUTOFF)
        api.assert_not_called()

    def test_block_ambiguous(self):
        for commits in (["docs: update"], ["fix: repair", "unclassified"]):
            with self.assertRaises(ValueError):
                classify(commits)


if __name__ == "__main__":
    unittest.main()
