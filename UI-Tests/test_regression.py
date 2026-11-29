"""
Regression tests for the My Devices app at http://127.0.0.1:8000/

Two sections:
  # UI  - tests that drive the browser (Playwright), marked @pytest.mark.ui
  # BE  - tests that call the server API directly (no browser), marked @pytest.mark.be

Each check(...) line is one row in the HTML report:
    success criteria | expected | actual | PASS/FAIL
The report is split into UI and BE, and shows each test's docstring under its name.

Before running:
  1. Start the server (in the FastAPI folder):   uvicorn main:app --reload
  2. The tests log in with the first user in ../user.txt
     (or set UI_USER and UI_PASS environment variables)
Run everything (in the UI-Tests folder):         python -m pytest test_regression.py -v
Run one section only:                            python -m pytest test_regression.py -m ui
                                                 python -m pytest test_regression.py -m be

Tests that create devices delete them again at the end, so items.json stays clean.
"""
import csv
import io
import time
import uuid

import pytest
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page, expect

URL = "http://127.0.0.1:8000"
MAX_DETAILS = 255
CSV_HEADER = ["Device Name", "Date Added", "Details"]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def unique(prefix):
    """A device name that's different every run, e.g. 'edit-test-1795947xxx-3fa1'."""
    return f"{prefix}-{int(time.time())}-{uuid.uuid4().hex[:4]}"


# The api_* helpers take a "requester": page.request in UI tests (uses the browser's
# login cookie), or the `api` fixture in BE tests. Both have .get/.post/.put/.delete.
def _req(requester):
    return requester.request if isinstance(requester, Page) else requester


def api_devices(requester):
    """All devices according to the server."""
    return _req(requester).get(f"{URL}/items").json()


def api_find(requester, name):
    """Returns (number, record) for a device name, or (None, None)."""
    for number, device in enumerate(api_devices(requester), start=1):
        if device["name"] == name:
            return number, device
    return None, None


def api_add(requester, name, date_added="17.11.2026", details="created by a test"):
    response = _req(requester).post(f"{URL}/items", data={
        "name": name, "date_added": date_added, "details": details})
    assert response.status == 201, f"Could not create test device: {response.status} {response.text()}"


def api_delete(requester, name):
    number, _ = api_find(requester, name)
    if number:
        _req(requester).delete(f"{URL}/items/{number}")


def parse_csv(text):
    """CSV text -> list of rows (each row a list of values). Removes the Excel BOM."""
    return list(csv.reader(io.StringIO(text.lstrip("\ufeff"))))


def list_rows(page: Page):
    """The devices shown on the main screen: [{name, date_added, details}, ...]"""
    rows = []
    for row in page.locator("ul li a.cols").all():
        details = row.locator(".dev-details")
        rows.append({
            "name": row.locator(".dev-name").inner_text(),
            "date_added": row.locator(".dev-date").inner_text(),
            "details": "" if "none" in (details.get_attribute("class") or "") else details.inner_text(),
        })
    return rows


def row_of(page: Page, name):
    """The <li> row on the main screen for this device name."""
    return page.locator("ul li").filter(has=page.locator(".dev-name", has_text=name))


def fill_new_device(page: Page, name="", date_iso="", details=""):
    """Fills the Add device form. date_iso is YYYY-MM-DD, like the calendar gives it."""
    if name:
        page.fill("#name", name)
    if date_iso:
        page.fill("#dateNative", date_iso)
    if details:
        page.fill("#details", details)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------
@pytest.fixture
def logged_in(page: Page, credentials):
    """A page that is already logged in.
    Logs in through the API - page.request shares cookies with the browser."""
    user, password = credentials
    response = page.request.post(f"{URL}/login", data={"username": user, "password": password})
    assert response.ok, f"Login failed ({response.status}) - check user.txt / UI_USER / UI_PASS"
    return page


@pytest.fixture
def temp_device(logged_in: Page):
    """Creates a device for the test and deletes it afterwards."""
    name = unique("test-device")
    api_add(logged_in, name, "17.11.2026", "original details")
    yield name
    api_delete(logged_in, name)


@pytest.fixture
def cleanup(logged_in: Page):
    """Tests add device names here; they are deleted at the end, even if the test fails."""
    names = []
    yield names
    for name in names:
        api_delete(logged_in, name)


