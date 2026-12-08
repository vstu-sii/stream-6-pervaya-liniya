import json
import unittest
from pathlib import Path

from app.triage import TOPICS, select_source
from ml.models.draft_details import draft_details


ANSWERABLE = (
    ("Как для роли SM добавить разрешение на создание индексов?", "role-index-create"),
    ("Нужно дать оператору право заводить новые индексы", "role-index-create"),
    ("Каким разрешением позволить роли создавать индексы с префиксом audit_?", "role-index-create"),
    ("Роли нужно только читать данные из индекса audit. Какие права выдать?", "role-index-read"),
    ("Разрешить аналитику поиск по индексам test_ через его роль", "role-index-read"),
    ("Куда привязать пользователя к роли аналитика?", "role-assign"),
    ("Где добавить backend-роль в список назначенных пользователей?", "role-assign"),
    ("Нужно создать новую роль для первой линии", "role-create"),
    ("Как открыть доступ на чтение к дашборду для роли?", "dashboard-access"),
    ("Настроить право на редактирование дашборда для группы оператора", "dashboard-access"),
    ("Где посмотреть историю поисковых запросов?", "search-history"),
    ("Как повторить ранее выполненный запрос?", "search-history"),
    ("Как в выдаче поиска вывести события от новых к старым?", "search-sort"),
    ("Отсортировать события поиска по полю timestamp по убыванию", "search-sort"),
    ("Как в SML получить первые 20 строк запроса?", "search-limit"),
    ("Как ограничить выдачу поиска десятью строками?", "search-limit"),
    ("Как в результатах поиска оставить только столбец action.code?", "search-fields"),
    ("Чем оставить в результатах только колонку action.code и убрать остальные столбцы?", "search-fields"),
    ("Есть итоги агрегации по сервисам. Как убрать группы с нулевым числом событий, если вычисленное поле называется event_count?", "search-where"),
    ("как выполнить запрос за 24 часа?", "search-period"),
    ("Как запустить запрос в поиске за последние 24 часа?", "search-period"),
    ("Как посмотреть события за сутки?", "search-period"),
    ("Поиск за последние 30 минут", "search-period"),
    ("Как запустить запрос за прошлую неделю?", "search-period"),
    ("Как посмотреть события за три часа?", "search-period"),
    ("Как в разделе «Поиск» задать интервал для запроса?", "search-period"),
    ("Как посмотреть события за вчера?", "search-period"),
    ("Как запустить поиск за 24ч?", "search-period"),
    ("Как отсортировать события поиска по времени за сутки?", "search-sort"),
    ("Где посмотреть историю поисковых запросов за вчера?", "search-history"),
    ("Как на дашборде поменять период на последние 24 часа?", "dashboard-period"),
)

NEEDS_SPECIALIST = (
    "Почему с ролью SM при создании индекса возвращается 403?",
    "Как выяснить, почему после назначения роли пользователь не видит индекс?",
    "Кто имеет доступ к нашему закрытому дашборду?",
    "Подскажите, когда истекает лицензия на наш кластер?",
    "Как дать роли разрешение на создание шаблонов индексов?",
    "Как разрешить ролью создание индекса и как назначить себе роль?",
    "Где посмотреть, какой запрос выполнял вчера коллега с закрытой учёткой?",
    "Как оставить только столбец action.code в Excel?",
    "Настроить индексы",
    "Почему запрос за последние 24 часа падает с ошибкой?",
    "В поиске запрос за сутки не выполняется. Как запустить его за последние 24 часа?",
    "Как выполнить запрос за 24 часа? При запуске он зависает.",
    "Поиск за последние сутки возвращает пустую выдачу. Как посмотреть события за сутки?",
    "Как запустить поиск за сутки, если при запуске таймаут?",
    "Как посмотреть длительность выполнения запроса за сутки?",
    "Как посмотреть события за сутки и как настроить уведомления?",
    "За сутки",
)


class SourceSelectionTests(unittest.TestCase):
    def test_selects_notes_for_everyday_paraphrases(self):
        for ticket, source in ANSWERABLE:
            with self.subTest(ticket=ticket):
                self.assertEqual(select_source(ticket), (TOPICS[source][0], source))

    def test_ambiguous_incident_and_uncovered_operation_have_no_source(self):
        for ticket in NEEDS_SPECIALIST:
            with self.subTest(ticket=ticket):
                self.assertIsNone(select_source(ticket)[1])

    def test_explicit_hour_windows_keep_the_requested_duration_in_the_draft(self):
        for ticket in (
            "как выполнить запрос за 24 часа?",
            "Как посмотреть события за сутки?",
            "Как запустить поиск за 24ч?",
        ):
            with self.subTest(ticket=ticket):
                details = draft_details(ticket, "search-period", "Выберите интервал и нажмите «Обновить».")
                self.assertIn("24 часа назад", details.excerpt)
                self.assertTrue(details.accepts(details.excerpt))
                self.assertFalse(details.accepts(details.excerpt.replace("24 часа", "2 часа")))

    def test_each_search_profile_points_to_a_documented_note(self):
        path = Path(__file__).resolve().parents[1] / "data/knowledge/lab3.jsonl"
        notes = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        self.assertCountEqual([note["id"] for note in notes], TOPICS)
