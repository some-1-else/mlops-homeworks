# ДЗ2, этап 2: конфигурация, хранение модели и проверки

Актуализация после получения официального чекера: `check.yaml` и `inference-request.json` находятся в корне, `k8s/` содержит только Kubernetes-манифесты. Схема используемых полей подтверждена принятием конфигурации чекером. Исторические ограничения формата ниже относятся к первому этапу подготовки.
## Как устроено

Сервис ДЗ1 и его образ не менялись. ConfigMap `inference-config` содержит `MODEL_NAME=mnist` и `MODEL_PATH=/models/model.onnx`. Deployment передаёт их контейнеру как переменные окружения. В отличие от файлов ConfigMap, переменные окружения уже запущенного процесса автоматически не обновляются: после изменения ConfigMap требуется перезапуск Pod, например `kubectl rollout restart deployment/inference`.

PVC `inference-data` запрашивает 256 MiB с режимом ReadWriteOnce. StorageClass в манифесте не указан: кластер выбирает класс по умолчанию. В локальном Docker Desktop это `hostpath`. **PV** — предоставленный кластером том; **PVC** — запрос приложения на хранилище; **StorageClass** определяет способ автоматического создания PV. Если в проверяющем кластере нет класса по умолчанию или подходящего RWO-тома, PVC сам не перейдёт в Bound; потребуется подходящее хранилище со стороны администратора.

Job `model-download` использует тот же публичный образ, закреплённый по digest, и стандартную библиотеку Python. Он скачивает `model.onnx` с Hugging Face по ревизии `e73e9bcbe06d7521a044e93f7b799b5b03ecf2bd`, проверяет SHA-256 `be9a4f4b24d53079e4a69e36e42fad89df1b307535582c03fa617ef4ee90eb71`, и только затем атомарно переименовывает временный файл на томе в `/models/model.onnx`. Файл имеет права 0644. Если файл уже есть и его хеш верен, загрузка пропускается. Job работает без root как UID/GID 10001, а `fsGroup: 10001` позволяет писать в том при поддержке используемого типа тома. Сеть и доступность Hugging Face нужны для первой загрузки; образ приложения уже содержит модель, но здесь она не используется как запасной вариант.

Job монтирует PVC для записи; оба Pod сервиса и их init-контейнеры — только для чтения. Init-контейнер ожидает появления файла, поэтому манифесты можно подать вместе: приложение не стартует до появления файла. После этого само приложение проверяет SHA-256 и сигнатуру при запуске. Если загрузка Job не удалась, init-контейнер продолжит ожидание, пока причина не будет исправлена; если уже присутствует повреждённый файл, приложение откажется стартовать. Повторный запуск Job проверит и при необходимости заменит файл.

**ReadWriteOnce не означает один Pod:** он ограничивает подключение тома одним узлом; несколько Pod на этом узле могут им пользоваться. На многоузловом кластере размещение обоих Pod и Job на разных узлах может вызвать ошибки подключения RWO или невозможность размещения. Доступность тома зависит от драйвера и топологии; локальная проверка на одном узле не доказывает работу на нескольких. Для настоящего многоузлового развёртывания необходимо подходящее общее хранилище или согласованное размещение Pod, но отдельные системы хранения здесь не устанавливаются.

## Проверки готовности

`readinessProbe` опрашивает `/v2/health/ready` каждые 5 секунд. Пока проверка не проходит, Pod не получает обычный трафик Service. `livenessProbe` обращается к `/v2/health/live`, начиная через 15 секунд и далее каждые 10 секунд; три последовательные ошибки приводят к перезапуску контейнера. Специальная startupProbe не добавлена: ожидание файла вынесено в init-контейнер, а liveness имеет запас на запуск. При более медленном окружении параметры следует пересмотреть по измерениям. Во время проверенного запуска readiness несколько раз вернула connection refused до старта Uvicorn; затем Pod стали Ready — это ожидаемое временное состояние, но не измерение максимального времени запуска.

## Воспроизведение

Используйте только свой локальный контекст и выполняйте команды из корня проекта. Namespace создаётся отдельно: в манифестах его нет, поэтому их можно применить во временном namespace преподавателя.

```bash
kubectl config get-contexts
kubectl --context docker-desktop get nodes
kubectl --context docker-desktop get storageclass
kubectl --context docker-desktop create namespace mlops-hw2
kubectl --context docker-desktop -n mlops-hw2 apply \
  -f k8s/configmap.yaml -f k8s/pvc.yaml -f k8s/job.yaml \
  -f k8s/deployment.yaml -f k8s/service.yaml
kubectl --context docker-desktop -n mlops-hw2 wait --for=condition=complete job/model-download --timeout=180s
kubectl --context docker-desktop -n mlops-hw2 rollout status deployment/inference --timeout=180s
kubectl --context docker-desktop -n mlops-hw2 get pvc,pods,job,svc
kubectl --context docker-desktop -n mlops-hw2 logs job/model-download
kubectl --context docker-desktop -n mlops-hw2 get events --sort-by=.lastTimestamp
```

