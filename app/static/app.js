const byId = (id) => document.getElementById(id);
const state = {
  ready: false, session: null, documents: [], working: false, chat: null, poll: 0, upload: null,
};
const conversation = byId("conversation");
const empty = byId("empty");
const question = byId("question");
const sheet = byId("source-sheet");
const dropZone = byId("drop-zone");
let turnstileWidget;
let turnstileToken;
let turnstileScript;

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function notice(message = "", error = false) {
  byId("status").textContent = message;
  byId("status").toggleAttribute("data-error", error);
}

async function api(path, options) {
  const response = await fetch("/api" + path, {
    cache: "no-store", signal: AbortSignal.timeout(40000), ...options,
  });
  return checkResponse(path, response);
}

async function checkResponse(path, response) {
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    const error = new Error(data.error?.message || "The playground is unavailable. Try again.");
    error.code = data.error?.code;
    throw error;
  }
  if (path !== "/chat" && response.status !== 204
    && !response.headers.get("Content-Type")?.includes("application/json")) {
    const error = new Error("The server did not finish the request. Try again.");
    error.code = "incomplete_response";
    throw error;
  }
  return response;
}

function uploadRequest(path, body, headers) {
  return new Promise((resolve, reject) => {
    const request = new XMLHttpRequest();
    request.open("POST", "/api" + path);
    request.timeout = 40000;
    for (const [name, value] of Object.entries(headers)) request.setRequestHeader(name, value);
    setUploadProgress(0, "Uploading");
    request.upload.addEventListener("progress", (event) => {
      if (event.lengthComputable && event.total > 0) {
        setUploadProgress(Math.round(100 * event.loaded / event.total), "Uploading");
      }
    });
    request.upload.addEventListener("load", () => {
      setUploadProgress(null, "Indexing");
      notice("Indexing documents…");
    });
    request.addEventListener("load", () => {
      const type = request.getResponseHeader("Content-Type");
      const response = new Response(request.responseText || null, {
        status: request.status, headers: type ? { "Content-Type": type } : {},
      });
      resolve(checkResponse(path, response));
    });
    request.addEventListener("error", () => reject(new Error("The upload connection was lost. Try again.")));
    request.addEventListener("timeout", () => reject(new Error("The server took too long to process the upload. Check your documents before retrying.")));
    request.send(body);
  });
}

function addDocumentProgress(row, name, label, percent = null) {
  const meter = element("progress", "", "file-progress");
  meter.max = 100;
  if (percent !== null) meter.value = percent;
  meter.setAttribute("aria-label", label + " " + name);
  const status = element("span", label, "status-chip");
  row.append(meter, status);
  return { meter, status, name };
}

function setUploadProgress(percent, label) {
  const pending = state.upload;
  if (!pending || (pending.percent === percent && pending.label === label)) return;
  const phaseChanged = pending.label !== label;
  pending.percent = percent;
  pending.label = label;
  for (const { meter, status, name } of pending.progress) {
    if (percent === null) meter.removeAttribute("value");
    else meter.value = percent;
    if (phaseChanged) {
      meter.setAttribute("aria-label", label + " " + name);
      status.textContent = label;
    }
  }
}

function controls() {
  const full = state.documents.length >= (state.session?.limits.max_files ?? 5);
  const canAdd = state.ready && !state.working && !full;
  byId("pick").disabled = !canAdd;
  byId("samples").disabled = !canAdd;
  byId("delete-data").disabled = !state.session || state.working;
  const indexed = state.documents.some((doc) => doc.status === "indexed");
  const canAsk = indexed && !state.chat && !state.working;
  question.disabled = !canAsk;
  byId("send").disabled = !canAsk;
  empty.querySelector("p").textContent = indexed
    ? "Ask about a requirement, deadline, or detail in your documents."
    : "Add a document to start asking questions.";
}

