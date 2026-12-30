import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import diskbackup
import linuxbackup


class BackupTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / "image"
        self.repo = self.root / "repo"

    def test_incremental(self):
        block = b"a" * diskbackup.BLOCK_SIZE
        for i, count in enumerate([2, 0, 1]):
            data = block * 2 + bytes(len(block)) + bytes([1 + i // 2])
            self.source.write_bytes(data)
            codec = "xz-v1" if i == 2 else "zlib-v1"
            result = diskbackup.backup(self.source, self.repo, codec)
            self.assertEqual(result["new_blocks"], count)
            target = self.root / str(i)
            diskbackup.restore(self.repo, result["snapshot"], target)
            self.assertEqual(target.read_bytes(), data)

    def test_corruption(self):
        self.source.write_bytes(b"original")
        result = diskbackup.backup(self.source, self.repo)
        block = next((self.repo / "blocks").iterdir())
        block.write_bytes(b"zlib-v1" + bytes([10]) + diskbackup.zlib.compress(b"changed!"))
        target = self.root / "restore"
        with self.assertRaises(ValueError):
            diskbackup.restore(self.repo, result["snapshot"], target)
        self.assertFalse(target.exists())

    @patch("linuxbackup.subprocess.run")
    @patch("linuxbackup.diskbackup.backup", side_effect=OSError)
    def test_lvm_cleanup(self, backup, run):
        with self.assertRaises(OSError):
            linuxbackup.snapshot_volume(self.repo, "/dev/vg/root", "1G")
        self.assertEqual(run.call_args.args[0][0], "lvremove")

    def test_pitr_config(self):
        with patch("linuxbackup.recover", side_effect=lambda r, s, d, **kw: d.mkdir()):
            target = self.root / "cluster"
            with patch("linuxbackup.Path.resolve", return_value=Path("/wal")), patch(
                    "linuxbackup.Path.is_dir", return_value=True):
                linuxbackup.pitr(self.repo, "id", target, "/wal", "2026-01-01T10:00:00+00:00")
            self.assertTrue((target / "recovery.signal").exists())
            self.assertIn("recovery_target_time", (target / "postgresql.auto.conf").read_text())
