// StoryStrings web app.
//
// Accounts and cloud storage come from the StoryStrings server (server/app.py).
// Storyboards are always saved in this browser first, so the app keeps working
// offline; changes are queued and synced to the server in the background. The
// rules are the same as in the desktop app: last write wins, and deletions are
// remembered so other devices remove the storyboard too.
//
// The data shapes mirror the Python models (Storyboard / StoryElement /
// ElementLink) and the editing rules mirror StoryboardEditor.

const TYPES = ["character", "setting", "plot", "mythology"];
const SESSION_KEY = "ss_session";                      // {token, user} so you stay signed in
const boardsKey = () => `ss_boards_${currentUser.user_id}`;
const pendingKey = () => `ss_pending_${currentUser.user_id}`;

// Served by the server: same origin. Opened as a file: talk to a local server.
const API = window.STORYSTRINGS_SERVER || (location.protocol.startsWith("http") ? "" : "http://127.0.0.1:5000");

const $ = (id) => document.getElementById(id);
const uid = () => crypto.randomUUID().replaceAll("-", "");
const nowIso = () => new Date().toISOString();
// Milliseconds since 1970 for a timestamp from either side (the server sends microseconds).
const ts = (iso) => Date.parse(String(iso).replace(/(\.\d{3})\d+/, "$1"));

let registerMode = false;
let session = null;       // {token, user: {user_id, email}} while signed in
let currentUser = null;
let boards = [];          // all of the user's storyboards (the local copy)
let board = null;         // the storyboard open in the editor
let editingId = null;     // element currently being edited
let view = "board";       // "board" (bulletin board) or "list"
let interacting = false;  // true while the user is dragging a note or a string
const NOTE_W = 190;       // note width in px (keeps string endpoints simple)

// ---------- local storage ----------
const load = (key, fallback) => JSON.parse(localStorage.getItem(key) || "null") ?? fallback;
const store = (key, value) => localStorage.setItem(key, JSON.stringify(value));

// Auto-save: every change to the open storyboard goes through here.
function persist() {
  if (board) {
    board.last_modified = nowIso();
    markPending(board.storyboard_id, "put");
  }
  store(boardsKey(), boards);
  $("save-status").textContent = `Saved ${new Date().toLocaleTimeString()}`;
  scheduleSync();
}

// ---------- the server ----------
class OfflineError extends Error {}               // could not reach the server
class AuthError extends Error {}                  // not signed in, or the session expired
class ApiError extends Error {
  constructor(status, message, body) { super(message); this.status = status; this.body = body; }
}

