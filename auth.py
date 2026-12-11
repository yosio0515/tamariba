import os, re, time, secrets, hashlib, hmac, asyncio
from datetime import datetime, timezone, timedelta
from aiohttp import web, ClientSession, ClientTimeout

COOKIE = "tamariba_session"
attempts = {}
def configured():
    return bool(os.getenv("SUPABASE_URL") and os.getenv("SUPABASE_SERVICE_ROLE_KEY"))
def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()
def password_hash(p, salt=None):
    salt = salt or secrets.token_hex(16)
    return salt + ":" + hashlib.scrypt(p.encode(), salt=bytes.fromhex(salt), n=16384,r=8,p=1,dklen=32).hex()
def check(p, stored):
    return hmac.compare_digest(password_hash(p,stored.split(":")[0]),stored)
async def db(method, table, params=None, body=None):
    key=os.environ["SUPABASE_SERVICE_ROLE_KEY"]
    url=os.environ["SUPABASE_URL"].rstrip("/")+"/rest/v1/"+table
    headers={"apikey":key,"Prefer":"return=representation"}
    if not key.startswith("sb_secret_"):
        headers["Authorization"]="Bearer "+key
    async with ClientSession(timeout=ClientTimeout(total=10)) as s:
        async with s.request(method,url,params=params,json=body,headers=headers) as res:
            if res.status==409: raise ValueError("IDはすでに使用されています。")
            if res.status>=400: raise RuntimeError("Database unavailable")
            return await res.json() if res.status!=204 else []
def validate_appearance(a):
    if not isinstance(a,dict): raise ValueError("外見設定が不正です。")
    out={}
    options={"shape":["normal","round","slim"],"eye":["round","line","sleepy","dot"],"hair":["short","bob","fluffy","none"],"gender":["free","male","female"],"outfit":["hoodie","shirt","overalls","dress"]}
    for k,values in options.items():
        if a.get(k) not in values: raise ValueError("外見設定が不正です。")
        out[k]=a[k]
    if type(a.get("size")) is not int or not 80<=a["size"]<=115: raise ValueError("サイズが不正です。")
    out["size"]=a["size"]
    for k in ("skin","cloth","hairColor"):
        v=a.get(k)
        if not isinstance(v,str) or not re.fullmatch(r"#[0-9a-fA-F]{6}",v): raise ValueError("色が不正です。")
        out[k]=v
    return out

def public(p):
    return {**{k:p[k] for k in ("id","nickname","avatar")}, "appearance":p.get("appearance") or {}}
async def resident(request):
    token=request.cookies.get(COOKIE,"")
    if not configured() or not token: return None
    rows=await db("GET","tamariba_sessions",{"token_hash":"eq."+digest(token),"expires_at":"gt."+datetime.now(timezone.utc).isoformat(),"select":"resident_id"})
    if not rows: return None
    rid=rows[0]["resident_id"]
    try:
        rows=await db("GET","tamariba_residents",{"id":"eq."+str(rid),"select":"id,nickname,avatar,appearance"})
    except RuntimeError:
        rows=await db("GET","tamariba_residents",{"id":"eq."+str(rid),"select":"id,nickname,avatar"})
    return rows[0] if rows else None
def response(data,status=200):
    return web.json_response(data,status=status,headers={"Cache-Control":"no-store"})
async def session(request,p,recovery=None):
    token=secrets.token_urlsafe(32)
    await db("POST","tamariba_sessions",body={"token_hash":digest(token),"resident_id":p["id"],"expires_at":(datetime.now(timezone.utc)+timedelta(days=30)).isoformat()})
    old=request.cookies.get(COOKIE)
    if old: await db("DELETE","tamariba_sessions",{"token_hash":"eq."+digest(old)})
    data={"resident":public(p)}
    if recovery: data["recovery_code"]=recovery
    res=response(data)
    res.set_cookie(COOKIE,token,max_age=2592000,httponly=True,secure=True,samesite="Strict",path="/")
    return res
