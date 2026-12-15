# Первая линия

2026, 6 курс · Первая линия

Учебный проект СИИ по теме БЗ17 «Разбор обращений в поддержку». Помощник разбирает справочные вопросы о поиске, дашбордах и типовых настройках доступа в Smart Monitor. Оператор проверяет предложенное решение и сохраняет его в учебной очереди.

## Лабораторная № 1

- [Публичная заглушка «Первая линия»](https://stream-6-pervaya-liniya.onrender.com/)
- [Материалы](course/lab1.md) и [карта критериев](course/criteria.md)
- [Черновик требований и замеров](docs/prd.md)
- [План эталонного набора](docs/quality/golden-dataset-plan.md)
- [Первые 10 вымышленных обращений](data/golden/lab1.jsonl)
- [Первый эксперимент по поиску источников](docs/experiments/lab1.md)
- [Первый эксперимент по генерации ответа](docs/experiments/lab1-generation.md)
- [Сравнение двух генераторов](docs/experiments/lab1-generation-comparison.md)
- [Архитектурное решение ADR-001](docs/adr/ADR-001.md) и [рассказ для приёмки](docs/lab1-defense.md)
- [Черновик критериев готовности лабы № 2](docs/quality/lab2-dod-draft.md)
- [Запуск и развёртывание заглушки](docs/deploy.md)

## Лабораторная № 2

- [Сценарии оператора и диаграмма](docs/use-cases/README.md)
- [Границы MVP и вехи](docs/roadmap.md)
- [Прототип интерфейса и инструкция прогона](frontend/prototype/README.md)
- [Архитектура MVP и проверка каркаса](docs/architecture/README.md)
- [Эксперимент по источникам и моделям](docs/experiments/lab2.md)
- [Эталонный набор v1](docs/quality/golden-dataset/README.md)
- [Критерии готовности](docs/quality/dod.md), [тест-план](docs/quality/test-plan.md) и [модель угроз](docs/quality/threat-model.md)

## Лабораторная № 3

[Публичный MVP «Первая линия»](https://pervaya-liniya.tail05a295.ts.net/) · По этому адресу сейчас работает [релиз для Demo Day](#demo-day).

Рабочий сценарий связывает [форму](frontend/index.html), [API](api/openapi.yaml), [генератор черновика](ml/models/baseline.py) и [хранилище SQLite](database/schema.sql). Заявка появляется в очереди после подтверждения оператором. При правке текста нужен новый разбор. Кнопка «Не сохранять» возвращает к вводу.

Для прогона с Qwen вставьте «Открываю дашборд и вижу данные за сутки. Где поменять период для его панелей?». Сверьте черновик со статьёй, подтвердите и обновите страницу. Карточка останется в очереди «Первая линия». При отсутствии подтверждённого источника можно сохранить комментарий специалисту. При сбое Qwen найденная ссылка остаётся в ручном разборе. [Запуск Qwen и результаты проверки](docs/experiments/lab3.md)

Для проверки подбора по ролям вставьте «Как для роли SM добавить разрешение на создание индексов?». Приложение покажет инструкцию с `indices:admin/create` и ссылкой на статью о разрешениях индексов. [Как подбирается статья](docs/experiments/lab3.md#подбор-статьи)

[Оценка и разбор ошибок](docs/quality/eval-report-1.md) · [Ноутбук эксперимента](docs/experiments/lab3.ipynb) · [Эталонный набор v3](docs/quality/golden-dataset/README.md#эталонный-набор-v3) · [Регрессионная проверка в CI](.github/workflows/evals.yml)

[Что показал прототип](docs/prd.md#что-показал-прототип) · [Итоги прогона и план спринта 4](docs/iteration-notes.md)

[Проверка публичного стенда и конфигурация HTTPS для отдельного сервера](docs/deploy-lab3.md) · [Отчёт об агентной разработке](docs/agent-workflow.md)

## Лабораторная № 4

[Границы MVP к Demo Day](docs/mvp-scope.md) · [Burndown спринта](docs/burndown.md) · [Исходный замер подбора статей](docs/experiments/lab4.md) · [Запуск staging, выкатка и откат](docs/environments.md) · [Контракт поиска утверждённого фрагмента](ml/tools/README.md)

[Требования v3](docs/prd.md) · [Приёмка инкрементов и сверка критериев](docs/acceptance.md)

[Автовыкладка из main и локальная репетиция](docs/deploy-lab4.md)

[Полная регрессия и пороги CI](docs/quality/test-plan.md#пороги-лабы--4) · [Сравнение промптов A и B](docs/experiments/lab4.md#сравнение-промптов-a-и-b) · [Проверка защиты staging](docs/quality/security-report-1.md) · [Проверка доработок](docs/quality/security-report-2.md)

[Отчёт по стоимости](docs/ml-cost.md) · [Изменения AI-части](docs/ml-changes.md)

## Лабораторная № 5

[Отчёт по качеству](docs/quality/final-quality-report.md) · [Финальные метрики AI](docs/ml-final-metrics.md) · [Воспроизведение AI-части](docs/ml-documentation.md) · [Ноутбук сравнения с пилотом](docs/experiments/lab5.ipynb)

[Итоговая приёмка лабы № 5](docs/acceptance.md#итоговая-приёмка-лабы--5) · [Замер North Star](docs/north-star.md) · [Нарратив Demo Day](docs/demo-narrative.md)

[Нагрузочный тест](docs/load-testing.md) · [Надёжность и доступность](docs/reliability.md)

## Demo Day

[Публичный стенд](https://pervaya-liniya.tail05a295.ts.net/) · [Проверка доступности](https://pervaya-liniya.tail05a295.ts.net/health) · [Релиз lab5-v1.0.0](https://github.com/vstu-sii/stream-6-pervaya-liniya/tree/lab5-v1.0.0) (`f0b31b1`)

Для показа нужен вход под тестовым оператором. Очередь содержит только учебные заявки. Стенд работает через Tailscale Funnel, пока на компьютере запущены приложение и локальная Qwen. Проверка доступности открывается без входа и проверяет только приложение.

[Презентация](docs/demo/presentation.pdf) · [Видеодемонстрация](https://youtu.be/hosRSt_5WMo) · [Сценарий](docs/demo/scenario.md) · [Результаты прогона](docs/demo-run.md) · [План Б](docs/demo/plan-b.md)

[Версия для показа](docs/demo-run.md#версия-для-показа) · [Демо-данные и сброс очереди](scripts/demo-seed/README.md) · [Три сценария](docs/demo/ai-cases.md) · [Прогон через API](docs/experiments/lab6.ipynb)

[Как работает помощник](docs/demo/ai-block.md) · [Метрики и ограничения](docs/demo/trust-block.md) · [Проверка защиты](docs/demo/redteam-check.md) · [Проверки релиза](docs/demo-run.md#quality-gates-на-версии-показа)

## Локальный запуск

Из корня репозитория запустите приложение и Qwen через Docker Compose.

```powershell
docker compose up -d --build --wait --wait-timeout 420
```

Откройте `http://127.0.0.1:8000/`. При первом запуске контейнер генератора скачивает около 1,1 ГБ весов Qwen2.5 1.5B Q4_K_M и сверяет SHA-256. Веса остаются в томе `qwen_models`. Генерация работает на CPU.

SQLite и трассы хранятся в томе `app_data`. Обычная остановка через `docker compose down` сохраняет оба тома. Если порт 8000 занят, задайте другой `APP_PORT` в `.env` по [примеру](.env.example). Для запуска без Docker используйте [инструкцию по запуску llama.cpp на CPU](docs/experiments/lab3.md#запуск-на-cpu).

Проверки на Python 3.12 охватывают карту критериев, эталонный набор и работу API. Исходники находятся в `app/` и `frontend/`, тесты — в `tests/`.

```powershell
python scripts/check_course_files.py
python -X utf8 scripts/lab2_experiment.py validate
python -m unittest discover -s tests
python -X utf8 tests/evals/lab3_ci.py --output .local/lab3-eval-report.json
```
