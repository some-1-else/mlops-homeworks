"""Protect the file layout required by the official HW2 checker."""
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


class HW2LayoutTests(unittest.TestCase):
    def test_checker_inputs_outside_manifests(self):
        self.assertTrue((ROOT / 'check.yaml').is_file())
        request = json.loads((ROOT / 'inference-request.json').read_text())
        self.assertEqual(len(request['inputs'][0]['data']), 784)
        files = list((ROOT / 'k8s').iterdir())
        self.assertTrue(files)
        for path in files:
            self.assertEqual(path.suffix, '.yaml', str(path))
            self.assertIn('apiVersion:', path.read_text(), str(path))
            self.assertIn('kind:', path.read_text(), str(path))
