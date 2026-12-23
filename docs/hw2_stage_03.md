# ДЗ2, этап 3: обновление, откат и HPA

Актуализация после получения официального чекера: `check.yaml` и `inference-request.json` находятся в корне, `k8s/` содержит только Kubernetes-манифесты. Схема используемых полей подтверждена принятием конфигурации чекером. Исторические ограничения формата ниже относятся к первому этапу подготовки.
## Обновление и откат

Deployment использует RollingUpdate с `maxSurge: 1` и `maxUnavailable: 0`: Kubernetes может добавить один Pod сверх желаемого числа и не должен намеренно уменьшать число доступных реплик. Это не гарантия отсутствия ошибок сети при завершении отдельных соединений.

7 декабря 2026 на Kubernetes Docker Desktop v1.34.1 (один ARM64-узел) выполнено обновление контейнера `inference` с образа `1.0.1@sha256:900db660d060d1ddd3d484f95e8626bda59b85395cc11d77e761fd758ab1d40c` до `2.0.1@sha256:35c8f8b5f43632c96eedc987948b8da5355c6011e33fcd11ea4eefbd4c20201d`. Обе новые готовые реплики независимо сообщили версию `2.0.1` и прочитали модель с `/models/model.onnx`, SHA-256 которой совпал с закреплённым. Затем `rollout undo` вернул образ 1.0.1; метаданные и хеш модели с PVC независимо проверены на обеих репликах. В истории rollout наблюдались ревизии 1, 2, 3, 5 и 6; после отката предыдущий ReplicaSet получил новую ревизию.

Параллельный временный Pod 150 секунд попеременно посылал metadata и inference на неверсионные пути через ClusterIP Service. Он записал 321 успешную metadata и 319 inference для 1.0.1, 94 metadata и 98 inference для 2.0.1, а также **6 ошибок `URLError`**. Тип детальной сетевой причины в этом эксперименте не сохранён; делать вывод о полностью бесшовном обновлении нельзя. Дополнительная диагностика нужна, если требуется строгое отсутствие ошибок. Генератор и его ConfigMap удалены.

Команды:

```bash
kubectl --context docker-desktop -n mlops-hw2 apply -f k8s/deployment.yaml
kubectl --context docker-desktop -n mlops-hw2 set image deployment/inference inference=ghcr.io/some-1-else/mlops-homeworks:2.0.1@sha256:35c8f8b5f43632c96eedc987948b8da5355c6011e33fcd11ea4eefbd4c20201d
kubectl --context docker-desktop -n mlops-hw2 rollout status deployment/inference
kubectl --context docker-desktop -n mlops-hw2 rollout history deployment/inference
kubectl --context docker-desktop -n mlops-hw2 rollout undo deployment/inference
kubectl --context docker-desktop -n mlops-hw2 rollout status deployment/inference
```

В шаблоне init-контейнер остаётся на 1.0.1: он только ждёт файл и не обслуживает инференс; версия сервиса определяется образом контейнера `inference`.

## Metrics Server

