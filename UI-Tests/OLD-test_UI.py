from playwright.sync_api import Page, expect

URL = "http://127.0.0.1:8000/"


def test_home_page_content(page: Page):
    page.goto(URL)                                              # loaded once
    expect(page).to_have_title("My Devices")
    expect(page.get_by_role("heading", name="My Devices")).to_be_visible()
    expect(page.locator("ul li a").first).to_be_visible()
    expect(page.locator("footer")).to_have_text("Hezi-Shemesh2026-2027")
    expect(page.locator("ul li a")).to_contain_text(["iphone4", "iphone4", "Android14", "Android15", "Andorid16"])





