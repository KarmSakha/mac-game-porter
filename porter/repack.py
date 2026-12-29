"""Understand a FreeArc-based repack (FitGirl and similar): its archives, its bundled
decoders, and how to run each method of a compression chain on macOS.

Every method in a chain becomes a Stage:
  native  - an arm64 tool we build (srep, FreeArc built-ins via fa-filter)
  pipe    - a Windows decoder reading stdin / writing stdout, run under Wine
  seek    - a Windows decoder that must read a real file (xtool/rtool); writes to a FIFO
  files   - a Windows decoder that works on temp files named in arc.ini ($$arcpackedfile$$ ...)
  4x4     - FreeArc's block-parallel container around another Stage
The repack's own arc.ini and cls-*.dll plugins decide which applies, so new repacks
need no code changes as long as they use the same mechanisms.
"""
import functools
import json
import os
import posixpath
import re
import shlex
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from . import paths

ARC_FOOTER = b'ArC\x01'
# FreeArc built-ins compiled into fa-filter.
FA_BUILTINS = {'delta', 'dispack', 'dispack070', 'lzma', 'lzma2', 'exe', 'bcj', 'dict', 'rep', 'lzp',
               'tor', 'tornado', 'grzip', 'mm', 'tta', 'ppmd', 'lz4', 'storing'}
SEEKABLE_TOOLS = re.compile(r'^(xtool|rtool)', re.I)   # read input with seeks; pipes stall them


@dataclass
class Stage:
    method: str
    kind: str
    cmd: list = field(default_factory=list)       # argv; '{in}'/'{out}' placeholders for seek
    packed: str = ''                               # files: name of the input file the tool reads
    unpacked: str = ''                             # files: name of the output file it writes
    header: bool = False                           # files/pipe: FreeArc 1-byte header present
    inner: 'Stage' = None                          # 4x4: per-block stage

    def to_json(self):
        d = dict(self.__dict__)
        d['inner'] = self.inner.to_json() if self.inner else None
        return d

    @staticmethod
    def from_json(d):
        d = dict(d)
        if d.get('inner'):
            d['inner'] = Stage.from_json(d['inner'])
        return Stage(**d)


def is_freearc(path):
    try:
        with open(path, 'rb') as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - 4096))
            return ARC_FOOTER in f.read()
    except OSError:
        return False


def find_archives(source):
    source = Path(source)
    archives = sorted(p for p in source.iterdir()
                      if p.is_file() and p.suffix.lower() in ('.bin', '.arc', '.0') and is_freearc(p))
    return archives


def is_repack(source):
    source = Path(source)
    return source.is_dir() and (source / 'setup.exe').exists() and bool(find_archives(source))


def extract_payload(source, dest):
    """Pull the installer's embedded helpers (arc.ini, decoders, cls-*.dll) without running it."""
    dest = Path(dest)
    unpack = dest / 'tmp'
    if (unpack / 'arc.ini').exists() or (unpack / 'unarc.dll').exists():
        return unpack
    bundled = paths.TOOLS / 'innoextract'
    innoextract = str(bundled) if bundled.is_file() else shutil.which('innoextract')
    if not innoextract:
        raise SystemExit('innoextract is required: brew install innoextract')
    dest.mkdir(parents=True, exist_ok=True)
    subprocess.run([innoextract, '-s', '-d', str(dest), '--include', 'tmp', str(Path(source) / 'setup.exe')],
                   check=True)
    if not unpack.exists():
        raise SystemExit('setup.exe payload has no {tmp} files; not a FreeArc repack installer')
    return unpack


