import unittest
from unittest.mock import patch

from core.disk_guard import minimum_free_gb_from_environment, minimum_free_space_available


class DiskGuardTests(unittest.TestCase):
    def test_invalid_reserve_configuration_fails_closed(self):
        with self.assertRaises(ValueError):
            minimum_free_gb_from_environment("invalid")

    def test_refuses_to_start_more_work_below_reserved_free_space(self):
        usage = type("Usage", (), {"total": 100, "used": 96, "free": 512 * 1024**2})()
        with patch("core.disk_guard.shutil.disk_usage", return_value=usage):
            self.assertFalse(minimum_free_space_available("/tmp", minimum_free_gb=1))

    def test_allows_work_when_reserved_free_space_remains(self):
        usage = type("Usage", (), {"total": 100, "used": 90, "free": 10 * 1024**3})()
        with patch("core.disk_guard.shutil.disk_usage", return_value=usage):
            self.assertTrue(minimum_free_space_available("/tmp", minimum_free_gb=1))


if __name__ == "__main__":
    unittest.main()
