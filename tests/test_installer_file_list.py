import argparse
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from porter import cli, repack

MD5 = 'd41d8cd98f00b204e9800998ecf8427e'
LISTING = ' - "tmp/arc.ini" [temp] (4 KiB)\n - "app/_Redist/files.md5" (5 KiB)\n - "app/tool.exe" (1 KiB)\n'


class FileList(unittest.TestCase):
    def test_paths_resolve_from_the_list_folder(self):
        text = f'; comment\r\n{MD5} *..\\Data\\main.pak\r\n{MD5.upper()}  setup.ini\r\nnot a line\r\n'
        self.assertEqual(repack.parse_file_list(text, '_Redist/files.md5'), ['Data/main.pak', '_Redist/setup.ini'])

    def test_paths_outside_the_game_are_dropped(self):
        text = f'{MD5} *..\\..\\other.bin\n{MD5} *C:\\Windows\\x.dll\n{MD5} *\\root.bin\n'
        self.assertEqual(repack.parse_file_list(text, '_Redist/files.md5'), [])

    def test_reads_only_md5_lists_meant_for_the_game_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            calls = []

            def run(argv, **_):
                calls.append(argv)
                if '--include' in argv:
                    out = Path(tmp) / 'app/_Redist/files.md5'
                    out.parent.mkdir(parents=True)
                    out.write_text(f'{MD5} *..\\game.exe\n')
                return mock.Mock(stdout=LISTING)

            with mock.patch.object(repack.subprocess, 'run', run), \
                    mock.patch.object(repack.shutil, 'which', return_value='innoextract'):
                self.assertEqual(repack.installer_file_list('/repack', tmp), ['game.exe'])
        self.assertEqual([c[c.index('--include') + 1] for c in calls if '--include' in c], ['app/_Redist/files.md5'])


class Unfinished(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.game = Path(tmp.name) / 'game'
        (self.game / 'Data').mkdir(parents=True)
        (self.game / 'Game.exe').touch()

    def message(self, expected, extracted):
        block = {'files': [{'path': p, 'dir': False} for p in extracted]}
        with mock.patch.object(repack, 'installer_file_list', return_value=expected), \
                mock.patch.object(repack, 'find_archives', return_value=['a.bin']), \
                mock.patch.object(repack, 'map_archive', return_value=[block]):
            return cli.unfinished_message(self.game, self.game, self.game.parent / 'work')

    def test_missing_files_with_build_scripts_stop_the_port(self):
        message = self.message(['Game.exe', 'Data/main.pak'], ['Game.exe', 'work\\build.bat', 'Data\\01.part'])
        self.assertIn('Data/main.pak', message)

    def test_skipped_optional_files_do_not_stop_the_port(self):
        self.assertIsNone(self.message(['Game.exe', 'Data/french.pak'], ['Game.exe']))

    def test_script_that_belongs_to_the_game_is_not_a_build_step(self):
        self.assertIsNone(self.message(['Game.exe', 'server.bat', 'Data/french.pak'], ['Game.exe', 'server.bat']))

    def test_complete_game_with_leftover_script(self):
        self.assertIsNone(self.message(['game.EXE'], ['Game.exe', 'work\\build.bat']))

    def test_installer_without_a_list(self):
        self.assertIsNone(self.message([], ['Game.exe', 'work\\build.bat']))

    def test_install_does_not_build_an_app(self):
        args = argparse.Namespace(source=str(self.game), name='Game', keep_extracted=False)
        with mock.patch.object(repack, 'is_repack', return_value=True), \
                mock.patch.object(repack, 'find_archives', return_value=[]), \
                mock.patch.object(cli, 'extract_repack', return_value=(self.game, self.game.parent / 'work')), \
                mock.patch.object(cli, 'unfinished_message', return_value='incomplete'), \
                mock.patch.object(cli, 'cmd_package') as package, self.assertRaisesRegex(SystemExit, 'incomplete'):
            cli.cmd_install(args)
        package.assert_not_called()


if __name__ == '__main__':
    unittest.main()
