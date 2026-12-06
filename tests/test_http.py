"""Integration tests against a separately running Uvicorn HTTP process."""
import concurrent.futures
import copy
import json
import os
import socket
import subprocess
import sys
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np
import onnx
from onnx.reference import ReferenceEvaluator

ROOT = Path(__file__).resolve().parents[1]
MODEL_NAME = os.getenv('TEST_MODEL_NAME', 'mnist')
MODEL_VERSION = os.getenv('TEST_MODEL_VERSION', '1')
MODEL_PREFIX = f'/v2/models/{MODEL_NAME}'


def request(path, data=None, raw=None):
    body = raw if raw is not None else (json.dumps(data, allow_nan=False).encode() if data is not None else None)
    req = urllib.request.Request(BASE + path, data=body, headers={'Content-Type': 'application/json'})
    try:
        response = urllib.request.urlopen(req, timeout=30)
    except urllib.error.HTTPError as exc:
        response = exc
    with response:
        return response.status, json.loads(response.read())


def payload(x):
    return {'id': 'test-7', 'inputs': [{'name': 'images', 'shape': list(x.shape), 'datatype': 'FP32', 'data': x.reshape(-1).tolist()}]}


class HTTPTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        global BASE
        cls.proc = None
        BASE = os.environ.get('TEST_BASE_URL')
        if not BASE:
            with socket.socket() as sock:
                sock.bind(('127.0.0.1', 0))
                port = sock.getsockname()[1]
            BASE = f'http://127.0.0.1:{port}'
            cls.proc = subprocess.Popen([sys.executable, '-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', str(port), '--log-level', 'warning'], cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        for _ in range(150):
            if cls.proc is not None and cls.proc.poll() is not None:
                raise RuntimeError(cls.proc.stderr.read().decode())
            try:
                if request('/v2/health/ready')[0] == 200:
                    break
            except (OSError, urllib.error.URLError):
                pass
            time.sleep(.1)
        else:
            if cls.proc is not None:
                cls.proc.terminate()
                cls.proc.wait(timeout=10)
            raise RuntimeError('Server did not start')
        cls.evaluator = ReferenceEvaluator(onnx.load(ROOT / 'artifacts/model.onnx'))
        pixels = np.frombuffer((ROOT / 'data/mnist-test-00000.raw').read_bytes(), dtype=np.uint8)
        cls.sample = (pixels.reshape(1, 1, 28, 28).astype(np.float32) / np.float32(255) - np.float32(.1307)) / np.float32(.3081)

    @classmethod
    def tearDownClass(cls):
        if cls.proc is not None:
            cls.proc.terminate()
            cls.proc.wait(timeout=10)
            cls.proc.stderr.close()

    def test_health_metadata(self):
        self.assertEqual(request('/v2/health/live'), (200, {'live': True}))
        self.assertEqual(request('/v2/health/ready'), (200, {'live': True}))
        self.assertEqual(request('/v2'), (200, {'name': 'mnist-reference-server', 'version': '1.0', 'extensions': []}))
        for prefix in (MODEL_PREFIX, MODEL_PREFIX + '/versions/' + MODEL_VERSION):
            self.assertEqual(request(prefix + '/ready'), (200, {'name': MODEL_NAME, 'ready': True}))
            status, body = request(prefix)
            self.assertEqual(status, 200)
            self.assertEqual(body, {'name': MODEL_NAME, 'versions': [MODEL_VERSION], 'platform': 'onnx_onnxv1', 'inputs': [{'name': 'images', 'datatype': 'FP32', 'shape': [-1, 1, 28, 28]}], 'outputs': [{'name': 'logits', 'datatype': 'FP32', 'shape': [-1, 10]}]})

    def test_real_and_batches_direct_comparison(self):
        rng = np.random.default_rng(42)
        for batch in (1, 4, 16, 64):
            x = self.sample if batch == 1 else (rng.random((batch, 1, 28, 28), dtype=np.float32) - np.float32(.1307)) / np.float32(.3081)
            p = payload(x)
            p['outputs'] = [{'name': 'logits'}]
            for path in (MODEL_PREFIX + '/infer', MODEL_PREFIX + '/versions/' + MODEL_VERSION + '/infer'):
                status, result = request(path, p)
                self.assertEqual(status, 200, result)
                self.assertEqual(set(result), {'model_name', 'model_version', 'id', 'outputs'})
                self.assertEqual((result['model_name'], result['model_version'], result['id']), (MODEL_NAME, MODEL_VERSION, 'test-7'))
                output = result['outputs'][0]
                self.assertEqual((output['name'], output['datatype'], output['shape']), ('logits', 'FP32', [batch, 10]))
                direct = self.evaluator.run(None, {'images': x})[0]
                np.testing.assert_allclose(np.array(output['data']).reshape(batch, 10), direct, rtol=1e-5, atol=1e-6)
                if batch == 1:
                    self.assertEqual(np.argmax(output['data']), 7)
        p = payload(self.sample)
        p['inputs'][0]['data'] = self.sample.tolist()
        del p['id']
        status, result = request(MODEL_PREFIX + '/infer', p)
        self.assertEqual(status, 200)
        self.assertNotIn('id', result)

    def test_invalid_requests(self):
        p = payload(self.sample)
        bad = []
        for key, value in [('name', 'unknown'), ('datatype', 'INT32'), ('shape', [1, 28, 28]), ('shape', [True, 1, 28, 28]), ('shape', [0, 1, 28, 28]), ('data', [0]), ('data', [False] * 784)]:
            q = copy.deepcopy(p); q['inputs'][0][key] = value; bad.append(q)
        for inputs in ([], [p['inputs'][0], p['inputs'][0]], None, [{}]):
            q = copy.deepcopy(p); q['inputs'] = inputs; bad.append(q)
        for outputs in ([{'name': 'unknown'}], [{'name': 'logits'}, {'name': 'logits'}], None, [{}]):
            q = copy.deepcopy(p); q['outputs'] = outputs; bad.append(q)
        for key in ('name', 'datatype', 'shape', 'data'):
            q = copy.deepcopy(p); del q['inputs'][0][key]; bad.append(q)
        q = copy.deepcopy(p); del q['inputs']; bad.append(q)
        q = copy.deepcopy(p); q['parameters'] = {'unsupported': True}; bad.append(q)
        q = copy.deepcopy(p); q['inputs'][0]['data'] = [[0] * 784]; bad.append(q)
        q = copy.deepcopy(p); q['id'] = 1; bad.append(q)
        for q in bad:
            status, result = request(MODEL_PREFIX + '/infer', q)
            self.assertEqual(status, 400, result)
            self.assertEqual(list(result), ['error'])
            self.assertIsInstance(result['error'], str)
        duplicate = json.dumps(p).encode().replace(b'"name": "images"', b'"name": "wrong", "name": "images"', 1)
        extreme = copy.deepcopy(p); extreme['inputs'][0]['data'] = [3.4028234663852886e38] * 784
        status, result = request(MODEL_PREFIX + '/infer', extreme)
        self.assertEqual(status, 400); self.assertEqual(list(result), ['error'])
        self.assertEqual(request(MODEL_PREFIX + '/infer', p)[0], 200)
        for raw in (b'{broken', b'{"inputs": [NaN]}', duplicate):
            self.assertEqual(request(MODEL_PREFIX + '/infer', raw=raw)[0], 400)
        for prefix in ('/v2/models/missing', MODEL_PREFIX + '/versions/unknown'):
            for suffix in ('', '/ready'):
                status, result = request(prefix + suffix)
                self.assertEqual(status, 404); self.assertEqual(list(result), ['error'])
            status, result = request(prefix + '/infer', p)
            self.assertEqual(status, 404); self.assertEqual(list(result), ['error'])

    def test_concurrent_requests(self):
        rng = np.random.default_rng(4)
        xs = [(rng.random((1, 1, 28, 28), dtype=np.float32) - np.float32(.1307)) / np.float32(.3081) for _ in range(24)]
        expected = [self.evaluator.run(None, {'images': x})[0] for x in xs]
        with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
            results = list(pool.map(lambda x: request(MODEL_PREFIX + '/infer', payload(x)), xs))
        for (status, body), direct in zip(results, expected):
            self.assertEqual(status, 200, body)
            np.testing.assert_allclose(np.array(body['outputs'][0]['data']).reshape(1, 10), direct, rtol=1e-5, atol=1e-6)


if __name__ == '__main__':
    unittest.main(verbosity=2)
