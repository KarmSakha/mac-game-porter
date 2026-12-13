import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from porter import repack, stagerun
from porter.extract import Extractor


def block(method, *names):
    return {'method': method, 'compsize': len(names), 'offset': 0,
            'files': [{'path': name, 'size': 1, 'dir': False} for name in names]}


def command(name):
    return {'unpackcmd': f'{name} decode - - <stdin> <stdout>', 'header': '0'}


class ArchiveDependencies(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.unpack = self.root / 'unpack-session'
        self.unpack.mkdir()
        self.a, self.b, self.c = [self.root / name for name in ('data.arc', 'extras.bin', 'third.0')]
        self.ini = {'x': command(r'Version4\xtool.exe'), 'y': command('version3/xtool'),
                    'unused': command('unused.exe')}

    def plan(self, archives):
        return repack.decoder_plan(archives, self.unpack, self.ini)

    def test_case_insensitive_path_and_quoted_token(self):
        folder = self.unpack / 'Tools 2'
        folder.mkdir()
        (folder / 'Decode.EXE').touch()
        with patch.dict(os.environ, PORTER_UNPACK=str(self.unpack)):
            self.assertEqual(stagerun.resolve_exe('"tools 2/DECODE"'),
                             r'C:\unpack-session\Tools 2\Decode.EXE')
        self.assertIsNone(repack.decoder_file(self.unpack, 'Decode'))

    def test_two_versions_and_split_companions(self):
        archives = {self.a: [block('x+y', 'game.exe')],
                    self.b: [block('srep', 'version4/xtool.exe', 'other.bin'),
                             block('srep', r'VERSION4\formats.ini', 'version4/sub/plugin.dll')],
                    self.c: [block('srep', 'version3/xtool.exe', 'version3/clsw.exe')]}
        order, helpers = self.plan(archives)
        self.assertEqual(order, [(self.b, 0), (self.b, 1), (self.c, 0)])
        self.assertIn((self.b, 'version4/sub/plugin.dll'), helpers)
        self.assertIn((self.c, 'version3/clsw.exe'), helpers)
        self.assertNotIn((self.b, 'other.bin'), helpers)
        self.assertEqual(len(helpers), 5)

    def test_transitive_dependency_inside_4x4(self):
        archives = {self.a: [block('4x4:b128mb:x', 'game.exe')],
                    self.b: [block('y', 'version4/xtool.exe')],
                    self.c: [block('delta', 'version3/xtool.exe')]}
        self.assertEqual(self.plan(archives)[0], [(self.c, 0), (self.b, 0)])

    def test_missing_tool_fails_before_writing_game_data(self):
        with self.assertRaisesRegex(SystemExit, 'Missing unpacking tool'):
            self.plan({self.a: [block('x', 'data')], self.b: [block('srep', 'other/xtool.exe')]})

    def test_ambiguous_provider(self):
        with self.assertRaisesRegex(SystemExit, 'Ambiguous unpacking tool'):
            self.plan({self.a: [block('x', 'data')], self.b: [block('delta', 'version4/xtool.exe')],
                       self.c: [block('delta', 'Version4/XTOOL.EXE')]})

    def test_cycle(self):
        with self.assertRaisesRegex(SystemExit, 'Circular unpacking dependency'):
            self.plan({self.b: [block('y', 'version4/xtool.exe')],
                       self.c: [block('x', 'version3/xtool.exe')]})

    def test_bundled_tool_and_unreferenced_catalogue_entries_need_no_setup(self):
        (self.unpack / 'version4').mkdir()
        (self.unpack / 'version4/xtool.exe').touch()
        self.assertEqual(self.plan({self.a: [block('x', 'game.exe')]}), ([], set()))

    def test_non_relative_names_and_links_are_not_resolved(self):
        for name in ('../dir', r'dir\..\xtool', '/tmp/xtool', r'C:\tools', r'\\host\share'):
            with self.subTest(name=name), self.assertRaises(SystemExit):
                repack.decoder_file(self.unpack, name)
        (self.root / 'outside.exe').touch()
        (self.unpack / 'link').symlink_to(self.root, target_is_directory=True)
        self.assertIsNone(repack.decoder_file(self.unpack, 'link/outside.exe'))

    def test_job_count_placeholder_and_explicit_setting(self):
        data = command('bzip3.exe')
        data['unpackcmd'] = 'bzip3.exe -dc -j fgrplc - - <stdin> <stdout>'
        self.assertEqual(repack.plan_stage('bz', self.unpack, {'bz': data}).cmd[3], '2')
        data['unpackcmd'] = data['unpackcmd'].replace('fgrplc', '1')
        self.assertEqual(repack.plan_stage('bz', self.unpack, {'bz': data}).cmd[3], '1')

    def test_legacy_seek_and_versioned_streaming(self):
        self.ini['old'] = command('xtool.exe')
        self.assertEqual(repack.plan_stage('old', self.unpack, self.ini).kind, 'seek')
        self.assertEqual(repack.plan_stage('x', self.unpack, self.ini).kind, 'pipe')

    def test_explicit_relative_paths_in_commands_and_archives(self):
        self.ini['v'] = command(r'.\xtool5\xtool.exe')
        self.ini['legacy'] = command('./xtool.exe')
        order, helpers = self.plan({self.a: [block('v', 'game.exe')],
                                    self.b: [block('srep', './XTOOL5/PLUGIN.dll', './XTOOL5/xtool.exe')]})
        self.assertEqual(order, [(self.b, 0)])
        self.assertIn((self.b, 'xtool5/xtool.exe'), helpers)
        self.assertEqual(repack.plan_stage('v', self.unpack, self.ini).kind, 'pipe')
        self.assertEqual(repack.plan_stage('legacy', self.unpack, self.ini).kind, 'seek')
        with self.assertRaises(SystemExit):
            repack.relative_name('./../x')

    def test_mixed_provider_and_retry(self):
        # Use cat in place of the decoders to exercise actual IO, ordering, and restart.
        self.a.write_bytes(b'g')
        self.b.write_bytes(b'xdb')
        data = {self.a: [block('x', 'play.exe')],
                self.b: [block('srep', 'version4/xtool.exe', 'version4/sibling.dll', 'level.bin')]}
        e = Extractor(self.root, self.root / 'work', self.root / 'game')
        e.ini, e.unpack, e.env = self.ini, self.unpack, dict(os.environ)
        def argv(stage):
            if stage.method == 'x':
                self.assertEqual((e.unpack / 'version4/sibling.dll').read_bytes(), b'd')
            return ['/bin/cat']
        with patch.object(repack, 'find_archives', return_value=[self.a, self.b]), \
                patch.object(repack, 'map_archive', side_effect=data.get), \
                patch.object(e, 'stage_argv', side_effect=argv), patch('porter.extract.time.sleep'):
            e.extract_archives()
            self.assertEqual((e.out / 'play.exe').read_bytes(), b'g')
            self.assertEqual((e.out / 'level.bin').read_bytes(), b'b')
            self.assertFalse((e.out / 'version4').exists())
            (e.unpack / 'version4/xtool.exe').unlink()
            (e.out / 'play.exe').unlink()
            e.write_state(e.work / 'extracted.json', [self.b.name])
            e.extract_archives()
            self.assertEqual((e.out / 'play.exe').read_bytes(), b'g')
            self.assertEqual((e.unpack / 'version4/xtool.exe').read_bytes(), b'x')