function resetConversation() {
  state.chat?.abort();
  state.chat = null;
  conversation.replaceChildren(empty);
  empty.hidden = false;
  question.value = "";
  if (sheet.open) sheet.close();
}

function clock() {
  if (!state.session) {
    byId("remaining").textContent = "—";
    return;
  }
  const seconds = Math.max(0, Math.ceil((Date.parse(state.session.expires_at) - Date.now()) / 1000));
  const parts = [Math.floor(seconds / 3600), Math.floor(seconds / 60) % 60, seconds % 60];
  byId("remaining").textContent = parts.map((n) => String(n).padStart(2, "0")).join(":");
  if (seconds === 0) {
    clearSession();
    notice("This session expired. Add documents to start a new one.");
  }
}

function renderDocuments(documents) {
  state.documents = documents;
  const list = byId("documents");
  const focused = list.contains(document.activeElement) ? document.activeElement.dataset.id : null;
  list.replaceChildren();
  for (const doc of documents) {
    const row = element("li");
    const name = element("strong", doc.doc_name);
    const remove = element("button", "×", "remove");
    remove.type = "button";
    remove.dataset.id = doc.doc_id;
    remove.setAttribute("aria-label", "Remove " + doc.doc_name);
    remove.addEventListener("click", () => operate(async () => {
      await api("/documents/" + encodeURIComponent(doc.doc_id), { method: "DELETE" });
      resetConversation();
      await refreshDocuments();
      byId("pick").focus();
    }));
    row.append(name, remove);
    if (doc.status === "queued" || doc.status === "parsing") {
      addDocumentProgress(row, doc.doc_name, doc.status === "queued" ? "Queued for indexing" : "Indexing");
    } else {
      row.append(element("span", doc.status === "indexed" ? "Indexed" : "Failed", "status-chip " + doc.status));
    }
    if (doc.reason) row.append(element("p", doc.reason));
    list.append(row);
    if (focused === doc.doc_id) remove.focus({ preventScroll: true });
  }
  const pending = state.upload;
  if (pending) {
    pending.progress = pending.names.map((name) => {
      const row = element("li");
      row.append(element("strong", name));
      const progress = addDocumentProgress(row, name, pending.label, pending.percent);
      list.append(row);
      return progress;
    });
  }
  byId("file-count").textContent = (documents.length + (pending?.names.length ?? 0)) + " / "
    + (state.session?.limits.max_files ?? 5);
  controls();
}

function clearSession() {
  state.session = null;
  clearTimeout(state.poll);
  byId("key").value = "";
  resetConversation();
  byId("challenge").hidden = true;
  turnstileToken = undefined;
  renderDocuments([]);
  clock();
}

async function refreshDocuments(pollDelay = 1500) {
  clearTimeout(state.poll);
  const current = state.session;
  if (!current) return;
  try {
    const response = await api("/documents");
    const { documents } = await response.json();
    if (state.session !== current) return;
    renderDocuments(documents);
    if (documents.some((doc) => doc.status === "queued" || doc.status === "parsing")) {
      state.poll = setTimeout(() => refreshDocuments(Math.min(pollDelay * 2, 5000)), pollDelay);
    }
  } catch (error) {
    if (state.session !== current) return;
    if (error.code === "session_missing") clearSession();
    else if (error.code === "ip_rate_limit") state.poll = setTimeout(refreshDocuments, 60000);
    else state.poll = setTimeout(refreshDocuments, 10000);
    notice(error.message, true);
  }
}

async function enableChallenge(siteKey) {
  if (!siteKey) return;
  const container = byId("challenge");
  container.hidden = false;
  if (turnstileWidget !== undefined) {
    window.turnstile.reset(turnstileWidget);
    return;
  }
  turnstileScript ??= new Promise((resolve, reject) => {
    const script = element("script");
    script.src = "https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit";
    script.onload = resolve;
    script.onerror = () => reject(new Error("Upload verification could not load. Reload to retry."));
    document.head.append(script);
  });
  await turnstileScript;
  turnstileWidget = window.turnstile.render(container, {
    sitekey: siteKey,
    size: "flexible",
    callback: (token) => { turnstileToken = token; },
    "expired-callback": () => { turnstileToken = undefined; },
    "error-callback": () => { turnstileToken = undefined; },
  });
}