def installer_file_list(source, dest):
    """Files a finished install should contain, from the checksum list (*.md5) the installer ships.

    Returns paths relative to the game folder, or an empty list when there is no usable list.
    """
    bundled = paths.TOOLS / 'innoextract'
    innoextract = str(bundled) if bundled.is_file() else shutil.which('innoextract')
    if not innoextract:
        return []
    setup, dest = str(Path(source) / 'setup.exe'), Path(dest)
    listing = subprocess.run([innoextract, '--list', '--color=0', '--progress=0', setup],
                             capture_output=True, text=True, errors='replace').stdout
    names = [n for n in re.findall(r'^ - "(.+?)"', listing, re.M)
             if n.lower().startswith('app/') and n.lower().endswith('.md5')]
    expected = []
    for name in names:
        dest.mkdir(parents=True, exist_ok=True)
        subprocess.run([innoextract, '-s', '-d', str(dest), '--include', name, setup], check=False)
        if (dest / name).is_file():
            expected += parse_file_list((dest / name).read_text(errors='replace'), name[len('app/'):])
    return sorted(set(expected))


def parse_file_list(text, name):
    """Paths in an md5 list, resolved from the list's own folder. Entries outside the game are dropped."""
    files = []
    for line in text.splitlines():
        m = re.match(r'[0-9a-f]{32} [ *](.+)$', line.strip(), re.I)
        if m:
            path = posixpath.normpath(posixpath.join(posixpath.dirname(name), m.group(1).replace('\\', '/')))
            if not path.startswith(('../', '/')) and ':' not in path:
                files.append(path)
    return files


def unfinished_files(expected, extracted, game):
    """Compare a finished install with what the archives held.

    Returns (missing files, unlisted batch scripts). Missing files alone can be optional downloads
    the player skipped. Together with scripts that the finished game does not contain, they mean the
    installer still had to build those files after unpacking.
    """
    have = {p.relative_to(game).as_posix().casefold() for p in Path(game).rglob('*') if p.is_file()}
    listed = {f.casefold() for f in expected}
    missing = [f for f in expected if f.casefold() not in have]
    scripts = [f for f in extracted if f.lower().endswith(('.bat', '.cmd')) and f.casefold() not in listed]
    return missing, scripts


def parse_arc_ini(unpack):
    """Return {method_name: section_dict} from the repack's arc.ini (External compressor sections)."""
    ini = Path(unpack) / 'arc.ini'
    sections = {}
    if not ini.exists():
        return sections
    current = None
    for raw in ini.read_text(errors='replace').splitlines():
        line = raw.strip()
        m = re.match(r'\[External compressor:(.+)\]', line, re.I)
        if m:
            current = {'header': '1'}
            for name in m.group(1).split(','):
                sections[name.strip().lower()] = current
            continue
        if line.startswith('['):
            current = None
            continue
        if current is not None and '=' in line and not line.startswith(';'):
            k, v = line.split('=', 1)
            current[k.strip().lower()] = v.strip()
    return sections


def relative_name(name):
    """Use only relative, drive-free Windows names in the unpack and output folders."""
    name = name.replace('\\', '/').rstrip('/')
    while name.startswith('./'):
        name = name[2:]
    if any(part in ('', '.', '..') or ':' in part or part.endswith((' ', '.'))
           for part in name.split('/')):
        raise SystemExit(f'Invalid relative path in installer: {name!r}')
    return name


def payload_file(unpack, *names):
    """Resolve each path component as Wine would, even on a case-sensitive disk."""
    root = Path(unpack)
    for name in names:
        current = root
        for part in relative_name(name).split('/'):
            if not current.is_dir():
                break
            child = next((p for p in current.iterdir() if p.name.casefold() == part.casefold()), None)
            if child is None or child.is_symlink():
                break
            current = child
        else:
            if current.is_file():
                return str(current.relative_to(root)).replace('/', '\\')
    return None


def decoder_file(unpack, token):
    name = token.strip('"')
    return payload_file(unpack, name, name + '.exe')


def split_4x4(method):
    """'4x4:b128mb:rzw' -> ('4x4:b128mb', 'rzw'); mirrors parse_4x4 in FreeArc."""
    parts = method.split(':')
    for i, p in enumerate(parts[1:], 1):
        if not (p[:1].isdigit() or p[1:2].isdigit()):
            return ':'.join(parts[:i]), ':'.join(parts[i:])
    raise SystemExit(f'cannot find inner method in {method}')


