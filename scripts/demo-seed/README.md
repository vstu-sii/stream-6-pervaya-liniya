# Демо-очередь «Первой линии»

Стартовый набор содержит по одной синтетической карточке в очередях «Первая линия», «Специалист» и «Ручной разбор». Карточки отличаются от заявок, которые оператор разыгрывает по [сценарию](../../docs/demo/scenario.md). [Исходные данные](cards.json) · [Требования к демо](https://sii.sergeivolchkov.ru/labs/lab6#done)

Из корня репозитория подготовьте [файл пароля тестового оператора](../../docs/environments.md#запуск-staging) и запустите демо-staging. Он открывается на `http://127.0.0.1:18082/` и использует отдельный Compose-проект с базой `demo-queue.sqlite3`.

```powershell
docker compose -f compose.dev.yml -f compose.staging.yml -f scripts/demo-seed/compose.yml up -d --build --wait --wait-timeout 420
```

Для первого наполнения и перед каждой репетицией выполните одну команду:

```powershell
docker compose -f compose.dev.yml -f compose.staging.yml -f scripts/demo-seed/compose.yml exec -T app python /opt/demo-seed/reset.py
```

Сброс заменяет анализы и подтверждённые решения в демо-базе тремя стартовыми карточками за одну транзакцию. Каталог источников остаётся прежним. Обновите страницу после сброса. [Результаты прогона и сверки очереди](../../docs/demo-run.md)
