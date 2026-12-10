# SPDX-License-Identifier: MIT
"""Launch the Chromium the install-playwright-browsers action installed (#1800).

Run with the interpreter of the virtual environment that holds the
``playwright`` PyPI package. Exits 0 when headless Chromium starts, renders a
page and reports a version; any failure raises.
"""

from __future__ import annotations

import importlib

PAGE = "data:text/html,<title>lgtm-ci</title><p id=ok>ok</p>"


def main() -> None:
    """Launch Chromium once and check that it rendered the page."""
    # Installed only in the self-test's virtual environment, not with the dev
    # extras or in the lint image, so it is imported when the fixture runs.
    sync_api = importlib.import_module("playwright.sync_api")
    with sync_api.sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            page = browser.new_page()
            page.goto(PAGE)
            title, text = page.title(), page.inner_text("#ok")
            if title != "lgtm-ci" or text != "ok":
                raise SystemExit(f"unexpected page: title={title!r} text={text!r}")
            print(f"Chromium {browser.version} launched and rendered the page")
        finally:
            browser.close()


if __name__ == "__main__":
    main()
