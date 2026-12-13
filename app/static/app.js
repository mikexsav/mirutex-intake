"use strict";

const byId = id => document.getElementById(id);
const form = byId("review-form");
const editors = {
  cowork: byId("cowork-content"),
  drawing: byId("drawing-content"),
  request: byId("request-content"),
};
const exampleButtons = [...document.querySelectorAll("[data-example]")];
const labels = {
  matched: "Совпало",
  model_difference: "Разные чтения",
  conflict: "Конфликт",
  missing: "Пропуск",
  unreadable: "Не читается",
  single_source: "Один источник",
};
const exampleContexts = {
  shaft: "Исходный комплект из кейса",
  conflict: "Учебное расхождение по материалу",
  housing: "Учебная подмена чертежа",
};
const partName = byId("part-name");
const drawingFile = byId("drawing-file");
const requestFile = byId("request-file");

let activeRequest = null;
let currentReport = null;
let previewRequest = null;
let previewURL = null;
const previewDialog = byId("source-preview");

function node(tag, className, text) {
  const el = document.createElement(tag);
  if (className) el.className = className;
  if (text !== undefined) el.textContent = text;
  return el;
}

function selectExample(name) {
  for (const button of exampleButtons) {
    button.setAttribute("aria-pressed", String(button.dataset.example === name));
  }
}

function syncMode() {
  const mode = form.elements.mode.value;
  byId("remote-panel").hidden = mode !== "documents";
  byId("source-documents").hidden = mode !== "documents";
  byId("source-cowork").hidden = mode !== "cowork";
  byId("source-team").hidden = mode !== "team";
}

function setError(message = "") {
  const error = byId("input-error");
  error.textContent = message;
  error.hidden = !message;
}

function setBusy(busy) {
  byId("run-review").disabled = busy;
  byId("result-panel").setAttribute("aria-busy", String(busy));
}

function showEmpty(message) {
  currentReport = null;
  byId("report-context").hidden = true;
  byId("result-title").textContent = "Результат проверки";
  byId("result-body").hidden = true;
  byId("export-menu").hidden = true;
  byId("export-menu").open = false;
  byId("report-state").hidden = false;
  byId("report-state").textContent = message;
}

let remoteId = null;
let remoteKit = null;
function invalidate() {
  remoteId = null;
  remoteKit = null;
  byId("session").hidden = true;
  activeRequest?.abort();
  activeRequest = null;
  setBusy(false);
  selectExample(null);
  setError();
  showEmpty("Данные изменились. Сверьте комплект, чтобы обновить результат.");
}

async function fetchJSON(url, options) {
  const response = await fetch(url, options);
  const result = await response.json().catch(() => null);
  if (!response.ok || !result) {
    throw new Error(result?.error || "Сервис временно недоступен. Повторите проверку.");
  }
  return result;
}

async function performCheck(operation, onSuccess) {
  activeRequest?.abort();
  const controller = new AbortController();
  activeRequest = controller;
  setError();
  setBusy(true);
  showEmpty("Сверяем данные комплекта…");
  try {
    const result = await operation(controller.signal);
    if (activeRequest === controller) onSuccess(result);
  } catch (error) {
    if (activeRequest === controller) {
      selectExample(null);
      setError(error.message);
      showEmpty("Проверка не выполнена. Исправьте входные данные и повторите.");
    }
  } finally {
    if (activeRequest === controller) {
      activeRequest = null;
      setBusy(false);
    }
  }
}

function showExample(name) {
  remoteId = null;
  remoteKit = null;
  byId("session").hidden = true;
  return performCheck(
    signal => fetchJSON("/api/examples/documents/" + name, { signal }),
    result => {
      form.querySelector('input[value="documents"]').checked = true;
      syncMode();
      drawingFile.value = "";
      requestFile.value = "";
      partName.value = result.part;
      selectExample(name);
      renderReport(result.report, exampleContexts[name]);
    },
  );
}

function readingCell(rows, source) {
  const td = node("td");
  const readings = rows.filter(row => row.source === source);
  if (!readings.length) td.append(node("span", "absent", "—"));
  for (const reading of readings) {
    const wrapper = node("div", reading.value === null ? "reading unreadable" : "reading");
    wrapper.append(node("span", "reading-value", reading.value ?? "Не читается"));
    const details = node("details");
    const summary = node("summary", "", "Источник");
    summary.setAttribute("aria-label", "Источник значения: " + (reading.value ?? "не читается"));
    details.append(summary, node("p", "", reading.reference));
    if (reading.quote) details.append(node("p", "", reading.quote));
    if (source === "drawing" && reading.bbox && currentReport?.documents) {
      const show = node("button", "preview-button", "Фрагмент PDF");
      show.type = "button";
      show.addEventListener("click", () => showPreview(reading));
      details.append(show);
    }
    wrapper.append(details);
    td.append(wrapper);
  }
  return td;
}

