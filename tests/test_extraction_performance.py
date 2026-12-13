import json
import os
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from porter import paths, repack
from porter.extract import Extractor


class WorkerTests(unittest.TestCase):
    def test_bounds(self):
        for cores, gib, expected in [(1, 8, 1), (4, 8, 2), (8, 16, 4), (10, 24, 8), (32, 128, 8)]:
            with self.subTest(cores=cores, gib=gib):
                self.assertEqual(repack.worker_limit(cores, gib), expected)
        self.assertEqual(repack.worker_limit(10, 24, True), 4)
        self.assertEqual(repack.worker_limit(10, 8, True), 2)

    def test_auto_threads_and_nested_parallelism(self):
        ini = {'x': {'unpackcmd': 'xt4/xtool.exe decode -t100p -dm50p - - <stdin> <stdout>'}}
        with tempfile.TemporaryDirectory() as folder, patch.object(repack, 'automatic_workers', return_value=7):
            stage = repack.plan_stage('x', folder, ini)
            self.assertEqual(stage.cmd[2:4], ['-t7', '-dm50p'])
            self.assertIn('-t1', repack.plan_stage('4x4:b32mb:x', folder, ini).inner.cmd)
            ini['x']['unpackcmd'] = ini['x']['unpackcmd'].replace('100p', '3')
            self.assertIn('-t3', repack.plan_stage('x', folder, ini).cmd)

    def test_fallback_and_explicit_block_limit(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(repack, 'native_blocks_available', return_value=False):
            self.assertEqual(repack.plan_stage('4x4:b1mb:delta', folder, {}).kind, '4x4')
        with patch.dict(os.environ, PORTER_JOBS='2'):
            self.assertEqual(repack.block_workers(), 2)

    def test_external_block_codecs_stay_external(self):
        with tempfile.TemporaryDirectory() as folder:
            ini = {'delta': {'unpackcmd': 'other.exe <stdin> <stdout>'}}
            stage = repack.plan_stage('4x4:b1mb:delta', folder, ini)
            self.assertEqual(stage.kind, '4x4')
            self.assertEqual(stage.inner.kind, 'pipe')

    def test_native_filter_preserves_mixed_block_order(self):
        if not (paths.TOOLS / 'fa-filter').is_file():
            self.skipTest('Build native helpers to exercise the native filter')
        with tempfile.TemporaryDirectory() as folder:
            stage = repack.plan_stage('4x4:b1mb:storing', folder, {})
            self.assertEqual(stage.kind, 'native')
            chunks = [bytes([i]) * 65536 for i in range(16)]
            stream = struct.pack('<i', 0) + b''.join(
                struct.pack('<ii', len(b) if i % 2 else -1, len(b)) + b for i, b in enumerate(chunks))
            result = subprocess.run(stage.cmd, input=stream, capture_output=True, timeout=10, check=True)
            self.assertEqual(result.stdout, b''.join(chunks))


class ProgressTests(unittest.TestCase):
    def test_order_multi_block_and_resumed_totals(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            a, b = root/'first.bin', root/'second.bin'
            a.write_bytes(b'12345')
            b.write_bytes(b'xt6')
            def block(method, start, *files):
                return dict(compsize=sum(n for _, n in files), offset=start, method=method,
                            files=[{'path': name, 'size': n, 'dir': False} for name, n in files])
            tables = {a: [block('x', 0, ('game.exe', 3)), block('x', 3, ('data', 2))],
                      b: [block('srep', 0, ('tools/x.exe', 2)), block('srep', 2, ('one', 1))]}
            records = []
            class Probe(Extractor):
                def update(self, **kw):
                    super().update(**kw)
                    records.append(json.loads(self.status_path.read_text()))
                def stage_argv(self, stage):
                    return ['/bin/cat']
            e = Probe(root, root/'work', root/'out')
            e.ini = {'x': {'unpackcmd': 'tools/x.exe - - <stdin> <stdout>', 'header': '0'}}
            e.unpack, e.env = root/'tmp', dict(os.environ)
            e.unpack.mkdir()
            with patch.object(repack, 'find_archives', return_value=[a, b]), \
                    patch.object(repack, 'map_archive', side_effect=tables.get), \
                    patch.dict(os.environ, PORTER_RUN_ID='test-run'):
                e.extract_archives()
                self.assertTrue(records[0]['preparing'])
                self.assertTrue(all(s['run_id'] == 'test-run' and s['overall_total'] == 8 for s in records))
                self.assertEqual([s['overall_written'] for s in records if s['phase'].endswith(': complete')],
                                 [2, 5, 7, 8])
                self.assertEqual(records[-1]['phase'], 'verified')
                self.assertEqual(records[-1]['overall_written'], 8)
                e.write_state(e.work/'extracted.json', [a.name])
                records.clear()
                e.extract_archives()
                self.assertTrue(all(s['resume_bytes'] == 5 for s in records))
                self.assertEqual([s['overall_written'] for s in records if s['phase'].endswith(': complete')],
                                 [7, 8])
                self.assertEqual(records[-1]['overall_written'], 8)