async function api(method, path, body, auth = true) {
  const headers = {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (auth && session) headers.Authorization = `Bearer ${session.token}`;
  let response;
  try {
    response = await fetch(API + path, {
      method, headers, signal: AbortSignal.timeout(8000),
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new OfflineError("Cannot reach the server.");
  }
  let data = null;
  if (response.status !== 204) { try { data = await response.json(); } catch { /* no body */ } }
  if (response.ok) return data;
  const message = data?.error || `The server returned an error (${response.status}).`;
  if (response.status === 401 && auth) throw new AuthError(message);
  throw new ApiError(response.status, message, data);
}

// ---------- sync ----------
let pendingChanges = {};  // storyboard_id -> {op: "put" | "delete", v}; kept across reloads
let changeCounter = 0;    // v: lets a sync tell whether a storyboard changed while it was uploading
let syncing = false;
let syncState = "idle";   // idle | syncing | synced | pending | offline | signed_out | error
let syncTimer = null;
let lastAttempt = 0;
let lastSynced = null;

const pendingCount = () => Object.keys(pendingChanges).length;

function markPending(id, op) {
  pendingChanges[id] = { op, v: ++changeCounter };
  store(pendingKey(), pendingChanges);
  if (syncState === "idle" || syncState === "synced") setSyncState("pending");
}

function donePending(id, change) {
  if (pendingChanges[id]?.v === change.v) {      // not changed again meanwhile
    delete pendingChanges[id];
    store(pendingKey(), pendingChanges);
  }
}

function setSyncState(state) {
  syncState = state;
  const n = pendingCount();
  const waiting = `${n} change${n === 1 ? "" : "s"} waiting`;
  const texts = {
    idle: "",
    syncing: "Syncing...",
    pending: `${waiting} to sync`,
    offline: n ? `Offline - ${waiting}` : "Offline - working locally",
    signed_out: "Sign in again to sync",
    error: "Sync problem - will retry",
    synced: lastSynced ? `Synced ${lastSynced.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}` : "",
  };
  $("sync-status").textContent = texts[state];
}

function scheduleSync(delay = 1500) {              // wait a moment so a burst of edits goes out together
  clearTimeout(syncTimer);
  syncTimer = setTimeout(syncNow, delay);
}

async function syncNow() {
  if (syncing || !session) return;
  syncing = true;
  lastAttempt = Date.now();
  setSyncState("syncing");
  const changed = new Set();                       // storyboards whose local copy this run changed
  try {
    await pushPending(changed);
    await pullChanges(changed);
    if (pendingCount()) await pushPending(changed);  // things the pull found had been missed
    lastSynced = new Date();
    setSyncState(pendingCount() ? "error" : "synced");
  } catch (e) {
    if (e instanceof OfflineError) setSyncState("offline");
    else if (e instanceof AuthError) { syncing = false; return endSession("Your session expired. Please sign in again; your changes are kept."); }
    else setSyncState("error");
  } finally {
    syncing = false;
  }
  refreshAfterSync(changed);
}

// 1. Send local changes
async function pushPending(changed) {
  for (const [id, change] of Object.entries({ ...pendingChanges })) {
    try {
      if (change.op === "delete") {
        await api("DELETE", `/api/storyboards/${id}`);
        donePending(id, change);
        continue;
      }
      const local = boards.find((b) => b.storyboard_id === id);
      if (!local) { donePending(id, change); continue; }
      try {
        await api("PUT", `/api/storyboards/${id}`, { storyboard: local });
      } catch (e) {
        const unchanged = pendingChanges[id]?.v === change.v;
        if (e instanceof ApiError && e.status === 409 && e.body?.status === "newer") {
          // Edited more recently on another device: theirs wins.
          if (unchanged && ts(e.body.storyboard.last_modified) > ts(local.last_modified)) {
            replaceLocal(e.body.storyboard);
            changed.add(id);
          }
        } else if (e instanceof ApiError && e.status === 410) {
          // Deleted on another device after this edit: the delete wins.
          if (unchanged) { removeLocal(id); changed.add(id); }
        } else {
          throw e;
        }
      }
      donePending(id, change);
    } catch (e) {
      if (e instanceof ApiError) continue;         // this storyboard was refused; the rest still sync
      throw e;
    }
  }
}

// 2. Bring in cloud changes
async function pullChanges(changed) {
  const index = await api("GET", "/api/storyboards");
  const remoteIds = new Set();
  for (const summary of index.storyboards) {
    const id = summary.storyboard_id;
    remoteIds.add(id);
    if (pendingChanges[id]) continue;              // our own change goes first
    const local = boards.find((b) => b.storyboard_id === id);
    if (!local || ts(summary.last_modified) > ts(local.last_modified)) {
      const { storyboard } = await api("GET", `/api/storyboards/${id}`);
      const now = boards.find((b) => b.storyboard_id === id);
      // Skip it if the user edited the storyboard while it was downloading.
      if (pendingChanges[id] || (now && now.last_modified !== local?.last_modified)) continue;
      replaceLocal(storyboard);
      changed.add(id);
    } else if (ts(summary.last_modified) < ts(local.last_modified)) {
      markPending(id, "put");                      // the cloud missed an edit
    }
  }
  const deletedIds = new Set();
  for (const tomb of index.deleted) {
    const id = tomb.storyboard_id;
    deletedIds.add(id);
    const local = boards.find((b) => b.storyboard_id === id);
    if (!local || remoteIds.has(id) || pendingChanges[id]) continue;
    if (ts(local.last_modified) > ts(tomb.deleted_at)) markPending(id, "put");   // edited after the delete
    else { removeLocal(id); changed.add(id); }
  }
  // Storyboards the cloud has never heard of (made offline, or before sync existed).
  for (const b of boards) {
    const id = b.storyboard_id;
    if (!remoteIds.has(id) && !deletedIds.has(id) && !pendingChanges[id]) markPending(id, "put");
  }
}

function replaceLocal(remote) {
  const i = boards.findIndex((b) => b.storyboard_id === remote.storyboard_id);
  if (i >= 0) boards[i] = remote; else boards.push(remote);
  store(boardsKey(), boards);
}

function removeLocal(id) {
  boards = boards.filter((b) => b.storyboard_id !== id);
  store(boardsKey(), boards);
}

// Show what another device changed, without disturbing what the user is doing.
function refreshAfterSync(changed) {
  if (!changed.size || !session) return;
  if (!$("list-view").hidden) return showList();
  if ($("editor-view").hidden || !board) return;
  const id = board.storyboard_id;
  if (!changed.has(id)) return;
  if (interacting || editingId) return setTimeout(() => refreshAfterSync(changed), 500);
  const fresh = boards.find((b) => b.storyboard_id === id);
  if (!fresh) {
    alert("This storyboard was deleted on another device.");
    return showList();
  }
  board = fresh;
  if (document.activeElement !== $("board-name")) $("board-name").value = board.title;
  renderEditor();
}

// Retry every 5 seconds while changes are waiting or there is no connection
// (so they go out soon after it returns), otherwise check every 30 seconds.
setInterval(() => {
  if (!session || syncing) return;
  const waiting = pendingCount() > 0 || syncState === "offline" || syncState === "error";
  if (Date.now() - lastAttempt >= (waiting ? 5000 : 30000)) syncNow();
}, 1000);
window.addEventListener("online", () => syncNow());

// ---------- tiny DOM helper ----------
function h(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key === "class") node.className = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else node[key] = value;
  }
  node.append(...children.filter((c) => c !== null && c !== undefined));
  return node;   // text goes in via append(), never innerHTML: no HTML injection
}

// ---------- views ----------
function show(view) {
  for (const id of ["auth-view", "list-view", "editor-view"]) $(id).hidden = id !== view;
  $("userbar").hidden = view === "auth-view";
}

// ---------- auth ----------
function setAuthMode(register) {
  registerMode = register;
  $("auth-title").textContent = register ? "Register" : "Log in";
  $("auth-submit").textContent = register ? "Create account" : "Log in";
  $("auth-toggle").textContent = register ? "Have an account? Log in" : "Need an account? Register";
  $("password").autocomplete = register ? "new-password" : "current-password";
  $("auth-error").textContent = "";
}

async function handleAuth(event) {
  event.preventDefault();
  const email = $("email").value.trim();
  const password = $("password").value;
  authError("Signing in...");
  try {
    if (registerMode) await api("POST", "/api/auth/register", { email, password }, false);
    const login = await api("POST", "/api/auth/login", { email, password }, false);
    session = { token: login.token, user: login.user };
  } catch (e) {
    return authError(e instanceof OfflineError
      ? "Cannot reach the server. Check your connection and try again."
      : e.message);
  }
  store(SESSION_KEY, session);
  $("auth-form").reset();
  authError("");
  startSession();
}

const authError = (msg) => { $("auth-error").textContent = msg; };

function startSession() {
  currentUser = session.user;
  adoptPrototypeStoryboards();
  boards = load(boardsKey(), []);
  pendingChanges = load(pendingKey(), {});
  changeCounter = Math.max(0, ...Object.values(pendingChanges).map((c) => c.v));
  $("user-email").textContent = currentUser.email;
  setSyncState(pendingCount() ? "pending" : "idle");
  showList();
  syncNow();
}

// Storyboards made in the earlier, browser-only version were stored under the email.
// Add them to the account (skipping any already there) and queue them for upload.
function adoptPrototypeStoryboards() {
  const oldKey = `ss_boards_${currentUser.email}`;
  const old = load(oldKey, null);
  if (!old) return;
  const mine = load(boardsKey(), []);
  const pending = load(pendingKey(), {});
  let v = Math.max(0, ...Object.values(pending).map((c) => c.v));
  for (const b of old) {
    if (mine.some((x) => x.storyboard_id === b.storyboard_id)) continue;
    mine.push({ ...b, owner_id: currentUser.user_id });
    pending[b.storyboard_id] = { op: "put", v: ++v };
  }
  store(boardsKey(), mine);
  store(pendingKey(), pending);
  localStorage.removeItem(oldKey);
}

async function logout() {
  if (session && pendingCount() && syncState !== "offline") await syncNow();   // send what is waiting
  if (session) api("POST", "/api/auth/logout").catch(() => {});
  endSession();
}

// Leave the signed-in state. The local copy and queued changes stay for the next sign-in.
function endSession(message = "") {
  clearTimeout(syncTimer);
  session = null;
  currentUser = null;
  boards = [];
  board = null;
  pendingChanges = {};
  localStorage.removeItem(SESSION_KEY);
  $("user-email").textContent = "";
  setSyncState("idle");
  setAuthMode(false);
  show("auth-view");
  if (message) authError(message);
}

// ---------- storyboard list ----------
function showList() {
  board = null;
  editingId = null;
  show("list-view");
  const list = $("board-list");
  list.replaceChildren();
  const sorted = [...boards].sort((a, b) => ts(b.last_modified) - ts(a.last_modified));
  $("list-empty").hidden = sorted.length > 0;

  for (const b of sorted) {
    list.append(h("li", {},
      h("span", { class: "title" }, b.title),
      h("span", { class: "muted" },
        `${b.elements.length} element${b.elements.length === 1 ? "" : "s"} · ` +
        new Date(b.last_modified).toLocaleDateString()),
      h("button", { type: "button", onclick: () => openBoard(b.storyboard_id) }, "Open"),
      h("button", { type: "button", class: "danger", onclick: () => deleteBoard(b) }, "Delete"),
    ));
  }
}

function createBoard(event) {
  event.preventDefault();
  const title = $("board-title").value.trim();
  if (!title) return;
  const created = nowIso();
  const b = { storyboard_id: uid(), title, created_date: created, last_modified: created,
              elements: [], links: [] };
  boards.push(b);
  $("board-form").reset();
  store(boardsKey(), boards);
  markPending(b.storyboard_id, "put");
  scheduleSync();
  openBoard(b.storyboard_id);
}

function deleteBoard(b) {
  if (!confirm(`Delete "${b.title}" and everything in it? This cannot be undone.`)) return;
  boards = boards.filter((x) => x.storyboard_id !== b.storyboard_id);
  store(boardsKey(), boards);
  markPending(b.storyboard_id, "delete");
  scheduleSync();
  showList();
}

// ---------- editor ----------
function openBoard(id) {
  board = boards.find((b) => b.storyboard_id === id);
  editingId = null;
  $("board-name").value = board.title;
  $("save-status").textContent = "";
  $("editor-error").textContent = "";
  show("editor-view");
  renderEditor();
}

function editorError(msg) { $("editor-error").textContent = msg; }

function renameBoard() {
  const title = $("board-name").value.trim();
  if (!title) { $("board-name").value = board.title; return editorError("Title cannot be empty."); }
  editorError("");
  if (title !== board.title) { board.title = title; persist(); }
}

function addElement(event) {
  event.preventDefault();
  const title = $("el-title").value.trim();
  if (!title) return editorError("Title cannot be empty.");
  editorError("");
  board.elements.push({
    element_id: uid(), title, type: $("el-type").value,
    description: $("el-desc").value.trim(),
  });
  $("el-title").value = "";
  $("el-desc").value = "";
  persist();
  renderEditor();
}

function saveElement(el, title, description) {
  title = title.trim();
  if (!title) return editorError("Title cannot be empty.");
  editorError("");
  el.title = title;
  el.description = description.trim();
  editingId = null;
  persist();
  renderEditor();
}

function removeElement(el) {
  // Like Storyboard.remove_element: also drop every link to or from it.
  board.elements = board.elements.filter((e) => e.element_id !== el.element_id);
  board.links = board.links.filter(
    (l) => l.source_element_id !== el.element_id && l.target_element_id !== el.element_id);
  persist();
  renderEditor();
}

function addLink(event) {
  event.preventDefault();
  const source = $("link-source").value;
  const target = $("link-target").value;
  if (!source || !target) return editorError("Add at least two elements first.");
  if (source === target) return editorError("An element cannot be linked to itself.");
  editorError("");
  board.links.push({ link_id: uid(), source_element_id: source,
                     target_element_id: target, relationship: $("link-rel").value.trim() });
  $("link-rel").value = "";
  persist();
  renderEditor();
}

function removeLink(link) {
  board.links = board.links.filter((l) => l.link_id !== link.link_id);
  persist();
  renderEditor();
}

const elementById = (id) => board.elements.find((e) => e.element_id === id);

function renderEditor() {
  renderBoard();
  renderColumns();
  renderLinkForm();
}

function setView(next) {
  view = next;
  $("board-wrap").hidden = view !== "board";
  $("list-wrap").hidden = view !== "list";
  $("view-board").setAttribute("aria-pressed", view === "board");
  $("view-list").setAttribute("aria-pressed", view === "list");
  hideStringMenu();
}

// ---------- bulletin board ----------
const SVG_NS = "http://www.w3.org/2000/svg";
const svgEl = (tag, attrs = {}) => {
  const node = document.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  return node;
};

// Notes without a saved position get a spot on a loose grid.
function ensurePositions() {
  board.elements.forEach((e, i) => {
    if (typeof e.x !== "number" || typeof e.y !== "number") {
      e.x = 24 + (i % 4) * (NOTE_W + 32) + (Math.floor(i / 4) % 2) * 16;
      e.y = 34 + Math.floor(i / 4) * 170;
    }
  });
}

function renderBoard() {
  hideStringMenu();
  ensurePositions();
  const cork = $("corkboard");
  cork.querySelectorAll(".note").forEach((n) => n.remove());
  for (const el of board.elements) cork.append(noteCard(el));
  drawStrings();
}

function noteCard(el) {
  const pin = h("div", { class: "pin", title: "Drag from here onto another note to tie a string" });
  pin.addEventListener("pointerdown", (e) => startString(e, el));

  const note = h("div", { class: `note type-${el.type}` }, pin, h("span", { class: "tag" }, el.type));
  note.dataset.id = el.element_id;
  note.style.left = `${el.x}px`;
  note.style.top = `${el.y}px`;

  if (el.element_id === editingId) {
    const title = h("input", { value: el.title, "aria-label": "Title" });
    const desc = h("textarea", { rows: 3, value: el.description, "aria-label": "Description" });
    note.append(title, desc, h("div", { class: "actions" },
      h("button", { type: "button", class: "small", onclick: () => saveElement(el, title.value, desc.value) }, "Save"),
      h("button", { type: "button", class: "small secondary",
                    onclick: () => { editingId = null; editorError(""); renderEditor(); } }, "Cancel")));
  } else {
    note.append(
      h("strong", {}, el.title),
      el.description ? h("p", {}, el.description) : null,
      h("div", { class: "actions" },
        h("button", { type: "button", class: "small secondary",
                      onclick: () => { editingId = el.element_id; renderEditor(); } }, "Edit"),
        h("button", { type: "button", class: "small danger", onclick: () => removeElement(el) }, "Delete")));
    note.addEventListener("pointerdown", (e) => startDrag(e, note, el));
  }
  return note;
}

// Dragging a note around the board.
function startDrag(e, note, el) {
  if (e.button !== 0 || e.target.closest("button, input, textarea, .pin")) return;
  const cork = $("corkboard");
  const startX = e.clientX, startY = e.clientY, origX = el.x, origY = el.y;
  note.setPointerCapture(e.pointerId);
  note.classList.add("dragging");
  interacting = true;

  const move = (ev) => {
    const maxX = cork.clientWidth - NOTE_W;
    const maxY = cork.clientHeight - note.offsetHeight;
    el.x = Math.round(Math.min(Math.max(0, origX + ev.clientX - startX), Math.max(0, maxX)));
    el.y = Math.round(Math.min(Math.max(0, origY + ev.clientY - startY), Math.max(0, maxY)));
    note.style.left = `${el.x}px`;
    note.style.top = `${el.y}px`;
    drawStrings();
  };
  const end = () => {
    note.removeEventListener("pointermove", move);
    note.removeEventListener("pointerup", end);
    note.removeEventListener("pointercancel", end);
    note.classList.remove("dragging");
    interacting = false;
    persist();                       // auto-save the new position
  };
  note.addEventListener("pointermove", move);
  note.addEventListener("pointerup", end);
  note.addEventListener("pointercancel", end);
}

// Dragging from a pin to another note ties a new string.
function startString(e, el) {
  if (e.button !== 0) return;
  e.preventDefault();
  e.stopPropagation();
  const pin = e.currentTarget;
  const cork = $("corkboard");
  const svg = $("strings");
  const origin = { x: el.x + NOTE_W / 2, y: el.y + 3 };
  const temp = svgEl("line", { class: "temp", x1: origin.x, y1: origin.y, x2: origin.x, y2: origin.y });
  svg.append(temp);
  pin.setPointerCapture(e.pointerId);
  interacting = true;

  const noteUnder = (ev) => {
    const target = document.elementFromPoint(ev.clientX, ev.clientY)?.closest(".note");
    return target && target.dataset.id !== el.element_id ? target : null;
  };
  let highlighted = null;
  const move = (ev) => {
    const rect = cork.getBoundingClientRect();
    temp.setAttribute("x2", ev.clientX - rect.left - cork.clientLeft);
    temp.setAttribute("y2", ev.clientY - rect.top - cork.clientTop);
    const over = noteUnder(ev);
    if (over !== highlighted) {
      highlighted?.classList.remove("drop-target");
      over?.classList.add("drop-target");
      highlighted = over;
    }
  };
  const end = (ev) => {
    interacting = false;
    pin.removeEventListener("pointermove", move);
    pin.removeEventListener("pointerup", end);
    pin.removeEventListener("pointercancel", end);
    temp.remove();
    highlighted?.classList.remove("drop-target");
    if (ev.type === "pointercancel") return;

    const target = noteUnder(ev);
    if (target) {
      // Cancel on the prompt means "never mind", an empty answer means "no label".
      const rel = prompt("How are these connected? (optional, e.g. \"lives in\")", "");
      if (rel !== null) {
        editorError("");
        board.links.push({ link_id: uid(), source_element_id: el.element_id,
                           target_element_id: target.dataset.id, relationship: rel.trim() });
        persist();
        renderEditor();
      }
    } else if (document.elementFromPoint(ev.clientX, ev.clientY)?.closest(".note")) {
      editorError("An element cannot be linked to itself.");
    }
  };
  pin.addEventListener("pointermove", move);
  pin.addEventListener("pointerup", end);
  pin.addEventListener("pointercancel", end);
}

// Red strings: a drooping curve from pin to pin, with the relationship as a label.
function drawStrings() {
  const svg = $("strings");
  svg.replaceChildren();
  for (const link of board.links) {
    const a = elementById(link.source_element_id);
    const b = elementById(link.target_element_id);
    if (!a || !b) continue;
    const x1 = a.x + NOTE_W / 2, y1 = a.y + 3;
    const x2 = b.x + NOTE_W / 2, y2 = b.y + 3;
    const sag = 30 + Math.hypot(x2 - x1, y2 - y1) * 0.15;     // longer strings droop more
    const cx = (x1 + x2) / 2, cy = (y1 + y2) / 2 + sag;
    const d = `M ${x1} ${y1} Q ${cx} ${cy} ${x2} ${y2}`;

    const hit = svgEl("path", { class: "hit", d });
    hit.addEventListener("click", (e) => showStringMenu(e, link));
    svg.append(svgEl("path", { class: "string", d }), hit);

    if (link.relationship) {
      const label = svgEl("text", { class: "string-label",
        x: (x1 + 2 * cx + x2) / 4, y: (y1 + 2 * cy + y2) / 4 + 4 });   // midpoint of the curve
      label.textContent = link.relationship;
      svg.append(label);
    }
  }
}

function showStringMenu(e, link) {
  e.stopPropagation();
  hideStringMenu();
  const cork = $("corkboard");
  const rect = cork.getBoundingClientRect();
  const menu = h("div", { class: "string-menu", id: "string-menu" },
    h("button", { type: "button", class: "small", onclick: () => {
      hideStringMenu();
      const rel = prompt("Relationship", link.relationship);
      if (rel !== null) { link.relationship = rel.trim(); persist(); renderEditor(); }
    } }, "Edit label"),
    h("button", { type: "button", class: "small danger", onclick: () => {
      hideStringMenu();
      removeLink(link);
    } }, "Remove string"));
  menu.style.left = `${Math.min(e.clientX - rect.left, cork.clientWidth - 190)}px`;
  menu.style.top = `${e.clientY - rect.top + 8}px`;
  cork.append(menu);
}

function hideStringMenu() { $("string-menu")?.remove(); }

function renderColumns() {
  const columns = $("columns");
  columns.replaceChildren();
  for (const type of TYPES) {
    const col = h("div", { class: "column" }, h("h3", {}, `${type}s`));
    for (const el of board.elements.filter((e) => e.type === type)) {
      col.append(el.element_id === editingId ? editCard(el) : viewCard(el));
    }
    columns.append(col);
  }
}

function viewCard(el) {
  const connected = board.links
    .filter((l) => l.source_element_id === el.element_id || l.target_element_id === el.element_id)
    .map((l) => {
      const outgoing = l.source_element_id === el.element_id;
      const other = elementById(outgoing ? l.target_element_id : l.source_element_id);
      const rel = l.relationship ? ` (${l.relationship})` : "";
      return `${outgoing ? "→" : "←"} ${other.title}${rel}`;
    });
  return h("div", { class: "element" },
    h("strong", {}, el.title),
    el.description ? h("p", {}, el.description) : null,
    connected.length ? h("p", { class: "connections" }, connected.join("  ·  ")) : null,
    h("div", { class: "actions" },
      h("button", { type: "button", class: "small secondary",
                    onclick: () => { editingId = el.element_id; renderEditor(); } }, "Edit"),
      h("button", { type: "button", class: "small danger", onclick: () => removeElement(el) }, "Delete"),
    ),
  );
}

function editCard(el) {
  const title = h("input", { value: el.title, "aria-label": "Title" });
  const desc = h("textarea", { rows: 3, value: el.description, "aria-label": "Description" });
  return h("div", { class: "element" }, title, desc,
    h("div", { class: "actions" },
      h("button", { type: "button", class: "small", onclick: () => saveElement(el, title.value, desc.value) }, "Save"),
      h("button", { type: "button", class: "small secondary",
                    onclick: () => { editingId = null; editorError(""); renderEditor(); } }, "Cancel"),
    ),
  );
}

function renderLinkForm() {
  const options = board.elements.map(
    (e) => h("option", { value: e.element_id }, `${e.title} (${e.type})`));
  for (const id of ["link-source", "link-target"]) {
    const select = $(id);
    const previous = select.value;
    select.replaceChildren(...options.map((o) => o.cloneNode(true)));
    if (previous && elementById(previous)) select.value = previous;
  }
  // Default the second dropdown to a different element when possible.
  if (board.elements.length > 1 && $("link-source").value === $("link-target").value) {
    $("link-target").selectedIndex = ($("link-source").selectedIndex + 1) % board.elements.length;
  }

  const list = $("link-list");
  list.replaceChildren();
  for (const l of board.links) {
    list.append(h("li", {},
      h("span", { class: "grow" },
        elementById(l.source_element_id).title, " ",
        h("span", { class: "rel" }, l.relationship ? `— ${l.relationship} →` : "→"),
        " ", elementById(l.target_element_id).title),
      h("button", { type: "button", class: "small danger", onclick: () => removeLink(l) }, "Remove"),
    ));
  }
}

// ---------- wiring ----------
$("auth-form").addEventListener("submit", handleAuth);
$("auth-toggle").addEventListener("click", (e) => { e.preventDefault(); setAuthMode(!registerMode); });
$("logout-btn").addEventListener("click", logout);
$("sync-btn").addEventListener("click", () => syncNow());
$("home-link").addEventListener("click", (e) => { e.preventDefault(); if (currentUser) showList(); });
$("board-form").addEventListener("submit", createBoard);
$("back-btn").addEventListener("click", showList);
$("board-name").addEventListener("change", renameBoard);
$("element-form").addEventListener("submit", addElement);
$("link-form").addEventListener("submit", addLink);
$("view-board").addEventListener("click", () => setView("board"));
$("view-list").addEventListener("click", () => setView("list"));
document.addEventListener("click", hideStringMenu);
setView("board");

// Stay signed in across visits: use the saved session, and keep working even if the server is down.
session = load(SESSION_KEY, null);
if (session) startSession(); else show("auth-view");
