import csv
import io
import json
import secrets
from datetime import datetime
from html import escape
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse, Response as RawResponse
from pydantic import BaseModel, Field, field_validator

app = FastAPI()

# Devices are saved in items.json next to this file, so they survive restarts.
# Each device is a record:  {"name": "...", "details": "..."}
DATA_FILE = Path(__file__).parent / "items.json"
MAX_DETAILS = 255
DATE_FORMAT = "%d.%m.%Y"            # DD.MM.YYYY, e.g. 29.11.2026
MIGRATION_DATE = "17.11.2026"       # "Date Added" given to devices created before the field existed


# ---------------------------------------------------------------------------
# Data model - what a POST /items request body must look like
# ---------------------------------------------------------------------------
class DeviceUpdate(BaseModel):
    """The fields that can be edited (PUT). The name is NOT here - it can't be changed."""
    date_added: str
    details: str = Field(min_length=1, max_length=MAX_DETAILS)

    # Strip spaces first, so "   " counts as empty
    @field_validator("details", "date_added", mode="before")
    @classmethod
    def strip_spaces(cls, value):
        return value.strip() if isinstance(value, str) else value

    # The date must be a real date written as DD.MM.YYYY (31.02.2026 is rejected)
    @field_validator("date_added")
    @classmethod
    def check_date(cls, value):
        try:
            datetime.strptime(value, DATE_FORMAT)
        except ValueError:
            raise ValueError("date_added must be a valid date in DD.MM.YYYY format")
        return value


class Device(DeviceUpdate):
    """A new device (POST): the editable fields + the name."""
    name: str = Field(min_length=1)

    @field_validator("name", mode="before")
    @classmethod
    def strip_name(cls, value):
        return value.strip() if isinstance(value, str) else value


# ---------------------------------------------------------------------------
# Storage
# ---------------------------------------------------------------------------
def load_items():
    """Read the devices from the file and bring old records up to date:
      - plain names (from before details existed) -> records with empty details
      - records without "date_added"               -> date_added = 17.11.2026
    If anything was migrated, the file is saved right away."""
    if not DATA_FILE.exists():
        return [
            {"name": "iphone4", "date_added": MIGRATION_DATE, "details": "Apple phone, 2010"},
            {"name": "Android15", "date_added": MIGRATION_DATE, "details": "Google Android OS, version 15"},
        ]
    data = json.loads(DATA_FILE.read_text())
    devices, migrated = [], False
    for d in data:
        if not isinstance(d, dict):
            d, migrated = {"name": d, "details": ""}, True
        if "date_added" not in d:
            d, migrated = {"name": d["name"], "date_added": MIGRATION_DATE, "details": d.get("details", "")}, True
        devices.append(d)
    if migrated:
        DATA_FILE.write_text(json.dumps(devices, indent=2))
    return devices


def save_items():
    """Write the current list to the file."""
    DATA_FILE.write_text(json.dumps(items, indent=2))


items = load_items()


# ---------------------------------------------------------------------------
# Login
# ---------------------------------------------------------------------------
# Users are kept in user.txt next to this file, one per line:  username:password
USERS_FILE = Path(__file__).parent / "user.txt"
SESSION_COOKIE = "session"
SESSIONS = {}   # session token -> username. In memory, so a server restart logs everyone out.


def load_users():
    """Reads user.txt into a dict {username: password}. Lines starting with # are comments."""
    users = {}
    if USERS_FILE.exists():
        for line in USERS_FILE.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and ":" in line:
                username, password = line.split(":", 1)
                users[username.strip()] = password.strip()
    return users


def check_credentials(username, password):
    """True only if the user exists and the password matches.
    The file is read on every login, so changes to user.txt work without a restart."""
    expected = load_users().get(username)
    # compare_digest takes the same time whether the password is close or not
    return expected is not None and secrets.compare_digest(expected, password)


def current_user(request: Request):
    """Returns the logged-in username, or None."""
    return SESSIONS.get(request.cookies.get(SESSION_COOKIE, ""))


