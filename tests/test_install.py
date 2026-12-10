import subprocess
import tempfile
import unittest
from pathlib import Path
from shutil import copy2


class InstallTest(unittest.TestCase):
    def test_upgrade_with_leftover_files_and_conflicting_destination(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            scripts = root / "scripts"
            scripts.mkdir()
            installer = scripts / "install.sh"
            copy2(Path(__file__).resolve().parents[1] / "scripts/install.sh", installer)
            source = root / "skills"
            target = root / "installed"
            target.mkdir()
            old = source / "devflow-make-spec"
            old.mkdir(parents=True)
            (old / "__pycache__").mkdir()
            (target / old.name).symlink_to(old)
            foreign = target / "devflow-simplify"
            foreign.symlink_to(root / "other-checkout")
            for name in ("devflow-plan-check", "devflow-spec-create"):
                folder = source / name
                folder.mkdir()
                (folder / "SKILL.md").touch()

            conflict = target / "devflow-spec-create"
            conflict.touch()
            command = ["bash", str(installer), str(target)]
            self.assertNotEqual(subprocess.run(command, capture_output=True).returncode, 0)
            self.assertFalse((target / "devflow-plan-check").is_symlink())
            self.assertTrue((target / old.name).is_symlink())
            self.assertTrue(conflict.is_file())
            conflict.unlink()
            for _ in range(2):
                subprocess.run(command, check=True, capture_output=True)
                for name in ("devflow-plan-check", "devflow-spec-create"):
                    self.assertEqual((target / name).readlink(), source / name)
                self.assertFalse((target / old.name).is_symlink())
                self.assertEqual(foreign.readlink(), root / "other-checkout")
