"""Takes the README screenshots from a running app.

    pip install playwright
    python docs/take_screenshots.py http://localhost:8501

It clicks the same buttons as a reviewer, so use it on an empty demo database. Google Chrome must be installed.
"""
import sys
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

URL = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8501"
OUT = Path(__file__).parent / "screenshots"


def settle(page: Page) -> None:
    """Wait until Streamlit has finished drawing."""
    page.wait_for_selector("h1", timeout=60000)
    page.wait_for_timeout(1500)
    page.wait_for_selector("[data-testid=stStatusWidget]", state="detached", timeout=60000)
    page.wait_for_timeout(1500)


def open_page(page: Page, path: str) -> None:
    page.goto(f"{URL}/{path}")
    settle(page)


def click(page: Page, name: str) -> None:
    page.get_by_role("button", name=name).first.click()
    settle(page)


def open_row(page: Page, number: int) -> None:
    """Tick the box at the left of a table row (the first row is 1)."""
    box = page.get_by_test_id("stDataFrame").first.bounding_box()
    assert box
    page.mouse.click(box["x"] + 15, box["y"] + 35 * number + 17)
    settle(page)


def shot(page: Page, name: str, height: int = 1000) -> None:
    page.set_viewport_size({"width": 1400, "height": height})
    page.wait_for_timeout(1200)
    assert page.get_by_test_id("stException").count() == 0, f"The page shows an error: {name}"
    page.screenshot(path=OUT / f"{name}.png")
    print("saved", name)
    page.set_viewport_size({"width": 1400, "height": 1000})


def ask(page: Page, text: str) -> None:
    box = page.get_by_test_id("stChatInputTextArea")
    box.fill(text)
    box.press("Enter")
    page.get_by_text(text, exact=True).first.wait_for(timeout=60000)
    settle(page)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome")
        page = browser.new_page(viewport={"width": 1400, "height": 1000})
        open_page(page, "")
        click(page, "Load demo data")
        for _ in range(10):
            click(page, "Simulate incoming email")
        open_page(page, "")
        shot(page, "1-home", 1350)

        open_page(page, "enquiries")
        open_row(page, 1)
        shot(page, "2-enquiries", 1300)

        open_page(page, "emails")
        shot(page, "3-emails")
        open_row(page, 1)
        shot(page, "4-email-held", 1600)
        page.get_by_text("Write your own test email").click()
        settle(page)
        click(page, "Send this test email")
        page.mouse.move(700, 5)
        shot(page, "5-email-sent-automatically", 1600)

        open_page(page, "followups")
        open_row(page, 1)
        shot(page, "6-follow-ups", 1300)

        open_page(page, "chatbot")
        ask(page, "What does error code E12 mean?")
        ask(page, "How do I replace the PLC motherboard?")
        shot(page, "7-chatbot-answer", 900)
        for answer in ("Ravi Kumar", "ravi@customer.example", "DEMO-LX100", "LX-2291"):
            ask(page, answer)
        shot(page, "8-chatbot-ticket", 900)

        open_page(page, "tickets")
        open_row(page, 1)
        shot(page, "9-tickets", 900)
        browser.close()


if __name__ == "__main__":
    main()
