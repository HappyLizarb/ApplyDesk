"""Keep macOS from idle-sleeping while an application run is open; the display may still sleep."""

import os
import subprocess
import sys
import threading

CAFFEINATE = "/usr/bin/caffeinate"


class IdleSleepGuard:
    """Hold one caffeinate assertion tied to this process, so it also ends if ApplyDesk exits."""

    def __init__(self):
        self.lock = threading.Lock()
        self.assertion = None  # The running caffeinate process while the Mac is kept awake.

    def keep_awake(self, wanted):
        """Start the assertion when wanted and stop it when not; repeated calls change nothing."""
        with self.lock:
            if wanted and self.assertion is None and sys.platform == "darwin":
                self.assertion = subprocess.Popen([CAFFEINATE, "-i", "-w", str(os.getpid())], stdin=subprocess.DEVNULL)
            elif not wanted and self.assertion is not None:
                self.assertion.kill()
                self.assertion.wait()
                self.assertion = None
