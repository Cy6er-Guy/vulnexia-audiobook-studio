"""Add bounded diagnostics to the pinned Workspace build without altering its source checkout."""
from pathlib import Path
import sys

MARK = "# VULNEXIA_STUDIO_SELECTOR_DIAGNOSTICS_V1"
CLI_PATCH = r'''
# VULNEXIA_STUDIO_SELECTOR_DIAGNOSTICS_V1
s=p.read_text()
old="    await page.goto('https://www.google.com/search?udm=50&hl=en&q=' + encodeURIComponent(query), {"
new=old.replace("await page.goto", "const navigation = await page.goto")
wait="    await page.waitForSelector(textMessage, { timeout: remaining(5000), state: 'attached' });"
replacement=r"""    // Never use search results or body text as an AI response. No access-control bypass.
    const status = navigation?.status() || 0;
    const diagnostics = async () => await page.evaluate(({answer, footer}) => {
      const count = (sel) => { try { return document.querySelectorAll(sel).length; } catch { return -1; } };
      const host = location.hostname;
      const path = location.pathname;
      const access = /(^|\.)accounts\.google\./.test(host) ||
        /(^|\.)consent\.google\./.test(host) || path.startsWith('/sorry') ||
        !!document.querySelector('form[action*="/sorry/"], iframe[src*="recaptcha"], #captcha-form');
      // Record only fixed structural selectors and counts: never text, URLs, query, cookies or HTML.
      // Candidate names only from semantic containers. These are hints, never selected automatically.
      const candidates = [...new Set([...document.querySelectorAll('[role="log"],[aria-live],main article')]
        .slice(0,20).flatMap(n => [...n.classList].filter(x => /^[A-Za-z][A-Za-z0-9_-]{1,40}$/.test(x))
          .slice(0,2).map(x => n.tagName.toLowerCase()+'.'+x)))].slice(0,12);
      return {access, answer: count(answer), footer: count(footer), candidates,
        search_results: count('#rso [data-hveid],#search [data-hveid]'),
        main: count('main, [role="main"]'), live: count('[aria-live="polite"], [aria-live="assertive"]'),
        log: count('[role="log"]'), articles: count('article')};
    }, {answer: textMessage, footer}).catch(() => ({}));
    const fail = async (code) => {
      const d = await diagnostics();
      console.error('GAI_DIAGNOSTIC ' + JSON.stringify({code, status, ...d}));
      throw new Error(code);
    };
    const first = await diagnostics();
    if ([401,403,429].includes(status) || first.access) await fail('access');
    if (status >= 400) await fail('http_error');
    if (first.answer === -1 || first.footer === -1) await fail('selector_invalid');
    if (first.answer > 1) await fail('selector_ambiguous');
    try {
      await page.waitForSelector(textMessage, { timeout: remaining(5000), state: 'attached', strict: true });
    } catch (error) {
      const d = await diagnostics();
      if (d.access) await fail('access');
      if (d.answer === -1) await fail('selector_invalid');
      if (d.answer > 1) await fail('selector_ambiguous');
      await fail('selector_missing');
    }
    const selected = await page.evaluate(sel => {
      const nodes = document.querySelectorAll(sel);
      return nodes.length === 1 && !nodes[0].matches('html,body,main,[role="main"],#search,form,nav,footer');
    }, textMessage).catch(() => false);
    if (!selected) await fail('selector_ambiguous');
"""
if s.count(old)!=1 or s.count(wait)!=1:
    raise SystemExit('Version CLI inattendue : patch diagnostic non appliqué.')
p.write_text(s.replace(old,new).replace(wait,replacement))
'''

