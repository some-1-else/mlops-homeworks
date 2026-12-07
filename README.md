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

Сборка и запуск контейнера: [этап 3](docs/stage_03_docker.md). Происхождение модели и MIT: [model_provenance.md](docs/model_provenance.md). Карточка модели указывает MIT; текст лицензии и доступные сведения об авторстве сохранены. Отдельное copyright notice не найдено. Обязательные транзитивные зависимости считаются допустимыми как рабочее предположение, а официальная проверка SBOM не подтверждена.

CI/CD и состояние проверок GitHub Actions / GHCR: [этап 4](docs/stage_04_cicd.md). Один 784-байтовый образец MNIST сохранён для теста, полный датасет не включён.

## Кратко для преподавателя

Исправленный релиз `1.0.1` содержит образы обеих архитектур. Пакет пока **приватный**; владелец самостоятельно изменит видимость GHCR. До проверки анонимного pull ДЗ нельзя считать готовым к публичной сдаче. При последней проверке 7 декабря 2026 года GHCR ещё возвращал `unauthorized` для анонимного pull; для текущего приватного доступа необходим токен с `read:packages`.

```bash
# Имя учётной записи с доступом задайте в GITHUB_USER, секрет заранее передайте в CR_PAT; не помещайте токен в файл проекта.
printf '%s' "$CR_PAT" | docker login ghcr.io -u "$GITHUB_USER" --password-stdin
docker pull ghcr.io/some-1-else/mlops-homeworks@sha256:900db660d060d1ddd3d484f95e8626bda59b85395cc11d77e761fd758ab1d40c
docker run --rm --name mnist -p 127.0.0.1:8080:8080 ghcr.io/some-1-else/mlops-homeworks@sha256:900db660d060d1ddd3d484f95e8626bda59b85395cc11d77e761fd758ab1d40c
```

После перевода **пакета** в Public вход в GHCR для этих команд больше не потребуется.

В другом терминале:

```bash
curl -fsS http://127.0.0.1:8080/v2/models/mnist/versions/1.0.1
python3 -c 'import json; print(json.dumps({"inputs":[{"name":"images","shape":[1,1,28,28],"datatype":"FP32","data":[0.0]*784}]}))' | curl -fsS -H 'Content-Type: application/json' --data-binary @- http://127.0.0.1:8080/v2/models/mnist/versions/1.0.1/infer
```

Это синтетический smoke-test, а не распознавание конкретной цифры. Для реальных изображений клиент должен подготовить нормализованный тензор согласно [контракту](docs/stage_02_serving.md).

Итоговые отчёты: [fuzzing и лицензия](docs/stage_05_testing.md), [нагрузка](docs/load_testing.md), [готовность ДЗ1](docs/hw1_checklist.md). Сырые результаты и сценарии лежат в `results/` и `scripts/`.
