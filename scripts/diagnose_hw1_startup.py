"""Measure published images on Linux without building or registry credentials."""
import json
import os
from pathlib import Path
import platform
import socket
import subprocess
import time
import urllib.error
import urllib.request

IMAGES = [
    ('ours', 'ghcr.io/some-1-else/mlops-homeworks:1.0.1', 8080, 5),
    ('rafasss32', 'ghcr.io/rafasss32/mnist-oip@sha256:662aca6aff4f8dda388ce37a66ba3407b27fd681c2056f59e57258201da5036d', 8080, 3),
    ('tushin', 'ghcr.io/tushin-official/mnist-inference-service:latest', 8000, 3),
    ('ezzenin', 'ghcr.io/ezzenin/mlops-mnist@sha256:2cc2acc03670e424519cc68609f59cd29022c3243c22fd0956d1dbc044ecda50', 8080, 3),
]
NETWORK = 'mlops-hw1-startup-v2'
OUT = Path('startup-results')
OUT.mkdir(exist_ok=True)


def docker(*args):
    return subprocess.check_output(['docker', *args], text=True).strip()


def http(url, payload=None):
    req = urllib.request.Request(url, data=json.dumps(payload).encode() if payload is not None else None,
                                 headers={'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=.5) as response:
            return {'status': response.status, 'body': response.read().decode()}
    except urllib.error.HTTPError as error:
        return {'status': error.code, 'body': error.read().decode()}
    except (OSError, urllib.error.URLError) as error:
        return {'error': str(error)}


def registry_index(ref):
    repo = ref.removeprefix('ghcr.io/').split('@')[0].split(':')[0]
    revision = ref.split('@')[1] if '@' in ref else ref.rsplit(':', 1)[1]
    token = json.load(urllib.request.urlopen('https://ghcr.io/token?service=ghcr.io&scope=repository:'+repo+':pull'))['token']
    req = urllib.request.Request('https://ghcr.io/v2/'+repo+'/manifests/'+revision, headers={
        'Authorization': 'Bearer '+token,
        'Accept': 'application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.list.v2+json, application/vnd.oci.image.manifest.v1+json'})
    with urllib.request.urlopen(req) as response:
        return {'digest': response.headers.get('Docker-Content-Digest'), 'manifest': json.load(response)}


results = {'host': {'machine': platform.machine(), 'cpus': os.cpu_count(),
                    'meminfo': Path('/proc/meminfo').read_text().splitlines()[0]}, 'images': []}
docker('network', 'create', NETWORK)
try:
    for label, image, port, trials in IMAGES:
        record = {'label': label, 'image': image, 'registry': registry_index(image), 'trials': []}
        results['images'].append(record)
        docker('pull', '--platform=linux/amd64', image)
        info = json.loads(docker('image', 'inspect', image))[0]
        record['config'] = info['Config']
        record['architecture'] = info['Architecture']
        for trial in range(trials):
            name = f'mlops-hw1-startup-{label}-{trial}'
            docker('create', '--name', name, '--network', NETWORK,
                   '--cpu-period=100000', '--cpu-quota=400000', '--memory=16g',
                   '-p', f'127.0.0.1::{port}', image)
            item = {'trial': trial}
            record['trials'].append(item)
            try:
                start = time.monotonic()
                docker('start', name)
                item['docker_start_s'] = time.monotonic()-start
                inspection = json.loads(docker('inspect', name))[0]
                ip = inspection['NetworkSettings']['Networks'][NETWORK]['IPAddress']
                binding = inspection['NetworkSettings']['Ports'][f'{port}/tcp'][0]
                base = 'http://127.0.0.1:'+binding['HostPort']
                item['limits'] = {key: inspection['HostConfig'][key] for key in ('CpuPeriod', 'CpuQuota', 'Memory')}
                item['first_attempt'] = http(base+'/v2/health/live')
                failures = 0
                while time.monotonic()-start < 30:
                    if 'tcp_s' not in item:
                        try:
                            with socket.create_connection((ip, port), timeout=.05):
                                item['tcp_s'] = time.monotonic()-start
                        except OSError:
                            pass
                    response = http(base+'/v2/health/live')
                    if 'status' in response and 'http_s' not in item:
                        item['http_s'] = time.monotonic()-start
                    if response.get('status') == 200:
                        ready = http(base+'/v2/health/ready')
                        if ready.get('status') == 200:
                            item['ready_s'] = time.monotonic()-start
                            break
                    failures += 1
                    time.sleep(.02)
                item['failed_polls'] = failures
                item['metadata'] = http(base+'/v2/models/mnist')
                item['model_ready'] = http(base+'/v2/models/mnist/ready')
                if label == 'ours':
                    payload = {'inputs': [{'name': 'images', 'datatype': 'FP32', 'shape': [1,1,28,28], 'data': [0.0]*784}]}
                    item['inference'] = http(base+'/v2/models/mnist/infer', payload)
                    item['versioned_inference'] = http(base+'/v2/models/mnist/versions/1.0.1/infer', payload)
                    item['peer'] = docker('run', '--rm', '--network', NETWORK, '--entrypoint=python', image,
                                          '-c', f'import urllib.request; print(urllib.request.urlopen("http://{name}:{port}/v2/health/ready").read())')
                item['state'] = json.loads(docker('inspect', '-f', '{{json .State}}', name))
                log = subprocess.run(['docker', 'logs', name], capture_output=True, text=True)
                (OUT/f'{label}-{trial}.log').write_text(log.stdout+log.stderr)
                docker('stop', '--time=10', name)
                item['stopped_state'] = json.loads(docker('inspect', '-f', '{{json .State}}', name))
                print(label, json.dumps(item), flush=True)
            finally:
                docker('rm', '-f', name)
                (OUT/'results.json').write_text(json.dumps(results, indent=2))
finally:
    docker('network', 'rm', NETWORK)
