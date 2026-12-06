"""Minimal REST implementation of Open Inference Protocol for one ONNX model."""
import hashlib
import json
import logging
import math
import os
import re
import threading
from contextlib import asynccontextmanager
from pathlib import Path

for key in ('OPENBLAS_NUM_THREADS', 'OMP_NUM_THREADS', 'MKL_NUM_THREADS', 'VECLIB_MAXIMUM_THREADS'):
    os.environ.setdefault(key, '4')

import numpy as np
import onnx
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from onnx.reference import ReferenceEvaluator
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException
from app._build import MODEL_VERSION

MODEL_NAME = os.environ.get('MODEL_NAME', 'mnist')
MODEL_PATH = Path(os.environ.get('MODEL_PATH', str(Path(__file__).resolve().parents[1] / 'artifacts' / 'model.onnx')))
MODEL_SHA256 = 'be9a4f4b24d53079e4a69e36e42fad89df1b307535582c03fa617ef4ee90eb71'
MAX_BATCH = 256
LOG = logging.getLogger(__name__)


class ProtocolError(Exception):
    def __init__(self, message, status=400):
        self.message, self.status = message, status


def fail(message):
    raise ProtocolError(message)


def verify_model(model):
    def sig(value):
        t = value.type.tensor_type
        return (value.name, t.elem_type, [d.dim_param or d.dim_value for d in t.shape.dim])
    if len(model.graph.input) != 1 or len(model.graph.output) != 1:
        raise RuntimeError('Unexpected model signature')
    inp, out = sig(model.graph.input[0]), sig(model.graph.output[0])
    if inp[:2] != ('images', onnx.TensorProto.FLOAT) or out[:2] != ('logits', onnx.TensorProto.FLOAT):
        raise RuntimeError('Unexpected model tensor names or datatypes')
    if not isinstance(inp[2][0], str) or not isinstance(out[2][0], str) or inp[2][1:] != [1, 28, 28] or out[2][1:] != [10]:
        raise RuntimeError('Unexpected model dimensions')


@asynccontextmanager
async def lifespan(app):
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*', MODEL_NAME):
        raise RuntimeError('Invalid MODEL_NAME')
    blob = MODEL_PATH.read_bytes()
    if hashlib.sha256(blob).hexdigest() != MODEL_SHA256:
        raise RuntimeError('Model SHA-256 mismatch')
    model = onnx.load_model_from_string(blob)
    onnx.checker.check_model(model)
    verify_model(model)
    app.state.evaluator = ReferenceEvaluator(model)
    app.state.lock = threading.Lock()
    try:
        yield
    finally:
        app.state.evaluator = None


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.exception_handler(ProtocolError)
async def protocol_error(request, exc):
    return JSONResponse({'error': exc.message}, status_code=exc.status)


@app.exception_handler(StarletteHTTPException)
async def http_error(request, exc):
    return JSONResponse({'error': str(exc.detail)}, status_code=exc.status_code, headers=exc.headers)


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    return JSONResponse({'error': 'Invalid request'}, status_code=400)


@app.exception_handler(Exception)
async def internal_error(request, exc):
    LOG.exception('Unexpected server error')
    return JSONResponse({'error': 'Internal server error'}, status_code=500)


def require_model(name, version):
    if name != MODEL_NAME or (version is not None and version != MODEL_VERSION):
        raise ProtocolError('Unknown model or version', 404)


def ready(request):
    return getattr(request.app.state, 'evaluator', None) is not None


@app.get('/v2/health/live')
def live():
    return {'live': True}


@app.get('/v2/health/ready')
def server_ready(request: Request):
    if not ready(request):
        raise ProtocolError('Server is not ready', 503)
    # The REST prose specifies a "live" field for server readiness.
    return {'live': True}


@app.get('/v2')
def server_metadata():
    return {'name': 'mnist-reference-server', 'version': '1.0', 'extensions': []}


@app.get('/v2/models/{name}/ready')
@app.get('/v2/models/{name}/versions/{version}/ready')
def model_ready(name: str, request: Request, version: str = None):
    require_model(name, version)
    if not ready(request):
        raise ProtocolError('Model is not ready', 503)
    return {'name': MODEL_NAME, 'ready': True}