# --- BE fixtures: talk to the server directly, no browser is opened ---
@pytest.fixture
def anon_api(playwright):
    """An API client that is NOT logged in."""
    ctx = playwright.request.new_context()
    yield ctx
    ctx.dispose()


@pytest.fixture
def api(playwright, credentials):
    """An API client that is logged in (keeps the session cookie like a browser)."""
    ctx = playwright.request.new_context()
    user, password = credentials
    response = ctx.post(f"{URL}/login", data={"username": user, "password": password})
    assert response.ok, f"Login failed ({response.status}) - check user.txt / UI_USER / UI_PASS"
    yield ctx
    ctx.dispose()


@pytest.fixture
def api_cleanup(api):
    """BE tests add device names here; they are deleted at the end, even if the test fails."""
    names = []
    yield names
    for name in names:
        api_delete(api, name)


# ###########################################################################
# #UI  -  tests that drive the browser
# ###########################################################################

# ===========================================================================
# UI - Login
# ===========================================================================
@pytest.mark.ui
def test_login_required(page: Page, check):
    """Not logged in -> the app shows the login screen"""
    page.goto(URL + "/")
    check("Opening / without login shows the login screen", f"{URL}/login", page.url)
    check("Login screen has a user name field", True, page.locator("#username").is_visible())
    check("Login screen has a password field", True, page.locator("#password").is_visible())


@pytest.mark.ui
def test_login_wrong_password(page: Page, check, credentials):
    """Wrong password -> error message, user stays on the login screen"""
    page.goto(URL + "/login")
    page.fill("#username", credentials[0])
    page.fill("#password", "definitely-wrong-password")
    page.click("#loginBtn")
    expect(page.locator("#loginError")).not_to_be_empty()
    check("Error message is shown", "Wrong user name or password", page.inner_text("#loginError"))
    check("User stays on the login screen", f"{URL}/login", page.url)


@pytest.mark.ui
def test_login_and_logout(page: Page, check, credentials):
    """Correct login -> My Devices with the user's name; Log out -> back to login"""
    page.goto(URL + "/login")
    page.fill("#username", credentials[0])
    page.fill("#password", credentials[1])
    with page.expect_navigation():
        page.click("#loginBtn")
    check("After login the user lands on My Devices", f"{URL}/", page.url)
    check("The logged-in user name is shown", credentials[0], page.inner_text("#currentUser"))
    page.click("#logoutBtn")
    page.wait_for_url(f"{URL}/login")
    check("Log out returns to the login screen", f"{URL}/login", page.url)
    page.goto(URL + "/")
    check("After log out, / needs a login again", f"{URL}/login", page.url)


# ===========================================================================
# UI - Main screen
# ===========================================================================
@pytest.mark.ui
def test_home_page_content(logged_in: Page, check):
    """Main screen shows the title, column headers, Add button and footer"""
    page = logged_in
    page.goto(URL + "/")
    check("Browser tab title is 'My Devices'", "My Devices", page.title())
    check("Page heading is 'My Devices'", "My Devices", page.locator("h1").inner_text())
    check("Column headers are Device Name / Date Added / Details",
          ["DEVICE NAME", "DATE ADDED", "DETAILS"],
          [t.upper() for t in page.locator(".list-header .cols span").all_inner_texts()[1:]])
    check("'+ Add device' button is shown", True, page.locator("#addDeviceBtn").is_visible())
    check("Footer shows the owner and years", "Hezi-Shemesh2026-2027", page.inner_text("footer"))


@pytest.mark.ui
def test_list_matches_api(logged_in: Page, check):
    """Every device in the list matches the server: name, date and details, in order"""
    page = logged_in
    expected = api_devices(page)
    page.goto(URL + "/")
    shown = list_rows(page)
    check("List shows the same number of devices as the API", len(expected), len(shown))
    check("Device names match the API, in order", [d["name"] for d in expected], [d["name"] for d in shown])
    check("Dates match the API, in order", [d["date_added"] for d in expected], [d["date_added"] for d in shown])
    check("Details match the API, in order", [d["details"] for d in expected], [d["details"] for d in shown])