def worker_limit(cores, memory_gib, conserve=False):
    """Leave capacity for the game stream, macOS and other applications."""
    cpu = max(1, cores - (2 if cores >= 6 else 1))
    # Wine codecs can each spawn a process and hold large compression buffers.
    memory = max(1, memory_gib // 4 if memory_gib <= 16 else (memory_gib - 8) // 2)
    return min(cpu, memory, 4 if conserve else 8)


def automatic_workers():
    try:
        memory = os.sysconf('SC_PHYS_PAGES') * os.sysconf('SC_PAGE_SIZE') // (1 << 30)
    except (AttributeError, ValueError, OSError):
        memory = 16
    return worker_limit(os.cpu_count() or 4, memory, os.getenv('PORTER_CONSERVE') == '1')


def block_workers():
    value = os.getenv('PORTER_JOBS', '')
    return max(1, min(8, int(value))) if value.isdecimal() else min(4, automatic_workers())


@functools.lru_cache(maxsize=4)
def native_blocks_available(tool):
    # Older helper builds could omit an optional FreeArc codec. Probe with a
    # tiny stored block before committing the archive's input to the pipe.
    import struct
    try:
        test = subprocess.run([str(tool), '4x4:t1:storing'],
                              input=struct.pack('<iii', 0, -1, 4) + b'test',
                              capture_output=True, timeout=3)
        return test.returncode == 0 and test.stdout == b'test'
    except (OSError, subprocess.TimeoutExpired):
        return False


def plan_stage(method, unpack, ini, *, nested=False):
    name, _, params = method.partition(':')
    lname = name.lower()
    if lname == 'srep':
        return Stage(method, 'native', [str(paths.TOOLS / 'srep'), '-d', '-', '-'])
    if lname == '4x4':
        outer, inner = split_4x4(method)
        child = plan_stage(inner, unpack, ini, nested=True)
        tool = paths.TOOLS / 'fa-filter'
        if (child.kind == 'native' and child.cmd[0] == str(tool)
                and inner.partition(':')[0] in FA_BUILTINS and native_blocks_available(tool)):
            # One native process handles ordered parallel decoding and I/O.
            # Override encoder concurrency, leaving the inner codec intact.
            cmd = f'{outer}:t{block_workers()}:i0:{inner}'
            return Stage(method, 'native', [str(tool), cmd])
        return Stage(method, '4x4', inner=child)
    cls = payload_file(unpack, f'cls-{lname}.dll')
    if lname in ini:
        sec = ini[lname]
        cmd = sec.get('unpackcmd', '').replace('{options}', '').replace('{compressor}', name)
        argv = shlex.split(cmd.replace('<stdin>', '').replace('<stdout>', ''), posix=False)
        # Some installers fill the job count in their setup script. We don't
        # run setup.exe. Keep memory use bounded for large bzip3 blocks.
        for i, arg in enumerate(argv):
            if i and argv[i-1] == '-j' and arg.casefold() == 'fgrplc':
                argv[i] = '2'
        # arc.ini can list a whole catalogue of tools absent from this installer.
        # Keep a shipped external tool's original header and I/O conventions.
        if cls and (not argv or not decoder_file(unpack, argv[0])):
            return Stage(method, 'pipe', ['clshost.exe', cls, params])
        if not argv:
            raise SystemExit(f'{method}: arc.ini has no unpackcmd')
        header = sec.get('header', '1') != '0'
        # A 100% CPU request can spawn a separate Wine decoder per thread.
        # Limit automatic requests while preserving explicit worker counts.
        relative = relative_name(argv[0].strip('"'))
        executable = relative.split('/')[-1].casefold()
        if executable in ('xtool', 'xtool.exe'):
            # For a 4x4 container the outer pool already supplies concurrency.
            workers = 1 if nested else automatic_workers()
            argv = [f'-t{workers}' if a.casefold() == '-t100p' else a for a in argv]
        if '<stdin>' in cmd or '<stdout>' in cmd:
            # Some installers supply separate streaming builds in versioned
            # subfolders. Honour their stdin/stdout commands without spooling
            # the entire game. Keep the legacy root-level seekable tools.
            if '/' not in relative and SEEKABLE_TOOLS.match(relative):
                dashes = [i for i, a in enumerate(argv) if a == '-']
                if len(dashes) >= 2:
                    argv[dashes[-2]], argv[dashes[-1]] = '{in}', '{out}'
                    return Stage(method, 'seek', argv, header=header)
            return Stage(method, 'pipe', argv, header=header)
        packed = sec.get('packedfile', '$$arcpackedfile$$.tmp')
        unpacked = sec.get('datafile', '$$arcdatafile$$.tmp')
        return Stage(method, 'files', argv, packed=packed, unpacked=unpacked, header=header)
    if cls:
        return Stage(method, 'pipe', ['clshost.exe', cls, params])
    if lname in FA_BUILTINS:
        return Stage(method, 'native', [str(paths.TOOLS / 'fa-filter'), method])
    raise SystemExit(f'no decoder for method {method!r} (not in arc.ini, no cls-{lname}.dll, not a FreeArc built-in)')


def plan_chain(chain, unpack, ini):
    """FreeArc chains list encode order ('a+b+c'); decoding runs right to left."""
    return [plan_stage(m.strip(), unpack, ini) for m in chain.split('+')][::-1]


def map_archive(archive):
    out = subprocess.run([str(paths.TOOLS / 'fg-arc-map'), str(archive)], check=True, capture_output=True)
    return json.loads(out.stdout)['blocks']


def decoder_plan(archives, unpack, ini):
    """Return prerequisite blocks in dependency order and their private tool files.

    The installer can put a command and support libraries in a later volume.
    Only follow commands actually used by data blocks, never the full catalogue.
    """
    files = {}
    dependencies = {}
    needed = {}
    for archive, blocks in archives.items():
        for i, block in enumerate(blocks):
            key = (archive, i)
            for item in block['files']:
                name = relative_name(item['path']).casefold()
                if not item['dir']:
                    files.setdefault(name, []).append(key)
            if not block['compsize']:
                continue
            for stage in plan_chain(block['method'], unpack, ini):
                while stage.inner:
                    stage = stage.inner
                if stage.kind == 'native' or decoder_file(unpack, stage.cmd[0]):
                    continue
                name = relative_name(stage.cmd[0].strip('"'))
                needed.setdefault(name, set()).add(key)

    # Include the companion executables, settings and DLLs in a decoder's
    # directory, even when the archive uses multiple solid blocks.
    helpers = set()
    providers = set()
    for name, consumers in needed.items():
        token = name.casefold()
        if token not in files and not token.endswith('.exe'):
            token += '.exe'
        matches = files.get(token, [])
        if not matches:
            raise SystemExit(f'Missing unpacking tool: {name}. Choose the complete installer folder.')
        if len(matches) != 1:
            raise SystemExit(f'Ambiguous unpacking tool: {name}. Choose a single installer folder.')
        archive, _ = matches[0]
        folder = token.rpartition('/')[0]
        for path, keys in files.items():
            if path != token and not (folder and path.startswith(folder + '/')):
                continue
            for key in keys:
                if key[0] != archive:
                    continue
                providers.add(key)
                helpers.add((archive, path))
                for consumer in consumers:
                    dependencies.setdefault(consumer, set()).add(key)

    order, visiting, complete = [], set(), set()

    def visit(block):
        if block in complete:
            return
        if block in visiting:
            raise SystemExit(f'Circular unpacking dependency in {block[0].name}')
        visiting.add(block)
        for dependency in sorted(dependencies.get(block, ())):
            visit(dependency)
        visiting.remove(block)
        order.append(block)
        complete.add(block)

    for block in sorted(providers):
        visit(block)
    return order, helpers
