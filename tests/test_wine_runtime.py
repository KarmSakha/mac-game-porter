"""Offline tests for choosing and locating the Wine Staging runtime. Run: python3 -m unittest discover -s tests"""
import os
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from porter import paths, runtime  # noqa: E402


def make_wine(base, app):
    wine = Path(base) / app / 'Contents/Resources/wine'
    (wine / 'bin').mkdir(parents=True)
    for tool in ('wine', 'wineserver'):
        binary = wine / 'bin' / tool
        binary.touch(mode=0o755)
    return wine


def release(tag, names, digest='sha256:' + 'ab' * 32):
    return {'tag_name': tag, 'assets': [
        {'name': n, 'browser_download_url': f'https://example.test/{tag}/{n}', 'digest': digest} for n in names]}


class FindWine(unittest.TestCase):
    def test_finds_staging_and_devel_bundles(self):
        for app in ('Wine Staging.app', 'Wine Devel.app'):
            with tempfile.TemporaryDirectory() as d:
                expected = make_wine(d, app)
                self.assertEqual(runtime.find_wine(d), expected)

    def test_none_when_nothing_unpacked(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(runtime.find_wine(d))
            self.assertIsNone(runtime.find_wine(Path(d) / 'missing'))


class PickAsset(unittest.TestCase):
    def test_accepts_old_and_new_file_names_and_ignores_devel(self):
        for name in ('wine-staging-11.18-osx64.tar.xz', 'wine-staging-11.23-macos-x64.tar.xz'):
            rel = release('11.23', ['wine-devel-11.23-macos-x64.tar.xz', name])
            got = runtime.pick_staging_asset(rel)
            self.assertEqual(got['url'], f'https://example.test/11.23/{name}')
            self.assertEqual(got['sha256'], 'ab' * 32)
            self.assertEqual(got['version'], '11.23')

    def test_refuses_an_asset_without_a_digest(self):
        rel = release('11.23', ['wine-staging-11.23-macos-x64.tar.xz'], digest=None)
        with self.assertRaises(SystemExit):
            runtime.pick_staging_asset(rel)

    def test_refuses_a_release_without_a_staging_build(self):
        with self.assertRaises(SystemExit):
            runtime.pick_staging_asset(release('11.23', ['wine-devel-11.23-macos-x64.tar.xz']))


class ResolveWine(unittest.TestCase):
    def test_default_is_the_pin_and_never_touches_the_network(self):
        def no_network(url):
            raise AssertionError('network used')
        got = runtime.resolve_wine(None, fetch=no_network)
        self.assertEqual(got['url'], runtime.RUNTIMES['wine-staging']['url'])
        self.assertEqual(got['sha256'], runtime.RUNTIMES['wine-staging']['sha256'])

    def test_latest_and_explicit_versions_use_the_releases_api(self):
        seen = []
        rel = release('11.23', ['wine-staging-11.23-macos-x64.tar.xz'])

        def fetch(url):
            seen.append(url)
            return rel
        runtime.resolve_wine('latest', fetch=fetch)
        runtime.resolve_wine('11.23', fetch=fetch)
        self.assertEqual(seen, ['https://api.github.com/repos/Gcenx/macOS_Wine_builds/releases/latest',
                                'https://api.github.com/repos/Gcenx/macOS_Wine_builds/releases/tags/11.23'])


class EnsureRuntime(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patches = [mock.patch.object(paths, 'RUNTIME', Path(self.tmp.name)),
                   mock.patch.object(paths, 'DECODER_WINE', Path('/unset')),
                   mock.patch.dict(os.environ, {}, clear=False)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        os.environ.pop('PORTER_WINE_VERSION', None)

    def test_existing_pinned_install_is_used_as_is(self):
        wine = make_wine(Path(self.tmp.name) / 'wine-staging', 'Wine Staging.app')
        runtime.ensure_runtime('wine-staging')
        self.assertEqual(paths.DECODER_WINE, wine)

    def test_explicit_version_installed_earlier_needs_no_network(self):
        wine = make_wine(Path(self.tmp.name) / 'wine-staging-11.21', 'Wine Devel.app')
        os.environ['PORTER_WINE_VERSION'] = '11.21'

        def no_network(url):
            raise AssertionError('network used')
        runtime.ensure_runtime('wine-staging', fetch=no_network)
        self.assertEqual(paths.DECODER_WINE, wine)

    def test_installed_wine_on_path_and_pinned_download_unavailable(self):
        wine = make_wine(self.tmp.name, 'Wine Stable.app').resolve()
        os.environ['PATH'] = str(wine / 'bin')
        with mock.patch.object(runtime, '_install', side_effect=urllib.error.URLError('404')):
            self.assertEqual(runtime.ensure_runtime('wine-staging'), wine)
        os.environ['PORTER_WINE_VERSION'] = 'system'
        with mock.patch.object(runtime, '_install', side_effect=AssertionError):
            self.assertEqual(runtime.ensure_runtime('wine-staging'), wine)

    def test_offline_latest_can_still_use_an_installed_build(self):
        wine = make_wine(self.tmp.name, 'Wine Stable.app').resolve()
        os.environ['PATH'] = str(wine / 'bin')
        os.environ['PORTER_WINE_VERSION'] = 'latest'
        with mock.patch.object(runtime, '_install', side_effect=TimeoutError):
            self.assertEqual(runtime.ensure_runtime('wine-staging', mock.Mock(side_effect=TimeoutError)), wine)

    def test_no_fallback_on_checksum_failure(self):
        with mock.patch.object(runtime, '_install', side_effect=SystemExit('checksum mismatch')), \
                mock.patch.object(runtime, 'installed_wine', side_effect=AssertionError):
            with self.assertRaisesRegex(SystemExit, 'checksum mismatch'):
                runtime.ensure_runtime('wine-staging')

    def test_latest_api_offline_uses_pinned_cache(self):
        wine = make_wine(Path(self.tmp.name) / 'wine-staging', 'Wine Staging.app')
        os.environ['PORTER_WINE_VERSION'] = 'latest'
        self.assertEqual(runtime.ensure_runtime('wine-staging', mock.Mock(side_effect=TimeoutError)), wine)

    def test_bad_release_or_digest(self):
        with self.assertRaises(SystemExit):
            runtime.staging_wine('../bad')
        with self.assertRaises(SystemExit):
            runtime.pick_staging_asset(release('11.23', ['wine-staging-11.23-macos-x64.tar.xz'], 'sha256:bad'))


if __name__ == '__main__':
    unittest.main()