# ===========================================================================
# UI - New device
# ===========================================================================
@pytest.mark.ui
def test_new_device_has_3_fields(logged_in: Page, check):
    """New device screen has exactly 3 fields: Device name, Date added, Device details"""
    page = logged_in
    page.goto(URL + "/")
    page.click("#addDeviceBtn")
    page.wait_for_url(f"{URL}/add")
    check("'+ Add device' opens the New device screen", f"{URL}/add", page.url)
    labels = [t.replace("*", "").strip() for t in page.locator("label").all_inner_texts()]
    check("The screen has 3 fields with these labels", ["Device name", "Date added", "Device details"], labels)
    check("Device name field is shown", True, page.locator("#name").is_visible())
    check("Date added field is shown", True, page.locator("#dateAdded").is_visible())
    check("Device details field is shown", True, page.locator("#details").is_visible())
    check("All fields start empty", ["", "", ""],
          [page.input_value("#name"), page.input_value("#dateAdded"), page.input_value("#details")])


@pytest.mark.ui
def test_new_device_all_fields_mandatory(logged_in: Page, check, cleanup):
    """All 3 fields are mandatory: marked with *, Save blocked and a message for each missing field"""
    page = logged_in
    name = unique("mandatory-test")
    cleanup.append(name)                       # in case it gets saved by mistake
    page.goto(URL + "/add")

    stars = [page.locator("label").nth(i).locator(".req").count() == 1 for i in range(3)]
    check("All 3 labels are marked with a red * (mandatory)", [True, True, True], stars)
    check("Save is blocked while the form is empty", "true", page.get_attribute("#saveBtn", "aria-disabled"))

    # Missing details
    fill_new_device(page, name=name, date_iso="2026-11-29")
    page.click("#saveBtn", force=True)        # force: click the greyed-out button anyway
    check("Missing details -> message", "plz add details", page.inner_text("#detailsError"))

    # Details with spaces only still count as missing
    page.fill("#details", "     ")
    check("Details with only spaces -> Save still blocked", "true", page.get_attribute("#saveBtn", "aria-disabled"))

    # Missing date
    page.goto(URL + "/add")
    fill_new_device(page, name=name, details="some details")
    page.click("#saveBtn", force=True)
    check("Missing date -> message", "plz add a date", page.inner_text("#dateError"))

    # Missing name
    page.goto(URL + "/add")
    fill_new_device(page, date_iso="2026-11-29", details="some details")
    page.click("#saveBtn", force=True)
    check("Missing name -> message", "plz add a device name", page.inner_text("#nameError"))

    check("User stays on the New device screen", f"{URL}/add", page.url)
    check("Nothing was saved", None, api_find(page, name)[0])


@pytest.mark.ui
def test_new_device_date_cannot_be_text(logged_in: Page, check, cleanup):
    """Date added can't be typed as text - only picked from the calendar (DD.MM.YYYY)"""
    page = logged_in
    name = unique("date-text-test")
    cleanup.append(name)
    page.goto(URL + "/add")

    check("The calendar input is a real date field", "date", page.get_attribute("#dateNative", "type"))
    check("The visible date box is read-only", True, page.locator("#dateAdded").get_attribute("readonly") is not None)

    page.locator("#dateAdded").press_sequentially("hello")
    check("Typing text into the date box does nothing", "", page.input_value("#dateAdded"))

    try:
        page.fill("#dateNative", "not a date")
        rejected = "accepted"
    except PlaywrightError:
        rejected = "rejected"
    check("The calendar field rejects text", "rejected", rejected)

    page.fill("#dateNative", "2026-11-29")
    check("A date picked in the calendar is shown as DD.MM.YYYY", "29.11.2026", page.input_value("#dateAdded"))


