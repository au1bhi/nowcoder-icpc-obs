import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from contextlib import ExitStack

from obs_session import start_background


@unittest.skipUnless(os.name == "posix", "requires POSIX process groups")
class SessionCleanupTests(unittest.TestCase):
    def test_session_exit_stops_background_wrapper_and_its_child(self):
        worker = """
import pathlib, signal, sys, time
directory = pathlib.Path(sys.argv[1])
def finish(*_):
    (directory / "stopped").touch()
    sys.exit(0)
signal.signal(signal.SIGTERM, finish)
(directory / "ready").touch()
time.sleep(30)
"""
        wrapper = """
import signal, subprocess, sys
child = subprocess.Popen([sys.executable, "-c", sys.argv[1], sys.argv[2]])
def finish(*_):
    child.wait(timeout=2)
    sys.exit(0)
signal.signal(signal.SIGTERM, finish)
signal.pause()
"""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            with ExitStack() as stack:
                process = start_background(stack, [sys.executable, "-c", wrapper, worker, directory])
                deadline = time.monotonic() + 3
                while not (path / "ready").exists() and time.monotonic() < deadline:
                    time.sleep(0.02)
                self.assertTrue((path / "ready").exists())
            self.assertEqual(process.returncode, 0)
            self.assertTrue((path / "stopped").exists())