# Do not echo raw browser stderr: it can include a private prompt or URL.
ENGINE_INSERT = r'''        if proc.returncode or not answer:
            import json
            for line in diagnostic.splitlines():
                if not line.startswith("GAI_DIAGNOSTIC "): continue
                try:
                    d=json.loads(line[len("GAI_DIAGNOSTIC "):])
                    code=d.get("code")
                    if code not in {"access","http_error","selector_missing","selector_ambiguous","selector_invalid"}: continue
                    safe={"code":code}
                    for key in ("status","answer","footer","main","live","log","articles","search_results"):
                        if type(d.get(key)) is int: safe[key]=d[key]
                    if type(d.get("access")) is bool: safe["access"]=d["access"]
                    import re
                    if isinstance(d.get("candidates"),list):
                        safe["candidates"]=[x for x in d["candidates"][:12] if isinstance(x,str) and re.fullmatch(r"[a-z]{1,10}\.[A-Za-z][A-Za-z0-9_-]{1,40}",x)]
                    print("Workspace diagnostic: "+json.dumps(safe),flush=True)
                    if code=="access": raise EngineError("Accès Google refusé ou interaction requise. [workspace_access]")
                    if code=="http_error": raise EngineError("Réponse HTTP Google en erreur. [workspace_engine_http]")
                    raise EngineError("Conteneur de réponse IA absent ou sélecteur invalide. [workspace_selector]")
                except (ValueError,TypeError,AttributeError): continue
            print("Workspace diagnostic: CLI exit="+str(proc.returncode)+" answer_present="+str(bool(answer)),flush=True)
            raise EngineError("Le moteur IA n'a pas renvoyé de réponse valide.")'''
ENGINE_OLD = '''        if proc.returncode or not answer:
            raise EngineError("Le moteur IA n'a pas renvoyé de réponse valide.")'''

def patch_context(root):
    root=Path(root)
    cli=root/"scripts/patch_cli.py"
    engine=root/"engine.py"
    c=cli.read_text()
    e=engine.read_text()
    if MARK not in c:
        if "previousMarkdown" not in c or "p.write_text" not in c:
            raise ValueError("Version du patch CLI Workspace incompatible.")
        c=c.rstrip()+"\n\n"+CLI_PATCH
    if MARK not in e:
        if e.count(ENGINE_OLD)!=1:
            raise ValueError("Version du moteur Workspace incompatible.")
        e=e.replace(ENGINE_OLD, "        "+MARK+"\n"+ENGINE_INSERT)
    # Upgrade both a fresh source and an already managed V1 context. Do not
    # infer availability from HTTP 200 alone or change any browser selectors.
    if "google_search_page" not in c:
        old="return {access, answer: count(answer), footer: count(footer), candidates,"
        new=("return {access, google_search_page: host === 'www.google.com' && path === '/search' && "
             "new URLSearchParams(location.search).get('udm') === '50', answer: count(answer), footer: count(footer), candidates,")
        if c.count(old)!=1: raise ValueError("Patch de récupération CLI incompatible.")
        c=c.replace(old,new)
    if "workspace_response_missing" not in e:
        old='                    if type(d.get("access")) is bool: safe["access"]=d["access"]'
        new=old+'\n                    if type(d.get("google_search_page")) is bool: safe["google_search_page"]=d["google_search_page"]'
        if e.count(old)!=1: raise ValueError("Patch de diagnostic Workspace incompatible.")
        e=e.replace(old,new)
        old='                    raise EngineError("Conteneur de réponse IA absent ou sélecteur invalide. [workspace_selector]")'
        new='''                    if (code=="selector_missing" and safe.get("status")==200
                        and safe.get("google_search_page") is True and safe.get("access") is False
                        and safe.get("answer")==0 and safe.get("footer")==0
                        and safe.get("main",0)>0 and safe.get("search_results")==0):
                        raise EngineError("Réponse IA absente sur la page attendue. [workspace_response_missing]")
'''+old
        if e.count(old)!=1: raise ValueError("Patch de récupération Workspace incompatible.")
        e=e.replace(old,new)
    compile(c,str(cli),"exec");compile(e,str(engine),"exec")
    cli.write_text(c);engine.write_text(e)

if __name__=="__main__":
    patch_context(sys.argv[1])
