"""Inspect an OCI image index and measure per-platform compressed layer sizes."""
import json
import os
import subprocess

ref = os.environ['IMAGE'] + '@' + os.environ['DIGEST']
def inspect(target):
    return json.loads(subprocess.check_output(['docker', 'buildx', 'imagetools', 'inspect', '--raw', target]))
index = inspect(ref)
platforms = {}
for descriptor in index.get('manifests', []):
    platform = descriptor.get('platform', {})
    if platform.get('os') == 'linux' and platform.get('architecture') in ('amd64', 'arm64'):
        arch = platform['architecture']
        if arch in platforms:
            raise SystemExit('Duplicate architecture in image index')
        platforms[arch] = descriptor['digest']
if set(platforms) != {'amd64', 'arm64'}:
    raise SystemExit(f'Expected amd64 and arm64: {platforms}')
lines = [f'Image index: {ref}']
for arch, digest in sorted(platforms.items()):
    manifest = inspect(os.environ['IMAGE'] + '@' + digest)
    layers = manifest.get('layers', [])
    if not layers:
        raise SystemExit('Missing layers')
    size = sum(layer['size'] for layer in layers)
    if size >= 1_000_000_000:
        raise SystemExit(f'{arch} compressed layers exceed size limit: {size}')
    lines.append(f'{arch}: manifest {digest}; compressed layers {size} bytes')
print('\n'.join(lines))
with open(os.environ['GITHUB_STEP_SUMMARY'], 'a') as summary:
    summary.write('\n'.join(lines) + '\n')
