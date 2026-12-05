# Первая линия

2026, 6 курс · Первая линия

Учебный проект СИИ по теме БЗ17 «Разбор обращений в поддержку». Помощник разбирает текстовые вопросы о поиске и дашбордах Smart Monitor. Оператор проверяет предложенное решение и сохраняет его в учебной очереди.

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

## Локальный запуск

Из корня репозитория запустите:

```powershell
docker compose up -d
```

Откройте `http://127.0.0.1:8000/`. Приложение показывает заглушку и отвечает на `/health`. Код находится в `app/`, проверки — в `tests/`, задания и подтверждения — в `course/` и `docs/`.

Следующие команды проверяют структуру карты, набор заявок и HTTP-ответы заглушки. Они проверены на Python 3.12.

```powershell
python scripts/check_course_files.py
python -m unittest discover -s tests
```