@pytest.mark.ui
def test_new_device_details_any_text_up_to_255(logged_in: Page, check, cleanup):
    """Device details accept any characters, up to 255 - not more"""
    page = logged_in
    name = unique("details-test")
    cleanup.append(name)
    special = "Hebrew שלום · digits 0123 · symbols !@#$%^&*()_+-=[]{}|;:'\",.<>/?`~ · <b>html</b>"

    page.goto(URL + "/add")
    page.fill("#details", "x" * 300)
    check("Typing 300 characters keeps only 255", MAX_DETAILS, len(page.input_value("#details")))
    check("Counter shows the limit", "255 / 255", page.inner_text("#counter"))

    page.fill("#details", "x" * MAX_DETAILS)
    check("Exactly 255 characters are allowed", MAX_DETAILS, len(page.input_value("#details")))

    # Save a device with special characters and read it back
    fill_new_device(page, name=name, date_iso="2026-11-29", details=special)
    with page.expect_navigation():
        page.click("#saveBtn")
    _, saved = api_find(page, name)
    check("Special characters are saved exactly as typed", special, saved and saved["details"])
    shown = next((r["details"] for r in list_rows(page) if r["name"] == name), None)
    check("Special characters are shown exactly on the main screen (not as HTML)", special, shown)


@pytest.mark.ui
def test_new_device_save(logged_in: Page, check, cleanup):
    """Filling all fields and clicking Save saves the device and shows it on the main screen"""
    page = logged_in
    name = unique("new-device")
    cleanup.append(name)
    page.goto(URL + "/")
    count_before = len(list_rows(page))

    page.click("#addDeviceBtn")
    fill_new_device(page, name=name, date_iso="2026-11-29", details="Samsung phone, 256GB")
    check("Save is allowed once all fields are filled", "false", page.get_attribute("#saveBtn", "aria-disabled"))
    with page.expect_navigation():
        page.click("#saveBtn")

    rows = list_rows(page)
    check("After Save the user is back on the main screen", f"{URL}/", page.url)
    check("The list grew by one device", count_before + 1, len(rows))
    check("The new device is last in the list", {"name": name, "date_added": "29.11.2026",
          "details": "Samsung phone, 256GB"}, rows[-1])
    check("The server saved name, date and details", {"name": name, "date_added": "29.11.2026",
          "details": "Samsung phone, 256GB"}, api_find(page, name)[1])


@pytest.mark.ui
def test_new_device_cancel(logged_in: Page, check, cleanup):
    """Cancel on the New device screen returns to the main screen without saving"""
    page = logged_in
    name = unique("cancel-test")
    cleanup.append(name)
    page.goto(URL + "/add")
    fill_new_device(page, name=name, date_iso="2026-11-29", details="should not be saved")
    page.click("#cancelBtn")
    page.wait_for_url(f"{URL}/")
    check("Cancel returns to the main screen", f"{URL}/", page.url)
    check("Nothing was saved", None, api_find(page, name)[0])


# ===========================================================================
# UI - View mode
# ===========================================================================
@pytest.mark.ui
def test_view_mode_then_edit_details(temp_device, logged_in: Page, check):
    """View mode is read-only; its Edit button opens Edit mode, where details can be changed"""
    page, name = logged_in, temp_device
    page.goto(URL + "/")
    row_of(page, name).locator("a.cols").click()
    page.wait_for_url(f"{URL}/devices/*")
    number, _ = api_find(page, name)

    check("Clicking a device opens View mode", f"{URL}/devices/{number}", page.url)
    check("View mode badge is shown", "View mode", page.inner_text(".mode-badge"))
    check("View mode shows the device's values", [name, "17.11.2026", "original details"],
          [page.input_value("#name"), page.input_value("#dateAdded"), page.input_value("#details")])
    check("All fields are read-only in View mode", [True, True, True],
          [page.is_disabled(f) for f in ("#name", "#dateAdded", "#details")])
    check("There is no Save button in View mode", 0, page.locator("#saveBtn").count())

    page.click("#editBtn")
    page.wait_for_url(f"{URL}/devices/{number}/edit*")
    check("Edit button opens Edit mode", "Edit mode", page.inner_text(".mode-badge"))

    page.fill("#details", "details changed from view mode")
    with page.expect_navigation():
        page.click("#saveBtn")
    check("After Save the user is back in View mode", f"{URL}/devices/{number}", page.url)
    check("View mode shows the new details", "details changed from view mode", page.input_value("#details"))
    check("The server saved the new details", "details changed from view mode", api_find(page, name)[1]["details"])