function prepareInspector(report) {
  const controls = byId("preview-fields");
  const inspect = byId("inspect");
  controls.replaceChildren();
  inspect.hidden = true;
  inspect.onclick = null;
  if (!report.documents) return;
  const available = report.criteria.filter(item => item.evidence.some(row => row.bbox));
  if (!available.length) return;
  for (const item of available) {
    const button = node("button", "", item.label);
    button.type = "button";
    button.dataset.key = item.key;
    button.onclick = () => showPreview(item.evidence.find(row => row.bbox));
    controls.append(button);
  }
  const initial = available.find(item => item.blocking) || available[0];
  inspect.hidden = false;
  inspect.onclick = () => showPreview(initial.evidence.find(row => row.bbox));
}

async function showPreview(reading) {
  const item = currentReport.criteria.find(field => field.evidence.includes(reading));
  const request = item.evidence.find(row => row.source === "request");
  for (const button of byId("preview-fields").children) {
    button.setAttribute("aria-pressed", String(button.dataset.key === item.key));
  }
  byId("preview-title").textContent = item.label + " · " + labels[item.state];
  byId("drawing-reading").textContent = "Чертёж · " + (reading.value ?? "Не читается");
  byId("request-reading").textContent = "ТЗ · " + (request ? request.value ?? "Не читается" : "Не указано");
  byId("quote-source").textContent = request?.reference ?? currentReport.documents.request;
  byId("quote").textContent = request?.quote ?? (request ? "Проверьте указанные пункты ТЗ." : "Для выбранной детали это поле в ТЗ не найдено.");
  const status = byId("preview-status");
  const image = byId("preview-image");
  const data = new FormData();
  data.set("bbox", JSON.stringify(reading.bbox));
  const example = exampleButtons.find(button => button.getAttribute("aria-pressed") === "true");
  if (example) data.set("example", example.dataset.example);
  else if (drawingFile.files[0]) data.set("drawing", drawingFile.files[0]);
  previewRequest?.abort();
  const controller = new AbortController();
  previewRequest = controller;
  status.textContent = "Открываем участок первого листа…";
  image.hidden = true;
  if (!previewDialog.open) previewDialog.showModal();
  try {
    const response = await fetch("/api/review/preview", { method: "POST", body: data, signal: controller.signal });
    if (!response.ok) throw new Error((await response.json()).error || "Не удалось открыть участок PDF.");
    const blob = await response.blob();
    if (previewRequest !== controller) return;
    if (previewURL) URL.revokeObjectURL(previewURL);
    previewURL = URL.createObjectURL(blob);
    image.src = previewURL;
    image.hidden = false;
    status.textContent = reading.reference;
  } catch (error) {
    if (previewRequest === controller) status.textContent = error.message;
  }
}

previewDialog.addEventListener("close", () => {
  previewRequest?.abort();
  previewRequest = null;
  if (previewURL) URL.revokeObjectURL(previewURL);
  previewURL = null;
  byId("preview-image").removeAttribute("src");
});

function reportName(report) {
  const names = new Map();
  for (const item of report.fields.detail ?? []) {
    if (item.value) names.set(item.value.trim().toLowerCase(), item.value);
  }
  if (names.size !== 1) return "Результат проверки";
  return names.values().next().value;
}

