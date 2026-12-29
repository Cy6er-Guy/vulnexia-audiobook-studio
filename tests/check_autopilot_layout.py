"""Optional visual smoke test: python -m playwright install chromium first."""
from pathlib import Path
from playwright.sync_api import sync_playwright
from app.autopilot import Settings

root=Path(__file__).resolve().parents[1]/"app"/"static"
s=Settings().model_dump()
with sync_playwright() as p:
    browser=p.chromium.launch(args=["--no-sandbox"])
    for width,height in [(1440,1000),(390,844)]:
        page=browser.new_page(viewport={"width":width,"height":height})
        errs=[]
        page.on("pageerror",lambda e:errs.append(str(e)))
        def route(r):
            u=r.request.url
            if "/api/autopilot" in u:
                r.fulfill(json={"settings":s,"runs":[],"campaigns":[{"id":"default","settings":s}],
                    "insights":{"views":None,"observed":0,"formats":{"long":{"count":0,"views_per_day":None},
                    "short":{"count":0,"views_per_day":None}},"recommendation":None},
                    "postiz_configured":False,"postiz_url":"http://localhost:45678"})
            elif "/static/" in u:
                f=root/u.split("/static/")[1].split("?")[0]
                r.fulfill(body=f.read_text(),content_type="text/css" if f.suffix==".css" else "application/javascript")
            else:
                r.fulfill(body=(root/"autopilot.html").read_text(),content_type="text/html")
        page.route("**/*",route)
        page.goto("http://studio.test/autopilot")
        page.wait_for_function("document.querySelector('#daily').textContent==='1'")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"),width
        assert page.locator("main").bounding_box()["width"]>width*.65
        assert not errs,errs
        page.close()
    browser.close()
