// StoryStrings web prototype.
// DEMO ONLY: accounts and storyboards live in this browser's localStorage.
// Real authentication and cloud sync will come from the server (see auth/).

const TYPES = ["character", "setting", "plot", "mythology"];
const USERS_KEY = "ss_users";
const SESSION_KEY = "ss_session";
const boardKey = (email) => `ss_board_${email}`;

const $ = (id) => document.getElementById(id);
let registerMode = false;
let currentEmail = null;
let elements = [];

// ---------- helpers ----------
const load = (key, fallback) => JSON.parse(localStorage.getItem(key) || "null") ?? fallback;
const save = (key, value) => localStorage.setItem(key, JSON.stringify(value));

async function hash(text) {
  const bytes = new TextEncoder().encode(text);
  const digest = await crypto.subtle.digest("SHA-256", bytes);
  return [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

// ---------- auth ----------
function setAuthMode(register) {
  registerMode = register;
  $("auth-title").textContent = register ? "Register" : "Log in";
  $("auth-submit").textContent = register ? "Create account" : "Log in";
  $("auth-toggle").textContent = register ? "Have an account? Log in" : "Need an account? Register";
  $("auth-error").textContent = "";
}

async function handleAuth(event) {
  event.preventDefault();
  const email = $("email").value.trim().toLowerCase();
  const password = $("password").value;
  const users = load(USERS_KEY, {});
  const passwordHash = await hash(password);

  if (registerMode) {
    if (users[email]) return showError("An account with that email already exists.");
    users[email] = passwordHash;
    save(USERS_KEY, users);
  } else if (users[email] !== passwordHash) {
    return showError("Incorrect email or password.");
  }
  $("auth-form").reset();
  startSession(email);
}

const showError = (msg) => { $("auth-error").textContent = msg; };

function startSession(email) {
  currentEmail = email;
  sessionStorage.setItem(SESSION_KEY, email);
  elements = load(boardKey(email), []);
  $("user-email").textContent = email;
  render();
  showView(true);
}

function logout() {
  sessionStorage.removeItem(SESSION_KEY);
  currentEmail = null;
  elements = [];
  setAuthMode(false);
  showView(false);
}

function showView(loggedIn) {
  $("auth-view").hidden = loggedIn;
  $("board-view").hidden = !loggedIn;
  $("userbar").hidden = !loggedIn;
}

// ---------- storyboard ----------
function persist() {
  save(boardKey(currentEmail), elements);
  $("save-status").textContent = `Saved ${new Date().toLocaleTimeString()}`;
}

function addElement(event) {
  event.preventDefault();
  elements.push({
    id: crypto.randomUUID(),
    type: $("el-type").value,
    title: $("el-title").value.trim(),
    description: $("el-desc").value.trim(),
  });
  $("el-title").value = "";
  $("el-desc").value = "";
  persist();
  render();
}

function removeElement(id) {
  elements = elements.filter((e) => e.id !== id);
  persist();
  render();
}

function render() {
  const columns = $("columns");
  columns.replaceChildren();
  for (const type of TYPES) {
    const col = document.createElement("div");
    col.className = "column";
    const heading = document.createElement("h3");
    heading.textContent = `${type}s`;
    col.append(heading);

    for (const el of elements.filter((e) => e.type === type)) {
      const card = document.createElement("div");
      card.className = "element";
      const title = document.createElement("strong");
      title.textContent = el.title;           // textContent: no HTML injection
      const desc = document.createElement("p");
      desc.textContent = el.description;
      const del = document.createElement("button");
      del.type = "button";
      del.textContent = "Delete";
      del.addEventListener("click", () => removeElement(el.id));
      card.append(title, desc, del);
      col.append(card);
    }
    columns.append(col);
  }
}

// ---------- wiring ----------
$("auth-form").addEventListener("submit", handleAuth);
$("auth-toggle").addEventListener("click", (e) => { e.preventDefault(); setAuthMode(!registerMode); });
$("logout-btn").addEventListener("click", logout);
$("element-form").addEventListener("submit", addElement);

const existing = sessionStorage.getItem(SESSION_KEY);
if (existing) startSession(existing);