function renderReport(report, context) {
  currentReport = report;
  byId("report-context").textContent = context ?? "";
  byId("report-context").hidden = !context;
  byId("result-title").textContent = reportName(report);
  byId("report-state").hidden = true;
  byId("result-body").hidden = false;
  byId("export-menu").hidden = false;

  const blocked = report.status === "blocked";
  byId("verdict").classList.toggle("blocked", blocked);
  const title = blocked ? "Передача приостановлена" : "Готово к проверке технологом";
  byId("verdict-title").textContent = title;
  byId("verdict-note").textContent = blocked
    ? "Откройте источники спорных значений и уточните данные."
    : "Технолог сверяет значения с оригиналами и решает, передавать ли комплект.";
  byId("announcement").textContent = title;
  for (const key of ["matched", "blocking", "review"]) {
    byId("metric-" + key).textContent = report.metrics[key];
  }

  const rows = document.createDocumentFragment();
  for (const item of report.criteria) {
    const row = node("tr");
    const heading = node("th", "", item.label);
    heading.scope = "row";
    const status = node("td");
    status.append(node("span", "chip " + item.state, labels[item.state] ?? item.state));
    if (item.blocking) row.classList.add("blocking");
    row.append(heading, readingCell(item.evidence, "drawing"), readingCell(item.evidence, "request"), status);
    rows.append(row);
  }
  byId("criteria-rows").replaceChildren(rows);

  const messages = [...report.issues.map(issue => issue.question), ...report.warnings];
  byId("follow-list").replaceChildren(...messages.map(message => node("li", "", message)));
  byId("follow-ups").hidden = !messages.length;
  renderTrace(report);
  prepareInspector(report);
  byId("remote-evidence").hidden = !report.cowork;
  const evidence = report.cowork?.report.criteria ?? [];
  byId("model-list").replaceChildren(...evidence.flatMap(item =>
    item.evidence.map(row => node("li", "", item.label + " · " + (row.value ?? "Не читается") + " — " + row.reference))
  ));
  const resultBody = byId("result-body");
  resultBody.classList.remove("result-arrived");
  requestAnimationFrame(() => resultBody.classList.add("result-arrived"));
}

function renderTrace(report) {
  const docs = report.documents;
  byId("processing-trace").hidden = !docs;
  if (docs) {
    byId("trace-files").textContent = docs.drawing + " · " + docs.request;
    byId("trace-method").textContent = ({
      ocr: "Распознавание скана",
      reference: "Скан по областям оригинала",
      pdf_text: "Текст чертежа и ТЗ",
    })[docs.mode];
    byId("trace-criteria").textContent = "Полей: " + report.criteria.length + " · Выписок: " + report.metrics.evidence;
  }
  const requirements = report.requirements ?? [];
  const panel = byId("request-requirements");
  panel.hidden = !requirements.length;
  panel.open = false;
  byId("requirements-list").replaceChildren(...requirements.map(item => {
    const li = node("li", "", item.text);
    const source = item.source;
    const where = source.type === "paragraph" ? "Абзац " + source.paragraph
      : "Таблица " + source.table + ", строка " + source.row + ", столбец " + source.column;
    li.append(node("small", "", where));
    return li;
  }));
}

