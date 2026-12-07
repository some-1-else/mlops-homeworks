# Пауза проекта и восстановление

7 декабря 2026 перед паузой локальная ветка `main` совпадала с `origin/main` на коммите `3f7c5649dd2bdba97b1d1595a6d7581a50b39f93`. Kubernetes Docker Desktop оставлен работающим: доступная CLI не предлагает отдельной остановки кластера с гарантированным сохранением состояния, а остановка всего Docker Desktop затронула бы другие проекты.

В namespace `mlops-hw2` удалён только объект HPA `inference` и Deployment `inference` уменьшен до нуля. Манифест HPA сохранён в Git; сам HPA необходимо восстановить при возвращении. Job `model-download` остался Complete, PVC `inference-data` — Bound. Namespace, PVC и данные не удалялись. Образы 1.0.1 и 2.0.1 остались локально и доступны в публичном GHCR. Объекты других проектов не менялись. Metrics Server и системные компоненты Kubernetes продолжают работать, поэтому их потребление не освобождено.

Перед остановкой два Pod приложения по `kubectl top pods` использовали примерно 163 и 165 MiB памяти и 6m и 4m CPU. После остановки они исчезли. Общая метрика узла в двух снимках изменилась с 5237 до 4943 MiB, а CPU — с 3688m до 3741m; другие процессы продолжали работать, поэтому разница по узлу не является точным измерением экономии. Docker Desktop может не сразу вернуть освобождённую память операционной системе Mac.

## Восстановление

Нужен запущенный Docker Desktop и тот же локальный кластер с контекстом `docker-desktop`. Из корня репозитория:

```bash
kubectl config get-contexts
kubectl --context docker-desktop get nodes
kubectl --context docker-desktop -n mlops-hw2 get pvc,job,configmap
kubectl --context docker-desktop -n mlops-hw2 apply -f k8s/deployment.yaml
kubectl --context docker-desktop -n mlops-hw2 rollout status deployment/inference --timeout=180s
kubectl --context docker-desktop -n mlops-hw2 apply -f k8s/hpa.yaml
kubectl --context docker-desktop -n mlops-hw2 get deployment,pods,hpa,pvc,job
kubectl --context docker-desktop -n mlops-hw2 top pods
```

Применение Deployment вернёт две реплики образа 1.0.1; применение HPA заново включит автоматическое масштабирование. Init-контейнер ждёт модель на PVC; само приложение проверяет её хеш. Если модель на томе отсутствует или повреждена, для повторного выполнения Job удалите **только Job** `model-download` и примените `k8s/job.yaml` заново; проверьте его журнал. PVC и namespace при этом не удаляйте. Первое скачивание требует сети.

Для HTTP-проверки:

```bash
kubectl --context docker-desktop -n mlops-hw2 port-forward service/inference 8080:8080
```

В другом терминале:

```bash
curl -fsS http://127.0.0.1:8080/v2/models/mnist/versions/1.0.1
curl -fsS -H 'Content-Type: application/json' --data-binary @k8s/inference-request.json http://127.0.0.1:8080/v2/models/mnist/versions/1.0.1/infer
```

Полный журнал проверок и ограничения — в [отчёте этапа 3](hw2_stage_03.md). В локальном Metrics Server отключена проверка TLS-сертификата kubelet, как описано в этом отчёте; для production такая настройка не рекомендуется.
