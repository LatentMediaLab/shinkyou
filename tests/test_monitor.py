from __future__ import annotations

import os
import sys
import unittest
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from world import monitor


class MonitorTests(unittest.TestCase):
    def test_disabled_monitor_needs_no_access_key(self) -> None:
        with patch.object(monitor, "PORT", 0), patch.object(monitor, "KEY", ""):
            monitor.serve("unused")

    def test_enabled_monitor_requires_an_access_key(self) -> None:
        with patch.object(monitor, "PORT", 8080), patch.object(monitor, "KEY", ""):
            with self.assertRaisesRegex(RuntimeError, "MONITOR_KEY"):
                monitor.serve("unused")


if __name__ == "__main__":
    unittest.main(verbosity=2)