def require_login(request: Request):
    """Used by the API endpoints: 401 if the caller isn't logged in."""
    user = current_user(request)
    if not user:
        raise HTTPException(status_code=401, detail="Please log in first")
    return user


class Credentials(BaseModel):
    username: str
    password: str


# ---------------------------------------------------------------------------
# Page design (CSS). A normal string, NOT an f-string, so { } stay single.
# ---------------------------------------------------------------------------
STYLE = """
  * { box-sizing: border-box; }
  body {
    margin: 0;
    min-height: 100vh;
    display: flex;
    flex-direction: column;
    align-items: center;
    font-family: "Segoe UI", Arial, sans-serif;
    background: #f2f4f8;
    color: #1f2937;
  }
  .card {
    width: 100%;
    max-width: 640px;
    margin: 60px 16px 24px;
    padding: 32px;
    background: white;
    border-radius: 16px;
    box-shadow: 0 4px 24px rgba(0, 0, 0, 0.08);
  }
  h1 { margin: 0 0 4px; font-size: 26px; }
  .subtitle { margin: 0 0 24px; color: #6b7280; font-size: 14px; }
  .header { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; }

  /* --- device list --- */
  ul { list-style: none; padding: 0; margin: 0 0 24px; }
  li { display: flex; align-items: center; gap: 8px; margin-bottom: 8px; }
  /* Device Name | Date Added | Details - the header and every row use the same columns */
  .cols {
    flex: 1;
    display: grid;
    grid-template-columns: 28px minmax(0, 1.2fr) 96px minmax(0, 1.5fr);
    align-items: center;
    gap: 12px;
  }
  .list-header { display: flex; gap: 8px; margin-bottom: 6px; }
  .list-header .cols { padding: 0 14px; font-size: 12px; font-weight: 700; color: #4b5563;
                       text-transform: uppercase; letter-spacing: 0.03em; }
  .list-header .spacer { width: 88px; flex-shrink: 0; }   /* same width as the edit + X buttons */
  .dev-date { font-size: 13px; color: #374151; white-space: nowrap; }
  li a.cols {
    flex: 1;
    padding: 12px 14px;
    border-radius: 10px;
    background: #dcfce7;          /* light green record */
    color: inherit;
    text-decoration: none;
    transition: background 0.15s;
  }
  li a.cols:hover { background: #bbf7d0; }
  .num {
    flex-shrink: 0;
    width: 28px; height: 28px;
    display: inline-flex; align-items: center; justify-content: center;
    border-radius: 50%;
    background: #2563eb; color: white;
    font-size: 13px; font-weight: 600;
  }
  .dev-name { font-weight: 600; }
  .dev-name { word-break: break-word; }
  .dev-details { font-size: 13px; color: #6b7280; white-space: pre-wrap; word-break: break-word; }
  .dev-details.none { font-style: italic; color: #9ca3af; }
  .empty { color: #9ca3af; justify-content: center; padding: 16px; }

  /* --- buttons --- */
  button, .btn {
    display: inline-block;
    padding: 11px 18px;
    border: none;
    border-radius: 10px;
    background: #2563eb;
    color: white;
    font-size: 15px;
    font-weight: 600;
    text-decoration: none;
    cursor: pointer;
    white-space: nowrap;
  }
  button:hover, .btn:hover { background: #1d4ed8; }
  button.secondary { background: #f3f4f6; color: #374151; }
  button.secondary:hover { background: #e5e7eb; }
  button[aria-disabled="true"] { background: #93b4f5; cursor: not-allowed; }
  .del { width: 40px; flex-shrink: 0; padding: 8px 0; background: #dc2626; color: white; font-size: 14px; }   /* red X */
  .del:hover { background: #b91c1c; }
  .edit { width: 40px; flex-shrink: 0; padding: 8px 0; text-align: center; font-size: 15px;
          background: #2563eb; color: white; }                                       /* pencil */
  .edit:hover { background: #1d4ed8; }

  /* --- Download CSV button (under the list) --- */
  .csv-row { display: flex; justify-content: flex-end; margin: -12px 0 8px; }
  .btn.csv { display: inline-flex; align-items: center; gap: 8px; background: #16a34a; }
  .btn.csv:hover { background: #15803d; }
  .btn.csv svg { width: 20px; height: 20px; flex-shrink: 0; }

  /* --- "Are you sure?" dialog --- */
  .overlay { position: fixed; inset: 0; background: rgba(17, 24, 39, 0.45);
             display: none; align-items: center; justify-content: center; z-index: 10; }
  .overlay.open { display: flex; }
  .dialog { background: white; border-radius: 14px; padding: 24px 28px; width: 90%; max-width: 380px;
            box-shadow: 0 10px 40px rgba(0, 0, 0, 0.2); }
  .dialog h2 { margin: 0 0 8px; font-size: 20px; }
  .dialog p { margin: 0; color: #4b5563; font-size: 14px; line-height: 1.5; }
  .dialog .actions { margin-top: 20px; }
  button.danger { background: #dc2626; }
  button.danger:hover { background: #b91c1c; }

  /* --- view / edit mode --- */
  input:disabled, textarea:disabled { background: #f3f4f6; color: #374151; cursor: not-allowed; }
  .view-mode input:disabled, .view-mode textarea:disabled { cursor: default; }
  .hint { font-size: 12px; color: #6b7280; }
  .mode-badge { font-size: 12px; font-weight: 600; padding: 3px 10px; border-radius: 10px;
                vertical-align: middle; margin-left: 8px; }
  .mode-badge.view { background: #e0e7ff; color: #3730a3; }
  .mode-badge.edit { background: #fef3c7; color: #92400e; }

  /* --- My Devices page: light blue background --- */
  body.list-page { background: #dbeafe; }

  /* --- logged-in user: upper right corner of the screen, Log out under it --- */
  .userbox {
    position: absolute;
    top: 16px;
    right: 24px;
    display: flex;
    flex-direction: column;
    align-items: flex-end;
    gap: 4px;
    padding: 12px 16px;
    background: white;
    border-radius: 12px;
    box-shadow: 0 2px 12px rgba(0, 0, 0, 0.08);
  }
  .userbox .label { font-size: 12px; color: #6b7280; }
  .userbox .user { font-size: 14px; font-weight: 600; color: #1f2937; }
  .userbox button { margin-top: 6px; padding: 7px 14px; font-size: 13px; }

  /* --- form --- */
  label { display: block; font-weight: 600; font-size: 14px; margin: 18px 0 6px; }
  .req { color: #dc2626; }
  input, textarea {
    width: 100%;
    padding: 12px 14px;
    border: 1px solid #d1d5db;
    border-radius: 10px;
    font-size: 15px;
    font-family: inherit;
  }
  textarea { height: 110px; resize: vertical; }

  /* Date field: the visible box shows DD.MM.YYYY; an invisible native date input
     sits on top of it, so clicking anywhere on the box opens the calendar */
  .date-wrap { position: relative; max-width: 220px; }
  .date-wrap input#dateAdded { padding-right: 40px; background: white; cursor: pointer; }
  .date-wrap input#dateAdded:disabled { background: #f3f4f6; cursor: default; padding-right: 14px; }
  .date-wrap .cal-icon { position: absolute; right: 12px; top: 50%; transform: translateY(-50%);
                         pointer-events: none; font-size: 18px; }
  .date-wrap input#dateNative { position: absolute; inset: 0; width: 100%; height: 100%;
                                opacity: 0; cursor: pointer; padding: 0; border: none; }
  input:focus, textarea:focus { outline: none; border-color: #2563eb; box-shadow: 0 0 0 3px #dbe6ff; }
  input.invalid, textarea.invalid { border-color: #dc2626; }
  .field-row { display: flex; justify-content: space-between; font-size: 13px; margin-top: 4px; min-height: 18px; }
  .error { color: #dc2626; }
  .counter { color: #9ca3af; margin-left: auto; }
  .actions { display: flex; justify-content: flex-end; gap: 8px; margin-top: 24px; }
  .server-error { color: #dc2626; font-size: 13px; margin-top: 12px; min-height: 18px; }

  .links { margin-top: 16px; font-size: 13px; text-align: center; }
  .links a { color: #2563eb; text-decoration: none; margin: 0 6px; }
  footer {
    margin-top: auto;
    padding: 20px;
    width: 100%;
    text-align: center;
    color: #6b7280;
    font-size: 13px;
  }
"""