async function ensureSession() {
  if (state.session) return state.session;
  const response = await api("/session", { method: "POST" });
  state.session = await response.json();
  const limits = state.session.limits;
  byId("formats").textContent = "PDF, DOCX, TXT, MD · " + limits.max_file_mb + " MB each";
  byId("privacy-text").textContent = "Don't upload sensitive documents. Files are deleted after "
    + limits.session_ttl_hours + (limits.session_ttl_hours === 1 ? " hour." : " hours.");
  clock();
  enableChallenge(state.session.turnstile_site_key).catch((error) => notice(error.message, true));
  return state.session;
}

async function connect() {
  try {
    await ensureSession();
    state.ready = true;
    notice();
    await refreshDocuments();
  } catch {
    notice("Waking up the playground… This can take a minute on free hosting.");
    setTimeout(connect, 10000);
  }
}

async function operate(operation) {
  if (state.working || !state.ready) return;
  state.working = true;
  controls();
  notice();
  try {
    await operation();
  } catch (error) {
    if (error.code === "session_missing") clearSession();
    notice(error.message, true);
  } finally {
    state.working = false;
    controls();
  }
}

async function sendUpload(path, body, retry = true) {
  const headers = {};
  const hadDocuments = Boolean(state.documents.length);
  const usesChallenge = Boolean(state.session.turnstile_site_key);
  if (usesChallenge) {
    if (!turnstileToken) throw new Error("Complete the upload security check first.");
    headers["X-Turnstile-Token"] = turnstileToken;
  }
  notice(body ? "Uploading documents…" : "Loading example documents…");
  try {
    const response = body ? await uploadRequest(path, body, headers)
      : await api(path, { method: "POST", headers });
    const { documents, suggested_question: suggested } = await response.json();
    state.upload = null;
    const newDocuments = documents.filter((doc) => !state.documents.some((item) => item.doc_id === doc.doc_id));
    renderDocuments([...state.documents, ...newDocuments]);
    notice();
    await refreshDocuments();
    if (suggested && state.session && !question.value) question.value = suggested;
  } catch (error) {
    if (error.code === "incomplete_response") {
      // Check the session before repeating a POST whose result may have been lost.
      await refreshDocuments();
      if (state.session) throw error;
      error.code = "session_missing";
    }
    if (error.code !== "session_missing" || !retry || usesChallenge || hadDocuments) {
      throw error;
    }
    clearSession();
    await ensureSession();
    await sendUpload(path, body, false);
  } finally {
    if (turnstileWidget !== undefined) {
      turnstileToken = undefined;
      window.turnstile.reset(turnstileWidget);
    }
  }
}

function upload(files) {
  if (!files.length) return;
  return operate(async () => {
    const { limits } = await ensureSession();
    const available = limits.max_files - state.documents.length;
    if (files.length > available) throw new Error("This session has " + available + " file slots left.");
    const body = new FormData();
    for (const file of files) {
      if (!/\.(pdf|docx|txt|md)$/i.test(file.name)) throw new Error("Choose PDF, DOCX, TXT, or MD files.");
      if (file.size > limits.max_file_mb * 1024 ** 2) {
        throw new Error(file.name + " is above the per-file size limit.");
      }
      body.append("files", file);
    }
    state.upload = { names: files.map((file) => file.name), percent: 0, label: "Uploading", progress: [] };
    renderDocuments(state.documents);
    try {
      await sendUpload("/documents", body);
    } finally {
      if (state.upload) {
        state.upload = null;
        renderDocuments(state.documents);
      }
    }
  });
}