async def api(request):
    action=request.match_info["action"]
    if action=="me":
        try: return response({"configured":configured(),"resident":await resident(request)})
        except Exception: return response({"error":"保存先に接続できません。"},503)
    if not configured(): return response({"error":"住人登録は準備中です。ゲスト入室は可能です。"},503)
    if request.method!="POST": return response({"error":"Invalid method"},405)
    if request.headers.get("Origin") != request.scheme+"://"+request.host and request.headers.get("Origin") != "https://"+request.host:
        return response({"error":"Invalid origin"},403)
    try:
        if action=="logout":
            token=request.cookies.get(COOKIE)
            if token: await db("DELETE","tamariba_sessions",{"token_hash":"eq."+digest(token)})
            res=response({"ok":True});res.del_cookie(COOKIE,path="/");return res
        d=await request.json()
        if not isinstance(d,dict): raise ValueError("入力を確認してください。")
        if action=="profile":
            p=await resident(request)
            if not p: return response({"error":"ログインしてください。"},401)
            name=d.get("nickname")
            if not isinstance(name,str) or not 1<=len(name.strip())<=16:
                return response({"error":"表示名は1〜16文字です。"},400)
            patch={"nickname":name.strip()}
            if "appearance" in d:
                av=d.get("avatar")
                if type(av) is not int or not 0<=av<=7: raise ValueError("キャラクターを選択してください。")
                patch["avatar"]=av
                patch["appearance"]=validate_appearance(d["appearance"])
            rows=await db("PATCH","tamariba_residents",{"id":"eq."+str(p["id"])},patch)
            if not rows: return response({"error":"保存できませんでした。"},503)
            updated=public(rows[0])
            callback=request.app.get("profile_changed")
            if callback: await callback(updated)
            return response({"resident":updated})
        login=str(d.get("login_id","")).strip().lower()
        password=str(d.get("password",""))
        if not re.fullmatch(r"[a-z0-9_.-]{4,32}",login) or not 8<=len(password)<=128:
            raise ValueError("IDは半角英数・_.-で4〜32文字、パスワードは8〜128文字です。")
        now=time.monotonic()
        for k,v in list(attempts.items()):
            if now-v[0]>300: attempts.pop(k,None)
        key=(request.remote,login)
        first,count=attempts.get(key,(now,0))
        ipkey=(request.remote,"*")
        ipfirst,ipcount=attempts.get(ipkey,(now,0))
        if count>=8 or ipcount>=60: return response({"error":"試行回数が多すぎます。時間をおいてください。"},429)
        attempts[key]=(first,count+1);attempts[ipkey]=(ipfirst,ipcount+1)
        if action=="register":
            recovery=secrets.token_urlsafe(24)
            p={"login_id":login,"nickname":str(d.get("nickname","")).strip()[:16] or "おさんぽさん","avatar":max(0,min(7,int(d.get("avatar",0)))),"password_hash":await asyncio.to_thread(password_hash,password),"recovery_hash":digest(recovery)}
            rows=await db("POST","tamariba_residents",body=p)
            return await session(request,rows[0],recovery)
        rows=await db("GET","tamariba_residents",{"login_id":"eq."+login})
        p=rows[0] if rows else None
        if action=="login":
            if not p or not await asyncio.to_thread(check,password,p["password_hash"]): return response({"error":"IDまたはパスワードが違います。"},401)
            return await session(request,p)
        if action=="recover":
            if not p or not hmac.compare_digest(digest(str(d.get("recovery_code",""))),p["recovery_hash"]): return response({"error":"IDまたは復旧コードが違います。"},401)
            recovery=secrets.token_urlsafe(24)
            await db("PATCH","tamariba_residents",{"id":"eq."+str(p["id"])},{"password_hash":await asyncio.to_thread(password_hash,password),"recovery_hash":digest(recovery)})
            await db("DELETE","tamariba_sessions",{"resident_id":"eq."+str(p["id"])})
            return await session(request,p,recovery)
        return response({"error":"Unknown action"},404)
    except ValueError as e: return response({"error":str(e)},400)
    except Exception: return response({"error":"保存先に接続できません。"},503)

def setup(app):
    app.router.add_get("/api/me",api_me)
    app.router.add_post("/api/{action:register|login|recover|logout|profile}",api)

async def api_me(request):
    try: return response({"configured":configured(),"resident":await resident(request)})
    except Exception: return response({"error":"保存先に接続できません。"},503)