LOGOUT_SCRIPT = """
  function logout() {
    fetch("/logout", { method: "POST" }).then(() => { location.href = "/login"; });
  }
"""


def page(title, body, script="", body_class="", user=None):
    """Wraps a screen's content in the shared HTML shell (style + footer).
    If a user is given, shows who is logged in + Log out in the upper right corner."""
    userbox = ""
    if user:
        userbox = f"""
        <div class="userbox">
          <span class="label">Logged in as</span>
          <span class="user" id="currentUser">{escape(user)}</span>
          <button id="logoutBtn" onclick="logout()">Log out</button>
        </div>"""
    return f"""
    <html>
      <head>
        <meta charset="utf-8">
        <title>{title}</title>
        <style>{STYLE}</style>
      </head>
      <body class="{body_class}">
        {userbox}
        <div class="card">{body}</div>
        <footer>Hezi-Shemesh2026-2027</footer>
        <script>{LOGOUT_SCRIPT if user else ""}{script}</script>
      </body>
    </html>
    """


# ---------------------------------------------------------------------------
# Screen 0: login
# ---------------------------------------------------------------------------
LOGIN_SCRIPT = """
  const userInput = document.getElementById("username");
  const passInput = document.getElementById("password");
  const msg = document.getElementById("loginError");
  const loginBtn = document.getElementById("loginBtn");

  function login() {
    msg.textContent = "";
    if (!userInput.value.trim() || !passInput.value) {
      msg.textContent = "Please enter user name and password";
      return;
    }
    loginBtn.textContent = "Logging in...";
    fetch("/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username: userInput.value.trim(), password: passInput.value }),
    })
      .then((r) => {
        if (r.ok) { location.href = "/"; return; }      // logged in -> My Devices
        msg.textContent = r.status === 401 ? "Wrong user name or password"
                                           : "Login failed (server returned " + r.status + ")";
        passInput.value = "";
        passInput.focus();
        loginBtn.textContent = "Log in";
      });
  }

  // Enter in either field = click Log in
  [userInput, passInput].forEach((el) =>
    el.addEventListener("keydown", (e) => { if (e.key === "Enter") login(); }));
"""


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    if current_user(request):
        return RedirectResponse("/", status_code=303)      # already logged in
    body = """
      <h1>Log in</h1>
      <p class="subtitle">Enter your user name and password</p>

      <label for="username">User name</label>
      <input id="username" autocomplete="username" autofocus>

      <label for="password">Password</label>
      <input id="password" type="password" autocomplete="current-password">

      <div class="server-error" id="loginError"></div>
      <div class="actions">
        <button id="loginBtn" onclick="login()">Log in</button>
      </div>
    """
    return page("Log in", body, LOGIN_SCRIPT)


