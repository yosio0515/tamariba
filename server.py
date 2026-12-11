import asyncio
import json
import math
import os
import time
import uuid
import random
import re
from urllib.parse import urlsplit, parse_qs
from aiohttp import ClientSession, ClientTimeout
from pathlib import Path
from aiohttp import web
import auth

players = {}
GUEST_NAMES = ("ななしさん","おさんぽさん","ひなたさん","のんびりさん","よりみちさん","おひるねさん","そよかぜさん","ふらっとさん","こもれびさん","ぽかぽかさん","まったりさん","ぶらりさん","おちゃさん","ひとやすみさん","きまぐれさん","ほのぼのさん","くもさん","つきみさん","ことりさん","おもちさん")

def guest_name():
    used = {p["name"] for p in players.values()}
    available = [n for n in GUEST_NAMES if n not in used]
    if available:
        return random.choice(available)
    base = random.choice(GUEST_NAMES)
    i = 2
    while f"{base}{i}" in used:
        i += 1
    return f"{base}{i}"

TV_EPOCH = 1767225600
# Curated trial schedule. start_offset permits a complete event within a long compilation.
TV_PROGRAMS = [
    {"video_id":"tmlM6e71_9c","title":"全自動で身支度する謎の機械","genre":"珍発明","duration":894,"start_offset":0},
    {"video_id":"B42VCeZ9puw","title":"冬のビー玉選手権・アイスダッシュ","genre":"競技","duration":474,"start_offset":240},
    {"video_id":"KKiHgBhW8UQ","title":"金属からビリヤードの8番球を作る","genre":"ものづくり","duration":499,"start_offset":0},
    {"video_id":"RUI8KHBGvDw","title":"ペンギンたちのごはん時間","genre":"動物","duration":420,"start_offset":0},
    {"video_id":"sHT9FaHtdX8","title":"普通じゃないドミノの連鎖","genre":"実験","duration":240,"start_offset":0},
]
TV_CYCLE = sum(p["duration"] for p in TV_PROGRAMS)

def regular_program():
    now = time.time()
    cycle = math.floor((now-TV_EPOCH)/TV_CYCLE)
    started = TV_EPOCH + cycle*TV_CYCLE
    # Alternate ordering every cycle, avoiding adjacent repeats.
    order = TV_PROGRAMS if cycle % 2 == 0 else [TV_PROGRAMS[i] for i in (2,0,3,1,4)]
    next_order = TV_PROGRAMS if (cycle+1) % 2 == 0 else [TV_PROGRAMS[i] for i in (2,0,3,1,4)]
    for i,p in enumerate(order):
        if now < started+p["duration"]:
            nxt=order[i+1] if i+1<len(order) else next_order[0]
            return {**p,"started_at":started,"now":now,"next_title":nxt["title"]}
        started += p["duration"]
    return {**order[0],"started_at":started,"now":now,"next_title":order[1]["title"]}

proposal = None
queued = None
custom_program = None
tv_notice = ""
tv_notice_until = 0
last_request = {}
validation_busy = False

def youtube_id(text):
    for raw in re.findall(r"https?://[^\s<>]+", text):
        try:
            u=urlsplit(raw.rstrip(".,!?)、。！）"))
            if u.hostname in ("youtube.com","www.youtube.com","m.youtube.com"):
                v=parse_qs(u.query).get("v",[""])[0] if u.path=="/watch" else (u.path.split("/")[2] if re.fullmatch(r"/(?:shorts|embed)/[A-Za-z0-9_-]{11}/?",u.path) else "")
            elif u.hostname=="youtu.be": v=u.path.strip("/")
            else: continue
            if re.fullmatch(r"[A-Za-z0-9_-]{11}",v): return v
        except ValueError: continue
    return None

def notice(text):
    global tv_notice,tv_notice_until
    tv_notice=text
    tv_notice_until=time.time()+15

