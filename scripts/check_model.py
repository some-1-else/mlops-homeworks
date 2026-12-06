#!/usr/bin/env python3
"""Validate the pinned ONNX model and exercise CPU reference inference."""
import collections
import hashlib
import os
import platform
import resource
import statistics
import sys
import time
from pathlib import Path

# Limit BLAS threads before importing NumPy; users can override explicitly.
for key in ('OPENBLAS_NUM_THREADS', 'OMP_NUM_THREADS', 'MKL_NUM_THREADS', 'VECLIB_MAXIMUM_THREADS'):
    os.environ.setdefault(key, '4')
import numpy as np
import onnx
from onnx.reference import ReferenceEvaluator

ROOT = Path(__file__).resolve().parents[1]
MODEL = ROOT / 'artifacts/model.onnx'
SAMPLE = ROOT / 'data/mnist-test-00000.raw'
SHA = 'be9a4f4b24d53079e4a69e36e42fad89df1b307535582c03fa617ef4ee90eb71'
SAMPLE_SHA = '8f6a418c9a639f9e14e96feca47a97df2a35a0a68ae2875431c5c80e05536941'

def check_hash(path, expected):
    actual = hashlib.sha256(path.read_bytes()).hexdigest()
    if actual != expected:
        raise ValueError(f'{path}: SHA-256 mismatch: {actual}')
    return actual

def describe(value):
    t = value.type.tensor_type
    shape = [d.dim_param or (d.dim_value if d.HasField('dim_value') else '?') for d in t.shape.dim]
    return f'{value.name}: {onnx.TensorProto.DataType.Name(t.elem_type)} {shape}'

def main():
    print('Python:', sys.version.split()[0], 'platform:', platform.platform())
    print('onnx:', onnx.__version__, 'numpy:', np.__version__)
    print('model SHA-256:', check_hash(MODEL, SHA))
    print('sample SHA-256:', check_hash(SAMPLE, SAMPLE_SHA))
    model = onnx.load(MODEL)
    onnx.checker.check_model(model, full_check=True)
    print('onnx.checker: OK; IR:', model.ir_version)
    print('opsets:', [(o.domain or 'ai.onnx', o.version) for o in model.opset_import])
    print('inputs:', *(describe(v) for v in model.graph.input))
    print('outputs:', *(describe(v) for v in model.graph.output))
    print('nodes:', dict(collections.Counter((n.domain or 'ai.onnx') + ':' + n.op_type for n in model.graph.node)))
    print('external initializers:', sum(t.data_location == onnx.TensorProto.EXTERNAL for t in model.graph.initializer))
    evaluator = ReferenceEvaluator(model)
    rng = np.random.default_rng(42)
    for batch in (1, 4, 16, 64):
        x = ((rng.random((batch, 1, 28, 28), dtype=np.float32) - np.float32(.1307)) / np.float32(.3081))
        evaluator.run(None, {'images': x})
        times = []
        for _ in range(10):
            start = time.perf_counter()
            y = evaluator.run(None, {'images': x})[0]
            times.append((time.perf_counter() - start) * 1000)
        assert y.shape == (batch, 10) and y.dtype == np.float32 and np.isfinite(y).all()
        print(f'batch={batch}: shape={y.shape}, median={statistics.median(times):.3f} ms, min={min(times):.3f} ms, max={max(times):.3f} ms')
    pixels = np.frombuffer(SAMPLE.read_bytes(), dtype=np.uint8)
    assert pixels.size == 784
    x = ((pixels.reshape(1, 1, 28, 28).astype(np.float32) / np.float32(255)) - np.float32(.1307)) / np.float32(.3081)
    scores = evaluator.run(None, {'images': x})[0]
    pred = int(scores.argmax(axis=1)[0])
    print('MNIST test sample index 0: expected=7, predicted=', pred, 'logits=', scores.tolist())
    assert pred == 7
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    if sys.platform != 'darwin':
        rss *= 1024
    print(f'peak process RSS: {rss / 1024**2:.2f} MiB (includes Python, imports, model, all batches)')

if __name__ == '__main__':
    main()