Metrics API изначально отсутствовал. В локальный кластер установлен официальный [Metrics Server v0.9.1](https://github.com/kubernetes-sigs/metrics-server/releases/tag/v0.9.1); [матрица совместимости](https://github.com/kubernetes-sigs/metrics-server#compatibility-matrix) указывает для 0.9.x Kubernetes 1.34+. SHA-256 официального `components.yaml`: `3c7f57cdbee0f57fb0259a150e8f6d6cb4f29d72d1aa5dce8803151dd6d4c2a1`. Это кластерный компонент, он не включён в сдаваемые namespace-манифесты.

В журнале первоначально была ошибка `x509: cannot validate certificate ... because it doesn't contain any IP SANs`: сертификат kubelet не подтверждал адрес `192.168.65.3`. Только для этого локального учебного кластера Metrics Server запущен с `--kubelet-insecure-tls`. Это отключает проверку сертификата kubelet и не подходит как рекомендация для production. После изменения APIService стал Available, `kubectl top nodes` и `kubectl top pods` заработали. Один из замеров узла: 5517m CPU и 4647Mi RAM; в среде одновременно работают и другие проекты, поэтому это не расход одного приложения.

```bash
# Только в своём локальном кластере и после проверки скачанного файла:
kubectl --context docker-desktop apply -f /tmp/mlops-metrics-server-v0.9.1.yaml
kubectl --context docker-desktop -n kube-system patch deployment metrics-server --type=json -p='[{"op":"add","path":"/spec/template/spec/containers/0/args/-","value":"--kubelet-insecure-tls"}]'
kubectl --context docker-desktop top nodes
kubectl --context docker-desktop -n mlops-hw2 top pods
```

Скачать проверяемый файл можно по адресу `https://github.com/kubernetes-sigs/metrics-server/releases/download/v0.9.1/components.yaml`, затем сверить приведённую выше сумму.

## HPA и эксперимент

`k8s/hpa.yaml` использует `autoscaling/v2`, целевой Deployment `inference`, минимум 2, максимум 3 реплики и целевое среднее 70% CPU **от requests** (250m на контейнер). Окно стабилизации уменьшения — 60 секунд: HPA учитывает предыдущие рекомендации, чтобы не уменьшать число реплик слишком быстро. Это окно не гарантирует завершение уменьшения ровно через 60 секунд: метрики и цикл контроллера обновляются периодически.

Временный отдельный Pod формировал batch 64 повторением данных существующего `inference-request.json` и десятью потоками отправлял реальные HTTP inference-запросы через Service. Никакой искусственной загрузки CPU внутри Pod приложения не выполнялось. При повторном эксперименте исходные две реплики потребляли 977m/170Mi и 972m/171Mi; HPA отобразил 389% от CPU request при цели 70% и событие `SuccessfulRescale: New size: 3`. Все три Pod стали Ready; новая реплика независимо вернула metadata версии 1.0.1 и корректный inference `[1,10]`. Позже три реплики потребляли 846m/166Mi, 899m/167Mi и 838m/168Mi. Последний журнал генератора перед остановкой: 945 успешных запросов, 0 ошибок; это накопленный промежуточный счётчик, не итоговая оценка пропускной способности.

После удаления генератора HPA самостоятельно уменьшает число реплик до двух. В первом запуске уже зафиксировано событие `SuccessfulRescale: New size: 2; reason: All metrics below target`; повторный запуск также завершился событием `New size: 2; reason: All metrics below target`; Deployment показал 2/2 готовых реплики. Никакой ручной `kubectl scale` не использовался. В эксперименте нагрузочный Pod и приложение делили узел с другими контейнерами; цифры не являются результатом изолированного нагрузочного теста.

HPA и Deployment совместно управляют одним полем количества реплик. При нагрузке проверен server-side dry-run `kubectl apply -f k8s/deployment.yaml`: текущее `.spec.replicas` было 3, а результат повторного применения — 2. Поэтому при активном HPA повторное применение манифеста может временно сбросить масштаб; HPA затем снова пересчитает его. Здесь `replicas: 2` оставлено ради явного начального требования. Само обновление образа не должно отключать HPA, но конкуренцию за число реплик следует учитывать.

## Чистое развёртывание

Все шесть манифестов (`configmap`, `pvc`, `job`, `deployment`, `service`, `hpa`) применены одной командой во временном namespace `mlops-hw2-final-test`. PVC Bound, Job Complete, Deployment достиг 2/2; HPA создан. При первом чтении его метрика ещё была `<unknown>`, что ожидаемо до появления метрик новых Pod и само по себе не подтверждает масштабирование в новом namespace. Проверка масштабирования выполнена в основном namespace. После проверки HPA получил метрику 2% и показал 2 реплики; временный namespace удалён.

Манифесты не содержат namespace, путей macOS или явного Docker Desktop StorageClass. PVC использует RWO: несколько Pod на одном узле могут использовать том, но на нескольких узлах подключение зависит от драйвера и топологии; multi-node не проверялся. `check.yaml` остаётся предварительным: точная схема проверяющей системы не предоставлена. База признаков и Secret не реализованы.
