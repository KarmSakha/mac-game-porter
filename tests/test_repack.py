import tempfile
import unittest
from pathlib import Path

from porter import repack


class DecoderSelection(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / 'CLS-mpzz.dll').touch()
        (self.root / 'arc.ini').write_text(
            '[External compressor:mpzz]\nheader = 0\n'
            'unpackcmd = oggre_dec.exe {options} $$arcpackedfile$$.tmp $$arcdatafile$$.tmp\n')
        self.ini = repack.parse_arc_ini(self.root)

    def test_catalogue_entry_with_missing_binary(self):
        stages = repack.plan_chain('mpzz:abc+srep:m3f:mem228mb', self.root, self.ini)
        self.assertEqual(stages[0].kind, 'native')
        self.assertEqual(stages[1], repack.Stage('mpzz:abc', 'pipe', ['clshost.exe', 'CLS-mpzz.dll', 'abc']))

    def test_external_wins_when_shipped(self):
        (self.root / 'OGGRE_DEC.EXE').touch()
        self.assertEqual(repack.plan_stage('mpzz', self.root, self.ini).kind, 'files')
        self.ini['mpzz']['unpackcmd'] = '"oggre_dec" <stdin> <stdout>'
        self.assertEqual(repack.plan_stage('mpzz', self.root, self.ini).cmd, ['"oggre_dec"'])

    def test_missing_command_inside_4x4(self):
        self.ini['mpzz'].clear()
        stage = repack.plan_stage('4x4:b128mb:mpzz', self.root, self.ini)
        self.assertEqual(stage.inner.cmd[0], 'clshost.exe')