function markdownText(value) {
  return String(value).replace(/\s*\n\s*/g, " ")
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/[\\|`*_[\]{}()#!~]/g, "\\$&");
}

function markdownReport(report) {
  const title = markdownText(reportName(report));
  const status = report.status === "blocked" ? "Передача приостановлена" : "Готово к проверке технологом";
  const lines = ["# " + title, "", "**" + status + "**", "",
    "| Критерий | Чертёж | ТЗ / заказ | Проверка |",
    "| --- | --- | --- | --- |"];
  for (const item of report.criteria) {
    const cells = ["drawing", "request"].map(source =>
      item.evidence.filter(row => row.source === source)
        .map(row => markdownText(row.value ?? "Не читается") + " — " + markdownText(row.reference))
        .join("<br>") || "—",
    );
    lines.push("| " + [item.label, ...cells, labels[item.state]].join(" | ") + " |");
  }
  const messages = [...report.issues.map(issue => issue.question), ...report.warnings];
  if (messages.length) lines.push("", "## Что уточнить", "", ...messages.map(text => "- " + markdownText(text)));
  if (report.cowork) {
    lines.push("", "## GigaCowork", "");
    if (report.cowork.session) lines.push("[Сессия](" + report.cowork.session + ")", "");
    for (const field of report.cowork.report.criteria) {
      for (const entry of field.evidence) {
        lines.push("- " + field.label + " — " + markdownText(entry.value ?? "Не читается") + " · " + markdownText(entry.reference));
      }
    }
  }
  return lines.join("\n") + "\n";
}

function downloadReport(format) {
  if (!currentReport) return;
  const markdown = format === "md";
  const content = markdown ? markdownReport(currentReport) : JSON.stringify(currentReport, null, 2) + "\n";
  const mime = markdown ? "text/markdown" : "application/json";
  const url = URL.createObjectURL(new Blob([content], { type: mime + ";charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = "mirutex-review." + format;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  byId("export-menu").open = false;
  byId("export-menu").querySelector("summary").focus();
}

window.addEventListener("message", event => {
  const message = event.data;
  if (event.source !== window || event.origin !== location.origin || message?.channel !== "mirutex-review") return;
  if (message.stage && !message.session) {
    invalidate();
    remoteId = message.id;
    remoteKit = {part: partName.value.trim(), drawing: drawingFile.files[0], request: requestFile.files[0]};
    setBusy(true);
  }
  if (message.error && !message.session && !remoteId) return setError(message.error);
  if (!remoteId || message.id !== remoteId) return;
  if (message.session?.startsWith("https://universities.cowork.ru/workspaces/b0e065d1-8181-4f61-ad36-064b1759a91c/sessions/")) {
    byId("session").href = message.session;
    byId("session").hidden = false;
  }
  if (message.stage) return showEmpty(message.stage);
  if (!remoteKit || remoteKit.part !== partName.value.trim() ||
      remoteKit.drawing !== drawingFile.files[0] || remoteKit.request !== requestFile.files[0]) {
    invalidate();
    return;
  }
  remoteId = null;
  remoteKit = null;
  if (message.error) {
    setBusy(false);
    setError(message.error);
    showEmpty("Ответ GigaCowork не получен. Можно выполнить локальную сверку.");
    return;
  }
  const data = new FormData();
  data.set("part", partName.value.trim());
  data.set("drawing", drawingFile.files[0]);
  data.set("request", requestFile.files[0]);
  data.set("cowork", message.content);
  performCheck(
    signal => fetchJSON("/api/review/documents", {method: "POST", body: data, signal}),
    report => {
      if (!byId("session").hidden) report.cowork.session = byId("session").href;
      showSubmittedReport(report, "Локальная проверка и GigaCowork");
    },
  );
});

form.addEventListener("submit", event => {
  event.preventDefault();
  if (remoteId) return;
  const mode = form.elements.mode.value;
  if (mode === "documents") {
    const selected = exampleButtons.find(button => button.getAttribute("aria-pressed") === "true");
    if (!drawingFile.files[0] && !requestFile.files[0] && selected) {
      showExample(selected.dataset.example);
      return;
    }
    if (!partName.value.trim() || !drawingFile.files[0] || !requestFile.files[0]) {
      setError("Укажите деталь и выберите оба файла комплекта.");
      return;
    }
    const data = new FormData();
    data.set("part", partName.value.trim());
    data.set("drawing", drawingFile.files[0]);
    data.set("request", requestFile.files[0]);
    performCheck(
      signal => fetchJSON("/api/review/documents", { method: "POST", body: data, signal }),
      report => showSubmittedReport(report),
    );
    return;
  }
  const data = mode === "cowork"
    ? { mode, content: editors.cowork.value }
    : { mode, drawing: editors.drawing.value, request: editors.request.value };
  const context = exampleButtons.find(button => button.getAttribute("aria-pressed") === "true");
  performCheck(
    signal => fetchJSON("/api/review", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data), signal,
    }),
    report => showSubmittedReport(report, context ? exampleContexts[context.dataset.example] : undefined),
  );
});
function showSubmittedReport(report, context) {
  renderReport(report, context);
  if (matchMedia("(max-width: 690px)").matches) byId("result-panel").scrollIntoView({ block: "start" });
}
form.addEventListener("change", event => {
  if (event.target.name === "mode") {
    syncMode();
    invalidate();
  }
});
for (const editor of Object.values(editors)) editor.addEventListener("input", invalidate);
partName.addEventListener("input", invalidate);
for (const file of [drawingFile, requestFile]) file.addEventListener("change", invalidate);
for (const button of exampleButtons) button.addEventListener("click", () => showExample(button.dataset.example));
for (const button of document.querySelectorAll("[data-export]")) {
  button.addEventListener("click", () => downloadReport(button.dataset.export));
}
for (const input of document.querySelectorAll('input[type="file"][data-target]')) {
  input.addEventListener("change", async () => {
    const file = input.files[0];
    input.value = "";
    if (!file) return;
    if (file.size > 240 * 1024) {
      setError("Файл слишком большой. Для каждой выписки выберите файл до 240 КБ.");
      return;
    }
    try {
      const bytes = await file.arrayBuffer();
      const content = new TextDecoder("utf-8", { fatal: true }).decode(bytes);
      byId(input.dataset.target).value = content;
      invalidate();
      byId(input.dataset.target).focus();
    } catch {
      setError("Не удалось прочитать файл. Сохраните выписку в UTF-8.");
    }
  });
}

byId("print-review").addEventListener("click", () => {
  byId("export-menu").open = false;
  const panels = [...document.querySelectorAll("#result-body details:not([open])")];
  for (const panel of panels) panel.open = true;
  window.addEventListener("afterprint", () => {
    for (const panel of panels) panel.open = false;
  }, { once: true });
  window.print();
});

const dialog = byId("rules");
byId("open-rules").addEventListener("click", () => dialog.showModal());

syncMode();
showExample("shaft");
