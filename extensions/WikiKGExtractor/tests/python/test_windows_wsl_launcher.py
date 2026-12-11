"""Launcher orchestration checks with stubbed WSL and Docker, not a Windows test."""
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[2] / "demo/synthetic/questions/windows-wsl.sh"


class WslLauncherTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name).resolve()
        self.bin = self.home / "bin"
        self.bin.mkdir()
        self.trace = self.home / "trace"
        self.manifest = self.home / "manifest.json"
        self.manifest.write_text("fixture")
        for name, body in {
            "grep": "exit 0",
            "docker": "exit 0",
            "node": "exit 0",
            "npm": "exit 0",
            "findmnt": "echo ext4",
            "python3": (
                'if [ "$1" = -B ] || [ "$1" = -u ]; then\n'
                '  printf "%s\\n" "$@" >> "$TRACE"\n'
                '  if [ "$1" = -u ]; then exit "${STUB_SERVE_EXIT:-0}"; fi\n'
                '  if [ "$3" = stop ]; then exit "${STUB_STOP_EXIT:-0}"; fi\n'
                '  exit 0\nfi\n'
                f'exec "{sys.executable}" "$@"'
            ),
        }.items():
            file = self.bin / name
            file.write_text("#!/bin/bash\n" + body + "\n")
            file.chmod(0o700)
        self.env = dict(os.environ, HOME=str(self.home), TRACE=str(self.trace),
                        PATH=str(self.bin) + ":/usr/bin:/bin")

    def invoke(self, *args):
        return subprocess.run(["/bin/bash", str(SCRIPT), *map(str, args)], env=self.env,
                              capture_output=True, text=True, timeout=20)

    def test_setup_calls_guarded_lifecycle_with_fresh_root(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            self.env["WIKIKG_HTTP_PORT"] = str(sock.getsockname()[1])
        result = self.invoke("setup", self.manifest)
        self.assertEqual(result.returncode, 0, result.stderr)
        root = result.stdout.split("Private demo root: ", 1)[1].splitlines()[0]
        self.assertTrue(root.startswith(str(self.home) + "/wikikg-demo."))
        self.assertFalse(Path(root).exists())
        args = self.trace.read_text().splitlines()
        self.assertEqual([arg for arg in args if arg in ("setup", "start", "serve")],
                         ["setup", "start", "serve"])
        self.assertEqual(args.count("--synthetic-only"), 3)
        self.assertEqual(args.count(root), 3)
        self.assertIn(str(self.manifest), args)

    def test_occupied_port_refuses_before_creating_root(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            sock.listen()
            self.env["WIKIKG_HTTP_PORT"] = str(sock.getsockname()[1])
            result = self.invoke("setup", self.manifest)
        self.assertEqual(result.returncode, 2)
        self.assertIn("port unavailable", result.stderr)
        self.assertFalse(self.trace.exists())
        self.assertFalse(list(self.home.glob("wikikg-demo.*")))

    def test_missing_manifest_and_windows_mounted_filesystem_are_refused(self):
        result = self.invoke("setup", self.home / "missing")
        self.assertEqual(result.returncode, 2)
        self.assertFalse(self.trace.exists())
        (self.bin / "findmnt").write_text("#!/bin/bash\necho 9p\n")
        result = self.invoke("setup", self.manifest)
        self.assertEqual(result.returncode, 2)
        self.assertIn("Windows-mounted drive", result.stderr)
        self.assertFalse(self.trace.exists())

    def test_restart_and_stop_pass_the_selected_root_to_the_guarded_runner(self):
        root = self.home / "existing-demo"
        result = self.invoke("start", root)
        self.assertEqual(result.returncode, 0, result.stderr)
        args = self.trace.read_text().splitlines()
        self.assertEqual([arg for arg in args if arg in ("start", "serve")], ["start", "serve"])
        self.assertEqual(args.count(str(root)), 2)
        offset = len(args)
        result = self.invoke("stop", root)
        self.assertEqual(result.returncode, 0, result.stderr)
        args = self.trace.read_text().splitlines()[offset:]
        self.assertEqual([arg for arg in args if arg in ("stop", "start", "serve")], ["stop"])
        self.assertIn("--synthetic-only", args)

    def test_stop_does_not_require_node_npm_or_findmnt(self):
        limited = self.home / "limited"
        limited.mkdir()
        for name in ("grep", "docker", "python3"):
            (limited / name).symlink_to(self.bin / name)
        for name in ("id", "dirname"):
            (limited / name).symlink_to(shutil.which(name))
        self.env["PATH"] = str(limited)
        result = self.invoke("stop", self.home / "existing-demo")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("stop", self.trace.read_text().splitlines())

    def test_relay_failure_attempts_guarded_stop_and_preserves_failure(self):
        self.env["STUB_SERVE_EXIT"] = "9"
        root = self.home / "existing-demo"
        result = self.invoke("start", root)
        self.assertEqual(result.returncode, 9)
        args = self.trace.read_text().splitlines()
        self.assertEqual([arg for arg in args if arg in ("start", "serve", "stop")],
                         ["start", "serve", "stop"])
        self.assertEqual(args.count(str(root)), 3)
        self.assertIn("stopped", result.stderr.lower())

    def test_relay_failure_reports_when_guarded_stop_also_fails(self):
        self.env.update(STUB_SERVE_EXIT="9", STUB_STOP_EXIT="2")
        result = self.invoke("start", self.home / "existing-demo")
        self.assertEqual(result.returncode, 9)
        self.assertIn("could not stop", result.stderr.lower())
        self.assertIn("stop", self.trace.read_text().splitlines())


if __name__ == "__main__":
    unittest.main()
