# ДЗ2, этап 1: Deployment и Service

Актуализация после получения официального чекера: `check.yaml` и `inference-request.json` находятся в корне, `k8s/` содержит только Kubernetes-манифесты. Схема используемых полей подтверждена принятием конфигурации чекером. Исторические ограничения формата ниже относятся к первому этапу подготовки.
## Что подготовлено

`k8s/deployment.yaml` создаёт Deployment `inference` с двумя одинаковыми репликами сервиса ДЗ1. Образ `1.0.1` закреплён по multi-platform digest `sha256:900db660d060d1ddd3d484f95e8626bda59b85395cc11d77e761fd758ab1d40c`: Kubernetes выберет вариант для архитектуры узла, а digest зафиксирует содержимое. Контейнер слушает TCP-порт 8080. Специальные привилегии и права Kubernetes API сервису не требуются.

`k8s/service.yaml` создаёт внутренний Service `inference` типа ClusterIP на порту 8080. У Deployment и Service нет `metadata.namespace`: namespace задаётся командой применения, поэтому те же файлы можно использовать во временном namespace преподавателя.

`inference-request.json` — корректный синтетический OIP-запрос: 784 нулевых числа, FP32, форма `[1, 1, 28, 28]`. Это проверка работы сервиса, не пример реальной цифры. `check.yaml` — предварительная запись известных условий: HTTP, порт и путь к запросу относительно корня репозитория. Точная схема проверяющей системы не предоставлена; совместимость этого файла с ней не подтверждена. Это не Kubernetes-манифест, применять его через `kubectl apply` не нужно.

## Основные понятия

- **Cluster** — совокупность управляющих компонентов и узлов Kubernetes. Здесь предполагается локальный кластер Docker Desktop.
- **Node** — машина или виртуальная машина, где запускаются рабочие нагрузки. В учебной конфигурации достаточно одного узла.
- **Pod** — минимальная единица размещения; каждый Pod здесь содержит один контейнер сервиса.
- **Deployment** описывает желаемое состояние приложения, в том числе число реплик. Он управляет **ReplicaSet**, который поддерживает нужное количество Pod и создаёт замену при сбое.
- **Labels** — метки объектов; **selector** выбирает объекты по меткам. Deployment и Service выбирают Pod с `app: inference`.
- **Service** предоставляет стабильное имя и адрес группе подходящих Pod. **ClusterIP** доступен внутри кластера, а DNS-имя `inference` разрешается внутри того же namespace. Для доступа с компьютера ниже используется временный port-forward.
- **Namespace** разделяет имена и ресурсы внутри общего кластера. Для локального эксперимента используется `mlops-hw2`; это не отдельный кластер и не граница полной изоляции.
- **Requests** — ресурсы, которые планировщик учитывает при размещении Pod; **limits** — верхние ограничения контейнера. Начальные значения на Pod: запрос 250m CPU (четверть ядра) и 256 MiB RAM; лимит 1 CPU и 512 MiB RAM. Для двух Pod суммарные requests — 500m CPU и 512 MiB, суммарные limits — 2 CPU и 1 GiB. Фактическое потребление необходимо измерить в кластере; при превышении лимита памяти контейнер может быть завершён.

## Состояние окружения

Проверено 7 декабря 2026: Docker Desktop запущен, Docker Engine 29.2.1, клиент `kubectl` 1.34.1. Docker сообщает 8 CPU и 12 528 861 184 байта RAM (около 11,67 GiB); это ресурсы Docker, а не измеренная доступность узла Kubernetes. На диске проекта доступно около 87 GiB, но это не показатель свободного места для Kubernetes PV. После включения Kubernetes появился контекст `docker-desktop`: один ARM64-узел в состоянии Ready, Kubernetes v1.34.1. Узел сообщает 8 CPU и 12 235 216 KiB памяти, из них allocatable 8 CPU и 12 132 816 KiB. StorageClass по умолчанию — `hostpath` (`docker.io/hostpath`), режим выделения Immediate. Metrics API недоступен, поэтому `kubectl top pods` вернул ошибку; дополнительное ПО не устанавливалось.

Чтобы включить встроенный кластер вручную: Docker Desktop → Settings → Kubernetes → Enable Kubernetes → выбрать один узел, если интерфейс предлагает выбор → Apply & restart → дождаться Running. Перезапуск Docker Desktop может ненадолго прервать существующие контейнеры. Прежде чем выполнять команды ниже, убедитесь, что контекст `docker-desktop` действительно относится к локальному Docker Desktop. Команды явно задают контекст и не переключают текущий контекст других проектов.

## Воспроизведение и проверка

Выполнять из корня проекта после запуска кластера:

