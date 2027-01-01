"""Opens the console in a real headless browser at 390 and 1366 wide, runs the simulation in it, and saves pictures.
Fails on any console error. Usage: python demo/screenshots.py <demo address> <example address>"""
import json
import os
import struct
import sys
import tempfile
import zlib

from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "screenshots")
demo, example = sys.argv[1], sys.argv[2]
errors = []


class WithKey:
    """A browser of the owner's: every page of it has the key already."""

    def __init__(self, browser):
        self.browser = browser

    def new_page(self, **more):
        context = self.browser.new_context(**more)
        context.add_init_script("if (location.host) localStorage.setItem('kit-owner-key', JSON.stringify({key: %s, at: Date.now()}))"
                                % json.dumps(os.environ["OWNER_KEY"]))
        return context.new_page()


def the_door(browser, width, height):
    """What a stranger sees, and what the owner sees after giving the key."""
    context = browser.new_context(viewport={"width": width, "height": height})
    page = context.new_page()
    page.on("pageerror", lambda e: errors.append(f"door: {e}"))
    page.goto(f"{demo}/admin/")
    page.wait_for_selector("#door input")
    shot(page, "closed", width)
    page.fill("#door input", os.environ["OWNER_KEY"])
    page.click("#door button")
    page.wait_for_selector("#panel ul.health")
    context.close()


def watch(page, where):
    page.on("console", lambda m: m.type in ("error", "warning") and errors.append(f"{where}: {m.type}: {m.text}"))
    page.on("pageerror", lambda e: errors.append(f"{where}: {e}"))
    page.on("response", lambda r: r.status >= 400 and errors.append(f"{where}: {r.status} {r.url}"))


def to_end(page):
    page.wait_for_selector("#diagram .node")
    page.wait_for_function("!document.querySelector('#start').disabled", timeout=60000)
    box = page.locator("#line").bounding_box()
    middle = box["y"] + box["height"] / 2
    page.mouse.move(box["x"] + box["width"] / 2, middle)
    page.mouse.down()
    page.mouse.move(box["x"] + box["width"] + 5, middle)     # past the end: it stops at the very end
    page.mouse.up()
    page.wait_for_timeout(1500)


def shot(page, name, width):
    over = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    if over > 0:
        errors.append(f"{name}-{width}: the page is {over} px wider than the screen")
    size = page.viewport_size
    if width < 760:       # a phone scrolls: make the window as tall as the page, so that the fixed tabs stand at its end
        page.set_viewport_size({"width": width, "height": page.evaluate("document.documentElement.scrollHeight")})
        page.wait_for_timeout(300)
    page.screenshot(path=os.path.join(OUT, f"{name}-{width}.png"))
    page.set_viewport_size(size)


def node(page, block):
    return page.locator(f"#diagram .node[aria-label^='{block},']")


def powers(page, width, block, name):
    """Opens the drawer of a block, waits for "What powers this", and saves a picture that shows it."""
    node(page, block).click()
    page.wait_for_selector("#panel .powers dl")
    said = page.locator("#panel .powers").inner_text().replace("\n", " / ")
    print("    drawer", block, "|", said)
    if page.locator("#panel .powers .wrong").count():
        errors.append(f"{width}: {block} says something declared is not there: {said}")
    for address in ("127.0.0.1", "postgresql:", "redis:"):
        if address in said:
            errors.append(f"{width}: the drawer of {block} shows an address")
    page.evaluate("(() => { const p = document.querySelector('#panel'); p.scrollTop = p.querySelector('.powers').offsetTop - 130; })()")
    shot(page, name, width)
    return said


def live_times(page, width):
    """The drawer of a block of the live system, at its list: a clock time beside each sentence."""
    page.goto("about:blank")
    page.goto(f"{demo}/admin/#/diagram/live")
    page.wait_for_selector("#diagram .node")
    node(page, "photo-service").click()
    page.wait_for_selector("#panel ol.steps li button")
    page.evaluate("document.querySelector('#panel ol.steps').previousElementSibling.scrollIntoView()")
    page.wait_for_timeout(500)
    page.screenshot(path=os.path.join(OUT, f"drawer-live-{width}.png"))          # not shot(): it would show the whole page