# ===========================================================================
# UI - Edit mode
# ===========================================================================
@pytest.mark.ui
def test_edit_details_can_be_saved(temp_device, logged_in: Page, check):
    """Edit mode (pencil on main screen): details and date can be changed and saved"""
    page, name = logged_in, temp_device
    page.goto(URL + "/")
    row_of(page, name).locator(".edit").click()
    page.wait_for_url("**/edit?from=list")
    check("Pencil button opens Edit mode", "Edit mode", page.inner_text(".mode-badge"))
    check("Edit mode starts with the current details", "original details", page.input_value("#details"))
    check("Details and date can be edited", [True, True],
          [page.is_editable("#details"), page.is_enabled("#dateNative")])

    page.fill("#details", "edited details")
    page.fill("#dateNative", "2026-12-01")
    with page.expect_navigation():
        page.click("#saveBtn")

    row = next((r for r in list_rows(page) if r["name"] == name), None)
    check("After Save the user is back on the main screen", f"{URL}/", page.url)
    check("Main screen shows the new details", "edited details", row and row["details"])
    check("Main screen shows the new date", "01.12.2026", row and row["date_added"])
    _, saved = api_find(page, name)
    check("The server saved the new details and date",
          {"date_added": "01.12.2026", "details": "edited details"},
          {"date_added": saved["date_added"], "details": saved["details"]})


@pytest.mark.ui
def test_edit_device_name_cannot_be_changed(temp_device, logged_in: Page, check):
    """Edit mode: the device name is disabled and can't be changed"""
    page, name = logged_in, temp_device
    page.goto(URL + "/")
    row_of(page, name).locator(".edit").click()
    page.wait_for_url("**/edit?from=list")

    check("Device name field is disabled", True, page.is_disabled("#name"))
    check("Device name field can't be edited", False, page.is_editable("#name"))
    check("Note explains the name can't be changed", "The device name can't be changed", page.inner_text("#nameHint"))

    # A user can't type into a disabled field - the click does nothing
    page.locator("#name").click(force=True)
    page.keyboard.type("NEW-NAME")
    check("Typing into the name field changes nothing", name, page.input_value("#name"))

    page.fill("#details", "saved with the name locked")
    with page.expect_navigation():
        page.click("#saveBtn")
    check("After Save the name is unchanged on the server", name, api_find(page, name)[1]["name"])


# ===========================================================================
# UI - Delete
# ===========================================================================
@pytest.mark.ui
def test_delete_cancel_keeps_device(temp_device, logged_in: Page, check):
    """Delete asks 'Are you sure?' - Cancel keeps the device"""
    page, name = logged_in, temp_device
    page.goto(URL + "/")
    row_of(page, name).locator(".del").click()
    check("'Are you sure?' popup is shown", True, page.locator("#confirmDialog").is_visible())
    check("Popup names the device", name, page.inner_text("#confirmName"))
    page.click("#confirmNo")
    check("Cancel closes the popup", False, page.locator("#confirmDialog").is_visible())
    check("The device is still in the list", True, name in [r["name"] for r in list_rows(page)])
    check("The device is still on the server", True, api_find(page, name)[0] is not None)


@pytest.mark.ui
def test_delete_device(logged_in: Page, check, cleanup):
    """Add a device, delete it with X + 'Yes, delete' - it's gone from the list and the server"""
    page = logged_in
    name = unique("to-be-deleted")
    cleanup.append(name)

    # Step 1: add it through the UI
    page.goto(URL + "/add")
    fill_new_device(page, name=name, date_iso="2026-11-29", details="will be deleted")
    with page.expect_navigation():
        page.click("#saveBtn")
    count_after_add = len(list_rows(page))
    check(f"Step 1 - device '{name}' was added to the list", True,
          name in [r["name"] for r in list_rows(page)])

    # Step 2: delete it with X -> Yes, delete
    row_of(page, name).locator(".del").click()
    expect(page.locator("#confirmDialog")).to_be_visible()
    with page.expect_navigation():
        page.click("#confirmYes")
    names = [r["name"] for r in list_rows(page)]
    check(f"Step 2 - device '{name}' is no longer in the list", False, name in names)
    check("Step 2 - list shrank by one device", count_after_add - 1, len(names))
    check(f"Step 2 - device '{name}' is gone from the server", None, api_find(page, name)[0])


