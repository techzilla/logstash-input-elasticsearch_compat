import io
import unittest
import zipfile
from compare_artifacts import jar_entries, OWN_POM
from prepare_release import classify, bump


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

    def test_block_ambiguous(self):
        for commits in (["docs: update"], ["fix: repair", "unclassified"]):
            with self.assertRaises(ValueError):
                classify(commits)


if __name__ == "__main__":
    unittest.main()
