import os
import plistlib
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from porter import game, icons, package, paths


class GameFolder(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.folder = self.root / "Game's files & \u2605"
        (self.folder / 'Tools').mkdir(parents=True)
        (self.folder / 'Game.exe').write_bytes(b'MZ')
        (self.folder / 'Settings.exe').write_bytes(b'larger than game')
        (self.folder / 'Tools/Pad Setup Utility.EXE').touch()
        (self.folder / 'Tools/Pad Config.EXE').touch()
        (self.folder / 'unins000.exe').touch()
        (self.folder / 'setup.exe').touch()
        (self.root / 'outside.exe').touch()
        (self.folder / 'link.exe').symlink_to(self.root / 'outside.exe')

    def test_primary_and_tools(self):
        info = game.detect(self.folder)
        self.assertEqual(info['exe'], 'Game.exe')
        self.assertEqual(game.utilities(self.folder, info['exe']),
                         ['Settings.exe', 'Tools/Pad Config.EXE', 'Tools/Pad Setup Utility.EXE'])
        self.assertEqual(game.detect(self.folder, r'Tools\Pad Config.EXE')['exe'], 'Tools/Pad Config.EXE')

    def test_override_stays_inside_game(self):
        for invalid in ('../outside.exe', 'link.exe', 'missing.exe'):
            with self.assertRaises(SystemExit):
                game.detect(self.folder, invalid)

    def test_invalid_icon_preserves_previous_app(self):
        existing = self.root / 'My Game.app/Contents/Resources/porter.conf'
        existing.parent.mkdir(parents=True)
        existing.write_text('old port')
        with mock.patch.object(package, 'launcher', return_value=paths.REPO / 'porter.sh'):
            with self.assertRaises(SystemExit):
                package.build_app('My Game', self.folder,
                                  dict(game.detect(self.folder), icon='nonexistent.png'), self.root)
        self.assertEqual(existing.read_text(), 'old port')

    @unittest.skipUnless(sys.platform == 'darwin', 'uses macOS packaging tools')
    def test_app_and_embedded_game_share_tool_configuration(self):
        (self.folder / 'Game_Data').mkdir()
        (self.folder / 'GameAssembly.dll').touch()
        info = game.detect(self.folder)
        wine = self.root / 'wine'
        (wine / 'bin').mkdir(parents=True)
        for binary in ('wine64', 'wineserver', 'wine'):
            fake = wine / 'bin' / binary
            fake.write_text('#!/bin/zsh\nprint -r -- "$WINEDLLOVERRIDES" > "$TRACE.dll"\n'
                            'print -rl -- "$WINEPREFIX" "$PWD" "$@" >> "$TRACE"\n')
            fake.chmod(0o755)
        prefix = self.root / 'test-prefix'
        (prefix / 'drive_c/windows/inf').mkdir(parents=True)
        (prefix / 'drive_c/windows/inf/winexinput.inf').touch()
        (prefix / 'system.reg').touch()
        name = "Rock & Roll's $Game"
        trace = self.root / 'trace.log'
        env = dict(os.environ, HOME=str(self.root), TRACE=str(trace), EXTRA_ARGS='-game-only')
        env.pop('WINEDLLOVERRIDES', None)
        for embed in (False, True):
            info['runtime'] = 'staging' if embed else 'gptk'
            info['icon'] = paths.REPO / 'docs/icon.png' if embed else None
            with mock.patch.object(paths, 'GAME_WINE', wine), \
                    mock.patch.object(package.runtime, 'staging_wine', return_value=wine), \
                    mock.patch.object(package, 'launcher', return_value=paths.REPO / 'porter.sh'), \
                    mock.patch.object(package, 'prefix_template', return_value=prefix):
                app = package.build_app(name, self.folder, info, self.root, embed=embed)
            res = app / 'Contents/Resources'
            plist = plistlib.loads((app / 'Contents/Info.plist').read_bytes())
            self.assertEqual(plist['CFBundleName'], name)
            self.assertIn('Settings.exe', plist['PorterTools'])
            self.assertEqual((res / plist['CFBundleIconFile']).read_bytes()[:4], b'icns')
            base = res / 'game' if embed else self.folder
            expected = self.root / 'Library/Application Support' / name / ('prefix-staging' if embed else 'prefix')

            def run(action, exe):
                trace.write_text('')
                subprocess.run(['/bin/zsh', res / 'launcher.sh', action, exe], env=env, check=True)
                lines = trace.read_text().splitlines()
                self.assertEqual(lines[0], str(expected))
                return lines[1:]

            args = run('play', 'Game.exe')
            self.assertIn('-logFile', args)
            self.assertIn('-screen-fullscreen', args)
            self.assertIn('-game-only', args)
            tool = run('play', 'Tools/Pad Config.EXE')
            self.assertNotIn('mscoree', trace.with_suffix('.log.dll').read_text())
            self.assertEqual(tool, [str(base / 'Tools'), r'C:\Games\rock---roll-s--game\Tools\Pad Config.EXE'])
            self.assertEqual(run('quit', 'Settings.exe')[1:], ['taskkill', '/IM', 'Settings.exe'])
            self.assertEqual(run('force', 'Game.exe')[1:], ['-k'])


class EmbeddedIcon(unittest.TestCase):
    def test_malformed_exe(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / 'empty.exe'
            for data in (b'', b'MZ', b'not a PE' * 100):
                exe.write_bytes(data)
                self.assertIsNone(icons.exe_icon(exe))

    def test_group_with_bitmap_and_larger_png(self):
        # Minimal PE32+ with one resource section and icon group.
        data = bytearray(2048)
        data[:2] = b'MZ'
        struct.pack_into('<I', data, 0x3c, 64)
        struct.pack_into('<4sHH', data, 64, b'PE\0\0', 0x8664, 1)
        struct.pack_into('<H', data, 84, 240)
        struct.pack_into('<H', data, 88, 0x20b)
        struct.pack_into('<II', data, 88 + 112 + 16, 4096, 1024)
        struct.pack_into('<III', data, 88 + 240 + 12, 4096, 1024, 512)

        def directory(offset, children):
            struct.pack_into('<H', data, 512 + offset + 14, len(children))
            for index, pair in enumerate(children):
                struct.pack_into('<II', data, 512 + offset + 16 + 8 * index, *pair)

        directory(0, [(3, 0x80000020), (14, 0x80000040)])
        directory(32, [(1, 0x80000060), (2, 0x80000080)])
        directory(64, [(1, 0x800000a0)])
        png = b'\x89PNG\r\n\x1a\nimage'
        group = (struct.pack('<HHH', 0, 1, 2) +
                 struct.pack('<BBBBHHIH', 16, 16, 0, 0, 1, 32, 3, 1) +
                 struct.pack('<BBBBHHIH', 0, 0, 0, 0, 1, 32, len(png), 2))
        for i, blob in enumerate((b'dib', png, group)):
            directory(96 + 32 * i, [(1033, 192 + 16 * i)])
            offset = 256 + 128 * i
            struct.pack_into('<II', data, 512 + 192 + 16 * i, 4096 + offset, len(blob))
            data[512 + offset:512 + offset + len(blob)] = blob
        self.assertEqual(icons._pe_icon(data), png)
        struct.pack_into('<H', data, 512 + 512 + 4, 1)
        self.assertTrue(icons._pe_icon(data).endswith(b'dib'))
