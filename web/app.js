// StoryStrings web prototype.
//
// DEMO ONLY: accounts and storyboards live in this browser's localStorage.
// The data shapes mirror the Python models (Storyboard / StoryElement /
// ElementLink) and the rules mirror StoryboardEditor, so this can later be
// pointed at the real server instead of localStorage.

const TYPES = ["character", "setting", "plot", "mythology"];
const USERS_KEY = "ss_users";
const SESSION_KEY = "ss_session";
const boardsKey = (email) => `ss_boards_${email}`;

const $ = (id) => document.getElementById(id);
const uid = () => crypto.randomUUID().replaceAll("-", "");
const nowIso = () => new Date().toISOString();

let registerMode = false;
let currentEmail = null;
let boards = [];          // all of the user's storyboards
let board = null;         // the storyboard open in the editor
let editingId = null;     // element currently being edited
let view = "board";       // "board" (bulletin board) or "list"
const NOTE_W = 190;       // note width in px (keeps string endpoints simple)

// ---------- storage ----------
const load = (key, fallback) => JSON.parse(localStorage.getItem(key) || "null") ?? fallback;
const store = (key, value) => localStorage.setItem(key, JSON.stringify(value));

async function hash(text) {
  const bytes = new TextEncoder().encode(text);
  const digest = await crypto.subtle.digest("SHA-256", bytes);
  return [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

// Auto-save: every change goes through here.
function persist() {
  if (board) board.last_modified = nowIso();
  store(boardsKey(currentEmail), boards);
  $("save-status").textContent = `Saved ${new Date().toLocaleTimeString()}`;
}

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
  const email = $("email").value.trim().toLowerCase();
  const password = $("password").value;
  if (password.length < 8) return authError("Password must be at least 8 characters.");

  const users = load(USERS_KEY, {});
  const passwordHash = await hash(password);
  if (registerMode) {
    if (users[email]) return authError("An account with that email already exists.");
    users[email] = passwordHash;
    store(USERS_KEY, users);
  } else if (users[email] !== passwordHash) {
    // Same message for unknown email and wrong password, like AuthService.
    return authError("Incorrect email or password.");
  }
  $("auth-form").reset();
  startSession(email);
}

const authError = (msg) => { $("auth-error").textContent = msg; };

function startSession(email) {
  currentEmail = email;
  sessionStorage.setItem(SESSION_KEY, email);
  boards = load(boardsKey(email), []);
  $("user-email").textContent = email;
  showList();
}

function logout() {
  sessionStorage.removeItem(SESSION_KEY);
  currentEmail = null;
  boards = [];
  board = null;
  setAuthMode(false);
  show("auth-view");
}

// ---------- storyboard list ----------
function showList() {
  board = null;
  editingId = null;
  show("list-view");
  const list = $("board-list");
  list.replaceChildren();
  const sorted = [...boards].sort((a, b) => b.last_modified.localeCompare(a.last_modified));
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
  const b = { storyboard_id: uid(), title, created_date: created,
              last_modified: created, elements: [], links: [] };
  boards.push(b);
  $("board-form").reset();
  store(boardsKey(currentEmail), boards);
  openBoard(b.storyboard_id);
}

function deleteBoard(b) {
  if (!confirm(`Delete "${b.title}" and everything in it? This cannot be undone.`)) return;
  boards = boards.filter((x) => x.storyboard_id !== b.storyboard_id);
  store(boardsKey(currentEmail), boards);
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
$("home-link").addEventListener("click", (e) => { e.preventDefault(); if (currentEmail) showList(); });
$("board-form").addEventListener("submit", createBoard);
$("back-btn").addEventListener("click", showList);
$("board-name").addEventListener("change", renameBoard);
$("element-form").addEventListener("submit", addElement);
$("link-form").addEventListener("submit", addLink);
$("view-board").addEventListener("click", () => setView("board"));
$("view-list").addEventListener("click", () => setView("list"));
document.addEventListener("click", hideStringMenu);
setView("board");

const existing = sessionStorage.getItem(SESSION_KEY);
if (existing) startSession(existing); else show("auth-view");
