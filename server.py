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
TV_LIBRARY_STATUS = {'state':'fallback','count':len(TV_PROGRAMS)}
LIBRARY_GENRES = [
    ('珍発明',15,['Josephs Machines inventions','colinfurze unusual inventions']),
    ('競技',15,['Jelles Marble Runs race','world unusual sports competition']),
    ('工場',10,['how its made manufacturing factory','factory production process']),
    ('動物',10,['zoo penguin feeding animals','aquarium octopus wildlife']),
    ('科学',10,['Hevesh5 domino chain reaction','science physics experiment demonstration']),
    ('旅行',10,['Swiss mountain train cab ride','Japan scenic railway window']),
    ('料理',5,['street food traditional cooking market']),
    ('修復',5,['my mechanics tool restoration']),
    ('レトロ',5,['vintage mechanical technology demonstration']),
    ('自然宇宙',5,['NASA earth space timelapse','nature geological timelapse']),
    ('アート',5,['miniature diorama making art']),
    ('癒やし',5,['aquarium relaxing scenery nature'])
]


def regular_program():
    now = time.time()
    cycle = math.floor((now-TV_EPOCH)/TV_CYCLE)
    started = TV_EPOCH + cycle*TV_CYCLE
    order = TV_PROGRAMS
    next_order = TV_PROGRAMS
    for i,p in enumerate(order):
        if now < started+p["duration"]:
            nxt=order[i+1] if i+1<len(order) else next_order[0]
            return {**p,"started_at":started,"now":now,"next_title":nxt["title"]}
        started += p["duration"]
    return {**order[0],"started_at":started,"now":now,"next_title":order[1]["title"]}

queue = []
custom_program = None
next_start = None
tv_notice = ""
tv_notice_until = 0
last_request = {}
validation_busy = False
YT_KEY = os.environ.get("YOUTUBE_API_KEY","").strip()
MAX_QUEUE = 5

def youtube_id(text):
    for raw in re.findall(r"https?://[^\s<>]+",text):
        try:
            u=urlsplit(raw.rstrip(".,!?)、。！）"))
            if u.hostname not in ("youtube.com","www.youtube.com","m.youtube.com","youtu.be"): continue
            q=parse_qs(u.query)
            pl=q.get("list",[""])[0]
            if re.fullmatch(r"[A-Za-z0-9_-]{10,100}",pl): return ("playlist",pl)
            v=u.path.strip("/") if u.hostname=="youtu.be" else q.get("v",[""])[0] if u.path=="/watch" else u.path.split("/")[-1] if re.fullmatch(r"/(?:shorts|embed)/[A-Za-z0-9_-]{11}",u.path) else ""
            if re.fullmatch(r"[A-Za-z0-9_-]{11}",v): return ("video",v)
        except ValueError: continue
    return None

def notice(text):
    global tv_notice,tv_notice_until
    tv_notice=text
    tv_notice_until=time.time()+15

def current_program():
    global custom_program,next_start
    now=time.time()
    if custom_program and now>=custom_program["started_at"]+custom_program["duration"]:
        next_start=custom_program["started_at"]+custom_program["duration"]
        custom_program=None
    while not custom_program and queue and next_start is not None and now>=next_start:
        p=queue.pop(0)
        end=next_start+p["duration"]
        if now<end: custom_program={**p,"started_at":next_start}
        next_start=end
    if not queue and not custom_program: next_start=None
    return {**custom_program,"now":now,"next_title":"通常放送"} if custom_program else regular_program()

def tv_program():
    p=current_program()
    if queue: p["next_title"]=queue[0]["title"]
    p["request"]=None
    p["queued"]=queue[0] if queue else None
    p["queue_count"]=len(queue)
    p["queue_titles"]=[q["title"] for q in queue[:10]]
    p["notice"]=tv_notice if time.time()<tv_notice_until else ""
    return p

def duration_seconds(value):
    m=re.fullmatch(r"P(?:(\d+)D)?T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?",value or "")
    if not m: return 0
    return sum(int(x or 0)*n for x,n in zip(m.groups(),(86400,3600,60,1)))

async def yt_api(session,resource,params):
    async with session.get("https://www.googleapis.com/youtube/v3/"+resource,params={**params,"key":YT_KEY}) as res:
        if res.status!=200: raise ValueError("YouTube API error")
        return await res.json()

def library_order(groups):
    # Spread every genre through the cycle; keep deterministic ordering across restarts.
    pools=[list(g) for g in groups if g]
    out=[]
    while any(pools):
        for pool in pools:
            if pool: out.append(pool.pop(0))
    return out

