const byId = id => document.getElementById(id);
const requestForm = byId("request-form");
const request = byId("request");
const requestMessage = byId("request-message");
const analyzeButton = byId("analyze");
const analyzeActions = byId("analyze-actions");
const workspace = byId("workspace");
const composer = byId("composer");
const result = byId("result");
const resultForm = byId("result-form");
const resultMessage = byId("result-message");
const confirmButton = byId("confirm");
const discardButton = byId("discard");
const note = byId("note");
const examples = byId("examples");
const queueStatus = byId("queue-status");
const queueItems = byId("queue-items");
const queueSearch = byId("queue-search");
const filters = [...document.querySelectorAll("#queue-filters button")];
const refreshButton = byId("refresh-queue");
const savedPanel = byId("saved-panel");

const categories = { search: "Поиск", dashboards: "Дашборды", access: "Роли и доступ", out_of_scope: "Другая тема" };
const queueNames = { first_line: "Первая линия", specialist: "Специалист", manual_review: "Ручной разбор" };
const outcomes = {
  draft_reply: {
    queue: "first_line",
    heading: "Черновик готов к проверке",
    label: "Текст ответа",
    savedLabel: "Сохранённый ответ",
    action: "Сохранить ответ",
    placeholder: "Отредактируйте черновик ответа",
  },
  escalate: {
    queue: "specialist",
    heading: "Нужен специалист",
    label: "Комментарий для специалиста",
    savedLabel: "Комментарий для специалиста",
    action: "Передать специалисту",
    placeholder: "Укажите, какие данные нужно уточнить для диагностики",
  },
  manual_review: {
    queue: "manual_review",
    heading: "Нужен ручной разбор",
    label: "Следующий шаг на первой линии",
    savedLabel: "Следующий шаг на первой линии",
    action: "Сохранить на ручной разбор",
    placeholder: "Запишите, что оператору нужно проверить или сделать вручную",
  },
};
const exampleTexts = {
  dashboard: "Открываю дашборд и вижу данные за сутки. Где поменять период для его панелей?",
  incident: "Со вчерашнего вечера поиск по нашему источнику ничего не показывает. Что именно сломалось? Запроса и времени у меня под рукой нет.",
  search: "Надо посмотреть события за последние два часа. Где задать этот период перед запуском запроса?",
};
const dateTime = new Intl.DateTimeFormat("ru-RU", {
  day: "numeric", month: "short", hour: "2-digit", minute: "2-digit",
});
const fullDateTime = new Intl.DateTimeFormat("ru-RU", {
  day: "numeric", month: "long", year: "numeric", hour: "2-digit", minute: "2-digit",
});
const queueLimit = 100;

let analysisId = null;
let requestVersion = 0;
let queueVersion = 0;
let analyzing = false;
let saving = false;
let activeId = null;
let activeFilter = "all";
let decisions = [];
let queueError = "";
let workspaceTouched = false;

function node(tag, className, value) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (value !== undefined) element.textContent = value;
  return element;
}

async function api(path, method = "GET", data) {
  const options = { method };
  if (data !== undefined) {
    options.headers = { "Content-Type": "application/json" };
    options.body = JSON.stringify(data);
  }
  const response = await fetch(`/api/v1${path}`, options).catch(() => {
    throw new Error("Нет связи с приложением. Повторите попытку.");
  });
  const payload = await response.json().catch(() => null);
  if (!response.ok || payload === null) {
    throw new Error(payload?.message || "Приложение не смогло обработать запрос.");
  }
  return payload;
}

function setMessage(element, message, isError = false) {
  element.textContent = message;
  element.classList.toggle("error", isError);
}

function showSource(row, container, source) {
  container.replaceChildren();
  row.hidden = !source;
  if (!source) return;
  const link = node("a", "", source.title);
  link.href = source.url;
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  container.append(link);
}

function showQueueName(element, queue) {
  element.className = `pill ${queue}`;
  element.textContent = queueNames[queue];
}

function shortId(id) {
  return `#${id.slice(0, 8).toUpperCase()}`;
}

function updateSelectedCard() {
  for (const button of queueItems.querySelectorAll("button")) {
    if (button.dataset.id === activeId) button.setAttribute("aria-current", "true");
    else button.removeAttribute("aria-current");
  }
}

function openComposer() {
  workspaceTouched = true;
  activeId = null;
  savedPanel.hidden = true;
  composer.hidden = false;
  workspace.dataset.view = "ticket";
  updateSelectedCard();
  (request.disabled ? byId("composer-heading") : request).focus();
}