# ===========================================================================
# UI - Download CSV
# ===========================================================================
@pytest.mark.ui
def test_csv_button_downloads_file(logged_in: Page, check):
    """Main screen: the CSV button sits under the last device and downloads a .csv file"""
    page = logged_in
    page.goto(URL + "/")
    button = page.locator("#downloadCsvBtn")
    check("CSV button is shown", True, button.is_visible())
    # (the icon itself also contains the letters CSV, so read the caption <span> only)
    check("Button caption is 'CSV'", "CSV", button.locator("span").inner_text().strip())
    check("Button has a CSV icon", 1, button.locator("svg").count())

    last_row = page.locator("ul li").last.bounding_box()
    check("Button is under the last device in the list", True,
          button.bounding_box()["y"] >= last_row["y"] + last_row["height"])

    with page.expect_download() as download_info:
        button.click()
    download = download_info.value
    check("Clicking it downloads a .csv file", True, download.suggested_filename.endswith(".csv"))
    rows = parse_csv(open(download.path(), encoding="utf-8").read())
    check("The file starts with the header row", CSV_HEADER, rows[0] if rows else None)
    check("The file has one row per device in the list", len(list_rows(page)), len(rows) - 1)


# ###########################################################################
# #BE  -  tests that call the server API directly (no browser)
# ###########################################################################

# ===========================================================================
# BE - Login and access
# ===========================================================================
@pytest.mark.be
def test_be_login(anon_api, check, credentials):
    """POST /login: correct details -> 200 + session cookie; wrong ones -> 401"""
    user, password = credentials
    wrong = anon_api.post(f"{URL}/login", data={"username": user, "password": "wrong-password"})
    check("Wrong password -> 401", 401, wrong.status)
    unknown = anon_api.post(f"{URL}/login", data={"username": "no-such-user", "password": password})
    check("Unknown user -> 401", 401, unknown.status)
    good = anon_api.post(f"{URL}/login", data={"username": user, "password": password})
    check("Correct details -> 200", 200, good.status)
    check("Login sets a session cookie", True, "session=" in good.headers.get("set-cookie", ""))
    check("Response says who logged in", {"logged_in": user}, good.json())


@pytest.mark.be
def test_be_endpoints_require_login(anon_api, check):
    """Every API endpoint refuses a caller who isn't logged in (401)"""
    body = {"name": "x", "date_added": "29.11.2026", "details": "x"}
    calls = {
        "GET /items": anon_api.get(f"{URL}/items"),
        "GET /items/1": anon_api.get(f"{URL}/items/1"),
        "GET /items.csv": anon_api.get(f"{URL}/items.csv"),
        "POST /items": anon_api.post(f"{URL}/items", data=body),
        "PUT /items/1": anon_api.put(f"{URL}/items/1", data=body),
        "DELETE /items/1": anon_api.delete(f"{URL}/items/1"),
    }
    for call, response in calls.items():
        check(f"{call} without login -> 401", 401, response.status)


# ===========================================================================
# BE - Create device (POST /items)
# ===========================================================================
@pytest.mark.be
def test_be_create_device(api, check, api_cleanup):
    """POST /items with all fields -> 201, and the device is saved with name, date and details"""
    name = unique("be-create")
    api_cleanup.append(name)
    response = api.post(f"{URL}/items", data={"name": name, "date_added": "29.11.2026", "details": "from BE test"})
    record = {"name": name, "date_added": "29.11.2026", "details": "from BE test"}
    check("Create -> 201 Created", 201, response.status)
    check("Response returns the saved record", record, response.json())
    check("GET /items now includes the device", record, api_find(api, name)[1])


