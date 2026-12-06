"""Fail closed if the GHCR package cannot be verified or a target tag exists."""
import json
import os
import urllib.error
import urllib.parse
import urllib.request

owner = os.environ['GITHUB_REPOSITORY_OWNER']
package = 'mlops-homeworks'
token = os.environ['GH_TOKEN']
targets = set(os.environ['TARGET_TAGS'].split(','))
base = f'https://api.github.com/users/{urllib.parse.quote(owner)}/packages/container/{package}'

def get(url):
    req = urllib.request.Request(url, headers={'Authorization': 'Bearer ' + token, 'Accept': 'application/vnd.github+json', 'X-GitHub-Api-Version': '2022-11-28', 'User-Agent': 'mlops-ci'})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise

info = get(base)
if info is None:
    raise SystemExit('Cannot verify existing package; refusing to publish')
if info.get('visibility') not in ('private', 'public'):
    raise SystemExit('Refusing to publish: unknown package visibility')
for page in range(1, 101):
    versions = get(base + f'/versions?per_page=100&page={page}')
    if versions is None:
        raise SystemExit('Cannot inspect package versions')
    for item in versions:
        found = targets.intersection(item.get('metadata', {}).get('container', {}).get('tags', []))
        if found:
            raise SystemExit('Refusing to overwrite existing tags: ' + ', '.join(sorted(found)))
    if len(versions) < 100:
        break
else:
    raise SystemExit('Too many pages to safely confirm tag uniqueness')
print('Package verified; target tags are absent')