@app.post("/login")
def login(credentials: Credentials, response: Response):
    if not check_credentials(credentials.username, credentials.password):
        raise HTTPException(status_code=401, detail="Wrong user name or password")
    token = secrets.token_urlsafe(32)          # random, impossible to guess
    SESSIONS[token] = credentials.username
    # httponly: page JavaScript can't read the cookie (protects it from scripts)
    response.set_cookie(SESSION_COOKIE, token, httponly=True, samesite="lax")
    return {"logged_in": credentials.username}


@app.post("/logout")
def logout(request: Request, response: Response):
    SESSIONS.pop(request.cookies.get(SESSION_COOKIE, ""), None)
    response.delete_cookie(SESSION_COOKIE)
    return {"logged_out": True}


# A small "CSV file" icon (a page with a folded corner and the letters CSV)
CSV_ICON = """<svg viewBox="0 0 24 24" aria-hidden="true">
  <path d="M6 2h8l5 5v13a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2z" fill="white" opacity="0.95"/>
  <path d="M14 2v5h5" fill="none" stroke="#16a34a" stroke-width="1.2"/>
  <text x="11.5" y="17.5" font-size="6.2" font-weight="700" text-anchor="middle"
        font-family="Arial, sans-serif" fill="#16a34a">CSV</text>
</svg>"""