def current_program():
    global custom_program,queued
    now=time.time()
    if custom_program and now>=custom_program["started_at"]+custom_program["duration"]:
        custom_program=None
    if queued and now>=queued["started_at"]:
        if now<queued["started_at"]+queued["duration"]: custom_program=queued
        queued=None
    return {**custom_program,"now":now,"next_title":"通常放送"} if custom_program else regular_program()

def settle():
    global proposal,queued
    if proposal and time.time()>=proposal["deadline"]:
        p=current_program()
        queued={**proposal["program"],"started_at":p["started_at"]+p["duration"]}
        proposal=None
        notice("リクエスト承認！ 次の番組として予約しました。")

def tv_program():
    settle()
    p=current_program()
    if queued: p["next_title"]=queued["title"]
    p["request"]={k:proposal[k] for k in ("id","name","deadline","program")} if proposal else None
    p["queued"]=queued
    p["notice"]=tv_notice if time.time()<tv_notice_until else ""
    return p

async def propose_video(video_id, uid, name, identity):
    global proposal,validation_busy
    try:
        async with ClientSession(timeout=ClientTimeout(total=8)) as session:
            async with session.get("https://www.youtube.com/oembed",params={"url":"https://www.youtube.com/watch?v="+video_id,"format":"json"}) as res:
                if res.status!=200: raise ValueError("動画を確認できません")
                data=await res.json()
                title=str(data.get("title",""))[:100]
                if not title: raise ValueError("動画を確認できません")
        async with lock:
            settle()
            if uid not in players or proposal or queued: return
            p=current_program()
            if p["video_id"]==video_id:
                notice("現在放送中の動画です。")
                return
            proposal={"id":uuid.uuid4().hex,"name":name,"owner":identity,"deadline":time.time()+30,
                      "program":{"video_id":video_id,"title":title,"genre":"リクエスト","duration":300,"start_offset":0}}
            notice("動画リクエスト受付中")
            await broadcast()
    except Exception:
        async with lock:
            notice("動画を確認できませんでした。別のURLをお試しください。")
            await broadcast()
    finally:
        validation_busy=False

async def television(request):
    return web.json_response(tv_program(),headers={'Cache-Control':'no-store'})

ACTIONS = {"wave":2,"clap":3,"laugh":2,"surprise":1,"bow":2,"sit":0,"lie":0,"doze":0}
lock = asyncio.Lock()

def snapshot():
    now = time.time()
    return {k: {**{a: b for a, b in p.items() if a not in ("ws", "last_move", "last_chat", "messages", "resident_id")},
                "messages": [m for m in p["messages"] if m["until"] > now]}
            for k, p in players.items()}

async def broadcast():
    data = {"type": "state", "players": snapshot(), "now": time.time(), "tv": tv_program()}
    async def send(p):
        try:
            await asyncio.wait_for(p["ws"].send_json(data), 1)
        except (Exception,):
            pass
    await asyncio.gather(*(send(p) for p in list(players.values())))

async def index(request):
    return web.FileResponse(Path(__file__).with_name("index.html"))

async def health(request):
    return web.Response(text="ok")