Namespace создаётся один раз. Job — одноразовый объект: для повторного запуска после успешного выполнения можно удалить **только Job**, затем снова применить `k8s/job.yaml`; PVC удалять не нужно. Если SHA-256 уже совпадает, журнал покажет `Verified model already exists; download skipped`.

Проверка DNS и HTTP:

```bash
kubectl --context docker-desktop -n mlops-hw2 run dns-check --rm -i --restart=Never --image=busybox:1.36 -- nslookup inference.mlops-hw2.svc.cluster.local.
kubectl --context docker-desktop -n mlops-hw2 port-forward service/inference 8080:8080
```

В другом терминале:

```bash
curl -fsS http://127.0.0.1:8080/v2/models/mnist/versions/1.0.1
curl -fsS -H 'Content-Type: application/json' --data-binary @inference-request.json http://127.0.0.1:8080/v2/models/mnist/versions/1.0.1/infer
```

Проверка настройки имени и восстановление исходного значения:

```bash
kubectl --context docker-desktop -n mlops-hw2 patch configmap inference-config --type merge -p '{"data":{"MODEL_NAME":"digits"}}'
kubectl --context docker-desktop -n mlops-hw2 rollout restart deployment/inference
kubectl --context docker-desktop -n mlops-hw2 rollout status deployment/inference --timeout=180s
# Проверить /v2/models/digits и /v2/models/digits/infer, используя тот же JSON.
kubectl --context docker-desktop -n mlops-hw2 apply -f k8s/configmap.yaml
kubectl --context docker-desktop -n mlops-hw2 rollout restart deployment/inference
kubectl --context docker-desktop -n mlops-hw2 rollout status deployment/inference --timeout=180s
```

Удаление namespace также удаляет его PVC; при локальной политике `hostpath` Delete это удаляет и соответствующий том. Не выполняйте это, если данные нужно сохранить.

## Фактические результаты 7 декабря 2026

- Локальный Kubernetes v1.34.1, один ARM64-узел Ready; default StorageClass `hostpath`, PVC Bound на 256 MiB. Образ 1.0.1 закреплён по `sha256:900db660d060d1ddd3d484f95e8626bda59b85395cc11d77e761fd758ab1d40c`. Две реплики готовы; requests 250m/256Mi и limits 1 CPU/512Mi сохранены.
- Job завершился успешно за 17 секунд и записал модель с ожидаемым SHA-256. В каждой реплике независимо проверены UID 10001, путь `/models/model.onnx`, хеш, metadata и inference. Попытка открыть этот файл на запись завершилась `EROFS` — файловая система смонтирована только для чтения.
- Изменено имя на `digits`, Deployment перезапущен; обе реплики независимо вернули metadata и inference с именем `digits`. Затем конфигурация восстановлена на `mnist` и Deployment перезапущен. При первой попытке автоматической проверки после rollout одна завершающаяся старая реплика ещё присутствовала в списке, из-за чего `kubectl exec` вернул ошибку потока; повторная проверка стабильных новых Pod прошла.
- Один Pod удалён: ReplicaSet создал новый, снова получены две готовые реплики. Новый Pod прочитал модель с PVC с ожидаемым хешем; исходный Job оставался завершённым и повторно не запускался.
- DNS из отдельного BusyBox Pod разрешил `inference.mlops-hw2.svc.cluster.local.`; через Service и port-forward metadata и inference для `mnist` вернули успешный ответ, выход `[1,10]`.
- В отдельном временном namespace `mlops-hw2-test` все пять манифестов применены одной командой: PVC стал Bound, Job завершился и Deployment достиг 2/2. Затем Job был удалён и создан заново: он обнаружил корректную модель и явно сообщил, что загрузка пропущена. Временный namespace и его PVC после проверки удалены.

## Оставшиеся ограничения

Произвольные обязательные поля `check.yaml` не добавлены: известны только HTTP, порт и путь к примеру; фактическая схема проверяющей системы не предоставлена. Проверка проведена на локальном одновузловом ARM64-кластере; работа RWO между разными узлами и на другом драйвере хранения не проверена. Официальное условие и схема автоматической проверки ДЗ2 в переписке не приведены, поэтому полный формальный зачёт требований преподавателя не подтверждён. Metrics Server, HPA, обновление версии, откат и база признаков здесь не реализованы.