# ---------------------------------------------------------------------------
# Screen 1: main screen - the device list
# ---------------------------------------------------------------------------
# JavaScript is kept in normal strings too, so its { } stay single.
LIST_SCRIPT = """
  const dialog = document.getElementById("confirmDialog");
  let pendingDelete = null;      // the device number waiting for "Yes, delete"

  // Clicking X asks first: "Are you sure?"
  function deleteDevice(number) {
    const row = document.querySelectorAll("ul li")[number - 1];
    const name = row.querySelector(".dev-name").textContent;
    document.getElementById("confirmName").textContent = name;
    pendingDelete = number;
    dialog.classList.add("open");
    document.getElementById("confirmNo").focus();   // safe default: Enter = cancel
  }

  function closeDialog() {
    dialog.classList.remove("open");
    pendingDelete = null;
  }

  // Only after "Yes, delete" do we send the DELETE request
  function confirmDelete() {
    const number = pendingDelete;
    closeDialog();
    fetch("/items/" + number, { method: "DELETE" })
      .then((r) => {
        if (!r.ok) throw new Error("Server returned " + r.status);
        location.reload();
      })
      .catch((err) => { document.getElementById("msg").textContent = "Could not delete: " + err.message; });
  }

  document.getElementById("confirmNo").addEventListener("click", closeDialog);
  document.getElementById("confirmYes").addEventListener("click", confirmDelete);
  // Clicking the dark background or pressing Esc also cancels
  dialog.addEventListener("click", (e) => { if (e.target === dialog) closeDialog(); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeDialog(); });
"""


@app.get("/", response_class=HTMLResponse)
def root(request: Request):
    user = current_user(request)
    if not user:
        return RedirectResponse("/login", status_code=303)   # not logged in -> login screen

    rows = []
    for number, d in enumerate(items, start=1):
        details = (f'<span class="dev-details">{escape(d["details"])}</span>' if d["details"]
                   else '<span class="dev-details none">No details</span>')
        rows.append(
            f'<li><a class="cols" href="/devices/{number}"><span class="num">{number}</span>'
            f'<span class="dev-name">{escape(d["name"])}</span>'
            f'<span class="dev-date">{escape(d["date_added"])}</span>'
            f'{details}</a>'
            f'<a class="btn edit" href="/devices/{number}/edit?from=list" title="Edit">✎</a>'
            f'<button class="del" onclick="deleteDevice({number})" title="Delete">✕</button></li>'
        )
    list_html = "".join(rows) or '<li class="empty">No devices yet - add one</li>'

    body = f"""
      <div class="header">
        <div>
          <h1>My Devices</h1>
          <p class="subtitle">{len(items)} devices - click one to see its details</p>
        </div>
        <a class="btn" href="/add" id="addDeviceBtn">+ Add device</a>
      </div>
      <div class="list-header">
        <div class="cols"><span></span><span>Device Name</span><span>Date Added</span><span>Details</span></div>
        <span class="spacer"></span>
      </div>
      <ul>{list_html}</ul>
      <div class="csv-row">
        <a class="btn csv" id="downloadCsvBtn" href="/items.csv" download title="Download CSV">
          {CSV_ICON}<span>CSV</span>
        </a>
      </div>
      <div class="server-error" id="msg"></div>
      <div class="links">
        <a href="/items">View JSON</a> | <a href="/docs">API docs</a>
      </div>

      <div class="overlay" id="confirmDialog" role="dialog" aria-modal="true" aria-labelledby="confirmTitle">
        <div class="dialog">
          <h2 id="confirmTitle">Are you sure?</h2>
          <p>Delete <b id="confirmName"></b>? This can't be undone.</p>
          <div class="actions">
            <button class="secondary" id="confirmNo">Cancel</button>
            <button class="danger" id="confirmYes">Yes, delete</button>
          </div>
        </div>
      </div>
    """
    return page("My Devices", body, LIST_SCRIPT, body_class="list-page", user=user)


