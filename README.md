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

Пакет [ghcr.io/some-1-else/mlops-homeworks](https://github.com/users/some-1-else/packages/container/package/mlops-homeworks) публичный; релиз `1.0.1` поддерживает `linux/amd64` и `linux/arm64`. Теги `1.0.1` и `2.0.1` скачаны без авторизации 7 декабря 2026 года. Digest закрепляет точное содержимое образа:

```bash
docker pull ghcr.io/some-1-else/mlops-homeworks@sha256:900db660d060d1ddd3d484f95e8626bda59b85395cc11d77e761fd758ab1d40c
docker run --rm --name mnist -p 127.0.0.1:8080:8080 ghcr.io/some-1-else/mlops-homeworks@sha256:900db660d060d1ddd3d484f95e8626bda59b85395cc11d77e761fd758ab1d40c
```

Сервис внутри контейнера слушает порт `8080`. GitHub-репозиторий исходного кода остаётся приватным.

В другом терминале:

```bash
curl -fsS http://127.0.0.1:8080/v2/models/mnist/versions/1.0.1
python3 -c 'import json; print(json.dumps({"inputs":[{"name":"images","shape":[1,1,28,28],"datatype":"FP32","data":[0.0]*784}]}))' | curl -fsS -H 'Content-Type: application/json' --data-binary @- http://127.0.0.1:8080/v2/models/mnist/versions/1.0.1/infer
```

Это синтетический smoke-test, а не распознавание конкретной цифры. Для реальных изображений клиент должен подготовить нормализованный тензор согласно [контракту](docs/stage_02_serving.md).

Итоговые отчёты: [fuzzing и лицензия](docs/stage_05_testing.md), [нагрузка](docs/load_testing.md), [готовность ДЗ1](docs/hw1_checklist.md). Сырые результаты и сценарии лежат в `results/` и `scripts/`.

## ДЗ2: Kubernetes

Локальное развёртывание использует два Pod, Service, ConfigMap, PVC и Job, загружающий и проверяющий закреплённую модель. Манифесты не содержат namespace. Команды, устройство и результаты проверок приведены в [этапе 2 ДЗ2](docs/hw2_stage_02.md); основы Deployment и Service — в [этапе 1](docs/hw2_stage_01.md). Официальный чекер запускается из корня проекта с `-manifests -no-upload`. В `check.yaml` заданы `transport: http`, порт, JSON-запрос, `updateImage` для обновления/отката и `hpa: true` для проверки масштабирования. В `k8s/` находятся только Kubernetes-манифесты.

Дополнительные задания ДЗ2 и финальная сверка: [обновление, откат и HPA](docs/hw2_stage_03.md), [checklist](docs/hw2_checklist.md). База признаков не реализована. Проверка обновления выявила несколько ошибок соединения; подробности зафиксированы в отчёте.

Проект приостановлен для экономии ресурсов: [состояние и команды восстановления](docs/hw2_pause.md).

Официальный локальный чекер HW2 подтвердил **12/13** с `-no-upload`: обязательные критерии, обновление/откат и HPA — PASS. [Команды и полный отчёт](docs/hw2_official_check.md), [итоговый checklist](docs/hw2_checklist.md).
