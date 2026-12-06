"""lib.fs.move_file: works across filesystems, as goinfre and HOME are separate ones."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path


class CrossDeviceMoveTest(unittest.TestCase):
    def test_move_falls_back_to_copy_across_filesystems(self) -> None:
        import errno
        from unittest import mock

        from space42.lib.fs import move_file

        base = Path(tempfile.mkdtemp(prefix="xdev-"))
        source, destination = base / "secret.env", base / "saved" / "secret.env"
        destination.parent.mkdir()
        source.write_text("TOKEN=1")
        source.chmod(0o640)

        real_replace = os.replace

        def fake_replace(src, dst):
            if Path(src) == source:  # pretend source and destination are on different filesystems
                raise OSError(errno.EXDEV, "Invalid cross-device link")
            return real_replace(src, dst)

        with mock.patch("space42.lib.fs.os.replace", side_effect=fake_replace):
            move_file(source, destination)
        self.assertEqual(destination.read_text(), "TOKEN=1")
        self.assertFalse(source.exists())
        self.assertEqual(oct(destination.stat().st_mode & 0o777), oct(0o640))
        self.assertEqual(sorted(p.name for p in destination.parent.iterdir()), ["secret.env"])


if __name__ == "__main__":
    unittest.main()