# ---------------------------------------------------------------------------
# Screen 2: the device form - one screen in 3 modes
#   add  (/add)                 all fields empty and editable
#   view (/devices/N)           all fields read-only, Edit button
#   edit (/devices/N/edit)      name disabled, date + details editable
# ---------------------------------------------------------------------------
# FORM (mode, where to save, where to go after) is set per page, before this script runs
FORM_SCRIPT = """
  const nameInput = document.getElementById("name");
  const dateInput = document.getElementById("dateAdded");      // visible, shows DD.MM.YYYY
  const dateNative = document.getElementById("dateNative");    // invisible calendar input
  const dateError = document.getElementById("dateError");
  const detailsInput = document.getElementById("details");
  const saveBtn = document.getElementById("saveBtn");
  const nameError = document.getElementById("nameError");
  const detailsError = document.getElementById("detailsError");
  const counter = document.getElementById("counter");
  const serverError = document.getElementById("serverError");
  const MAX = Number(detailsInput.getAttribute("maxlength"));

  // A field counts as filled only if it has more than spaces
  function isFilled(input) { return input.value.trim().length > 0; }

  // The calendar gives YYYY-MM-DD; show and send it as DD.MM.YYYY
  function onDatePicked() {
    if (dateNative.value) {
      const [y, m, d] = dateNative.value.split("-");
      dateInput.value = d + "." + m + "." + y;
    } else {
      dateInput.value = "";
    }
    updateForm();
  }

  // Save is allowed only when all fields are filled
  function updateForm() {
    const ready = isFilled(nameInput) && isFilled(dateInput) && isFilled(detailsInput);
    saveBtn.setAttribute("aria-disabled", ready ? "false" : "true");
    counter.textContent = detailsInput.value.length + " / " + MAX;
    // Clear a field's error as soon as the user fixes it
    if (isFilled(nameInput)) { nameError.textContent = ""; nameInput.classList.remove("invalid"); }
    if (isFilled(dateInput)) { dateError.textContent = ""; dateInput.classList.remove("invalid"); }
    if (isFilled(detailsInput)) { detailsError.textContent = ""; detailsInput.classList.remove("invalid"); }
  }

  function showErrors() {
    if (!isFilled(nameInput)) {
      nameError.textContent = "plz add a device name";
      nameInput.classList.add("invalid");
    }
    if (!isFilled(dateInput)) {
      dateError.textContent = "plz add a date";
      dateInput.classList.add("invalid");
    }
    if (!isFilled(detailsInput)) {
      detailsError.textContent = "plz add details";
      detailsInput.classList.add("invalid");
    }
  }

  function saveDevice() {
    serverError.textContent = "";
    if (saveBtn.getAttribute("aria-disabled") === "true") {
      showErrors();          // the user tried to save with a missing field
      return;
    }
    saveBtn.setAttribute("aria-disabled", "true");
    saveBtn.textContent = "Saving...";
    // add -> POST with the name;  edit -> PUT without it (the name can't change)
    const body = { date_added: dateInput.value, details: detailsInput.value };
    if (FORM.mode === "add") body.name = nameInput.value;
    fetch(FORM.saveUrl, {
      method: FORM.method,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    })
      .then((r) => {
        if (!r.ok) throw new Error("Server returned " + r.status);
        location.href = FORM.afterSave;
      })
      .catch((err) => {
        serverError.textContent = "Could not save the device: " + err.message;
        saveBtn.textContent = "Save";
        updateForm();
      });
  }

  if (FORM.mode !== "view") {
    // Clicking the date box opens the calendar
    dateNative.addEventListener("click", () => { try { dateNative.showPicker(); } catch (e) {} });
    dateNative.addEventListener("change", onDatePicked);
    dateNative.addEventListener("input", onDatePicked);
    // Leaving the details box empty (after typing a name) shows the message right away
    detailsInput.addEventListener("blur", () => {
      if (!isFilled(detailsInput) && isFilled(nameInput)) showErrors();
    });
    nameInput.addEventListener("input", updateForm);
    detailsInput.addEventListener("input", updateForm);
    updateForm();
  }
"""


