"""The release guard must reject missing, unknown-visibility or already tagged packages."""
import io
import json
import os
import runpy
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts/check_ghcr_tags.py'
ENV = {'GITHUB_REPOSITORY_OWNER': 'example', 'GH_TOKEN': 'test-only', 'TARGET_TAGS': '1.0.0,sha-abc-1.0.0'}


def response(obj):
    return io.BytesIO(json.dumps(obj).encode())


class ReleaseGuardTests(unittest.TestCase):
    def run_guard(self, responses):
        with patch.dict(os.environ, ENV), patch('urllib.request.urlopen', side_effect=responses):
            runpy.run_path(str(SCRIPT), run_name='__main__')

    def test_missing_package_fails_closed(self):
        error = urllib.error.HTTPError('https://api.github.com', 404, 'missing', {}, io.BytesIO())
        try:
            with self.assertRaisesRegex(SystemExit, 'Cannot verify'):
                self.run_guard([error])
        finally:
            error.close()

    def test_unknown_visibility_rejected(self):
        with self.assertRaisesRegex(SystemExit, 'unknown package visibility'):
            self.run_guard([response({'visibility': 'internal'})])

    def test_existing_tag_rejected(self):
        versions = [{'metadata': {'container': {'tags': ['1.0.0']}}}]
        with self.assertRaisesRegex(SystemExit, 'Refusing to overwrite'):
            self.run_guard([response({'visibility': 'private'}), response(versions)])

    def test_private_package_with_new_tags_passes(self):
        self.run_guard([response({'visibility': 'private'}), response([])])

    def test_public_package_with_new_tags_passes(self):
        self.run_guard([response({'visibility': 'public'}), response([])])
