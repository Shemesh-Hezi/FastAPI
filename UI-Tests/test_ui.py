"""
UI tests for http://127.0.0.1:8000/  (the FastAPI devices page)

Each check(...) line is one row in the report:
    success criteria | expected | actual | PASS/FAIL

Start the server first (in the FastAPI folder):  uvicorn main:app --reload
Run:                                              python -m pytest test_ui.py -v
"""
import re
import time

from playwright.sync_api import Page, expect

URL = "http://127.0.0.1:8000/"


def device_names(page: Page):
    """Returns the device names shown on the page, without the number badges."""
    texts = page.locator("ul li a").all_inner_texts()        # e.g. "1\niphone4"
    return [re.sub(r"^\d+\s*", "", t).strip() for t in texts]


def test_home_page_content(page: Page, check):
    page.goto(URL)
    check("Browser tab title is 'My Devices'", "My Devices", page.title())
    check("Page heading is 'My Devices'", "My Devices",
          page.get_by_role("heading").inner_text())
    check("Footer shows the owner and years", "Hezi-Shemesh2026-2027",
          page.locator("footer").inner_text())
    check("Add device button is shown", True,
          page.get_by_role("button", name="Add device").is_visible())


def test_list_matches_api(page: Page, check):
    api_devices = page.request.get(URL + "items").json()    # the backend's truth
    page.goto(URL)
    ui_devices = device_names(page)
    check("Page shows the same number of devices as the API", len(api_devices), len(ui_devices))
    check("Page shows the same devices, in the same order, as the API", api_devices, ui_devices)
    check("Subtitle shows the device count", f"{len(api_devices)} devices",
          page.locator(".subtitle").inner_text(), mode="contains")


def test_add_device(page: Page, check):
    page.goto(URL)
    count_before = len(device_names(page))
    name = f"test-device-{int(time.time())}"

    page.get_by_placeholder("New device name").fill(name)
    with page.expect_navigation():                           # wait for the page reload
        page.get_by_role("button", name="Add device").click()

    names_after = device_names(page)
    check("List grows by one device", count_before + 1, len(names_after))
    check("New device appears last in the list", name, names_after[-1])


def test_empty_name_shows_message(page: Page, check):
    page.goto(URL)
    count_before = len(device_names(page))
    page.get_by_role("button", name="Add device").click()
    expect(page.locator("#msg")).not_to_be_empty()           # wait for the message
    check("Clicking Add with an empty box shows an error message",
          "Please type a device name first.", page.locator("#msg").inner_text())
    check("No device is added", count_before, len(device_names(page)))


def test_click_device_opens_its_page(page: Page, check):
    page.goto(URL)
    first_name = device_names(page)[0]
    page.locator("ul li a").first.click()
    page.wait_for_url(re.compile(r"/items/1$"))
    check("Clicking device #1 opens /items/1", "/items/1", page.url, mode="contains")
    check("The device page shows device #1's name", first_name,
          page.locator("body").inner_text(), mode="contains")


def test_delete_device(page: Page, check):
    page.goto(URL)
    count_before = len(device_names(page))
    name = f"to-be-deleted-{int(time.time())}"

    # --- Step 1: add the device ---
    page.get_by_placeholder("New device name").fill(name)
    with page.expect_navigation():
        page.get_by_role("button", name="Add device").click()

    names_after_add = device_names(page)
    check(f"Step 1 - device '{name}' was added to the list", True, name in names_after_add)
    check("Step 1 - list grew by one device", count_before + 1, len(names_after_add))

    # --- Step 2: delete it, using the ✕ button on ITS row ---
    row = page.locator("ul li").filter(has_text=name)
    with page.expect_navigation():
        row.locator(".del").click()

    names_after_delete = device_names(page)
    check(f"Step 2 - device '{name}' is no longer in the list", False, name in names_after_delete)
    check("Step 2 - list is back to its original size", count_before, len(names_after_delete))

    # --- Extra: the server agrees (the device is gone from the API, not just the page) ---
    api_devices = page.request.get(URL + "items").json()
    check(f"Step 2 - device '{name}' is gone from the API", False, name in api_devices)