function inline(parent, text, citations) {
  const pattern = /\[(\d+)\]|\*\*([^*]+)\*\*|\x60([^\x60]+)\x60/g;
  let offset = 0;
  for (const match of text.matchAll(pattern)) {
    parent.append(text.slice(offset, match.index));
    const source = citations.get(Number(match[1]));
    if (source) {
      const chip = element("button", match[0], "citation");
      chip.type = "button";
      chip.setAttribute("aria-label", "Source " + source.n + ", " + source.doc_name + ", page " + source.page);
      chip.addEventListener("click", () => openSource(source));
      parent.append(chip);
    } else if (match[2]) {
      const strong = element("strong");
      inline(strong, match[2], citations);
      parent.append(strong);
    }
    else if (match[3]) parent.append(element("code", match[3]));
    else parent.append(match[0]);
    offset = match.index + match[0].length;
  }
  parent.append(text.slice(offset));
}

function markdown(parent, text, citations = new Map()) {
  const lines = text.split(/\r?\n/);
  const cells = (line) => line.trim().replace(/^\||\|$/g, "").split(/(?<!\\)\|/)
    .map((cell) => cell.trim().replace(/\\\|/g, "|"));
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i].trim();
    const next = lines[i + 1]?.trim() || "";
    if (!line) continue;
    if (line.includes("|") && next.includes("-") && /^[|:\s-]+$/.test(next)) {
      const wrap = element("div", "", "markdown-table");
      const table = element("table");
      const header = table.createTHead().insertRow();
      for (const value of cells(line)) {
        const cell = element("th");
        cell.scope = "col";
        inline(cell, value, citations);
        header.append(cell);
      }
      const body = table.createTBody();
      i++;
      while (lines[i + 1]?.trim().includes("|")) {
        const row = body.insertRow();
        for (const value of cells(lines[++i])) inline(row.insertCell(), value, citations);
      }
      wrap.append(table);
      parent.append(wrap);
    } else {
      const header = /^#{1,6}\s+(.+)$/.exec(line);
      const node = element(header ? "h4" : "p");
      inline(node, header ? header[1] : line, citations);
      parent.append(node);
    }
  }
}

async function openSource(source) {
  const passage = byId("passage");
  sheet.dataset.chunkId = source.chunk_id;
  byId("source-document").textContent = source.doc_name;
  byId("source-location").textContent = ["Page " + source.page, source.section_path].filter(Boolean).join(" · ");
  passage.textContent = "Loading passage…";
  sheet.showModal();
  try {
    const response = await api("/chunks/" + encodeURIComponent(source.chunk_id));
    const chunk = await response.json();
    if (sheet.dataset.chunkId !== source.chunk_id) return;
    passage.replaceChildren();
    markdown(passage, chunk.text);
  } catch (error) {
    if (sheet.dataset.chunkId === source.chunk_id) passage.textContent = error.message;
  }
}

function tracePanel(questionId) {
  const panel = element("details", "", "debug");
  const body = element("div", "Loading retrieval scores…");
  panel.append(element("summary", "How this answer was found"), body);
  panel.addEventListener("toggle", async () => {
    if (!panel.open || panel.dataset.loaded) return;
    try {
      const response = await api("/trace/" + encodeURIComponent(questionId));
      const trace = await response.json();
      panel.dataset.loaded = "true";
      body.replaceChildren(element("p", "Search query · " + trace.rewritten_query));
      const list = element("ol");
      for (const match of trace.fused) {
        list.append(element("li", match.doc_name + " · Page " + match.page + " · " + match.score.toFixed(4)));
      }
      body.append(list.children.length ? list : element("p", "No passages matched."));
    } catch (error) {
      body.textContent = error.message;
    }
  });
  return panel;
}