async def collect_library():
    global TV_PROGRAMS,TV_CYCLE,TV_LIBRARY_STATUS
    if not YT_KEY: return
    TV_LIBRARY_STATUS={'state':'collecting','count':len(TV_PROGRAMS)}
    groups=[]; used=set()
    try:
        async with ClientSession(timeout=ClientTimeout(total=12)) as session:
            for genre,target,queries in LIBRARY_GENRES:
                pool=[]
                for query in queries:
                    try:
                        result=await yt_api(session,"search",{"part":"snippet","q":query,"type":"video","maxResults":50,"videoEmbeddable":"true","videoSyndicated":"true","safeSearch":"strict","regionCode":"JP","videoDuration":"medium","order":"relevance"})
                        ids=[x.get("id",{}).get("videoId","") for x in result.get("items",[])]
                        ids=[v for v in ids if re.fullmatch(r"[A-Za-z0-9_-]{11}",v) and v not in used]
                        if not ids: continue
                        details=await yt_api(session,"videos",{"part":"snippet,contentDetails,status","id":",".join(ids)})
                        for x in details.get("items",[]):
                            v=x["id"]; status=x.get("status",{}); cd=x.get("contentDetails",{}); sn=x.get("snippet",{})
                            dur=duration_seconds(cd.get("duration"))
                            region=cd.get("regionRestriction",{})
                            if v in used or not 180<=dur<=1200 or not status.get("embeddable") or status.get("privacyStatus")!="public" or sn.get("liveBroadcastContent")!="none": continue
                            if "JP" in region.get("blocked",[]) or ("allowed" in region and "JP" not in region["allowed"]): continue
                            if cd.get("contentRating",{}).get("ytRating")=="ytAgeRestricted": continue
                            if not sn.get("title"): continue
                            pool.append({"video_id":v,"title":sn["title"][:100],"genre":genre,"duration":dur,"start_offset":0})
                            used.add(v)
                            if len(pool)>=target: break
                        if len(pool)>=target: break
                    except Exception:
                        continue
                groups.append(pool)
        programs=library_order(groups)
        if len(programs)>=20:
            async with lock:
                # Preserve the current regular program and any queued boundary until it ends.
                old=regular_program()
                boundary=old["started_at"]+old["duration"]
            await asyncio.sleep(max(0,boundary-time.time()))
            async with lock:
                TV_PROGRAMS=programs
                TV_CYCLE=sum(p["duration"] for p in programs)
                TV_LIBRARY_STATUS={'state':'ready','count':len(programs),'genres':{g:sum(p["genre"]==g for p in programs) for g,_,_ in LIBRARY_GENRES}}
                await broadcast()
        else:
            TV_LIBRARY_STATUS={'state':'fallback','count':len(TV_PROGRAMS),'candidates':len(programs)}
    except asyncio.CancelledError: raise
    except Exception:
        TV_LIBRARY_STATUS={'state':'fallback','count':len(TV_PROGRAMS)}

async def library_lifecycle(app):
    task=asyncio.create_task(collect_library())
    yield
    task.cancel()
    await asyncio.gather(task,return_exceptions=True)

async def library_info(request):
    return web.json_response(TV_LIBRARY_STATUS,headers={'Cache-Control':'no-store'})

async def propose_video(target,uid,name,identity):
    global validation_busy,next_start
    try:
        kind,vid=target
        programs=[]
        async with ClientSession(timeout=ClientTimeout(total=15)) as session:
            if YT_KEY:
                ids=[vid]
                if kind=="playlist":
                    ids=[]; token=""
                    while len(ids)<MAX_QUEUE:
                        d=await yt_api(session,"playlistItems",{"part":"contentDetails","playlistId":vid,"maxResults":50,**({"pageToken":token} if token else {})})
                        ids.extend(x.get("contentDetails",{}).get("videoId","") for x in d.get("items",[]))
                        token=d.get("nextPageToken","")
                        if not token: break
                    ids=ids[:MAX_QUEUE]
                for k in range(0,len(ids),50):
                    batch=ids[k:k+50]
                    d=await yt_api(session,"videos",{"part":"snippet,contentDetails,status","id":",".join(batch)})
                    byid={x["id"]:x for x in d.get("items",[])}
                    for v in batch:
                        x=byid.get(v,{})
                        dur=duration_seconds(x.get("contentDetails",{}).get("duration"))
                        status=x.get("status",{})
                        if dur>0 and status.get("embeddable") and status.get("privacyStatus") in ("public","unlisted"):
                            programs.append({"video_id":v,"title":x["snippet"]["title"][:100],"genre":"リクエスト","duration":dur,"start_offset":0})
            elif kind=="playlist":
                async with lock:
                    notice("再生リストにはYouTube APIキーの設定が必要です。")
                    await broadcast()
                return
            else:
                async with session.get("https://www.youtube.com/oembed",params={"url":"https://www.youtube.com/watch?v="+vid,"format":"json"}) as res:
                    if res.status!=200: raise ValueError("video unavailable")
                    data=await res.json()
                    title=str(data.get("title",""))[:100]
                    if title: programs.append({"video_id":vid,"title":title,"genre":"リクエスト","duration":300,"start_offset":0})
        if not programs: raise ValueError("no playable video")
        async with lock:
            p=current_program()
            existing={q["video_id"] for q in queue}|{p["video_id"]}
            added=[]
            for q in programs:
                if q["video_id"] not in existing and len(queue)+len(added)<MAX_QUEUE:
                    added.append(q);existing.add(q["video_id"])
            if added:
                if not queue and not custom_program: next_start=p["started_at"]+p["duration"]
                queue.extend(added)
                notice(str(len(added))+"本を予約しました！")
            else: notice("放送中・予約済み、または予約上限です。")
            await broadcast()
    except Exception:
        async with lock:
            notice("動画情報を取得できませんでした。")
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
    global validation_busy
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
                            identity = "r:"+str(p["resident_id"]) if p.get("registered") else "g:"+uid
                            if len(queue)<MAX_QUEUE and not validation_busy and time.time()-last_request.get(identity,0)>=3:
                                last_request[identity]=time.time()
                                for k,v in list(last_request.items()):
                                    if time.time()-v>3600: last_request.pop(k,None)
                                validation_busy=True
                                asyncio.create_task(propose_video(vid,uid,p["name"],identity))
                            else:
                                notice("動画確認中・予約上限、または連続投稿制限中です。")
                        p["last_chat"] = now
                        p["action"] = ""
                        p["action_until"] = 0
                        p["messages"] = ([m for m in p["messages"] if m["until"] > time.time()] +
                                         [{"text":s,"until":time.time()+25}])[-4:]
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
app.router.add_get("/api/tv/library", library_info)
app.cleanup_ctx.append(library_lifecycle)
auth.setup(app)
if __name__ == "__main__":
    web.run_app(app,host="0.0.0.0",port=int(os.environ.get("PORT","8000")))