def device_form(mode, device=None, number=None, back_url="/"):
    """Builds the device screen. mode = "add", "view" or "edit"."""
    device = device or {"name": "", "date_added": "", "details": ""}
    name, date, details = (escape(device[k]) for k in ("name", "date_added", "details"))
    # The calendar input needs YYYY-MM-DD
    iso = (datetime.strptime(device["date_added"], DATE_FORMAT).strftime("%Y-%m-%d")
           if device["date_added"] else "")

    view, edit = mode == "view", mode == "edit"
    titles = {"add": "Add device", "view": "Device details", "edit": "Edit device"}
    badge = f'<span class="mode-badge {mode}">{mode.title()} mode</span>' if mode != "add" else ""
    subtitle = ("" if view else 'Fields marked <span class="req">*</span> are mandatory')
    star = "" if view else ' <span class="req">*</span>'

    # Name: editable only when adding.  Date + details: read-only only in view mode
    name_attr = "disabled" if (view or edit) else "autofocus"
    field_attr = "disabled" if view else ""
    date_picker = "" if view else (f'<input id="dateNative" type="date" value="{iso}" aria-label="Date added">'
                                   '<span class="cal-icon">📅</span>')
    name_hint = '<span class="hint" id="nameHint">The device name can\'t be changed</span>' if edit else ""

    if view:
        buttons = (f'<button class="secondary" id="backBtn" onclick="location.href=\'/\'">Back</button>'
                   f'<button id="editBtn" onclick="location.href=\'/devices/{number}/edit?from=view\'">Edit</button>')
    else:
        buttons = (f'<button class="secondary" id="cancelBtn" onclick="location.href=\'{back_url}\'">Cancel</button>'
                   '<button id="saveBtn" onclick="saveDevice()" aria-disabled="true">Save</button>')

    body = f"""
      <div class="{mode}-mode">
      <h1>{titles[mode]} {badge}</h1>
      <p class="subtitle">{subtitle}</p>

      <label for="name">Device name{star}</label>
      <input id="name" value="{name}" placeholder="e.g. iphone15" {name_attr}>
      <div class="field-row"><span class="error" id="nameError"></span>{name_hint}</div>

      <label for="dateAdded">Date added{star}</label>
      <div class="date-wrap">
        <input id="dateAdded" value="{date}" placeholder="DD.MM.YYYY" readonly tabindex="-1" {field_attr}>
        {date_picker}
      </div>
      <div class="field-row"><span class="error" id="dateError"></span></div>

      <label for="details">Device details{star}</label>
      <textarea id="details" maxlength="{MAX_DETAILS}" placeholder="e.g. Apple phone, 128GB, black"
                {field_attr}>{details}</textarea>
      <div class="field-row">
        <span class="error" id="detailsError"></span>
        <span class="counter" id="counter">{len(device["details"])} / {MAX_DETAILS}</span>
      </div>

      <div class="server-error" id="serverError"></div>
      <div class="actions">{buttons}</div>
      </div>
    """
    form = {"mode": mode,
            "saveUrl": "/items" if mode == "add" else f"/items/{number}",
            "method": "POST" if mode == "add" else "PUT",
            "afterSave": back_url}
    script = f"const FORM = {json.dumps(form)};" + FORM_SCRIPT
    return body, script


def find_device(item_id):
    """Returns the device for a 1-based number, or None."""
    return items[item_id - 1] if 1 <= item_id <= len(items) else None


