"""
UI tests for the My Devices app at http://127.0.0.1:8000/

Each check(...) line is one row in the HTML report:
    success criteria | expected | actual | PASS/FAIL
Each test's docstring (its first line) is shown under the test name in the report.

Before running:
  1. Start the server (in the FastAPI folder):   uvicorn main:app --reload
  2. The tests log in with the first user in ../user.txt
     (or set UI_USER and UI_PASS environment variables)
Run (in the UI-Tests folder):                    python -m pytest test_ui.py -v

Tests that create devices delete them again at the end, so items.json stays clean.
"""
import time
import uuid

import pytest
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page, expect

URL = "http://127.0.0.1:8000"
MAX_DETAILS = 255


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def unique(prefix):
    """A device name that's different every run, e.g. 'edit-test-1795947xxx-3fa1'."""
    return f"{prefix}-{int(time.time())}-{uuid.uuid4().hex[:4]}"


def api_devices(page: Page):
    """All devices according to the server (uses the browser's login cookie)."""
    return page.request.get(f"{URL}/items").json()


def api_find(page: Page, name):
    """Returns (number, record) for a device name, or (None, None)."""
    for number, device in enumerate(api_devices(page), start=1):
        if device["name"] == name:
            return number, device
    return None, None


def api_add(page: Page, name, date_added="17.11.2026", details="created by a test"):
    response = page.request.post(f"{URL}/items", data={
        "name": name, "date_added": date_added, "details": details})
    assert response.status == 201, f"Could not create test device: {response.status} {response.text()}"


def api_delete(page: Page, name):
    number, _ = api_find(page, name)
    if number:
        page.request.delete(f"{URL}/items/{number}")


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


# ===========================================================================
# Login
# ===========================================================================
def test_login_required(page: Page, check):
    """Not logged in -> the app shows the login screen, and the API refuses (401)"""
    page.goto(URL + "/")
    check("Opening / without login shows the login screen", f"{URL}/login", page.url)
    check("Login screen has a user name field", True, page.locator("#username").is_visible())
    check("Login screen has a password field", True, page.locator("#password").is_visible())
    check("API /items without login is refused", 401, page.request.get(f"{URL}/items").status)


def test_login_wrong_password(page: Page, check, credentials):
    """Wrong password -> error message, user stays on the login screen"""
    page.goto(URL + "/login")
    page.fill("#username", credentials[0])
    page.fill("#password", "definitely-wrong-password")
    page.click("#loginBtn")
    expect(page.locator("#loginError")).not_to_be_empty()
    check("Error message is shown", "Wrong user name or password", page.inner_text("#loginError"))
    check("User stays on the login screen", f"{URL}/login", page.url)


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
# Main screen
# ===========================================================================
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
# New device
# ===========================================================================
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
    check("API also refuses a device without details", 422,
          page.request.post(f"{URL}/items", data={"name": name, "date_added": "29.11.2026"}).status)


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

    api_status = page.request.post(f"{URL}/items", data={
        "name": name, "date_added": "hello", "details": "x"}).status
    check("API refuses a text date", 422, api_status)
    api_status = page.request.post(f"{URL}/items", data={
        "name": name, "date_added": "2026-11-29", "details": "x"}).status
    check("API refuses a date not in DD.MM.YYYY format", 422, api_status)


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

    check("API refuses 256 characters of details", 422, page.request.post(f"{URL}/items", data={
        "name": name + "-256", "date_added": "29.11.2026", "details": "x" * 256}).status)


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
# View mode
# ===========================================================================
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
# Edit mode
# ===========================================================================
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


def test_edit_device_name_cannot_be_changed(temp_device, logged_in: Page, check):
    """Edit mode: the device name is disabled and can't be changed - not in the UI, not via the API"""
    page, name = logged_in, temp_device
    page.goto(URL + "/")
    row_of(page, name).locator(".edit").click()
    page.wait_for_url("**/edit?from=list")
    number, _ = api_find(page, name)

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

    # Even a direct API call can't rename the device
    page.request.put(f"{URL}/items/{number}", data={
        "name": "HACKED-NAME", "date_added": "17.11.2026", "details": "api rename attempt"})
    check("API ignores a name change", name, page.request.get(f"{URL}/items/{number}").json()["name"])


# ===========================================================================
# Delete
# ===========================================================================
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
