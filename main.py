import json
from html import escape
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse

app = FastAPI()

# Items are saved in items.json next to this file, so they survive restarts
DATA_FILE = Path(__file__).parent / "items.json"


def load_items():
    """Read the items from the file. If the file doesn't exist yet, use the defaults."""
    if DATA_FILE.exists():
        return json.loads(DATA_FILE.read_text())
    return ["iphone4", "iphone4", "Android14", "Android15"]


def save_items():
    """Write the current list to the file."""
    DATA_FILE.write_text(json.dumps(items, indent=2))


items = load_items()


# The page design (CSS). It's a normal string, NOT an f-string,
# so the { } here don't need to be doubled.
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
    max-width: 480px;
    margin: 60px 16px 24px;
    padding: 32px;
    background: white;
    border-radius: 16px;
    box-shadow: 0 4px 24px rgba(0, 0, 0, 0.08);
  }
  h1 { margin: 0 0 4px; font-size: 26px; }
  .subtitle { margin: 0 0 24px; color: #6b7280; font-size: 14px; }
  ul { list-style: none; padding: 0; margin: 0 0 24px; }
  li { display: flex; align-items: center; gap: 8px; margin-bottom: 8px; }
  li a {
    flex: 1;
    display: flex;
    align-items: center;
    gap: 12px;
    padding: 12px 14px;
    border-radius: 10px;
    background: #f9fafb;
    color: inherit;
    text-decoration: none;
    transition: background 0.15s;
  }
  li a:hover { background: #e8efff; }
  .num {
    width: 28px; height: 28px;
    display: inline-flex; align-items: center; justify-content: center;
    border-radius: 50%;
    background: #2563eb; color: white;
    font-size: 13px; font-weight: 600;
  }
  .del {
    padding: 8px 12px;
    background: #f3f4f6;
    color: #6b7280;
    font-size: 14px;
  }
  .del:hover { background: #fee2e2; color: #dc2626; }
  .empty { color: #9ca3af; justify-content: center; padding: 16px; }
  .add-row { display: flex; gap: 8px; }
  input {
    flex: 1;
    padding: 12px 14px;
    border: 1px solid #d1d5db;
    border-radius: 10px;
    font-size: 15px;
  }
  input:focus { outline: none; border-color: #2563eb; box-shadow: 0 0 0 3px #dbe6ff; }
  button {
    padding: 12px 18px;
    border: none;
    border-radius: 10px;
    background: #2563eb;
    color: white;
    font-size: 15px;
    font-weight: 600;
    cursor: pointer;
  }
  button:hover { background: #1d4ed8; }
  button:disabled { background: #93b4f5; cursor: default; }
  .msg { min-height: 20px; margin-top: 8px; font-size: 13px; color: #dc2626; }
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


@app.get("/", response_class=HTMLResponse)
def root():
    # One <li> per item, each one a link to /items/<number>.
    # escape() makes names like <b>test</b> show as text instead of breaking the page.
    rows = "".join(
        f'<li><a href="/items/{number}"><span class="num">{number}</span>{escape(item)}</a>'
        f'<button class="del" onclick="deleteDevice({number})" title="Delete">✕</button></li>'
        for number, item in enumerate(items, start=1)
    )
    if not rows:
        rows = '<li class="empty">No devices yet - add one below</li>'

    return f"""
    <html>
      <head>
        <title>My Devices</title>
        <style>{STYLE}</style>
      </head>
      <body>
        <div class="card">
          <h1>My Devices</h1>
          <p class="subtitle">{len(items)} devices - click one to see its details</p>

          <ul>{rows}</ul>

          <div class="add-row">
            <input id="device" placeholder="New device name, e.g. iphone15" autofocus>
            <button id="addBtn" onclick="addDevice()">Add device</button>
          </div>
          <div class="msg" id="msg"></div>

          <div class="links">
            <a href="/items">View JSON</a> | <a href="/docs">API docs</a>
          </div>
        </div>

        <footer>Hezi-Shemesh2026-2027</footer>

        <script>
          // Pressing Enter in the box works like clicking the button
          document.getElementById("device").addEventListener("keydown", (e) => {{
            if (e.key === "Enter") addDevice();
          }});

          function addDevice() {{
            const input = document.getElementById("device");
            const msg = document.getElementById("msg");
            const btn = document.getElementById("addBtn");
            const name = input.value.trim();

            if (!name) {{ msg.textContent = "Please type a device name first."; return; }}

            btn.disabled = true;
            btn.textContent = "Adding...";
            fetch("/items?item=" + encodeURIComponent(name), {{ method: "POST" }})
              .then((r) => {{
                if (!r.ok) throw new Error("Server returned " + r.status);
                location.reload();
              }})
              .catch((err) => {{
                msg.textContent = "Could not add the device: " + err.message;
                btn.disabled = false;
                btn.textContent = "Add device";
              }});
          }}
          function deleteDevice(number) {{
            fetch("/items/" + number, {{ method: "DELETE" }})
              .then((r) => {{
                if (!r.ok) throw new Error("Server returned " + r.status);
                location.reload();
              }})
              .catch((err) => {{
                document.getElementById("msg").textContent = "Could not delete: " + err.message;
              }});
          }}
        </script>
      </body>
    </html>
    """


@app.get("/items")
def list_items():
    return items


@app.get("/items/{item_id}")
def get_item(item_id: int):
    if item_id < 1 or item_id > len(items):
        raise HTTPException(status_code=404, detail=f"Item {item_id} not found")
    return items[item_id - 1]


@app.post("/items")
def create_item(item: str):
    items.append(item)
    save_items()          # write to items.json so it isn't lost on restart
    return item


app.delete("/items/{item_id}")
def delete_item(item_id: int):
    if item_id < 1 or item_id > len(items):
        raise HTTPException(status_code=404, detail=f"Item {item_id} not found")
    removed = items.pop(item_id - 1)      # pop removes it from the list and returns it
    save_items()                          # write the change to items.json
    return {"deleted": removed}


@app.delete("/items/{item_id}")
def delete_item(item_id: int):
    if item_id < 1 or item_id > len(items):
        raise HTTPException(status_code=404, detail=f"Item {item_id} not found")
    removed = items.pop(item_id - 1)      # pop removes it from the list and returns it
    save_items()                          # write the change to items.json
    return {"deleted": removed}
