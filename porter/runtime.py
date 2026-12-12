"""Download and verify the Wine runtimes (cached once per machine) and build native tools."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import tarfile
import urllib.error
import urllib.request
from pathlib import Path

from . import paths

RUNTIMES = {
    # The decoder Wine. Pinned (known-good with the repack decoders) unless PORTER_WINE_VERSION asks otherwise.
    'wine-staging': {
        'url': 'https://github.com/Gcenx/macOS_Wine_builds/releases/download/11.18/wine-staging-11.18-macos-x64.tar.xz',
        'sha256': 'b63704b91af269bc026a87f12bd297c4a50caaf570c322e600b6621ef918f127',
    },
    'gptk': {
        'url': 'https://github.com/Gcenx/game-porting-toolkit/releases/download/Game-Porting-Toolkit-3.0-3/'
               'game-porting-toolkit-3.0-3.tar.xz',
        'sha256': 'd377683937340f914823dbb2e1252b329cbf834ff58907d0293db8cebf0e392e',
        'check': paths.GAME_WINE / 'bin/wine64',
    },
}
NATIVE_TOOLS = ['fa-filter', 'srep', 'clshost.exe', 'fg-arc-map']

WINE_RELEASES_API = 'https://api.github.com/repos/Gcenx/macOS_Wine_builds/releases/'
# Gcenx has named the file both ways over time.
STAGING_ASSET = re.compile(r'^wine-staging-.+-(osx64|macos-x64)\.tar\.xz$')


def log(msg):
    print(f'[porter] {msg}', flush=True)


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def fetch_json(url):
    req = urllib.request.Request(url, headers={'Accept': 'application/vnd.github+json',
                                               'User-Agent': 'mac-game-porter'})
    with urllib.request.urlopen(req, timeout=30) as response:
        return json.load(response)


def usable_wine(root):
    return all(p.is_file() and os.access(p, os.X_OK)
               for p in (root / 'bin/wine', root / 'bin/wineserver'))


def installed_wine():
    """Only use an installation with a matching wineserver alongside wine."""
    binary = shutil.which('wine')
    if binary:
        root = Path(binary).resolve().parent.parent
        if usable_wine(root):
            return root
    for folder in (Path('/Applications'), Path.home() / 'Applications'):
        for app in ('Wine Staging.app', 'Wine Stable.app', 'Wine Devel.app'):
            root = folder / app / 'Contents/Resources/wine'
            if usable_wine(root):
                return root
    return None


def find_wine(dest):
    """The Wine inside an unpacked Gcenx build, whatever its app bundle is called (Wine Staging.app, Wine Devel.app)."""
    for app in sorted(Path(dest).glob('*.app')):
        wine = app / 'Contents/Resources/wine'
        if usable_wine(wine):
            return wine
    return None


def pick_staging_asset(release):
    """url, sha256 and version of the Wine Staging build in a GitHub release; refuses one it cannot verify."""
    for asset in release.get('assets', []):
        if STAGING_ASSET.match(asset['name']):
            digest = asset.get('digest') or ''
            if not re.fullmatch(r'sha256:[a-f0-9]{64}', digest):
                raise SystemExit(f'{asset["name"]}: GitHub gives no SHA-256 for it, refusing to use it')
            return {'url': asset['browser_download_url'], 'sha256': digest[len('sha256:'):],
                    'version': release['tag_name']}
    raise SystemExit(f'release {release.get("tag_name")}: no Wine Staging build for macOS in it')


def validate_version(version):
    if version != 'latest' and not re.fullmatch(r'[0-9]+(?:\.[0-9]+){1,2}(?:-rc[0-9]+)?', version):
        raise SystemExit(f'Invalid Wine version: {version!r}. Choose a release, latest or system.')


def resolve_wine(version, fetch=fetch_json):
    """None -> the pinned build; 'latest' or a version such as '11.21' -> that Gcenx release."""
    if not version:
        spec = RUNTIMES['wine-staging']
        return {'url': spec['url'], 'sha256': spec['sha256'], 'version': None}
    validate_version(version)
    ref = 'latest' if version == 'latest' else 'tags/' + version
    return pick_staging_asset(fetch(WINE_RELEASES_API + ref))


def _install(dest, spec):
    dest.mkdir(parents=True, exist_ok=True)
    archive = paths.RUNTIME / Path(spec['url']).name
    if not archive.exists() or sha256(archive) != spec['sha256']:
        log(f'downloading {dest.name} ({spec["url"]})')
        with urllib.request.urlopen(spec['url'], timeout=60) as response, archive.open('wb') as out:
            shutil.copyfileobj(response, out)
    if sha256(archive) != spec['sha256']:
        raise SystemExit(f'{archive.name}: checksum mismatch, refusing to use it')
    log(f'unpacking {dest.name}')
    with tarfile.open(archive) as t:
        try:
            t.extractall(dest, filter='tar')
        except TypeError:           # Python < 3.12 (macOS system python is 3.9)
            t.extractall(dest)
    # Downloaded runtimes carry quarantine; strip it so Gatekeeper doesn't stall first launch.
    subprocess.run(['xattr', '-dr', 'com.apple.quarantine', str(dest)], check=False)


def staging_wine(version=None, fetch=fetch_json):
    """Return a managed, portable Wine build. Exact versions can be reused offline."""
    spec = None
    if version:
        validate_version(version)
    if version == 'latest':
        spec = resolve_wine(version, fetch)
        version = spec['version']
        if version == 'latest':
            raise SystemExit('Wine release has no version number')
        validate_version(version)
    dest = paths.RUNTIME / (f'wine-staging-{version}' if version else 'wine-staging')
    root = find_wine(dest)
    if not root:
        _install(dest, spec or resolve_wine(version, fetch))
        root = find_wine(dest)
        if not root:
            raise SystemExit(f'wine-staging: missing wine or wineserver in {dest}')
    return root


def _ensure_decoder_wine(fetch):
    version = os.environ.get('PORTER_WINE_VERSION') or None
    if version == 'system':
        root = installed_wine()
        if not root:
            raise SystemExit('No installed Wine with wine and wineserver in the same bin directory')
    else:
        # Only network failures permit a fallback. Digest and layout failures are fatal.
        while True:
            try:
                root = staging_wine(version, fetch)
                break
            except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
                if version == 'latest':
                    log(f'Latest Wine unavailable ({error}), using the pinned build')
                    version = None
                    continue
                if version is None and (local := installed_wine()):
                    log(f'Pinned Wine unavailable ({error}), using installed Wine')
                    root = local
                    break
                raise SystemExit(f'Cannot download Wine ({error}). Try --wine-version system.') from error
    paths.DECODER_WINE = root
    log(f'decoder Wine: {root}')
    return root


def ensure_runtime(name, fetch=fetch_json):
    if name == 'wine-staging':
        return _ensure_decoder_wine(fetch)
    spec = RUNTIMES[name]
    if spec['check'].exists():
        return
    dest = paths.RUNTIME / name
    _install(dest, spec)
    if not spec['check'].exists():
        raise SystemExit(f'{name}: unexpected archive layout ({spec["check"]} missing)')


def ensure_tools():
    if all((paths.TOOLS / t).exists() for t in NATIVE_TOOLS):
        return
    log('building native helpers (one-time)')
    subprocess.run([str(paths.REPO / 'native/build.sh'), str(paths.TOOLS)], check=True)
