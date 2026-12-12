"""Read the first application icon group from a Windows PE without running it."""
import mmap
import struct
import subprocess
import tempfile
from pathlib import Path

from . import game, paths
from .runtime import log


def _pe_icon(data):
    def read(fmt, offset):
        return struct.unpack_from('<' + fmt, data, offset)

    pe, = read('I', 0x3c)
    if data[:2] != b'MZ' or data[pe:pe + 4] != b'PE\0\0':
        return None
    count, = read('H', pe + 6)
    size, = read('H', pe + 20)
    optional = pe + 24
    magic, = read('H', optional)
    directories = optional + {0x10b: 96, 0x20b: 112}[magic]
    rva, length = read('II', directories + 16)  # IMAGE_DIRECTORY_ENTRY_RESOURCE
    if not rva or not length or count > 96:
        return None
    sections = [read('III', optional + size + 40 * i + 12) for i in range(count)]

    def file_offset(address, n):
        for start, raw_size, raw in sections:
            if start <= address and address + n <= start + raw_size:
                pos = raw + address - start
                if pos + n <= len(data):
                    return pos
        raise ValueError('invalid resource address')

    base = file_offset(rva, length)

    def entries(offset):
        named, ids = read('HH', base + offset + 12)
        if named + ids > 4096 or offset + 16 + 8 * (named + ids) > length:
            raise ValueError('invalid resource directory')
        for i in range(named + ids):
            key, child = read('II', base + offset + 16 + i * 8)
            yield key, child & 0x7fffffff

    def resource(offset):
        # Resource names have a subdirectory per language. Use the first.
        _, leaf = next(entries(offset))
        address, n = read('II', base + leaf)
        if n > 4 * 1024 * 1024:
            raise ValueError('oversized icon')
        pos = file_offset(address, n)
        return data[pos:pos+n]

    types = dict(entries(0))
    icons = dict(entries(types[3]))  # RT_ICON
    _, first = next(entries(types[14]))  # RT_GROUP_ICON
    group = resource(first)
    reserved, kind, count = struct.unpack_from('<HHH', group)
    if reserved or kind != 1 or not 1 <= count <= 256:
        return None
    # Prefer the largest, highest-colour rendition. A zero width denotes 256px.
    frames = struct.iter_unpack('<BBBBHHIH', group[6:6 + 14 * count])
    width, height, colors, _, planes, bits, _, ident = max(
        frames, key=lambda frame: ((frame[0] or 256) * (frame[1] or 256), frame[5]))
    blob = resource(icons[ident])
    if blob.startswith(b'\x89PNG\r\n\x1a\n'):
        return blob
    # Legacy bitmap resources need the ICO directory in front of their DIB.
    return struct.pack('<HHHBBBBHHII', 0, 1, 1, width, height, colors, 0, planes, bits, len(blob), 22) + blob


def exe_icon(exe):
    try:
        with open(exe, 'rb') as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as data:
            return _pe_icon(data)
    except (OSError, ValueError, KeyError, struct.error, StopIteration):
        return None


def convert(src, dest, work):
    def sips(*args):
        return subprocess.run(['sips', *args], capture_output=True, text=True, check=True).stdout

    png, square, iconset = work / 'src.png', work / 'square.png', work / 'icon.iconset'
    iconset.mkdir(exist_ok=True)
    sips('-s', 'format', 'png', src, '--out', png)
    dims = sips('-g', 'pixelWidth', '-g', 'pixelHeight', png).split()
    side = str(min(int(dims[dims.index(k) + 1]) for k in ('pixelWidth:', 'pixelHeight:')))
    sips('-c', side, side, png, '--out', square)
    for size in (16, 32, 128, 256, 512):
        for scale, suffix in ((1, ''), (2, '@2x')):
            pixels = str(size * scale)
            sips('-z', pixels, pixels, square, '--out', iconset / f'icon_{size}x{size}{suffix}.png')
    subprocess.run(['iconutil', '-c', 'icns', iconset, '-o', dest], capture_output=True, check=True)


def make_icon(game_dir, exe, dest, custom=None):
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        if custom:
            sources = [Path(custom).expanduser().resolve()]
        else:
            sources = []
            image = exe_icon(Path(game_dir) / exe)
            if image:
                embedded = work / ('game.png' if image.startswith(b'\x89PNG') else 'game.ico')
                embedded.write_bytes(image)
                sources.append(embedded)
            sources.extend([game.find_icon_source(game_dir), paths.REPO / 'docs/icon.png'])
        for src in sources:
            if not src:
                continue
            try:
                convert(src, dest, work)
                log(f'icon: {exe if src.parent == work else src.name}')
                return
            except (OSError, subprocess.CalledProcessError, ValueError, IndexError):
                if custom:
                    raise SystemExit(f'Cannot use icon {src}. Choose a PNG, JPEG, ICO or ICNS image.')
                log(f'could not convert icon {src.name}')
        raise SystemExit('Could not create an app icon. Check that sips and iconutil are available.')
