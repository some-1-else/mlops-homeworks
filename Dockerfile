FROM python:3.14.5-slim-trixie@sha256:c845af9399020c7e562969a13689e929074a10fd057acd1b1fad06a2fb068e97

ARG MODEL_VERSION=1
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    MODEL_NAME=mnist MODEL_PATH=/app/artifacts/model.onnx \
    OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
WORKDIR /app

COPY requirements-runtime.txt ./
RUN pip install --no-cache-dir -r requirements-runtime.txt && pip check
COPY app/ ./app/
COPY artifacts/model.onnx ./artifacts/model.onnx
COPY docs/model_provenance.md ./docs/model_provenance.md
RUN MODEL_VERSION="$MODEL_VERSION" python -c "import os, pathlib, re; v=os.environ['MODEL_VERSION']; assert re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*', v), 'Invalid MODEL_VERSION'; pathlib.Path('/app/app/_build.py').write_text('MODEL_VERSION = ' + repr(v) + '\\n')" \
    && python -m compileall -q /app/app \
    && useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin appuser
USER 10001:10001
EXPOSE 8080
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080"]