@app.get('/v2/models/{name}')
@app.get('/v2/models/{name}/versions/{version}')
def model_metadata(name: str, version: str = None):
    require_model(name, version)
    return {'name': MODEL_NAME, 'versions': [MODEL_VERSION], 'platform': 'onnx_onnxv1',
            'inputs': [{'name': 'images', 'datatype': 'FP32', 'shape': [-1, 1, 28, 28]}],
            'outputs': [{'name': 'logits', 'datatype': 'FP32', 'shape': [-1, 10]}]}


def parameters(obj):
    if 'parameters' in obj:
        if not isinstance(obj['parameters'], dict):
            fail('parameters must be an object')
        if obj['parameters']:
            fail('No parameters are supported')


def validate(payload):
    if not isinstance(payload, dict):
        fail('Request must be an object')
    if 'id' in payload and not isinstance(payload['id'], str):
        fail('id must be a string')
    parameters(payload)
    inputs = payload.get('inputs')
    if not isinstance(inputs, list) or len(inputs) != 1 or not isinstance(inputs[0], dict):
        fail('Exactly one images input is required')
    item = inputs[0]
    parameters(item)
    if item.get('name') != 'images':
        fail('Input name must be images')
    if item.get('datatype') != 'FP32':
        fail('Input datatype must be FP32')
    shape = item.get('shape')
    if not isinstance(shape, list) or len(shape) != 4 or any(type(n) is not int for n in shape):
        fail('Input shape must contain four integers')
    if not 1 <= shape[0] <= MAX_BATCH or shape[1:] != [1, 28, 28]:
        fail(f'Input shape must be [batch, 1, 28, 28], batch 1..{MAX_BATCH}')
    data = item.get('data')
    if not isinstance(data, list):
        fail('Input data must be an array')
    # Only flat or exactly shaped natural arrays are valid, not ragged/mixed arrays.
    if any(isinstance(v, list) for v in data):
        def flatten(values, dims):
            if not dims:
                if type(values) not in (int, float):
                    fail('Input data must contain numbers')
                return [values]
            if not isinstance(values, list) or len(values) != dims[0]:
                fail('Nested input data must match shape')
            return [x for child in values for x in flatten(child, dims[1:])]
        flat = flatten(data, shape)
    else:
        flat = data
    if len(flat) != math.prod(shape):
        fail('Input data element count does not match shape')
    if any(type(x) not in (int, float) or not -3.4028234663852886e38 <= x <= 3.4028234663852886e38 for x in flat):
        fail('Input data must contain finite FP32 numbers')
    outputs = payload.get('outputs')
    if 'outputs' in payload:
        if not isinstance(outputs, list):
            fail('outputs must be an array')
        names = []
        for output in outputs:
            if not isinstance(output, dict):
                fail('Each output must be an object')
            parameters(output)
            if output.get('name') != 'logits':
                fail('Unknown output name')
            names.append(output['name'])
        if len(set(names)) != len(names):
            fail('Duplicate output names')
    return np.asarray(flat, dtype=np.float32).reshape(shape), outputs


def infer_sync(app, payload):
    x, outputs = validate(payload)
    with app.state.lock, np.errstate(over='ignore', invalid='ignore'):
        y = app.state.evaluator.run(None, {'images': x})[0]
    if not np.isfinite(y).all():
        raise ProtocolError('Input causes non-finite inference output', 400)
    result = {'model_name': MODEL_NAME, 'model_version': MODEL_VERSION, 'outputs': []}
    if 'id' in payload:
        result['id'] = payload['id']
    if outputs is None or outputs:
        result['outputs'].append({'name': 'logits', 'datatype': 'FP32', 'shape': list(y.shape), 'data': y.reshape(-1).tolist()})
    return result


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate JSON key')
        result[key] = value
    return result


def reject_constant(value):
    raise ValueError('Non-standard JSON constant')


@app.post('/v2/models/{name}/infer')
@app.post('/v2/models/{name}/versions/{version}/infer')
async def infer(name: str, request: Request, version: str = None):
    require_model(name, version)
    if not ready(request):
        raise ProtocolError('Model is not ready', 503)
    try:
        payload = json.loads(await request.body(), parse_constant=reject_constant, object_pairs_hook=unique_object)
    except (ValueError, UnicodeDecodeError, RecursionError):
        fail('Invalid JSON')
    return await run_in_threadpool(infer_sync, request.app, payload)
