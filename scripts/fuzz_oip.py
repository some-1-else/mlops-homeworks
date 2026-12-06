#!/usr/bin/env python3
"""Deterministic OIP black-box fuzz/smoke checks; not an official checker."""
import argparse
import copy
import json
import time
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np
import onnx
from onnx.reference import ReferenceEvaluator

ROOT = Path(__file__).resolve().parents[1]
SEED = 20261206

def main():
    p = argparse.ArgumentParser()
    p.add_argument('--url', default='http://127.0.0.1:18080')
    p.add_argument('--output', default='results/fuzz.json')
    p.add_argument('--model', default='mnist')
    p.add_argument('--version', default='1.0.0')
    args = p.parse_args()
    base = args.url.rstrip('/')
    prefix = f'/v2/models/{args.model}/versions/{args.version}'
    rows = []
    count = 0
    def call(path, obj=None, raw=None):
        nonlocal count
        count += 1
        data = raw if raw is not None else (json.dumps(obj, allow_nan=False).encode() if obj is not None else None)
        req = urllib.request.Request(base + path, data=data, headers={'Content-Type': 'application/json'})
        try:
            r = urllib.request.urlopen(req, timeout=30)
        except urllib.error.HTTPError as e:
            r = e
        with r:
            status, body = r.status, r.read()
        try:
            body = json.loads(body)
        except (ValueError, UnicodeDecodeError):
            body = None
        return status, body
    def record(name, ok, detail):
        rows.append({'case': name, 'pass': bool(ok), 'detail': detail})
    status, meta = call(prefix)
    if status != 200 or not isinstance(meta, dict):
        raise SystemExit('Cannot obtain OIP metadata')
    inp, out = meta['inputs'][0], meta['outputs'][0]
    assert inp['datatype'] == 'FP32' and len(inp['shape']) == 4 and inp['shape'][0] == -1
    spatial = inp['shape'][1:]
    evaluator = ReferenceEvaluator(onnx.load(ROOT / 'artifacts/model.onnx'))
    rng = np.random.default_rng(SEED)
    def body(x):
        return {'id':'fuzz', 'inputs':[{'name':inp['name'],'datatype':inp['datatype'],'shape':list(x.shape),'data':x.reshape(-1).tolist()}]}
    for batch in (1, 2, 4, 16, 64, 256):
        x = (rng.random((batch, *spatial), dtype=np.float32) - np.float32(.1307)) / np.float32(.3081)
        status, response = call(prefix+'/infer', body(x))
        try:
            result = response['outputs'][0]
            expected = evaluator.run(None, {inp['name']:x})[0]
            actual = np.asarray(result['data'], dtype=np.float32).reshape(expected.shape)
            delta = float(np.max(np.abs(actual-expected)))
            ok = status == 200 and result['name'] == out['name'] and result['datatype'] == out['datatype'] and result['shape'] == list(expected.shape) and np.allclose(actual, expected, rtol=1e-5, atol=1e-6)
            record(f'valid_batch_{batch}', ok, {'status':status, 'max_abs_error':delta})
        except (KeyError, TypeError, IndexError, ValueError) as e:
            record(f'valid_batch_{batch}', False, {'status':status,'error':str(e)})
    x = np.zeros((1,*spatial), dtype=np.float32)
    good = body(x)
    for outputs, name in (([{'name':out['name']}], 'explicit_output'), ([], 'empty_outputs')):
        q = copy.deepcopy(good); q['outputs'] = outputs
        status, reply = call(prefix + '/infer', q)
        expected_names = [out['name']] if outputs else []
        names = [v.get('name') for v in reply.get('outputs', [])] if isinstance(reply, dict) else None
        record(name, status == 200 and names == expected_names, {'status': status, 'output_names': names})
    cases = []
    def add(name, mutation):
        q = copy.deepcopy(good); mutation(q); cases.append((name,q,None,400))
    add('missing_inputs', lambda q:q.pop('inputs'))
    add('empty_inputs', lambda q:q.update(inputs=[]))
    add('duplicate_tensors', lambda q:q['inputs'].append(copy.deepcopy(q['inputs'][0])))
    add('wrong_name', lambda q:q['inputs'][0].update(name='wrong'))
    add('missing_name', lambda q:q['inputs'][0].pop('name'))
    add('missing_shape', lambda q:q['inputs'][0].pop('shape'))
    add('missing_datatype', lambda q:q['inputs'][0].pop('datatype'))
    add('missing_data', lambda q:q['inputs'][0].pop('data'))
    add('wrong_type', lambda q:q['inputs'][0].update(datatype='FP64'))
    add('bool_dimension', lambda q:q['inputs'][0].update(shape=[True,*spatial]))
    add('zero_batch', lambda q:q['inputs'][0].update(shape=[0,*spatial]))
    add('negative_batch', lambda q:q['inputs'][0].update(shape=[-1,*spatial]))
    add('batch_above_limit', lambda q:q['inputs'][0].update(shape=[257,*spatial]))
    add('wrong_rank', lambda q:q['inputs'][0].update(shape=[1,*spatial[1:]]))
    add('wrong_spatial', lambda q:q['inputs'][0].update(shape=[1,1,29,28]))
    add('too_few_elements', lambda q:q['inputs'][0]['data'].pop())
    add('too_many_elements', lambda q:q['inputs'][0]['data'].append(0))
    add('bool_element', lambda q:q['inputs'][0]['data'].__setitem__(0,True))
    add('string_element', lambda q:q['inputs'][0]['data'].__setitem__(0,'0'))
    add('missing_output_name', lambda q:q.update(outputs=[{}]))
    add('unknown_output', lambda q:q.update(outputs=[{'name':'bad'}]))
    add('duplicate_output', lambda q:q.update(outputs=[{'name':out['name']},{'name':out['name'] }]))
    add('null_outputs', lambda q:q.update(outputs=None))
    add('nonempty_parameters', lambda q:q.update(parameters={'x':1}))
    cases.extend([('malformed_json',None,b'{not json',400),('nonstandard_nan',None,b'{"inputs":[NaN]}',400)])
    # Ambiguous JSON object members must not be silently accepted by this strict audit.
    raw = json.dumps(good).encode().replace(b'"name": "images"', b'"name": "wrong", "name": "images"', 1)
    assert raw.count(b'"name"') == 2
    cases.append(('duplicate_json_field',None,raw,400))
    def recovery(name):
        health, _ = call('/v2/health/ready')
        infer_status, reply = call(prefix+'/infer', good)
        ok = health == 200 and infer_status == 200 and isinstance(reply, dict) and len(reply.get('outputs', [])) == 1
        record(name + '_recovery', ok, {'health_status': health, 'inference_status': infer_status})
    for name,q,raw,expected_status in cases:
        status, reply = call(prefix+'/infer',q,raw)
        correct_error = isinstance(reply,dict) and set(reply)=={'error'} and isinstance(reply['error'],str)
        record(name, status == expected_status and correct_error, {'status':status,'expected':expected_status,'error_format':correct_error})
        recovery(name)
    for path in ('/v2/models/unknown/infer', f'/v2/models/{args.model}/versions/unknown/infer'):
        status, reply=call(path,good)
        record('unknown_'+path.split('/')[-2],status==404 and isinstance(reply,dict) and set(reply)=={'error'}, {'status':status})
        recovery('unknown')
    for magnitude in (0.0, -0.0, 1e-45, 1.0, -1.0, 3.4028234663852886e38):
        q=copy.deepcopy(good); q['inputs'][0]['data']=[magnitude]*int(np.prod(spatial))
        status,reply=call(prefix+'/infer',q)
        expected = 400 if magnitude > 1e38 else 200
        valid_error = isinstance(reply, dict) and set(reply) == {'error'} and isinstance(reply['error'], str)
        record('boundary_'+str(magnitude), status == expected and (expected == 200 or valid_error), {'status':status, 'expected':expected, 'reply_error':reply.get('error') if isinstance(reply,dict) else None})
        recovery('boundary')
    report={'seed':SEED,'model_metadata':meta,'http_requests':count,'passed':sum(r['pass'] for r in rows),'failed':sum(not r['pass'] for r in rows),'cases':rows}
    path=Path(args.output);path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(report,indent=2,ensure_ascii=False)+'\n')
    print(json.dumps({k:v for k,v in report.items() if k!='cases'},ensure_ascii=False))
    print('FAILURES:',json.dumps([r for r in rows if not r['pass']],ensure_ascii=False))

if __name__ == '__main__':
    main()