async def socket(request):
    global proposal,validation_busy
    ws = web.WebSocketResponse(heartbeat=20, max_msg_size=4096)
    try:
        resident = await auth.resident(request)
    except Exception:
        resident = None
    await ws.prepare(request)
    if len(players) >= 30:
        await ws.close(code=1013, message=b"Room full")
        return ws
    uid = uuid.uuid4().hex
    p = {"ws": ws, "name": "おさんぽさん", "avatar": 0, "x": 0.5, "y": 0.85,
         "last_move": 0, "last_chat": 0, "messages": [], "active": time.time(), "action": "", "action_until": 0, "action_start": 0, "registered": False}
    try:
        await ws.send_json({"type": "welcome", "id": uid})
        async for msg in ws:
            if msg.type != web.WSMsgType.TEXT:
                continue
            try:
                d = json.loads(msg.data)
                if not isinstance(d, dict):
                    continue
                kind = d.get("type")
                now = time.monotonic()
                async with lock:
                    if kind == "join":
                        if uid in players:
                            continue
                        p["name"] = str(d.get("name", "")).strip()[:16] or guest_name()
                        p["avatar"] = max(0, min(7, int(d.get("avatar", 0))))
                        if d.get("resident"):
                            if not resident:
                                await ws.close(code=1008,message=b"Login required")
                                return ws
                            p["name"] = resident["nickname"]
                            p["avatar"] = resident["avatar"]
                            p["appearance"] = resident.get("appearance") or {}
                            p["registered"] = True
                            p["resident_id"] = resident["id"]
                        if len(players) >= 30:
                            await ws.close(code=1013,message=b"Room full")
                            return ws
                        p["x"] = .44 + (len(players) % 5)*.04
                        players[uid] = p
                    elif uid not in players:
                        continue
                    elif kind == "move":
                        if now-p["last_move"] < .08:
                            continue
                        x,y = float(d["x"]),float(d["y"])
                        if not math.isfinite(x) or not math.isfinite(y):
                            continue
                        p["x"] = max(.045,min(.955,x))
                        p["y"] = max(.46,min(.92,y))
                        p["last_move"] = now
                        p["action"] = ""
                        p["action_until"] = 0
                    elif kind == "chat":
                        if now-p["last_chat"] < .35:
                            continue
                        raw = str(d.get("text","")).strip()[:1500]
                        vid = youtube_id(raw)
                        s = "📺 動画リクエスト" if vid else raw[:60]
                        if not s:
                            continue
                        if vid:
                            settle()
                            identity = "r:"+str(p["resident_id"]) if p.get("registered") else "g:"+uid
                            if not proposal and not queued and not validation_busy and time.time()-last_request.get(identity,0)>=60:
                                last_request[identity]=time.time()
                                for k,v in list(last_request.items()):
                                    if time.time()-v>3600: last_request.pop(k,None)
                                validation_busy=True
                                asyncio.create_task(propose_video(vid,uid,p["name"],identity))
                            else:
                                notice("リクエスト受付中・予約済み、または連続投稿制限中です。")
                        p["last_chat"] = now
                        p["action"] = ""
                        p["action_until"] = 0
                        p["messages"] = ([m for m in p["messages"] if m["until"] > time.time()] +
                                         [{"text":s,"until":time.time()+25}])[-4:]
                    elif kind == "tv_veto":
                        settle()
                        if not proposal or d.get("id") != proposal["id"]: continue
                        proposal=None
                        notice("今回は見送りになりました。通常放送を続けます。")
                        await broadcast()
                        continue
                    elif kind == "action":
                        action = d.get("action")
                        if not p["registered"] or not isinstance(action,str) or action not in ACTIONS:
                            continue
                        stamp = time.time()
                        if stamp-p["action_start"] < .25:
                            continue
                        p["action"] = action
                        p["action_start"] = stamp
                        p["action_until"] = stamp+ACTIONS[action] if ACTIONS[action] else 0
                    elif kind == "wake":
                        p["action"] = ""
                        p["action_until"] = 0
                    else:
                        continue
                    p["active"] = time.time()
                    await broadcast()
            except (ValueError, TypeError, KeyError, OverflowError):
                continue
    finally:
        async with lock:
            players.pop(uid,None)
            await broadcast()
    return ws

async def profile_changed(updated):
    async with lock:
        for p in players.values():
            if p.get("resident_id") == updated["id"]:
                p["name"] = updated["nickname"]
                p["avatar"] = updated["avatar"]
                p["appearance"] = updated.get("appearance") or {}
        await broadcast()

app = web.Application()
app["profile_changed"] = profile_changed
app.router.add_get("/", index)
app.router.add_get("/ws", socket)
app.router.add_get("/health", health)
app.router.add_get("/api/tv", television)
auth.setup(app)
if __name__ == "__main__":
    web.run_app(app,host="0.0.0.0",port=int(os.environ.get("PORT","8000")))