function openSaved(decision, focus = true) {
  activeId = decision.analysis_id;
  const heading = byId("saved-heading");
  heading.textContent = `Заявка ${shortId(activeId)}`;
  heading.title = activeId;
  showQueueName(byId("saved-queue"), decision.queue);
  byId("saved-category").textContent = categories[decision.category];
  const time = byId("saved-time");
  time.dateTime = decision.confirmed_at;
  time.textContent = fullDateTime.format(new Date(decision.confirmed_at));
  byId("saved-ticket").textContent = decision.ticket_text;
  byId("saved-note-heading").textContent = outcomes[decision.outcome].savedLabel;
  byId("saved-note").textContent = decision.note;
  showSource(byId("saved-source-row"), byId("saved-source"), decision.source);
  composer.hidden = true;
  savedPanel.hidden = false;
  updateSelectedCard();
  if (focus) {
    workspace.dataset.view = "ticket";
    heading.focus();
  }
}

function queueCard(decision) {
  const item = node("li");
  const button = node("button", "queue-card");
  button.type = "button";
  button.dataset.id = decision.analysis_id;
  const top = node("span", "queue-card-top");
  const time = node("time", "", dateTime.format(new Date(decision.confirmed_at)));
  time.dateTime = decision.confirmed_at;
  top.append(node("span", "ticket-id", shortId(decision.analysis_id)), time);
  const bottom = node("span", "queue-card-bottom");
  const badge = node("span");
  showQueueName(badge, decision.queue);
  bottom.append(badge, node("span", "category", categories[decision.category]));
  button.append(top, node("span", "queue-snippet", decision.ticket_text), bottom);
  item.append(button);
  return item;
}

