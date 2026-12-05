// Синтетические заявки из data/golden/lab1.jsonl. Для SM-001 имитируется сбой генератора.
const samples = [
  {
    id: "SM-006",
    input: "Открываю дашборд и вижу данные за сутки. Где поменять период для его панелей?",
    category: "Дашборды",
    action: "Проверить готовый черновик",
    reason: "Сверьте черновик со статьёй, при необходимости поправьте и сохраните. Карточка появится в очереди «Первая линия».",
    source: ["Визуализация данных · Работа с дашбордами", "https://docs.smartmonitor.ru/docs/getting-started/visualizations/#работа-с-дашбордами"],
    noteLabel: "Черновик ответа",
    note: "Используйте временной фильтр в левом верхнем углу дашборда. Он задаёт период для запросов панелей, которые используют этот фильтр.",
    queue: "Первая линия",
  },
  {
    id: "SM-008",
    input: "Со вчерашнего вечера поиск по нашему источнику ничего не показывает. Что именно сломалось? Запроса и времени у меня под рукой нет.",
    category: "Поиск",
    action: "Передать специалисту",
    reason: "Для диагностики не хватает сведений. Подтверждённого источника для ответа нет.",
    noteLabel: "Комментарий для специалиста",
    note: "Для диагностики нужны текст запроса, выбранный интервал и название источника данных.",
    queue: "Специалист",
  },
  {
    id: "SM-001",
    input: "Надо посмотреть события за последние два часа. Где задать этот период перед запуском запроса?",
    category: "Поиск",
    action: "Разобрать вручную на первой линии",
    reason: "Генератор не ответил вовремя. Запишите, что сделать дальше. После сохранения заявка останется на первой линии в списке «Ручной разбор».",
    source: ["Поиск · Относительный интервал", "https://docs.smartmonitor.ru/docs/data/search/timeranges/usingtimeranges/#относительный-интервал"],
    noteLabel: "Следующий шаг для оператора",
    note: "",
    queue: "Ручной разбор",
  },
];

const requestForm = document.querySelector("#request-form");
const request = document.querySelector("#request");
const requestMessage = document.querySelector("#request-message");
const sampleButtons = document.querySelectorAll("[data-sample]");
const resultForm = document.querySelector("#result-form");
const resultEmpty = document.querySelector("#result-empty");
const note = document.querySelector("#note");
const sourceRow = document.querySelector("#source-row");
const sourceLink = document.querySelector("#source");
const queueStatus = document.querySelector("#queue-status");
const queueItems = document.querySelector("#queue-items");
let currentSample = null;

function normalize(text) {
  return text.trim().replace(/\s+/gu, " ");
}

function refreshRequest() {
  currentSample = null;
  resultForm.hidden = true;
  resultEmpty.hidden = false;
  requestMessage.hidden = true;
  const text = normalize(request.value);
  for (const button of sampleButtons) {
    const sample = samples.find((item) => item.id === button.dataset.sample);
    button.setAttribute("aria-pressed", String(sample.input === text));
  }
}

for (const button of sampleButtons) {
  button.addEventListener("click", () => {
    const sample = samples.find((item) => item.id === button.dataset.sample);
    request.value = sample.input;
    refreshRequest();
    request.focus();
  });
}
request.addEventListener("input", refreshRequest);

requestForm.addEventListener("submit", (event) => {
  event.preventDefault();
  const sample = samples.find((item) => item.input === normalize(request.value));
  if (!sample) {
    requestMessage.textContent = "Для прогона выберите одну из трёх учебных заявок.";
    requestMessage.hidden = false;
    return;
  }

  currentSample = sample;
  document.querySelector("#category").textContent = sample.category;
  document.querySelector("#action").textContent = sample.action;
  document.querySelector("#reason").textContent = sample.reason;
  if (sample.source) {
    const [label, url] = sample.source;
    sourceLink.textContent = label;
    sourceLink.href = url;
  } else {
    sourceLink.removeAttribute("href");
    sourceLink.textContent = "";
  }
  sourceRow.hidden = !sample.source;
  document.querySelector("#note-label").textContent = sample.noteLabel;
  note.value = sample.note;
  note.setCustomValidity("");
  resultEmpty.hidden = true;
  resultForm.hidden = false;
  document.querySelector("#result-heading").focus();
});

note.addEventListener("input", () => note.setCustomValidity(""));

resultForm.addEventListener("submit", (event) => {
  event.preventDefault();
  if (!currentSample) return;

  const text = note.value.trim();
  if (!text) {
    note.setCustomValidity("Заполните поле перед сохранением.");
    note.reportValidity();
    return;
  }

  const card = document.createElement("li");
  const title = document.createElement("strong");
  title.textContent = `${currentSample.id} · ${currentSample.queue}`;
  const input = document.createElement("p");
  input.textContent = request.value.trim();
  const comment = document.createElement("p");
  comment.className = "saved-note";
  comment.textContent = text;
  card.append(title, input, comment);
  if (currentSample.source) {
    const [label, url] = currentSample.source;
    const link = document.createElement("a");
    link.textContent = label;
    link.href = url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    card.append(link);
  }
  queueItems.prepend(card);
  queueItems.hidden = false;
  queueStatus.textContent = `Заявка ${currentSample.id} сохранена. Очередь: ${currentSample.queue}.`;
  requestForm.reset();
  refreshRequest();
  request.focus();
});
