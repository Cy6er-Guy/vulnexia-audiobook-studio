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
                    "postiz_instances":[{"id":"primary","label":"Postiz principal","configured":False,"public_url":"http://localhost:45678"},{"id":"secondary","label":"Postiz secondaire","configured":False,"public_url":"http://localhost:45679"}],"postiz_configured":False,"postiz_url":"http://localhost:45678"})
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
    # Confirm the existing-video draft button uses only the draft endpoint.
    page=browser.new_page(viewport={"width":1440,"height":1000})
    settings=Settings(topic="Test original",publication="draft",visibility="private",channel="yt",approved=True).model_dump()
    run={"id":"abc","state":"validated","date":"2026-12-29T12:00:00+00:00","preview":True,"kind":"long",
         "project":"project","artifact":"video.mp4","thumbnail":"thumb.jpg","report":{"duration":61,"width":1920,"height":1080,"lufs":-16},
         "annotation_report":{"total":5,"validated":5,"requests":5,"reasons":[]},"seo":{"title":"Test","description":"Une histoire","tags":["conte","nuit","récit","magie","château"],"source":"workspace"}}
    sends=[]
    def draft_route(r):
        u=r.request.url
        if "/api/autopilot/abc/draft?" in u and r.request.method=="POST":
            sends.append(u);run.update(state="draft",post_id="post-abc");r.fulfill(json=run)
        elif "/api/autopilot/abc/thumbnail" in u:
            r.fulfill(status=404,body="")
        elif "/api/autopilot" in u:
            r.fulfill(json={"settings":settings,"runs":[run],"campaigns":[{"id":"default","settings":settings}],
                "insights":{"views":None,"observed":0,"formats":{"long":{"count":0,"views_per_day":None},
                "short":{"count":0,"views_per_day":None}},"recommendation":None},
                "postiz_instances":[{"id":"primary","label":"Postiz principal","configured":True,"public_url":"http://localhost:45678"},{"id":"secondary","label":"Postiz secondaire","configured":False,"public_url":"http://localhost:45679"}],"postiz_configured":True,"postiz_url":"http://localhost:45678"})
        elif "/static/" in u:
            f=root/u.split("/static/")[1].split("?")[0]
            r.fulfill(body=f.read_text(),content_type="text/css" if f.suffix==".css" else "application/javascript")
        else: r.fulfill(body=(root/"autopilot.html").read_text(),content_type="text/html")
    page.route("**/*",draft_route)
    page.on("dialog",lambda d:d.accept())
    page.goto("http://studio.test/autopilot")
    page.get_by_role("button",name="Envoyer en brouillon Postiz").click()
    page.get_by_text("Postiz : post-abc").wait_for()
    assert len(sends)==1 and page.get_by_role("button",name="Envoyer en brouillon Postiz").count()==0
    page.close()
    browser.close()