function renderQueue() {
  const term = queueSearch.value.trim().toLocaleLowerCase("ru-RU").replace(/^#/, "");
  const counts = { all: decisions.length, first_line: 0, specialist: 0, manual_review: 0 };
  for (const decision of decisions) counts[decision.queue]++;
  for (const filter of filters) {
    filter.setAttribute("aria-pressed", String(filter.dataset.queue === activeFilter));
    filter.querySelector("span").textContent = counts[filter.dataset.queue];
  }

  const filtered = decisions.filter(decision => {
    if (activeFilter !== "all" && activeFilter !== decision.queue) return false;
    return [decision.analysis_id, decision.ticket_text, decision.note]
      .some(value => value.toLocaleLowerCase("ru-RU").includes(term));
  });
  queueItems.replaceChildren(...filtered.map(queueCard));
  queueItems.hidden = filtered.length === 0;
  updateSelectedCard();
  const count = byId("queue-count");
  count.hidden = !decisions.length;
  count.textContent = `Показано ${filtered.length} из ${decisions.length}${decisions.length === queueLimit ? " последних" : ""}`;
  let message = queueError;
  if (!message && !filtered.length) {
    if (term) message = "По этому запросу ничего не найдено.";
    else if (activeFilter !== "all") message = "В этой очереди пока нет заявок.";
    else message = "Очередь пока пуста. Заявка появится после сохранения решения.";
  }
  setMessage(queueStatus, message, Boolean(queueError));
}

async function loadQueue(initial = false) {
  const version = ++queueVersion;
  refreshButton.disabled = true;
  queueError = "";
  setMessage(queueStatus, "Загружаем очередь…");
  try {
    const records = await api(`/decisions?limit=${queueLimit}`);
    if (version !== queueVersion) return;
    decisions = records;
    if (initial && !workspaceTouched && decisions.length) openSaved(decisions[0], false);
  } catch (error) {
    if (version !== queueVersion) return;
    queueError = `Не удалось обновить очередь. ${error.message}`;
  } finally {
    if (version === queueVersion) {
      refreshButton.disabled = false;
      renderQueue();
    }
  }
}

function resetResult() {
  analysisId = null;
  result.hidden = true;
  note.value = "";
  setMessage(resultMessage, "");
  analyzeActions.hidden = false;
  analyzeButton.disabled = analyzing || saving;
}

function showResult(analysis) {
  const outcome = outcomes[analysis.outcome];
  analysisId = analysis.id;
  byId("result-heading").textContent = outcome.heading;
  byId("result-category").textContent = categories[analysis.category];
  showQueueName(byId("destination"), outcome.queue);
  byId("reason").textContent = analysis.reason;
  byId("note-label").textContent = outcome.label;
  note.placeholder = outcome.placeholder;
  confirmButton.textContent = outcome.action;
  note.value = analysis.draft || "";
  showSource(byId("source-row"), byId("result-source"), analysis.source);
  analyzeActions.hidden = true;
  result.hidden = false;
  if (composer.getClientRects().length) byId("result-heading").focus();
}

function updateRequestLength() {
  byId("request-length").textContent = `${request.value.length.toLocaleString("ru-RU")} / 4 000`;
}

function onRequestChange() {
  workspaceTouched = true;
  requestVersion++;
  const changedAfterAnalysis = Boolean(analysisId) || analyzing;
  resetResult();
  updateRequestLength();
  setMessage(requestMessage, changedAfterAnalysis ? "Текст изменился. Разберите заявку заново." : "");
}

byId("new-ticket").addEventListener("click", openComposer);
for (const back of document.querySelectorAll(".back-link")) {
  back.addEventListener("click", () => {
    workspace.dataset.view = "queue";
    byId("queue-heading").focus();
  });
}
refreshButton.addEventListener("click", () => loadQueue());
queueSearch.addEventListener("input", () => {
  workspaceTouched = true;
  renderQueue();
});
for (const filter of filters) {
  filter.addEventListener("click", () => {
    workspaceTouched = true;
    activeFilter = filter.dataset.queue;
    renderQueue();
  });
}
queueItems.addEventListener("click", event => {
  const button = event.target.closest("button");
  if (!button) return;
  const decision = decisions.find(item => item.analysis_id === button.dataset.id);
  if (decision) {
    workspaceTouched = true;
    openSaved(decision);
  }
});

request.addEventListener("input", onRequestChange);
examples.addEventListener("click", event => {
  const button = event.target.closest("button[data-example]");
  if (!button) return;
  request.value = exampleTexts[button.dataset.example];
  onRequestChange();
  examples.parentElement.open = false;
  request.focus();
});

requestForm.addEventListener("submit", async event => {
  event.preventDefault();
  if (analyzing || saving || analysisId) return;
  const ticket = request.value.trim();
  if (!ticket) {
    setMessage(requestMessage, "Введите текст заявки.", true);
    request.focus();
    return;
  }
  workspaceTouched = true;
  const version = ++requestVersion;
  analyzing = true;
  resetResult();
  setMessage(requestMessage, "Ищем статью и готовим рекомендацию…");
  try {
    const analysis = await api("/analyses", "POST", { ticket_text: ticket });
    if (version === requestVersion) {
      setMessage(requestMessage, "");
      showResult(analysis);
    }
  } catch (error) {
    if (version === requestVersion) setMessage(requestMessage, error.message, true);
  } finally {
    analyzing = false;
    analyzeButton.disabled = Boolean(analysisId) || saving;
  }
});

discardButton.addEventListener("click", () => {
  resetResult();
  setMessage(requestMessage, "Решение отброшено. Текст заявки остался в форме.");
  request.focus();
});

resultForm.addEventListener("submit", async event => {
  event.preventDefault();
  if (!analysisId || saving) return;
  const finalNote = note.value.trim();
  if (!finalNote) {
    setMessage(resultMessage, "Заполните поле перед сохранением.", true);
    note.focus();
    return;
  }
  saving = true;
  const controls = [request, analyzeButton, note, confirmButton, discardButton, ...examples.querySelectorAll("button")];
  controls.forEach(control => { control.disabled = true; });
  setMessage(resultMessage, "Сохраняем решение…");
  try {
    const saved = await api(`/analyses/${encodeURIComponent(analysisId)}/decision`, "PUT", { note: finalNote });
    requestForm.reset();
    updateRequestLength();
    resetResult();
    decisions = [saved, ...decisions.filter(decision => decision.analysis_id !== saved.analysis_id)].slice(0, queueLimit);
    if (composer.getClientRects().length) {
      if (activeFilter !== "all") activeFilter = saved.queue;
      queueSearch.value = "";
      openSaved(saved);
    }
    renderQueue();
    byId("announcement").textContent = `Заявка ${shortId(saved.analysis_id)} сохранена в очереди «${queueNames[saved.queue]}».`;
    await loadQueue();
  } catch (error) {
    setMessage(resultMessage, error.message, true);
  } finally {
    saving = false;
    controls.forEach(control => { control.disabled = false; });
    analyzeButton.disabled = Boolean(analysisId);
  }
});

loadQueue(true);
