"""Compare published images, without rebuilding or authenticating to registries."""
import json
import os
import platform
import subprocess
import time
import urllib.error
import urllib.request

IMAGES = [
    'ghcr.io/some-1-else/mlops-homeworks:1.0.1',
    'ghcr.io/rafasss32/mnist-oip@sha256:662aca6aff4f8dda388ce37a66ba3407b27fd681c2056f59e57258201da5036d',
    'ghcr.io/tushin-official/mnist-inference-service:latest',
    'ghcr.io/ezzenin/mlops-mnist@sha256:2cc2acc03670e424519cc68609f59cd29022c3243c22fd0956d1dbc044ecda50',
    'docker.io/sufa01/mobilenetv3-service:latest',
]

def docker(*args):
    return subprocess.check_output(['docker', *args], text=True).strip()


def http(url, payload=None):
    request = urllib.request.Request(url, data=json.dumps(payload).encode() if payload is not None else None,
                                     headers={'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(request, timeout=1) as response:
            return response.status, response.read().decode()
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode()
    except (OSError, urllib.error.URLError):
        return None, ''


def audit(image, number):
    print('\nIMAGE', image, flush=True)
    print(docker('pull', '--platform', 'linux/amd64', image), flush=True)
    info = json.loads(docker('image', 'inspect', image))[0]
    config = info['Config']
    print(json.dumps({key: config.get(key) for key in ('Entrypoint', 'Cmd', 'ExposedPorts', 'Env', 'User', 'WorkingDir')}), flush=True)
    print('architecture', info['Architecture'], 'digests', info['RepoDigests'], flush=True)
    ports = [int(p.split('/')[0]) for p in (config.get('ExposedPorts') or {}) if p.endswith('/tcp')]
    ports = list(dict.fromkeys(ports + [8080, 8000, 5000, 80]))
    for trial in range(3):
        name = f'audit-{number}-{trial}'
        args = ['create', '--name', name, '--network', 'startup-audit', '--cpus=4', '--memory=16g']
        for port in ports:
            args += ['-p', f'127.0.0.1::{port}']
        docker(*args, image)
        try:
            start = time.monotonic()
            docker('start', name)
            launch = time.monotonic() - start
            bases = {p: 'http://' + docker('port', name, f'{p}/tcp').splitlines()[0] for p in ports}
            first = None
            ready = None
            refused = 0
            while time.monotonic() - start < 30:
                for port, base in bases.items():
                    status, body = http(base + '/v2/health/live')
                    if status is None:
                        refused += 1
                        continue
                    if first is None:
                        first = (port, round(time.monotonic()-start, 3), status, body)
                    status, body = http(base + '/v2/health/ready')
                    if status == 200:
                        ready = (port, round(time.monotonic()-start, 3), body)
                        break
                if ready or docker('inspect', '-f', '{{.State.Running}}', name) == 'false':
                    break
                time.sleep(.025)
            print('trial', trial, 'docker_start_s', round(launch,3), 'first_http', first, 'ready', ready, 'connection_failures', refused, flush=True)
            if ready:
                port = ready[0]
                base = bases[port]
                for path in ('/v2', '/v2/models/mnist/ready', '/v2/models/mnist'):
                    print(path, http(base + path), flush=True)
                if number == 0:
                    payload = {'inputs': [{'name': 'images', 'datatype': 'FP32', 'shape': [1,1,28,28], 'data': [0.0]*784}]}
                    print('inference', http(base+'/v2/models/mnist/infer', payload), flush=True)
                    print('versioned inference', http(base+'/v2/models/mnist/versions/1.0.1/infer', payload), flush=True)
                    print('peer', docker('run', '--rm', '--network', 'startup-audit', '--entrypoint', 'python', image, '-c', f'import urllib.request; print(urllib.request.urlopen("http://{name}:{port}/v2/health/ready").read())'), flush=True)
            print('state', docker('inspect', '-f', '{{json .State}}', name), flush=True)
            print('logs', subprocess.run(['docker','logs','--tail','15',name], capture_output=True,text=True).stderr, flush=True)
        finally:
            docker('rm', '-f', name)


if __name__ == '__main__':
    print('host', platform.machine(), os.cpu_count(), flush=True)
    print(open('/proc/meminfo').read().splitlines()[0], flush=True)
    docker('network', 'create', 'startup-audit')
    try:
        for number, image in enumerate(IMAGES):
            try:
                audit(image, number)
            except Exception as error:
                print('AUDIT ERROR', repr(error), flush=True)
    finally:
        docker('network', 'rm', 'startup-audit')
