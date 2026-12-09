import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import main


class PersistenceTests(unittest.TestCase):
    def test_write_json_file_falls_back_to_home_dir(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            target = Path(tmp_dir) / "target" / "folder_config.json"
            home_dir = Path(tmp_dir) / "home"
            home_dir.mkdir(parents=True, exist_ok=True)

            real_open = Path.open

            def fake_open(self, *args, **kwargs):
                if self == target and (args and args[0] == "w"):
                    raise PermissionError("denied")
                return real_open(self, *args, **kwargs)

            with patch("pathlib.Path.home", return_value=home_dir), patch("pathlib.Path.open", new=fake_open):
                main._write_json_file(target, {"ok": True})

            fallback_path = home_dir / ".fastapi-gdrive-monitor" / target.name
            self.assertTrue(fallback_path.exists())
            self.assertTrue(fallback_path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
