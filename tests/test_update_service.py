"""Pure unit tests for GitHub Releases update discovery."""
import json
from pathlib import Path
import sys
import unittest
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from update_service import RELEASE_ASSET, UpdateCheckError, is_newer, latest_release, version_tuple


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return json.dumps(self.payload).encode('utf-8')


def response_for(version='v1.2.3'):
    return {
        'tag_name': version,
        'html_url': 'https://example.invalid/release',
        'assets': [{
            'name': RELEASE_ASSET,
            'browser_download_url': 'https://example.invalid/yin-reader.zip',
            'digest': 'sha256:abc123',
        }],
    }


class UpdateServiceTests(unittest.TestCase):
    def test_strict_three_part_versions_and_comparison(self):
        self.assertEqual(version_tuple('v1.2.3'), (1, 2, 3))
        self.assertTrue(is_newer('1.2.4', '1.2.3'))
        self.assertFalse(is_newer('1.2.3', '1.2.3'))
        with self.assertRaises(ValueError):
            version_tuple('version-one')

    def test_finds_newer_named_windows_package_and_digest(self):
        result = latest_release('1.0.0', opener=lambda *_args, **_kwargs: FakeResponse(response_for()))
        self.assertTrue(result.update_available)
        self.assertEqual(result.release.version, '1.2.3')
        self.assertEqual(result.release.sha256, 'abc123')

    def test_current_version_is_reported_as_latest(self):
        result = latest_release('1.2.3', opener=lambda *_args, **_kwargs: FakeResponse(response_for()))
        self.assertEqual(result.status, 'latest')

    def test_missing_release_is_not_an_error(self):
        missing = HTTPError('https://example.invalid', 404, 'missing', None, None)
        result = latest_release('1.0.0', opener=lambda *_args, **_kwargs: (_ for _ in ()).throw(missing))
        self.assertEqual(result.status, 'no_release')

    def test_missing_package_is_rejected(self):
        payload = response_for()
        payload['assets'] = []
        with self.assertRaises(UpdateCheckError):
            latest_release('1.0.0', opener=lambda *_args, **_kwargs: FakeResponse(payload))


if __name__ == '__main__':
    unittest.main()