def not_found_page(item_id, user):
    body = (f'<h1>Device not found</h1><p class="subtitle">There is no device #{item_id}.</p>'
            '<div class="actions"><button id="backBtn" onclick="location.href=\'/\'">Back to My Devices</button></div>')
    return HTMLResponse(page("Not found", body, user=user), status_code=404)


@app.get("/add", response_class=HTMLResponse)
def add_device_page(request: Request):
    user = current_user(request)
    if not user:
        return RedirectResponse("/login", status_code=303)
    body, script = device_form("add")
    return page("Add device", body, script, user=user)


@app.get("/devices/{item_id}", response_class=HTMLResponse)
def view_device_page(item_id: int, request: Request):
    user = current_user(request)
    if not user:
        return RedirectResponse("/login", status_code=303)
    device = find_device(item_id)
    if not device:
        return not_found_page(item_id, user)
    body, script = device_form("view", device, item_id)
    return page(f"{device['name']} - view", body, script, user=user)


@app.get("/devices/{item_id}/edit", response_class=HTMLResponse)
def edit_device_page(item_id: int, request: Request, source: str = Query("view", alias="from")):
    user = current_user(request)
    if not user:
        return RedirectResponse("/login", status_code=303)
    device = find_device(item_id)
    if not device:
        return not_found_page(item_id, user)
    # Cancel / Save go back where the user came from: the list, or the device's view screen
    back_url = "/" if source == "list" else f"/devices/{item_id}"
    body, script = device_form("edit", device, item_id, back_url)
    return page(f"{device['name']} - edit", body, script, user=user)


# ---------------------------------------------------------------------------
# API - every endpoint needs a logged-in user (401 otherwise)
# ---------------------------------------------------------------------------
@app.get("/items")
def list_items(user: str = Depends(require_login)):
    return items


CSV_HEADER = ["Device Name", "Date Added", "Details"]


@app.get("/items.csv")
def download_csv(user: str = Depends(require_login)):
    """All devices as a CSV file:  Device Name, Date Added, Details"""
    out = io.StringIO()
    writer = csv.writer(out)          # handles commas, quotes and new lines inside values
    writer.writerow(CSV_HEADER)
    for d in items:
        writer.writerow([d["name"], d["date_added"], d["details"]])
    filename = f"devices_{datetime.now():%Y-%m-%d}.csv"
    # "\ufeff" (BOM) at the start tells Excel the file is UTF-8, so Hebrew etc. show correctly
    return RawResponse(
        content="\ufeff" + out.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/items/{item_id}")
def get_item(item_id: int, user: str = Depends(require_login)):
    if item_id < 1 or item_id > len(items):
        raise HTTPException(status_code=404, detail=f"Item {item_id} not found")
    return items[item_id - 1]


@app.post("/items", status_code=201)
def create_item(device: Device, user: str = Depends(require_login)):
    # Pydantic already rejected a missing/empty name, date or details, a date
    # that isn't DD.MM.YYYY, or details over 255 chars, with a 422 error
    # before this function runs.
    record = {"name": device.name, "date_added": device.date_added, "details": device.details}
    items.append(record)
    save_items()          # write to items.json so it isn't lost on restart
    return record


@app.put("/items/{item_id}")
def update_item(item_id: int, changes: DeviceUpdate, user: str = Depends(require_login)):
    """Edits the date and details. The name is not part of DeviceUpdate,
    so a "name" sent in the body is ignored - it can't be changed."""
    device = find_device(item_id)
    if not device:
        raise HTTPException(status_code=404, detail=f"Item {item_id} not found")
    device["date_added"] = changes.date_added
    device["details"] = changes.details
    save_items()
    return device


@app.delete("/items/{item_id}")
def delete_item(item_id: int, user: str = Depends(require_login)):
    if item_id < 1 or item_id > len(items):
        raise HTTPException(status_code=404, detail=f"Item {item_id} not found")
    removed = items.pop(item_id - 1)      # pop removes it from the list and returns it
    save_items()                          # write the change to items.json
    return {"deleted": removed}
