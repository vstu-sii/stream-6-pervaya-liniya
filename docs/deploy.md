# Запуск и развёртывание заглушки

Из корня репозитория можно запустить заглушку напрямую командой `python -m app.server`. Страница доступна на `http://127.0.0.1:8000/`, проверка состояния — на `http://127.0.0.1:8000/health`.

Для запуска контейнера установите Docker с Compose. Сервис по умолчанию открывается на порту 8000 на вашем компьютере. Если порт занят, скопируйте `.env.example` в `.env` и задайте другой `APP_PORT`.

```powershell
docker compose -f compose.dev.yml up --build --wait
```

Чтобы остановить контейнер, запустите `docker compose -f compose.dev.yml down`.

## Локальная проверка Compose

29 ноября 2026 года в Docker Desktop проверили запуск с Docker Engine 29.1.3 и Docker Compose v5.0.1. Команда `docker compose -f compose.dev.yml up --build --wait` собрала образ и запустила сервис `app`. Контейнер перешёл в состояние `healthy`.

| Адрес | Фактический результат |
|---|---|
| `http://127.0.0.1:8000/` | HTTP 200, заголовок страницы «Первая линия» |
| `http://127.0.0.1:8000/health` | HTTP 200, ответ `{"status":"ok"}` |

Временный контейнер и сеть остановили и удалили штатной командой Compose после проверки.

## Публичная заглушка

Заглушка развёрнута на Render из коммита `8d39a2c` ветки `lab1-solo-initiation`. В настройках сервиса выбраны источник Public Git Repository, среда Docker, корневой `Dockerfile` и тариф Free. Render направляет запросы на `PORT=8000` и проверяет состояние по `/health`. При изменении кода приложения нужно запустить новый деплой вручную. [Настройки веб-сервиса Render](https://render.com/docs/web-services) · [Первый деплой](https://dashboard.render.com/web/srv-dc9vg13rjlhs738b8tpg/deploys/dep-dc9vg1jrjlhs738b8uu0)

5 декабря 2026 года оба адреса проверили внешними HTTPS-запросами без авторизации.

| Адрес | Фактический результат |
|---|---|
| [Публичная страница](https://stream-6-pervaya-liniya.onrender.com/) | HTTP 200, заголовок «Первая линия» |
| [Проверка состояния](https://stream-6-pervaya-liniya.onrender.com/health) | HTTP 200, ответ `{"status":"ok"}` |

После простоя бесплатный сервис может запускаться около минуты. [Ограничения тарифа Free](https://render.com/docs/free#spinning-down-on-idle)
