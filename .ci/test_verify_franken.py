"""Exercise manifest-only syncs and the upstream catalog boundary in a disposable repo."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

VERIFIER = Path(__file__).with_name("verify_franken.py").resolve()


class ManifestReplayTest(unittest.TestCase):
    def test_only_pinned_fixes_reach_the_candidate(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)

            def git(*args):
                return subprocess.check_output(
                    ["git", *args], cwd=repo, text=True
                ).strip()

            def commit(path, contents):
                target = repo / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(contents)
                git("add", path)
                git("commit", "-qm", path)
                return git("rev-parse", "HEAD")

            git("init", "-q")
            git("config", "user.name", "test")
            git("config", "user.email", "test")
            catalog = "cartography/rules/data/rules"
            base = commit(f"{catalog}/upstream.py", "upstream")
            fix = commit("collector.py", "collector evidence")
            rule = commit(f"{catalog}/custom.py", "custom rule")

            def build(*pins):
                manifest = repo / "manifest"
                manifest.write_text("\n".join(pins) + "\n")
                return subprocess.run(
                    [
                        sys.executable,
                        str(VERIFIER),
                        "--base",
                        base,
                        "--manifest",
                        str(manifest),
                        "--build",
                    ],
                    cwd=repo,
                    text=True,
                    capture_output=True,
                )

            result = build(fix)
            self.assertEqual(result.returncode, 0, result.stderr)
            candidate = git("rev-parse", "refs/franken/candidate")
            self.assertEqual(
                git("diff", "--name-only", base, candidate), "collector.py"
            )
            result = build(fix, rule)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(f"{catalog}/custom.py", result.stderr)
            self.assertEqual(git("rev-parse", "refs/franken/candidate"), candidate)


if __name__ == "__main__":
    unittest.main()