def kinds_of_work(page, width, run):
    """The row of kinds: above the diagram it shows a kind's path, above the list it keeps to one kind."""
    page.goto("about:blank")
    page.goto(f"{demo}/admin/#/diagram/{run}")
    to_end(page)
    page.locator("#kinds").get_by_role("button", name="Prints").click()
    page.wait_for_selector("#diagram .arrow.path")
    print(width, "path of prints |", page.locator("#diagram .arrow.path").count(), "arrows,",
          page.locator("#diagram .node.faded").count(), "blocks faded")
    shot(page, "kind-path", width)
    page.locator("#panel .follow button.chip", has_text="cat").click()
    page.wait_for_selector("#panel ol.steps")
    to_end(page)
    shot(page, "kind-follow", width)
    page.goto("about:blank")
    page.goto(f"{demo}/admin/#/bookings/{run}")
    page.wait_for_selector("#panel ul.rows")
    shot(page, "kinds-all", width)
    page.locator("#panel .kinds").get_by_role("button", name="Morning summaries").click()
    page.wait_for_function("[...document.querySelectorAll('#panel ul.rows b')].every((b) => b.textContent.startsWith('Morning summary'))")
    print(width, "one kind |", page.locator("#panel ul.rows li").count(), "morning summaries")
    shot(page, "kinds-one", width)
    page.goto("about:blank")
    page.goto(f"{demo}/admin/#/story/{run}/print-cat")
    page.wait_for_selector("#panel ol.story")
    print(width, "story |", page.locator("#panel h2").first.inner_text(), "|", page.locator("#panel .overall").inner_text())
    shot(page, "kind-story", width)


def case(page, width):
    """A support person finds the broken photo and puts it right, at the one address for actions."""
    page.goto("about:blank")
    page.goto(f"{demo}/admin/#/desk/live")
    page.get_by_role("button", name="Take this case").click()
    page.locator("#panel button.row.red").first.click(timeout=90000)
    page.get_by_role("button", name="Make it findable").click()
    shot(page, "action-confirm", width)
    with page.expect_response(lambda r: "/support/index-again/tower" in r.url) as pressed:
        page.get_by_role("button", name="Yes, do it").click()
    page.wait_for_function("document.querySelector('#panel').innerText.includes('Solved')", timeout=60000)
    print("    case |", pressed.value.status, pressed.value.json())
    shot(page, "action-solved", width)


def lighthouse():
    """A picture to upload, made here: a sea, a sky and a tower."""
    def colour(x, y):
        if 148 <= x <= 176 and 50 <= y <= 180:
            return (196, 36, 27) if (y // 26) % 2 else (245, 247, 248)
        return (31, 99, 196) if y > 170 else (250, 200 - y // 3, 120 + y // 2)

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    rows = b"".join(b"\0" + bytes(c for x in range(320) for c in colour(x, y)) for y in range(240))
    path = os.path.join(tempfile.mkdtemp(), "lighthouse.png")
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 320, 240, 8, 2, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))
    return path


