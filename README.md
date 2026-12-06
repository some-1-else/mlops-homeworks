# MLOps: сервис распознавания MNIST

ДЗ1 магистратуры ВШЭ: CPU-сервис классификации рукописных цифр на FastAPI по REST Open Inference Protocol (KServe V2). Модель `mnist`, версия по умолчанию `1`; ONNX-граф исполняется с помощью `onnx.reference.ReferenceEvaluator`. Контракт и нормализация входа описаны в [этапе 2](docs/stage_02_serving.md).

Модель не хранится в Git. Для получения строго закреплённой ревизии с проверкой SHA-256:

```bash
python3 scripts/download_model.py
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-runtime.txt
.venv/bin/python scripts/check_model.py
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8080
```

Сборка и запуск контейнера: [этап 3](docs/stage_03_docker.md). Происхождение модели и MIT: [model_provenance.md](docs/model_provenance.md). Оригинальное copyright notice не найдено; публичное распространение модели и образа отложено до выяснения. Доступность транзитивных зависимостей согласно официальным правилам SBOM не подтверждена.

CI/CD и состояние проверок GitHub Actions / GHCR: [этап 4](docs/stage_04_cicd.md). Один 784-байтовый образец MNIST сохранён для теста, полный датасет не включён.