@pytest.mark.be
def test_be_create_validation(api, check, api_cleanup):
    """POST /items refuses (422) missing fields, bad dates and details over 255 chars"""
    name = unique("be-validation")
    api_cleanup.extend([name, name + "-255"])
    ok = {"name": name, "date_added": "29.11.2026", "details": "x"}

    def status(**changes):
        body = {**ok, **changes}
        body = {k: v for k, v in body.items() if v is not None}     # None = leave the field out
        return api.post(f"{URL}/items", data=body).status

    check("Missing name -> 422", 422, status(name=None))
    check("Missing date -> 422", 422, status(date_added=None))
    check("Missing details -> 422", 422, status(details=None))
    check("Name with only spaces -> 422", 422, status(name="   "))
    check("Details with only spaces -> 422", 422, status(details="   "))
    check("Text instead of a date -> 422", 422, status(date_added="hello"))
    check("Date as YYYY-MM-DD -> 422", 422, status(date_added="2026-11-29"))
    check("Date as MM.DD.YYYY -> 422", 422, status(date_added="11.29.2026"))
    check("A date that doesn't exist (31.02) -> 422", 422, status(date_added="31.02.2026"))
    check("Details of 256 chars -> 422", 422, status(details="x" * 256))
    check("Nothing invalid was saved", None, api_find(api, name)[0])
    check("Details of exactly 255 chars -> 201", 201, status(name=name + "-255", details="x" * 255))


# ===========================================================================
# BE - Edit and delete (PUT / DELETE /items/N)
# ===========================================================================
@pytest.mark.be
def test_be_edit_device(api, check, api_cleanup):
    """PUT /items/N changes date and details; the name can't be changed; bad input -> 422/404"""
    name = unique("be-edit")
    api_cleanup.append(name)
    api_add(api, name, "17.11.2026", "before")
    number, _ = api_find(api, name)

    response = api.put(f"{URL}/items/{number}", data={
        "name": "HACKED-NAME", "date_added": "01.12.2026", "details": "after"})
    check("Edit -> 200", 200, response.status)
    check("Date and details changed, name ignored",
          {"name": name, "date_added": "01.12.2026", "details": "after"},
          api.get(f"{URL}/items/{number}").json())
    check("Empty details -> 422", 422, api.put(f"{URL}/items/{number}", data={
        "date_added": "01.12.2026", "details": " "}).status)
    check("Bad date -> 422", 422, api.put(f"{URL}/items/{number}", data={
        "date_added": "2026-12-01", "details": "x"}).status)
    check("A device that doesn't exist -> 404", 404, api.put(f"{URL}/items/99999", data={
        "date_added": "01.12.2026", "details": "x"}).status)


@pytest.mark.be
def test_be_delete_device(api, check, api_cleanup):
    """DELETE /items/N removes the device; a missing device -> 404"""
    name = unique("be-delete")
    api_cleanup.append(name)
    api_add(api, name)
    number, _ = api_find(api, name)
    count_before = len(api_devices(api))

    response = api.delete(f"{URL}/items/{number}")
    check("Delete -> 200", 200, response.status)
    check("Response names the deleted device", name, response.json()["deleted"]["name"])
    check("The device is gone", None, api_find(api, name)[0])
    check("One device less", count_before - 1, len(api_devices(api)))
    check("A device that doesn't exist -> 404", 404, api.delete(f"{URL}/items/99999").status)


# ===========================================================================
# BE - Download CSV (GET /items.csv)
# ===========================================================================
@pytest.mark.be
def test_be_download_csv(api, check, api_cleanup):
    """GET /items.csv returns every device as CSV: Device Name, Date Added, Details"""
    name = unique("be-csv")
    tricky = 'Comma, "quotes" and\na new line · שלום'      # things that break naive CSV
    api_cleanup.append(name)
    api_add(api, name, "29.11.2026", tricky)

    response = api.get(f"{URL}/items.csv")
    check("Download -> 200", 200, response.status)
    check("Content type is CSV", "text/csv", response.headers.get("content-type", ""), mode="contains")
    disposition = response.headers.get("content-disposition", "")
    check("It downloads as a file (attachment)", "attachment", disposition, mode="contains")
    check("File name ends with .csv", True, disposition.rstrip('"').endswith(".csv"))

    text = response.text()
    check("File starts with a BOM, so Excel reads it as UTF-8", True, text.startswith("\ufeff"))
    rows = parse_csv(text)
    devices = api_devices(api)
    check("First row is the header", CSV_HEADER, rows[0] if rows else None)
    check("One row per device", len(devices), len(rows) - 1)
    check("Every row matches the API, in order",
          [[d["name"], d["date_added"], d["details"]] for d in devices], rows[1:])
    row = next((r for r in rows[1:] if r and r[0] == name), None)
    check("Commas, quotes, new lines and Hebrew survive the CSV", [name, "29.11.2026", tricky], row)
