"""Pictures of the console in laptop mode, at 390 and 1366 wide: the banner, a block on a real engine and a block on a
stand-in. It first runs the simulation in the console. Fails on any console error. Start the demonstration first:

    python -m kit.laptop --render demo/render.yaml
    python demo/screenshots_laptop.py <the admin address it prints>
"""
import os
import sys

from playwright.sync_api import sync_playwright

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "screenshots")
admin = sys.argv[1].rstrip("/")
errors = []


def watch(page, where):
    page.on("console", lambda m: m.type in ("error", "warning") and errors.append(f"{where}: {m.type}: {m.text}"))
    page.on("pageerror", lambda e: errors.append(f"{where}: {e}"))
    page.on("response", lambda r: r.status >= 400 and errors.append(f"{where}: {r.status} {r.url}"))


def shot(page, name, width):
    over = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    if over > 0:
        errors.append(f"{name}-{width}: the page is {over} px wider than the screen")
    page.screenshot(path=os.path.join(OUT, f"laptop-{name}-{width}.png"))


with sync_playwright() as p:
    browser = p.chromium.launch(executable_path=os.environ.get("CHROMIUM", "/usr/bin/chromium"))
    page = browser.new_page(viewport={"width": 1366, "height": 900})
    watch(page, "simulation")
    page.goto(f"{admin}/#/diagram/live")
    page.get_by_role("button", name="Photos in, a search, a print, mornings").click()
    page.wait_for_function("location.hash.includes('sim-1-')")
    run = page.evaluate("location.hash.split('/')[2].split('?')[0]")
    page.wait_for_function("!document.querySelector('#start').disabled", timeout=90000)
    verdict = page.evaluate("JSON.parse(localStorage.getItem('kit-verdicts'))")
    print("verdict in the console |", verdict)
    if verdict.get("1") is not True:
        errors.append("the simulation did not hold")
    page.close()
    for width, height in ((390, 844), (1366, 900)):
        page = browser.new_page(viewport={"width": width, "height": height})
        watch(page, str(width))
        page.goto(f"{admin}/#/desk/{run}")
        page.wait_for_selector("#laptop:not([hidden])")
        page.wait_for_selector("#panel ul.health")
        page.locator("#laptop summary").click()
        print(width, "banner |", page.locator("#laptop").inner_text().replace("\n", " / ")[:160])
        shot(page, "banner", width)
        page.locator("#laptop summary").click()
        page.goto("about:blank")
        page.goto(f"{admin}/#/diagram/{run}")
        page.wait_for_selector("#diagram .node")
        for block, name in (("shelf-db", "drawer-real-engine"), ("photo-vectors", "drawer-stand-in")):
            page.locator(f"#diagram .node[aria-label^='{block},']").click()
            page.wait_for_selector("#panel .powers h4")
            said = page.locator("#panel .powers").inner_text().replace("\n", " / ")
            print(width, block, "|", said)
            for address in ("127.0.0.1", "postgresql:", "redis:"):
                if address in said:
                    errors.append(f"{width}: the drawer of {block} shows an address")
            if width < 760:
                page.evaluate("window.scrollTo(0, document.querySelector('.powers').getBoundingClientRect().top + window.scrollY - 70)")
            else:
                page.evaluate("(() => { const p = document.querySelector('#panel'); p.scrollTop = p.querySelector('.powers').offsetTop - 130; })()")
            shot(page, name, width)
            page.locator("#panel button.close").click()
        page.close()
    browser.close()

print("console errors:", len(errors))
for line in errors:
    print("  ", line)
sys.exit(1 if errors else 0)
