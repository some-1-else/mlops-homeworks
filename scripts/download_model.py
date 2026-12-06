#!/usr/bin/env python3
"""Download only the pinned ONNX model and check its SHA-256 before use."""
import hashlib
import os
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / 'artifacts/model.onnx'
URL = ('https://huggingface.co/tsilva/mnist-classifier-mlp/resolve/'
       'e73e9bcbe06d7521a044e93f7b799b5b03ecf2bd/model.onnx')
SHA = 'be9a4f4b24d53079e4a69e36e42fad89df1b307535582c03fa617ef4ee90eb71'

def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()

def main():
    DEST.parent.mkdir(parents=True, exist_ok=True)
    if DEST.exists() and digest(DEST) == SHA:
        print('Pinned model already present:', SHA)
        return
    name = None
    try:
        with tempfile.NamedTemporaryFile(dir=DEST.parent, delete=False) as out:
            name = out.name
            with urllib.request.urlopen(URL, timeout=90) as response:
                while chunk := response.read(1024 * 1024):
                    out.write(chunk)
        if digest(Path(name)) != SHA:
            raise ValueError('Downloaded model SHA-256 mismatch')
        os.chmod(name, 0o644)  # The image runs as a non-root UID.
        os.replace(name, DEST)
        print('Verified model:', SHA)
    finally:
        if name and os.path.exists(name):
            os.unlink(name)

if __name__ == '__main__':
    main()