```bash
kubectl config get-contexts
kubectl --context docker-desktop get nodes -o wide
kubectl --context docker-desktop describe node
kubectl --context docker-desktop get storageclass
kubectl --context docker-desktop create namespace mlops-hw2
kubectl --context docker-desktop -n mlops-hw2 apply -f k8s/deployment.yaml -f k8s/service.yaml
kubectl --context docker-desktop -n mlops-hw2 rollout status deployment/inference --timeout=180s
kubectl --context docker-desktop -n mlops-hw2 get deploy,rs,pods,svc -o wide
kubectl --context docker-desktop -n mlops-hw2 describe deployment inference
kubectl --context docker-desktop -n mlops-hw2 get pods -l app=inference -o jsonpath='{range .items[*]}{.metadata.name}{"\t"}{.status.containerStatuses[0].imageID}{"\n"}{end}'
kubectl --context docker-desktop -n mlops-hw2 logs -l app=inference --prefix=true
kubectl --context docker-desktop -n mlops-hw2 get events --sort-by=.lastTimestamp
kubectl --context docker-desktop -n mlops-hw2 top pods
```

Создание namespace выполняется один раз. `imageID` может указывать digest платформенного manifest, а закреплённый в Deployment digest относится к общему multi-platform индексу; их не следует сравнивать как одинаковые значения. `kubectl top` работает только при доступном Metrics API и не устанавливает его автоматически. StorageClass на этом этапе проверяется только информационно; PVC не создаётся.

Проверка DNS из отдельного временного Pod (потребуется скачивание публичного образа BusyBox):

```bash
kubectl --context docker-desktop -n mlops-hw2 run dns-check --rm -i --restart=Never --image=busybox:1.36 -- nslookup inference.mlops-hw2.svc.cluster.local.
```

В одном терминале открыть туннель к Service:

```bash
kubectl --context docker-desktop -n mlops-hw2 port-forward service/inference 8080:8080
```

В другом терминале проверить метаданные и инференс:

```bash
curl -fsS http://127.0.0.1:8080/v2/models/mnist/versions/1.0.1
curl -fsS -H 'Content-Type: application/json' --data-binary @inference-request.json http://127.0.0.1:8080/v2/models/mnist/versions/1.0.1/infer
```

Ответ инференса содержит `model_name: mnist`, `model_version: 1.0.1` и выход `logits` формы `[1, 10]`. Туннель можно остановить Ctrl+C. При необходимости удалить только учебный namespace: `kubectl --context docker-desktop delete namespace mlops-hw2`.

## Результаты и ограничения

7 декабря 2026 манифесты применены в `mlops-hw2` локального кластера. Deployment и ReplicaSet показали 2/2 доступных реплики; оба Pod — Running и Ready, без перезапусков. При этом readinessProbe ещё не настроен: Kubernetes отмечает контейнер готовым после его запуска; успешные HTTP-проверки ниже отдельно подтверждают работу приложения. Фактический `imageID` обоих Pod содержит digest `sha256:900db660d060d1ddd3d484f95e8626bda59b85395cc11d77e761fd758ab1d40c`. В `describe deployment` подтверждены requests 250m/256Mi и limits 1 CPU/512Mi на Pod.

Service получил ClusterIP `10.110.225.96`, EndpointSlice содержал оба адреса Pod: `10.1.0.6` и `10.1.0.7`. Временный BusyBox Pod разрешил полное имя `inference.mlops-hw2.svc.cluster.local.` в этот ClusterIP. Первая попытка `nslookup inference` также показала правильный адрес, но BusyBox вернул ненулевой код из-за дополнительных поисковых запросов с NXDOMAIN; полное имя с завершающей точкой успешно завершилось с кодом 0.

Через `kubectl port-forward service/inference 18080:8080` проверены `/v2/health/live`, `/v2/health/ready`, версионные metadata и inference: все вернули HTTP 200. Metadata сообщила версию `1.0.1`, вход `[-1,1,28,28]` и выход `[-1,10]`; запрос из JSON вернул 10 значений logits. Логи обоих контейнеров подтверждают запуск Uvicorn, события — нормальное создание и запуск Pod; ошибок на момент проверки не обнаружено. После проверки временный Pod и port-forward удалены/остановлены; Deployment и Service оставлены в namespace для дальнейшей работы.

Metrics API недоступен: фактическое CPU/RAM не измерено, поэтому достаточность лимитов при нагрузке не подтверждена. Проверка проведена на локальном ARM64, а не на AMD64-кластере преподавателя. Файл `check.yaml` требует сверки с фактической схемой проверяющей системы, когда она будет доступна. Probes, ConfigMap, PVC, Job, HPA и дополнительные версии Deployment относятся к следующим этапам и здесь не создаются.
