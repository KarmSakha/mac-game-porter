"""Build the per-game Wine prefix template, the .app bundle and (optionally) a DMG."""
import os
import plistlib
import shlex
import shutil
import subprocess
import tempfile
from pathlib import Path

from . import game, icons, paths, runtime
from .runtime import log

REGISTRY = r'''Windows Registry Editor Version 5.00

[HKEY_CURRENT_USER\Software\Wine]
"Version"="win10"

[HKEY_CURRENT_USER\Software\Wine\Mac Driver]
"RetinaMode"="n"
"CaptureDisplaysForFullscreen"="n"

[HKEY_LOCAL_MACHINE\System\CurrentControlSet\Services\winebus]
"Enable SDL"=dword:00000000
'''
# RetinaMode off: Wine reports the screen in points, so fullscreen windows match the display.
# Display capture off: Cmd-Tab keeps working. SDL off: pads come from macOS IOHID; whether they reach
# the game raw (DualSense triggers/haptics) or XInput-converted is chosen per game by the launcher.


def clone(src, dst):
    """APFS clone when possible (instant, no extra space), plain copy otherwise."""
    r = subprocess.run(['cp', '-Rc', str(src), str(dst)], stderr=subprocess.DEVNULL)
    if r.returncode != 0:
        shutil.copytree(src, dst, symlinks=True, dirs_exist_ok=True)


def prefix_template(staging=False):
    tpl = paths.RUNTIME / ('prefix-template-staging' if staging else 'prefix-template')
    if (tpl / 'system.reg').exists():
        return tpl
    log('creating game Wine prefix template')
    wine = (runtime.staging_wine() if staging else paths.GAME_WINE) / 'bin'
    binary = wine / ('wine' if staging else 'wine64')
    env = dict(os.environ, WINEPREFIX=str(tpl), WINEDEBUG='-all',
               WINEDLLOVERRIDES='winemenubuilder.exe=d;mscoree,mshtml=')
    subprocess.run([str(binary), 'wineboot', '-i'], env=env,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    with tempfile.NamedTemporaryFile('w', suffix='.reg', delete=False) as f:
        f.write(REGISTRY)
    subprocess.run([str(binary), 'regedit', '/S', 'Z:' + f.name.replace('/', '\\')], env=env,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    subprocess.run([str(wine / 'wineserver'), '-w'], env=env, check=False)
    os.unlink(f.name)
    if not (tpl / 'system.reg').exists():
        raise SystemExit('Wine could not create a game prefix. Check that Rosetta is installed.')
    return tpl


def launcher():
    """GUI releases contain a compiled launcher. Source installs build it on demand."""
    binary = paths.TOOLS / 'GameLauncher'
    source = paths.REPO / 'templates/GameLauncher.swift'
    if not binary.exists() or (source.exists() and source.stat().st_mtime > binary.stat().st_mtime):
        paths.TOOLS.mkdir(parents=True, exist_ok=True)
        subprocess.run(['xcrun', '--sdk', 'macosx', 'swiftc', '-O', '-target', 'arm64-apple-macos14',
                        source, '-o', binary], check=True)
    return binary


def build_app(name, game_dir, info, out_dir, embed=False):
    """Assemble beside the destination so a failed build leaves an existing port intact."""
    app = Path(out_dir) / f'{name}.app'
    if app.exists() and not (app / 'Contents/Resources/porter.conf').is_file():
        raise SystemExit(f'{app} already exists and is not a Mac Game Porter app')
    with tempfile.TemporaryDirectory(dir=out_dir) as stage:
        new = Path(stage) / app.name
        assemble(new, name, game_dir, info, embed)
        if app.exists():
            app.rename(Path(stage) / 'previous')
        try:
            new.rename(app)
        except OSError:
            if (Path(stage) / 'previous').exists():
                (Path(stage) / 'previous').rename(app)
            raise
    log(f'app ready: {app}')
    return app


def assemble(app, name, game_dir, info, embed):
    slug = paths.slug(name)
    res = app / 'Contents/Resources'
    (app / 'Contents/MacOS').mkdir(parents=True)
    res.mkdir()
    shutil.copy2(launcher(), app / 'Contents/MacOS' / name)
    for filename in ('launcher.sh', 'winexinput.inf'):
        shutil.copy2(paths.REPO / 'templates' / filename, res / filename)
    icons.make_icon(game_dir, info['exe'], res / 'AppIcon.icns', info.get('icon'))
    staging = info.get('runtime') == 'staging'
    log('assembling app bundle (APFS clones where available)')
    clone(runtime.staging_wine() if staging else paths.GAME_WINE, res / 'wine')
    clone(prefix_template(staging), res / 'prefix-template')
    config = dict(GAME_NAME=name, GAME_SLUG=slug, GAME_EXE=info['exe'], ENGINE=info['engine'],
                  CONTROLLER=info.get('controller', 'xinput'), WINE_BIN='wine' if staging else 'wine64',
                  PREFIX_NAME='prefix-staging' if staging else 'prefix')
    if embed:
        clone(game_dir, res / 'game')
    else:
        config['GAME_DIR'] = str(Path(game_dir).resolve())
    (res / 'porter.conf').write_text(''.join(f'{key}={shlex.quote(value)}\n' for key, value in config.items()))
    plist = dict(CFBundleName=name, CFBundleDisplayName=name, CFBundleIdentifier=f'local.macgameporter.{slug}',
                 CFBundleExecutable=name, CFBundleIconFile='AppIcon.icns', CFBundlePackageType='APPL',
                 CFBundleShortVersionString='1.0', LSMinimumSystemVersion='14.0',
                 LSApplicationCategoryType='public.app-category.games', NSHighResolutionCapable=True,
                 PorterGame=info['exe'], PorterTools=game.utilities(game_dir, info['exe']))
    (app / 'Contents/Info.plist').write_bytes(plistlib.dumps(plist))


def build_dmg(name, game_dir, info, out_dir):
    """Self-contained app (game embedded) wrapped in a DMG for another Mac."""
    dmg = Path(out_dir) / f'{name}.dmg'
    dmg.unlink(missing_ok=True)
    with tempfile.TemporaryDirectory(dir=out_dir) as stage:
        app = build_app(name, game_dir, info, stage, embed=True)
        os.symlink('/Applications', Path(stage) / 'Applications')
        log('creating DMG (compressing; large games take a while)')
        subprocess.run(['hdiutil', 'create', '-volname', name, '-srcfolder', stage, '-fs', 'APFS',
                        '-format', 'ULFO', str(dmg)], check=True)
    log(f'dmg ready: {dmg}')
    return dmg
