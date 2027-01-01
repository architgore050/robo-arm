import unittest


class CiProbeFailureTests(unittest.TestCase):
    def test_probe_deliberately_fails(self):
        self.assertFalse(True, "probe165: deliberate failure to test CI failure-path artifacts")
