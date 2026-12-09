"""Drive one OIDC authorization-code + PKCE sign-in through Authentik's emailed link.
Usage: python3 flow.py [scanner]   ('scanner' = GET the link once before the user opens it)"""
import base64, hashlib, json, os, re, secrets, sys, time, urllib.parse, urllib.request
from playwright.sync_api import sync_playwright
P = open('port').read().strip(); BASE = f"http://127.0.0.1:{P}"; CB = "http://127.0.0.1:19700/callback"
scanner = 'scanner' in sys.argv; email = sys.argv[-1] if '@' in sys.argv[-1] else 'vol1@databook.test'
ver = secrets.token_urlsafe(48); chal = base64.urlsafe_b64encode(hashlib.sha256(ver.encode()).digest()).rstrip(b'=').decode()
state, nonce = secrets.token_urlsafe(16), secrets.token_urlsafe(16)
auth = f"{BASE}/application/o/authorize/?" + urllib.parse.urlencode({"response_type":"code","client_id":"databook-web","redirect_uri":CB,"scope":"openid email profile","state":state,"nonce":nonce,"code_challenge":chal,"code_challenge_method":"S256"})
def mail():
    return json.load(urllib.request.urlopen("http://127.0.0.1:8025/api/v1/messages"))["messages"]
before = {m["ID"] for m in mail()}
with sync_playwright() as p:
    b = p.chromium.launch(); pg = b.new_page()
    got = {}
    open('callback.log','w').close()
    pg.goto(auth); pg.wait_for_selector("input[name=uidField]", timeout=30000)
    pg.fill("input[name=uidField]", email); pg.keyboard.press("Enter")
    t0 = time.time(); msg = None
    while time.time() - t0 < 30 and not msg:
        new = [m for m in mail() if m["ID"] not in before]; msg = new[0] if new else None; time.sleep(1)
    if not msg: print("NO EMAIL ARRIVED; page says:", pg.inner_text("body")[:300]); sys.exit(1)
    body = json.load(urllib.request.urlopen(f"http://127.0.0.1:8025/api/v1/message/{msg['ID']}"))
    link = re.findall(r'https?://[^\s"<>]+flow_token[^\s"<>]*|https?://[^\s"<>]+/if/flow/[^\s"<>]+', body.get("HTML","") + body.get("Text",""))[0].replace("&amp;","&")
    print("email:", msg["Subject"], "| to", msg["To"][0]["Address"], "| link host", urllib.parse.urlparse(link).netloc)
    if scanner:
        code = urllib.request.urlopen(link).status; print("scanner GET ->", code)
    pg.goto(link)
    pg.get_by_role("button", name="Continue").click(timeout=20000)
    try:
        pg.wait_for_function("() => true", timeout=1000); t1=time.time()
        while "url" not in got and time.time()-t1 < 30:
            pg.wait_for_timeout(500)
            lines = [l for l in open('callback.log').read().split("\n") if state in l]
            if lines: got["url"] = "http://127.0.0.1:19700" + lines[-1]
    except Exception as e: print("err", e)
    if "url" not in got:
        pg.wait_for_timeout(8000); pg.screenshot(path="stuck.png")
    if "url" not in got:
        print("NO REDIRECT TO CLIENT. page:", pg.url, "|", pg.inner_text("body")[:300].replace("\n"," ")); sys.exit(2)
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(got["url"]).query)); assert q["state"] == state, "state mismatch"
    data = urllib.parse.urlencode({"grant_type":"authorization_code","code":q["code"],"redirect_uri":CB,"code_verifier":ver,"client_id":"databook-web","client_secret":"spike-secret"}).encode()
    tok = json.load(urllib.request.urlopen(f"{BASE}/application/o/token/", data))
    claims = json.loads(base64.urlsafe_b64decode(tok["id_token"].split(".")[1] + "=="))
    if 'logout' in sys.argv:
        es = f"{BASE}/application/o/databook-web/end-session/?" + urllib.parse.urlencode({"id_token_hint": tok["id_token"], "post_logout_redirect_uri": "http://127.0.0.1:19700/signed-out"})
        pg.goto(es)
        try: pg.get_by_role("button", name=re.compile("log ?out|sign ?out|continue", re.I)).click(timeout=8000)
        except Exception: pass
        t2=time.time()
        while time.time()-t2 < 20 and not open('backchannel.log').read().strip(): pg.wait_for_timeout(500)
        try: print("logout page:", pg.url[:90], "|", pg.inner_text("body")[:200].replace("\n"," "))
        except Exception as e: print("logout page unreadable:", e)
        bc = open('backchannel.log').read().strip()
        if bc:
            lt = urllib.parse.parse_qs(bc.split(" ",1)[1]).get("logout_token",[""])[0]
            lc = json.loads(base64.urlsafe_b64decode(lt.split(".")[1] + "==")) if lt else {}
            print("back-channel logout:", {k: lc.get(k) for k in ("iss","sid","events")}, "| sid matches session:", lc.get("sid") == claims.get("sid"))
        else:
            print("NO BACK-CHANNEL LOGOUT within 20s; page:", pg.url[:100])
    print("id_token:", {k: claims.get(k) for k in ("iss","email","email_verified","amr","acr","nonce","sid")}, "| nonce ok:", claims.get("nonce")==nonce)
    b.close()
