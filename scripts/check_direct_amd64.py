"""Verify anonymous direct-manifest pull and its identity with tag 1.0.1."""
import json
from pathlib import Path
import platform
import subprocess
import time
import urllib.request

REPO = 'some-1-else/mlops-homeworks'
TAG = 'ghcr.io/'+REPO+':1.0.1'
DIGEST = 'sha256:786f552be843d7a68da4bcbf5a42c5622ed48243cc4347260f0f2c9b5d312972'
DIRECT = 'ghcr.io/'+REPO+'@'+DIGEST
OUT = Path('direct-results')
OUT.mkdir(exist_ok=True)


def docker(*args):
    return subprocess.check_output(['docker', *args], text=True).strip()


def manifest(ref):
    token = json.load(urllib.request.urlopen('https://ghcr.io/token?service=ghcr.io&scope=repository:'+REPO+':pull'))['token']
    req = urllib.request.Request('https://ghcr.io/v2/'+REPO+'/manifests/'+ref, headers={
        'Authorization': 'Bearer '+token,
        'Accept': 'application/vnd.oci.image.index.v1+json, application/vnd.oci.image.manifest.v1+json'})
    with urllib.request.urlopen(req) as response:
        return {'digest': response.headers.get('Docker-Content-Digest'), 'body': json.load(response)}


assert platform.machine() == 'x86_64'
result = {'host': platform.machine(), 'tag_index': manifest('1.0.1'), 'direct': manifest(DIGEST)}
entries = result['tag_index']['body']['manifests']
selected = [x for x in entries if x.get('platform', {}).get('architecture') == 'amd64' and x['platform']['os'] == 'linux']
assert len(selected) == 1 and selected[0]['digest'] == DIGEST
assert result['direct']['body']['mediaType'] == 'application/vnd.oci.image.manifest.v1+json'
print(docker('pull', DIRECT), flush=True)
direct = json.loads(docker('image', 'inspect', DIRECT))[0]
print(docker('pull', TAG), flush=True)
tag = json.loads(docker('image', 'inspect', TAG))[0]
assert direct['Architecture'] == tag['Architecture'] == 'amd64'
assert direct['Id'] == tag['Id'] and direct['RootFS'] == tag['RootFS']
result['same_config_id'] = direct['Id']
result['same_rootfs'] = direct['RootFS']
result['config'] = direct['Config']
name = 'mlops-direct-amd64-check'
try:
    start = time.monotonic()
    docker('run', '-d', '--name', name, '--cpu-period=100000', '--cpu-quota=400000', '--memory=16g', '-p', '127.0.0.1::8080', DIRECT)
    port = docker('port', name, '8080/tcp').split(':')[-1]
    base = 'http://127.0.0.1:'+port
    for _ in range(300):
        try:
            with urllib.request.urlopen(base+'/v2/health/ready', timeout=1) as response:
                assert response.status == 200
                result['ready_seconds'] = time.monotonic()-start
                break
        except OSError:
            time.sleep(.05)
    else:
        raise RuntimeError('Model never ready')
    result['http'] = {}
    for path in ('/v2/health/live','/v2/health/ready','/v2','/v2/models/mnist','/v2/models/mnist/versions/1.0.1'):
        with urllib.request.urlopen(base+path) as response:
            result['http'][path] = {'status': response.status, 'body': json.load(response)}
    q = {'inputs': [{'name':'images','datatype':'FP32','shape':[1,1,28,28],'data':[0.0]*784}]}
    req = urllib.request.Request(base+'/v2/models/mnist/infer', data=json.dumps(q).encode(), headers={'Content-Type':'application/json'})
    with urllib.request.urlopen(req) as response:
        result['inference'] = json.load(response)
    assert result['inference']['model_name'] == 'mnist'
    assert result['inference']['model_version'] == '1.0.1'
    assert result['inference']['outputs'][0]['shape'] == [1,10]
    result['state'] = json.loads(docker('inspect','-f','{{json .State}}',name))
    logs = subprocess.run(['docker','logs',name],capture_output=True,text=True)
    (OUT/'container.log').write_text(logs.stdout+logs.stderr)
    docker('stop',name)
    result['stopped_state'] = json.loads(docker('inspect','-f','{{json .State}}',name))
finally:
    docker('rm','-f',name)
    (OUT/'result.json').write_text(json.dumps(result,indent=2))
print(json.dumps(result,indent=2))