def two_shelves(browser, width, height, picture):
    """A photo put on the shelf in one page is on the other, which asks nothing; the console shows the arrow held."""
    first, second = (browser.new_page(viewport={"width": width, "height": height}) for _ in range(2))
    for page in (first, second):
        watch(page, f"shelf {width}")
        page.goto(f"{demo}/shelf/")
        page.wait_for_selector("#state.on")
    asked = []
    second.on("request", lambda r: asked.append(r.url))
    words = f"a lighthouse at dawn, {width} wide"
    first.set_input_files("#file", picture)
    first.fill("#words", words)
    first.get_by_role("button", name="Put it on the shelf").click()
    second.wait_for_function("(words) => [...document.images].some((i) => i.alt === words && i.naturalWidth > 0)",
                             arg=words, timeout=10000)
    again = [url for url in asked if "/shelf/photos" in url or "/shelf/live" in url]
    print(width, "shelf | the second page was told, and asked again", len(again), "times")
    if again:
        errors.append(f"{width}: the second page asked again: {again}")
    shot(second, "shelf", width)
    console = browser.new_page(viewport={"width": width, "height": height})
    watch(console, f"held {width}")
    console.goto(f"{demo}/admin/#/diagram/live")
    console.wait_for_selector("#diagram .arrow.held text", state="attached", timeout=30000)
    console.wait_for_timeout(1500)
    print(width, "held arrow |", console.locator("#diagram .arrow.held text").text_content())
    shot(console, "held", width)
    for page in (console, first, second):
        page.close()


def five_verdicts(browser, run):
    """Five simulations, each with a verdict and a requirement of three lines, all in sight on a laptop screen, also
    while one of them is watched to its end and shows its numbers and proof."""
    page = browser.new_page(viewport={"width": 1366, "height": 850})
    watch(page, "five")
    with open(os.path.join(HERE, "design.json")) as f:
        design = json.load(f)
    text = ("Every order that is paid for is packed once, in the right box, and the buyer is told when it left, "
            "also when the card company is slow to answer and when two buyers want the last one at the same moment.")
    design["requirements"] = [{"id": str(n), "text": text} for n in range(1, 6)]
    design["simulations"] = [{"id": str(n), "requirement": str(n), "title": f"Simulation number {n}"} for n in range(1, 6)]
    page.route("**/admin/design.json", lambda route: route.fulfill(json=design))
    page.add_init_script("localStorage.setItem('kit-verdicts', JSON.stringify({1: true, 2: true, 3: false, 4: true, 5: true}))")
    page.goto(f"{demo}/admin/#/diagram/{run}")
    to_end(page)
    page.wait_for_selector("#panel .sim.here .proof")
    fifth = page.locator("#panel .sim").nth(4).locator(".run b")
    fifth.wait_for()
    bottom = fifth.bounding_box()
    print("five verdicts | the fifth ends at", round(bottom["y"] + bottom["height"]), "of 850")
    if bottom["y"] + bottom["height"] > 850:
        errors.append("the fifth verdict is below the fold at 1366x850")
    shot(page, "five-verdicts", 1366)
    page.set_viewport_size({"width": 390, "height": 844})          # a phone: the same five, scrolled to
    page.locator("#panel .tally").scroll_into_view_if_needed()
    if page.locator("#panel .tally b").count() != 5:
        errors.append("five verdicts are not in one line")
    shot(page, "five-verdicts", 390)
    page.close()


os.makedirs(OUT, exist_ok=True)
for old in os.listdir(OUT):
    if not old.startswith(("laptop-", "before-")):          # of demo/screenshots_laptop.py, and of a fault before it was fixed
        os.remove(os.path.join(OUT, old))
