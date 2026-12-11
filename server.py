import asyncio
import json
import math
import os
import time
import uuid
from pathlib import Path
from aiohttp import web
import auth

players = {}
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

def tv_program():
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
    data = {"type": "state", "players": snapshot(), "now": time.time()}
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
                        p["name"] = str(d.get("name", "")).strip()[:16] or "おさんぽさん"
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
                        s = str(d.get("text","")).strip()[:60]
                        if not s:
                            continue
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
auth.setup(app)
if __name__ == "__main__":
    web.run_app(app,host="0.0.0.0",port=int(os.environ.get("PORT","8000")))
