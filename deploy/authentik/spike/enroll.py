import base64, hashlib, json, re, secrets, sys, time, urllib.parse, urllib.request
from playwright.sync_api import sync_playwright
BASE="http://127.0.0.1:19600"; CB="http://127.0.0.1:19700/callback"; email=sys.argv[1]
ver=secrets.token_urlsafe(48); chal=base64.urlsafe_b64encode(hashlib.sha256(ver.encode()).digest()).rstrip(b'=').decode()
state,nonce=secrets.token_urlsafe(16),secrets.token_urlsafe(16)
auth=f"{BASE}/application/o/authorize/?"+urllib.parse.urlencode({"response_type":"code","client_id":"databook-web","redirect_uri":CB,"scope":"openid email profile","state":state,"nonce":nonce,"code_challenge":chal,"code_challenge_method":"S256"})
mail=lambda: json.load(urllib.request.urlopen("http://127.0.0.1:8025/api/v1/messages"))["messages"]
before={m["ID"] for m in mail()}; open('callback.log','w').close()
with sync_playwright() as p:
    b=p.chromium.launch(); pg=b.new_page()
    pg.goto(auth); pg.wait_for_selector("input[name=uidField]", timeout=30000)
    pg.get_by_text(re.compile("sign up", re.I)).first.click()
    pg.wait_for_selector("input[name=name]", timeout=20000)
    pg.fill("input[name=name]","New Volunteer"); pg.fill("input[name=email]",email)
    pg.fill("input[name='attributes.affiliation']","BetaNYC"); pg.fill("input[name='attributes.interests']","procurement, GIS")
    pg.fill("textarea[name='attributes.why']","I review contracts.")
    pg.get_by_role("button", name=re.compile("continue", re.I)).click()
    t0=time.time(); msg=None
    while time.time()-t0<30 and not msg:
        new=[m for m in mail() if m["ID"] not in before]; msg=new[0] if new else None; time.sleep(1)
    if not msg: pg.screenshot(path="enroll-stuck.png"); print("NO EMAIL:", pg.inner_text("body")[:300].replace("\n"," ")); sys.exit(1)
    body=json.load(urllib.request.urlopen(f"http://127.0.0.1:8025/api/v1/message/{msg['ID']}"))
    link=re.findall(r'https?://[^\s"<>]+flow_token[^\s"<>]*',body.get("HTML","")+body.get("Text",""))[0].replace("&amp;","&")
    print("email:",msg["Subject"])
    pg.goto(link)
    try: pg.get_by_role("button", name=re.compile("continue", re.I)).click(timeout=15000)
    except Exception: pass
    t1=time.time(); url=None
    while time.time()-t1<30 and not url:
        pg.wait_for_timeout(500); l=[x for x in open('callback.log').read().split("\n") if state in x]; url=l[-1] if l else None
    if not url: pg.screenshot(path="enroll-stuck.png"); print("NO REDIRECT:", pg.url[:120], pg.inner_text("body")[:300].replace("\n"," ")); sys.exit(2)
    q=dict(urllib.parse.parse_qsl(urllib.parse.urlparse(url).query))
    tok=json.load(urllib.request.urlopen(f"{BASE}/application/o/token/",urllib.parse.urlencode({"grant_type":"authorization_code","code":q["code"],"redirect_uri":CB,"code_verifier":ver,"client_id":"databook-web","client_secret":"spike-secret"}).encode()))
    c=json.loads(base64.urlsafe_b64decode(tok["id_token"].split(".")[1]+"=="))
    print("id_token:",{k:c.get(k) for k in ("email","email_verified","name","amr")})
    b.close()