with sync_playwright() as p:
    browser = p.chromium.launch(executable_path=os.environ.get("CHROMIUM", "/usr/bin/chromium"))
    for width, height in ((390, 844), (1366, 860)):
        the_door(browser, width, height)
    plain, browser = browser, WithKey(browser)

    page = browser.new_page(viewport={"width": 1366, "height": 860})
    watch(page, "simulation")
    page.goto(f"{demo}/admin/#/diagram/live")
    page.get_by_role("button", name="Photos in, a search, a print, mornings").click()
    page.wait_for_function("location.hash.includes('sim-1-')")
    run = page.evaluate("location.hash.split('/')[2].split('?')[0]")
    page.wait_for_function("!document.querySelector('#start').disabled", timeout=90000)
    print("verdict |", page.evaluate("JSON.parse(localStorage.getItem('kit-verdicts'))"))
    if page.evaluate("JSON.parse(localStorage.getItem('kit-verdicts'))['1']") is not True:
        errors.append("the simulation did not hold")
    page.close()

    # The second simulation: it uses one ticket twice on purpose, which the browser reports as a 409.
    page = browser.new_page(viewport={"width": 1366, "height": 860})
    page.on("pageerror", lambda e: errors.append(f"simulation 2: {e}"))
    page.goto(f"{demo}/admin/#/diagram/live")
    page.get_by_role("button", name="An upload by ticket, and thirty open pages").click()
    page.wait_for_function("location.hash.includes('sim-2-')")
    second = page.evaluate("location.hash.split('/')[2].split('?')[0]")
    page.wait_for_function("!document.querySelector('#start').disabled", timeout=90000)
    print("verdict 2 |", page.evaluate("JSON.parse(localStorage.getItem('kit-verdicts'))"))
    if page.evaluate("JSON.parse(localStorage.getItem('kit-verdicts'))['2']") is not True:
        errors.append("the second simulation did not hold")
    page.close()
    five_verdicts(browser, run)
    picture = lighthouse()

    blocks = ("photo-service", "photo-files", "photo-vectors", "shelf-db", "print-shop", "summary-queue", "summary-worker",
              "clock")
    for width, height in ((390, 844), (1366, 860)):
        page = browser.new_page(viewport={"width": width, "height": height})
        watch(page, f"{width}")
        for where, name in ((run, "diagram"), ("live", "live")):
            page.goto("about:blank")
            page.goto(f"{demo}/admin/#/diagram/{where}")
            to_end(page)
            print(width, name, "|", page.locator("#sentence").inner_text().replace("\n", " "))
            shot(page, name, width)
        page.goto("about:blank")
        page.goto(f"{demo}/admin/#/diagram/{run}")
        to_end(page)
        for block in blocks:
            powers(page, width, block, f"drawer-{block}")
            if block == "photo-files" and page.locator("#panel td button.link").count() != 9:
                errors.append(f"{width}: the files of the drawer cannot be opened")
            page.locator("#panel button.close").click()
        live_times(page, width)
        page.goto("about:blank")
        page.goto(f"{demo}/admin/#/desk/{run}")
        page.wait_for_selector("#panel ul.health")
        print("    desk |", page.locator("#panel section").first.inner_text().replace("\n", " "))
        shot(page, "desk", width)
        kinds_of_work(page, width, run)
        case(page, width)
        page.goto("about:blank")
        page.goto(f"{demo}/admin/#/story/{second}/sunset")
        page.wait_for_selector("#panel ol.story")
        print(width, "ticket story |", page.locator("#panel .overall").inner_text().replace("\n", " "))
        shot(page, "ticket-story", width)
        two_shelves(browser, width, height, picture)
        page.goto("about:blank")
        page.goto(f"{example}/admin/#/diagram/live")
        page.wait_for_selector("#diagram .node")
        page.wait_for_function("!document.querySelector('#sentence').textContent.startsWith('Reading')")
        page.wait_for_selector("#diagram .light circle")
        print(width, "example design |", page.locator("#diagram .node").count(), "shapes")
        shot(page, "example-design", width)
        if "cannot collide" not in powers(page, width, "tool-places", "example-drawer-tool-places"):
            errors.append(f"{width}: two blocks in one Redis do not say so")
        page.close()

    # An opened file is an image in the drawer.
    page = browser.new_page(viewport={"width": 1366, "height": 860})
    watch(page, "file")
    page.goto(f"{demo}/admin/#/diagram/{run}")
    to_end(page)
    node(page, "photo-files").click()
    page.locator("#panel td button.link", has_text="photos/cat.png").first.click()
    page.wait_for_function("[...document.querySelectorAll('#panel .file img')].some((i) => i.naturalWidth > 0)")
    print("opened file |", page.locator("#panel .file h3").inner_text())
    plain.close()

print("console errors:", len(errors))
for line in errors:
    print("  ", line)
sys.exit(1 if errors else 0)
