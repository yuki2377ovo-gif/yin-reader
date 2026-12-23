"""Installer filesystem tests; no desktop shortcuts or real user folders."""
import tempfile
from pathlib import Path
import sys
import unittest
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from installer import APP_NAME, install_package


class InstallerTests(unittest.TestCase):
    def package(self, root, include_executable=True):
        package = Path(root) / 'package.zip'
        with zipfile.ZipFile(package, 'w') as archive:
            if include_executable:
                archive.writestr(f'{APP_NAME}/隐读.exe', b'new executable')
            archive.writestr(f'{APP_NAME}/_internal/runtime.bin', b'new runtime')
            archive.writestr(f'{APP_NAME}/使用说明.txt', 'new guide')
        return package

    def test_install_replaces_program_files_and_preserves_data(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            target = root / APP_NAME
            (target / 'data').mkdir(parents=True)
            (target / 'data' / 'settings.json').write_text('{"progress": 12}', encoding='utf-8')
            (target / '隐读.exe').write_bytes(b'old executable')
            executable = install_package(self.package(root), target)
            self.assertEqual(executable.read_bytes(), b'new executable')
            self.assertEqual((target / '_internal' / 'runtime.bin').read_bytes(), b'new runtime')
            self.assertEqual((target / 'data' / 'settings.json').read_text(encoding='utf-8'), '{"progress": 12}')

    def test_missing_executable_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with self.assertRaises(ValueError):
                install_package(self.package(root, include_executable=False), root / APP_NAME)


if __name__ == '__main__':
    unittest.main()