async function streamEvents(response, receive) {
  if (!response.headers.get("Content-Type")?.startsWith("text/event-stream")) {
    throw new Error("The answer service returned an unexpected response.");
  }
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += value;
      let boundary;
      while ((boundary = buffer.indexOf("\n\n")) >= 0) {
        const frame = buffer.slice(0, boundary);
        buffer = buffer.slice(boundary + 2);
        const [event, data] = frame.split("\n");
        if (event?.startsWith("event: ") && data?.startsWith("data: ")) {
          receive(event.slice(7), JSON.parse(data.slice(6)));
        }
      }
    }
  } finally {
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}

byId("chat-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const text = question.value.trim();
  if (!text || state.chat || question.disabled) return;
  const current = new AbortController();
  state.chat = current;
  question.value = "";
  controls();
  notice("Finding relevant passages…");
  empty.hidden = true;
  const answer = element("article", "", "answer streaming");
  const sample = document.createTextNode("");
  answer.append(sample);
  conversation.append(element("p", text, "question"), answer);
  const scroll = () => { conversation.scrollTop = conversation.scrollHeight; };
  scroll();
  try {
    const headers = { "Content-Type": "application/json" };
    const key = byId("key").value.trim();
    if (key) headers["X-User-LLM-Key"] = key;
    const response = await api("/chat", {
      method: "POST", headers, body: JSON.stringify({ question: text }), signal: current.signal,
    });
    let final = false;
    await streamEvents(response, (name, payload) => {
      if (current.signal.aborted) return;
      if (name === "error") throw new Error(payload.error.message);
      if (name === "token") sample.appendData(payload.text);
      if (name === "done") {
        final = true;
        const citations = new Map(payload.citations.map((source) => [source.n, source]));
        answer.replaceChildren();
        answer.classList.remove("streaming");
        answer.classList.toggle("refused", payload.refused);
        if (payload.passage_only) {
          answer.append(element("p", "Matching source passage"));
          markdown(answer, payload.answer);
          inline(answer, "[1]", citations);
        } else {
          markdown(answer, payload.answer, citations);
        }
        for (const sentence of payload.unsupported) {
          answer.append(element("mark", "Support could not be verified · " + sentence, "unsupported"));
        }
        answer.append(tracePanel(payload.question_id));
        notice(payload.refused ? "No matching passage was found." : "");
      }
      scroll();
    });
    if (!final && !current.signal.aborted) throw new Error("The answer stream ended early. Try again.");
  } catch (error) {
    if (current.signal.aborted) return;
    if (error.code === "session_missing") clearSession();
    answer.classList.add("error");
    answer.textContent = error.message;
    notice(error.message, true);
  } finally {
    if (state.chat === current) {
      state.chat = null;
      controls();
      if (document.activeElement === document.body) question.focus();
    }
  }
});

byId("pick").addEventListener("click", () => byId("files").click());
byId("files").addEventListener("change", (event) => {
  upload(Array.from(event.target.files));
  event.target.value = "";
});
for (const type of ["dragover", "dragleave", "drop"]) {
  dropZone.addEventListener(type, (event) => {
    event.preventDefault();
    dropZone.classList.toggle("dragging", type === "dragover" && !byId("pick").disabled);
    if (type === "drop" && !byId("pick").disabled) upload(Array.from(event.dataTransfer.files));
  });
}
byId("samples").addEventListener("click", () => operate(async () => {
  await ensureSession();
  await sendUpload("/documents/samples");
}));
byId("delete-data").addEventListener("click", () => operate(async () => {
  if (!window.confirm("Delete the documents and answers in this session?")) return;
  await api("/session", { method: "DELETE" });
  clearSession();
  byId("pick").focus();
  notice("Your session data was deleted.");
}));
question.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    byId("chat-form").requestSubmit();
  }
});
setInterval(clock, 1000);
if (document.querySelector('meta[name="policypilot-frontend-preview"]')) {
  notice("Frontend preview. Connect a PolicyPilot backend to upload documents and ask questions.");
} else {
  connect();
}
