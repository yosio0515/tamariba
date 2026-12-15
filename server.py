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
from puzzle import Puzzle
puzzle = Puzzle()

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
    {"video_id":"KKiHgBhW8UQ","title":"金属からビリヤードの8番球を作る","genre":"ものづくり","duration":499,"start_offset":0},
    {"video_id":"RUI8KHBGvDw","title":"ペンギンたちのごはん時間","genre":"動物","duration":420,"start_offset":0},
    {"video_id":"sHT9FaHtdX8","title":"普通じゃないドミノの連鎖","genre":"実験","duration":240,"start_offset":0},
]
TV_CYCLE = sum(p["duration"] for p in TV_PROGRAMS)
TV_LIBRARY_STATUS = {'state':'fallback','count':len(TV_PROGRAMS)}
TV_GROUPS = {
  "バラエティ": {
    "ドッキリ": [
      "面白い ドッキリ 日本語字幕",
      "ほのぼの ドッキリ"
    ],
    "コメディ": [
      "お笑い コント",
      "海外 コメディ 字幕"
    ],
    "珍事件": [
      "面白い ハプニング 日常"
    ]
  },
  "動物": {
    "動物": [
      "犬 猫 面白い",
      "動物園 動物 日常"
    ],
    "赤ちゃん動物": [
      "動物 赤ちゃん"
    ],
    "癒やし": [
      "水族館 生き物"
    ]
  },
  "グルメ": {
    "料理": [
      "台湾 屋台料理",
      "家庭料理 世界"
    ],
    "お菓子": [
      "和菓子 職人",
      "ケーキ 作り方"
    ],
    "巨大料理": [
      "巨大料理 大食い"
    ]
  },
  "娯楽": {
    "ギャンブル": [
      "競馬 名勝負 回顧",
      "パチンコ 珍しい演出"
    ],
    "ゲーム": [
      "ゲーム 面白い 珍プレー",
      "昔のゲーム 紹介"
    ],
    "マジック": [
      "マジック 手品"
    ]
  },
  "暮らし": {
    "ファッション": [
      "街角 ファッション 世界",
      "着物 コーディネート"
    ],
    "美容": [
      "メイク プロ 技術",
      "ヘアアレンジ"
    ],
    "インテリア": [
      "部屋 模様替え",
      "収納 アイデア"
    ],
    "園芸": [
      "庭 花 ガーデニング"
    ]
  },
  "スポーツ": {
    "珍スポーツ": [
      "世界 珍スポーツ"
    ],
    "世界記録": [
      "ギネス 世界記録"
    ],
    "スポーツ": [
      "野球 珍プレー",
      "サッカー 名場面",
      "卓球 スーパー プレー"
    ]
  },
  "知識・科学": {
    "科学": [
      "面白い 科学実験"
    ],
    "宇宙": [
      "宇宙 天体"
    ],
    "歴史": [
      "歴史 昔の暮らし"
    ],
    "人体": [
      "人体 不思議"
    ],
    "雑学": [
      "生活 雑学"
    ],
    "自然": [
      "自然 生き物 絶景"
    ]
  },
  "旅行": {
    "旅行": [
      "世界 街歩き",
      "温泉 観光"
    ],
    "鉄道": [
      "鉄道 絶景"
    ],
    "世界の暮らし": [
      "世界の暮らし 紹介",
      "豪華客船 船内"
    ]
  },
  "趣味・技術": {
    "珍発明": [
      "面白い発明 からくり"
    ],
    "工場": [
      "工場見学 製造工程"
    ],
    "修復": [
      "古い道具 修復"
    ],
    "DIY": [
      "DIY 工作"
    ],
    "ロボット": [
      "ロボット 技術"
    ],
    "最新技術": [
      "最新技術 紹介"
    ],
    "職人": [
      "職人 技"
    ],
    "車": [
      "クラシックカー 紹介",
      "バイク ツーリング"
    ],
    "ミニチュア": [
      "ミニチュア 制作"
    ]
  },
  "文化・芸能": {
    "レトロ": [
      "昭和 懐かしい CM",
      "昔の暮らし 映像"
    ],
    "ダンス": [
      "ダンス パフォーマンス"
    ],
    "アート": [
      "アート 制作"
    ],
    "伝統文化": [
      "世界 祭り 伝統文化",
      "結婚式 世界"
    ],
    "音楽": [
      "楽器 演奏 パフォーマンス"
    ]
  }
}
# Expand the collection catalogue without dropping legacy genre mappings.
TV_TOPICS = {"住まい・不動産":["豪邸","激安物件","狭小住宅","海外の住宅","古民家","リノベーション","間取り","賃貸住宅","団地","集合住宅","田舎の家","変わった家","小さな家","住宅設備","モデルハウス"],"交通・乗り物":["飛行機","空港","路線バス","高速バス","路面電車","新幹線","寝台列車","貨物列車","船舶","フェリー","自動車","バイク","自転車","道路","橋梁"],"仕事・産業":["重機","建設現場","工場見学","港湾","物流","漁師","農家","酪農","パン職人","時計職人","消防","郵便","清掃","印刷","市場"],"学校・家族":["世界の学校","学校給食","部活動","文化祭","運動会","赤ちゃん","子供の発想","親子工作","子供の遊び","昔の学校","通学風景","学習教材","おもちゃ","家族の暮らし","保育"],"経済・商品":["世界の物価","企業の歴史","ヒット商品","百円ショップ","便利グッズ","家電","文房具","自動販売機","スーパーマーケット","商店街","老舗","商品開発","パッケージ","広告","昔の商品"],"アウトドア":["キャンプ","釣り","登山","焚き火","野鳥観察","星空観察","カヌー","スキー","海水浴","サイクリング","ハイキング","キャンピングカー","アウトドア料理","森林散歩","野営道具"],"農業・園芸":["野菜栽培","果樹","花畑","盆栽","多肉植物","庭づくり","収穫風景","稲作","農業機械","養蜂","温室","家庭菜園","果物","茶畑","植物園"],"建築・デザイン":["珍しい建物","世界の建築","木造建築","城郭","寺社建築","照明","家具設計","椅子","建築模型","店舗デザイン","公共施設","図書館","美術館","街並み","庭園"],"自然・地理":["火山","滝","洞窟","砂漠","氷河","山脈","珊瑚礁","離島","湖","川","雲","雪景色","地図","地形","世界の気候"],"懐かしさ":["昭和の生活","平成の生活","昔のテレビCM","昔のゲーム機","昔の自動車","昔の家電","昔の街並み","昔の台所","昔の給食","昔のお菓子","昔の遊び","昔の電車","昔の旅行","古い写真","レトロ看板"],"バラエティ":["ドッキリ","コメディ","珍事件","失敗集","面白い看板","面白い発明","面白い会話","大道芸","ものまね","早技","奇妙な習慣","面白い実験","海外の珍風景","面白い動き","意外な結末"],"動物":["犬","猫","ペンギン","カワウソ","パンダ","ウサギ","馬","象","昆虫","爬虫類","深海魚","水族館","動物園","野生動物","動物の赤ちゃん"],"グルメ":["屋台料理","寿司","ラーメン","パン","和菓子","ケーキ","巨大料理","世界の朝食","郷土料理","定食","弁当","市場の食事","お好み焼き","カレー","食堂"],"娯楽":["競馬","パチンコ","手品","ボードゲーム","パズル","クレーンゲーム","アーケードゲーム","レトロゲーム","カードゲーム","ゲーム珍プレー","模型遊び","遊園地","祭りの屋台","謎解き","けん玉"],"暮らし":["ファッション","美容","ヘアアレンジ","靴","バッグ","腕時計","古着","着物","収納","掃除","洗濯","台所用品","インテリア","日用品","節約"],"スポーツ":["プロ野球","サッカー","卓球","相撲","柔道","体操","バスケットボール","テニス","バレーボール","陸上競技","水泳","バドミントン","ラグビー","世界記録","珍スポーツ"],"知識・科学":["科学実験","宇宙","歴史","人体","雑学","数学","物理","化学","気象","考古学","錯視","音の科学","光の科学","科学史","世界の不思議"],"旅行":["世界の街歩き","温泉","離島旅行","豪華客船","田舎町","世界のホテル","絶景旅行","海外の市場","世界の暮らし","国内旅行","世界遺産","夜景","朝市","国境の街","秘境"],"趣味・技術":["からくり","修復","DIY","ロボット","最新技術","ミニチュア","木工","金属加工","陶芸","模型製作","折り紙","刺繍","写真","鉄道模型","ガラス細工"],"文化・芸能":["ダンス","アート","伝統文化","音楽","楽器","祭り","結婚式","伝統芸能","書道","絵画","彫刻","影絵","人形劇","民族衣装","世界の風習"]}
LEGACY_GROUPS = {genre:group for group,genres in TV_GROUPS.items() for genre in genres}
for group,topics in TV_TOPICS.items():
    bucket=TV_GROUPS.setdefault(group,{})
    for topic in topics:
        bucket.setdefault(topic,[topic+" 面白い 映像",topic+" 紹介 日本語字幕",topic+" 珍しい",topic+" 見学 体験"])
LIBRARY_GENRES = [(genre,4,queries) for group in TV_GROUPS.values() for genre,queries in group.items()]
GENRE_GROUP = {genre:group for group,genres in TV_GROUPS.items() for genre in genres}
GENRE_GROUP.update(LEGACY_GROUPS)
GENRE_GROUP.update({'ものづくり':'趣味・技術','実験':'知識・科学','競技':'スポーツ'})

# One shared schedule. History records actual scheduled starts, not individual viewing.
regular_current=None
regular_next=None
tv_history={}
tv_last_collect=0
tv_retry_after=0
tv_collect_errors={}
tv_collect_version=6
recent_regular=[]
group_round=[]
tv_dirty=0
tv_saved=-1
tv_storage=False
tv_ready=False
REPEAT_SECONDS=72*3600
MAX_LIBRARY=1000
BOOST_TARGET=200
BOOST_INTERVAL=3600
BOOST_BATCH=60
NORMAL_INTERVAL=86400

def tv_changed():
    global tv_dirty
    tv_dirty+=1

def eligible_regular(p):
    title=str(p.get("title","")).lower()
    return 0<p.get("duration",0)<=600 and p.get("video_id")!="B42VCeZ9puw" and not any(k in title for k in ("ビー玉","marble race","marble run","marble league","marbula"))

def program_topic(p):
    title=str(p.get("title","")).lower()
    # Titles override misleading search labels for frequently overrepresented subjects.
    if any(k in title for k in ("競馬","馬券","有馬記念","ジャパンカップ","jra","horse racing","競走馬","ダービー馬")):
        return "競馬"
    if any(k in title for k in ("プロ野球","野球","大谷翔平","メジャーリーグ","ホームラン","甲子園","mlb","npb","baseball","侍ジャパン")):
        return "プロ野球"
    if any(k in title for k in ("パチンコ","パチスロ","pachinko")): return "パチンコ"
    if any(k in title for k in ("偏西風","地球の","地球は","自転","公転","大気圏","気圧","季節風","earth rotation","coriolis")):
        return "気象"
    if any(k in title for k in ("ルームツアー","物件紹介","不動産","豪邸","内見","賃貸物件","room tour","house tour")):
        return "不動産"
    return p.get("genre") or "雑学"

def program_group(p):
    topic=program_topic(p)
    if topic=="不動産": return "住まい・不動産"
    if topic in ("競馬","パチンコ"): return "娯楽"
    if topic=="プロ野球": return "スポーツ"
    if topic=="気象": return "知識・科学"
    return GENRE_GROUP.get(topic,"知識・科学")

def topic_gap(p):
    return 10800 if program_topic(p) in ("競馬","プロ野球") else 7200

def title_tokens(p):
    title=re.sub(r"[\W_]+","",str(p.get("title","")).lower())
    return {title[i:i+3] for i in range(max(0,len(title)-2))}

def similar_title(a,b):
    x,y=title_tokens(a),title_tokens(b)
    return bool(x and y and len(x&y)/min(len(x),len(y))>=.55)

def pick_regular(now,previous=None):
    pool=[p for p in TV_PROGRAMS if p["video_id"] not in blocked_videos]
    if not pool: pool=TV_PROGRAMS
    if previous and len(pool)>1:
        pool=[p for p in pool if p["video_id"]!=previous["video_id"]] or pool
    # Prefer topic diversity across ALL groups, even if fresh videos are unevenly distributed.
    last_topic={}
    for q in TV_PROGRAMS:
        topic=program_topic(q)
        last_topic[topic]=max(last_topic.get(topic,0),tv_history.get(q["video_id"],0))
    for q in recent_regular:
        topic=program_topic(q)
        last_topic[topic]=max(last_topic.get(topic,0),tv_history.get(q["video_id"],0))
    if previous:
        last_topic[program_topic(previous)]=now
    spaced=[p for p in pool if now-last_topic.get(program_topic(p),0)>=topic_gap(p)]
    if spaced: pool=spaced
    else:
        # Small libraries may not satisfy the gap. Prefer the longest-rested topic.
        oldest=min(last_topic.get(program_topic(p),0) for p in pool)
        pool=[p for p in pool if last_topic.get(program_topic(p),0)==oldest]
    fresh=[p for p in pool if now-tv_history.get(p["video_id"],0)>=REPEAT_SECONDS]
    pool=fresh or pool
    recent=recent_regular[-10:]
    channels={p.get("channel_id") for p in recent if p.get("channel_id")}
    available={program_group(p) for p in pool}
    remaining=available-set(group_round)
    if not remaining:
        group_round.clear()
        remaining=available
    if previous and len(remaining)>1:
        remaining.discard(program_group(previous))
    # Choose categories uniformly, not in proportion to their video count.
    group=random.choice(sorted(remaining))
    candidates=[p for p in pool if program_group(p)==group]
    distinct=[p for p in candidates if (not p.get("channel_id") or p["channel_id"] not in channels) and not any(similar_title(p,q) for q in recent[-5:])]
    candidates=distinct or candidates
    if not fresh:
        candidates=sorted(candidates,key=lambda p:tv_history.get(p["video_id"],0))[:max(1,min(5,len(candidates)))]
    topics=sorted({program_topic(p) for p in candidates})
    topic=random.choice(topics)
    return dict(random.choice([p for p in candidates if program_topic(p)==topic]))

def mark_played(p):
    tv_history[p["video_id"]]=p["started_at"]
    tv_changed()

def regular_program():
    global regular_current,regular_next
    now=time.time()
    if regular_current is None or now>=regular_current["started_at"]+regular_current["duration"]:
        old=regular_current
        chosen=regular_next if regular_next and regular_next["video_id"] not in blocked_videos else pick_regular(now,old)
        # Do not replay missed programmes after server sleep.
        regular_current={**chosen,"started_at":now}
        mark_played(regular_current)
        group=program_group(regular_current)
        if group not in group_round: group_round.append(group)
        recent_regular.append({k:regular_current.get(k) for k in ("video_id","title","genre","channel_id")})
        del recent_regular[:-10]
        regular_next=pick_regular(now,regular_current)
    return {**regular_current,"now":now,"next_title":regular_next["title"] if regular_next else "通常放送"}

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
    global custom_program,next_start,regular_current,regular_next
    now=time.time()
    if custom_program and now>=custom_program["started_at"]+custom_program["duration"]:
        next_start=custom_program["started_at"]+custom_program["duration"]
        custom_program=None
        regular_current=None
        regular_next=None
        tv_changed()
    while not custom_program and queue and next_start is not None and now>=next_start:
        p=queue.pop(0)
        end=next_start+p["duration"]
        if now<end:
            custom_program={**p,"started_at":next_start}
            mark_played(custom_program)
        next_start=end
        tv_changed()
    if not queue and not custom_program: next_start=None
    return {**custom_program,"now":now,"next_title":"通常放送"} if custom_program else regular_program()

def tv_program():
    p=current_program()
    if not p.get("description"):
        p["description"]=next((q.get("description","") for q in TV_PROGRAMS if q["video_id"]==p["video_id"]),"")
    if queue: p["next_title"]=queue[0]["title"]
    p["suspended"]=tv_suspended or p["video_id"] in blocked_videos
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

class YouTubeAPIError(Exception):
    pass

async def yt_api(session,resource,params):
    async with session.get("https://www.googleapis.com/youtube/v3/"+resource,params={**params,"key":YT_KEY}) as res:
        if res.status!=200:
            reason="unknown"
            try:
                data=await res.json()
                reason=str(data.get("error",{}).get("errors",[{}])[0].get("reason","unknown"))
            except Exception: pass
            # Expose only a bounded error code, never request URL or API key.
            reason=re.sub(r"[^A-Za-z0-9_]","",reason)[:60] or "unknown"
            raise YouTubeAPIError(str(res.status)+":"+reason)
        return await res.json()

async def restore_tv():
    global TV_PROGRAMS,regular_current,regular_next,custom_program,next_start,tv_last_collect,tv_storage,tv_saved,tv_retry_after
    rows=await auth.db("GET","tamariba_tv_state",{"id":"eq.main","select":"payload"})
    if not rows: raise RuntimeError("TV state missing")
    d=rows[0]["payload"]
    if not isinstance(d,dict): raise RuntimeError("TV state invalid")
    async with lock:
        if isinstance(d.get("library"),list) and d["library"]:
            TV_PROGRAMS=[p for p in d["library"] if eligible_regular(p)][:MAX_LIBRARY] or TV_PROGRAMS
        tv_history.update(d.get("history",{}))
        recent_regular[:]=d.get("recent_regular",[])[:10]
        group_round[:]=[g for g in d.get("group_round",[]) if g in TV_GROUPS]
        regular_current=d.get("current")
        if regular_current and not eligible_regular(regular_current): regular_current=None
        regular_next=d.get("next")
        if regular_next and not eligible_regular(regular_next): regular_next=None
        custom_program=d.get("custom")
        next_start=d.get("next_start")
        queue[:]=d.get("queue",[])[:MAX_QUEUE]
        blocked_videos.update(d.get("blocked",[]))
        tv_last_collect=float(d.get("last_collect",0))
        if d.get("collect_version")==tv_collect_version:
            tv_retry_after=float(d.get("retry_after",0))
            tv_collect_errors.update(d.get("collect_errors",{}))
        else:
            regular_next=None
            tv_last_collect=0
            tv_retry_after=float(d.get("retry_after",0))
            tv_changed()
        tv_storage=True
        tv_saved=tv_dirty-1

async def save_tv():
    global tv_saved
    version=tv_dirty
    payload={"library":TV_PROGRAMS[:],"history":dict(tv_history),"recent_regular":recent_regular[:],"group_round":group_round[:],"current":regular_current,"next":regular_next,"custom":custom_program,"next_start":next_start,"queue":queue[:],"last_collect":tv_last_collect,"retry_after":tv_retry_after,"collect_errors":dict(tv_collect_errors),"collect_version":tv_collect_version,"blocked":list(blocked_videos)}
    await auth.db("PATCH","tamariba_tv_state",{"id":"eq.main"},{"payload":payload})
    tv_saved=version

async def collect_library():
    global tv_last_collect,regular_next,TV_LIBRARY_STATUS,tv_retry_after
    if not YT_KEY: return
    # Enrich legacy entries with channel IDs using inexpensive videos.list batches.
    missing=[p for p in TV_PROGRAMS if not p.get("channel_id") or "description" not in p]
    if missing:
        try:
            async with ClientSession(timeout=ClientTimeout(total=12)) as session:
                for i in range(0,len(missing),50):
                    batch=missing[i:i+50]
                    data=await yt_api(session,"videos",{"part":"snippet","id":",".join(p["video_id"] for p in batch)})
                    byid={x["id"]:x.get("snippet",{}) for x in data.get("items",[])}
                    for p in batch:
                        snippet=byid.get(p["video_id"])
                        if snippet is not None:
                            p["channel_id"]=snippet.get("channelId","")
                            p["description"]=str(snippet.get("description",""))[:360]
                    tv_changed()
        except Exception: pass
    used={p["video_id"] for p in TV_PROGRAMS}
    initial=len(TV_PROGRAMS)<BOOST_TARGET
    target=min(MAX_LIBRARY-len(TV_PROGRAMS),min(BOOST_BATCH,BOOST_TARGET-len(TV_PROGRAMS)) if initial else 10)
    # At capacity, replace least recently broadcast items with new discoveries.
    if target<=0: target=10
    found=[]
    errors={}
    searches=0
    details_count=0
    from collections import Counter
    channel_counts=Counter(p.get("channel_id") for p in TV_PROGRAMS if p.get("channel_id"))
    group_counts=Counter(program_group(p) for p in TV_PROGRAMS)
    genres=[]
    group_names=list(TV_GROUPS);random.shuffle(group_names)
    group_names.sort(key=lambda g:group_counts[g])
    for group in group_names[:10]:
        options=[x for x in LIBRARY_GENRES if GENRE_GROUP[x[0]]==group]
        random.shuffle(options)
        options.sort(key=lambda x:sum(program_topic(p)==x[0] or p["genre"]==x[0] for p in TV_PROGRAMS))
        genres.append(options[0])
    TV_LIBRARY_STATUS={"state":"collecting","count":len(TV_PROGRAMS)}
    async with ClientSession(timeout=ClientTimeout(total=12)) as session:
        for genre,weight,queries in genres:
            if len(found)>=target: break
            wanted=min(target-len(found),max(1,math.ceil(target/max(1,len(genres))))) if initial else min(2,target-len(found))
            q=random.choice(queries)
            try:
                result=await yt_api(session,"search",{"part":"snippet","q":q,"type":"video","maxResults":50,"videoEmbeddable":"true","videoSyndicated":"true","safeSearch":"strict","regionCode":"JP","videoDuration":"any","videoCaption":"closedCaption","relevanceLanguage":"ja","order":random.choice(["relevance","date","viewCount"])})
                searches+=1
                ids=[x.get("id",{}).get("videoId","") for x in result.get("items",[])]
                ids=list(dict.fromkeys(v for v in ids if re.fullmatch(r"[A-Za-z0-9_-]{11}",v) and v not in used and v not in blocked_videos))
                if not ids: continue
                details=await yt_api(session,"videos",{"part":"snippet,contentDetails,status","id":",".join(ids)})
                candidates=details.get("items",[]);details_count+=len(candidates);random.shuffle(candidates)
                accepted=0
                batch_channels=set()
                for x in candidates:
                    v=x["id"]; status=x.get("status",{}); cd=x.get("contentDetails",{}); sn=x.get("snippet",{})
                    dur=duration_seconds(cd.get("duration"));region=cd.get("regionRestriction",{})
                    if v in used or not 30<=dur<=600 or not status.get("embeddable") or status.get("privacyStatus")!="public" or sn.get("liveBroadcastContent")!="none": continue
                    if "JP" in region.get("blocked",[]) or ("allowed" in region and "JP" not in region["allowed"]): continue
                    if cd.get("contentRating",{}).get("ytRating")=="ytAgeRestricted" or not sn.get("title") or cd.get("caption")!="true": continue
                    if not eligible_regular({"video_id":v,"title":sn["title"],"duration":dur}): continue
                    channel=sn.get("channelId","")
                    if not channel or channel in batch_channels or channel_counts[channel]>=3: continue
                    p={"video_id":v,"title":sn["title"][:100],"genre":genre,"duration":dur,"start_offset":0,"channel_id":channel,"description":str(sn.get("description",""))[:360]}
                    if program_group(p)!=GENRE_GROUP[genre]: continue
                    if program_topic(p) in ("競馬","プロ野球") and sum(program_topic(q)==program_topic(p) for q in TV_PROGRAMS+found)>=max(3,math.ceil(len(TV_PROGRAMS)*.02)): continue
                    if any(similar_title(p,q) for q in found): continue
                    found.append(p);used.add(v);accepted+=1
                    batch_channels.add(channel);channel_counts[channel]+=1
                    if accepted>=wanted or len(found)>=target: break
            except YouTubeAPIError as e:
                code=str(e);errors[code]=errors.get(code,0)+1
                if code.startswith(("401:","403:","429:")): break
            except Exception as e:
                code=type(e).__name__;errors[code]=errors.get(code,0)+1
    async with lock:
        protected={p["video_id"] for p in (regular_current,regular_next,custom_program) if p}
        protected.update(p["video_id"] for p in queue)
        for p in found:
            if len(TV_PROGRAMS)>=MAX_LIBRARY:
                candidates=[q for q in TV_PROGRAMS if q["video_id"] not in protected and q["video_id"] not in {f["video_id"] for f in found}]
                if not candidates: break
                TV_PROGRAMS.remove(min(candidates,key=lambda q:tv_history.get(q["video_id"],0)))
            TV_PROGRAMS.append(p)
        if found and regular_current:
            regular_next=pick_regular(time.time(),regular_current)
        tv_collect_errors.clear();tv_collect_errors.update(errors)
        if found:
            tv_last_collect=time.time()
            tv_retry_after=time.time()+21600 if any(k.startswith(('401:','403:','429:')) for k in errors) else 0
        else:
            tv_retry_after=time.time()+(21600 if any(k.startswith(("401:","403:","429:")) for k in errors) else 3600)
        tv_changed()
        TV_LIBRARY_STATUS={"state":"ready" if len(TV_PROGRAMS)>5 else "fallback","count":len(TV_PROGRAMS),"added":len(found),"successful_searches":searches,"candidates_checked":details_count,"genres":{g:sum(p["genre"]==g for p in TV_PROGRAMS) for g,_,_ in LIBRARY_GENRES}}

async def tv_worker():
    global tv_storage
    collection=None
    try:
        while True:
            if not tv_storage and auth.configured():
                try: await restore_tv()
                except Exception: pass
            if tv_storage and tv_saved!=tv_dirty:
                try: await save_tv()
                except Exception: pass
            # Collection is separate from the playback and persistence loop.
            if tv_storage and YT_KEY and (collection is None or collection.done()) and time.time()>=tv_retry_after and time.time()-tv_last_collect>=(BOOST_INTERVAL if len(TV_PROGRAMS)<BOOST_TARGET else NORMAL_INTERVAL):
                collection=asyncio.create_task(collect_library())
            if players:
                async with lock:
                    current_program()
            # Keep history bounded; do not remove entries inside the repeat window.
            if len(tv_history)>1200:
                cutoff=time.time()-REPEAT_SECONDS
                for k,v in list(tv_history.items()):
                    if v<cutoff: tv_history.pop(k,None)
                tv_changed()
            await asyncio.sleep(5 if tv_storage else 30)
    finally:
        if collection:
            collection.cancel()
            await asyncio.gather(collection,return_exceptions=True)

async def library_lifecycle(app):
    global tv_ready
    try: await restore_tv()
    except Exception: pass
    tv_ready=True
    task=asyncio.create_task(tv_worker())
    yield
    task.cancel()
    await asyncio.gather(task,return_exceptions=True)

async def library_info(request):
    return web.json_response({**TV_LIBRARY_STATUS,'count':len(TV_PROGRAMS),'persistent':tv_storage,'history_count':len(tv_history),'last_collect':tv_last_collect,'target':MAX_LIBRARY,'repeat_hours':72,'boost_target':BOOST_TARGET,'collection_interval_hours':1 if len(TV_PROGRAMS)<BOOST_TARGET else 24,'topic_catalogue_count':sum(len(v) for v in TV_TOPICS.values()),'group_catalogue_count':len(TV_GROUPS),'topic_counts':{t:sum(program_topic(p)==t for p in TV_PROGRAMS) for t in sorted({program_topic(p) for p in TV_PROGRAMS})},'recent_topics':[program_topic(p) for p in recent_regular],'group_counts':{g:sum(program_group(p)==g for p in TV_PROGRAMS) for g in TV_GROUPS},'recent_groups':[program_group(p) for p in recent_regular],'group_round':group_round[:],'api_key_configured':bool(YT_KEY),'collection_errors':dict(tv_collect_errors),'retry_after':tv_retry_after},headers={'Cache-Control':'no-store'})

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
                            programs.append({"video_id":v,"title":x["snippet"]["title"][:100],"genre":"リクエスト","duration":dur,"start_offset":0,"description":str(x["snippet"].get("description",""))[:360]})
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
                if q["video_id"] not in existing and q["video_id"] not in blocked_videos and len(queue)+len(added)<MAX_QUEUE:
                    added.append(q);existing.add(q["video_id"])
            if added:
                if not queue and not custom_program: next_start=p["started_at"]+p["duration"]
                queue.extend(added)
                tv_changed()
                notice(str(len(added))+"本を予約しました！")
            else: notice("放送中・予約済み、または予約上限です。")
            await broadcast()
    except Exception:
        async with lock:
            notice("動画情報を取得できませんでした。")
            await broadcast()
    finally:
        validation_busy=False

# Moderation: privileged identity is configured on the server, never by nickname.
ADMIN_ID=os.getenv("TAMARIBA_ADMIN_ID","").strip()
REPORT_LIMIT=200
reports=[]
report_times={}
blocked_videos=set()
blocked_residents=set()
tv_suspended=False

def admin_ok(resident):
    return bool(ADMIN_ID and resident and str(resident.get("id"))==ADMIN_ID)

async def moderation(request):
    global tv_suspended
    try: resident=await auth.resident(request)
    except Exception: return auth.response({"error":"認証を確認できません"},503)
    if not admin_ok(resident): return auth.response({"error":"管理者権限が必要です"},403)
    if request.method=="GET":
        try:
            rows=await auth.db("GET","tamariba_reports",{"select":"id,payload,reviewed","reviewed":"eq.false","order":"created_at.desc","limit":"200"})
            saved=[{**row["payload"],"id":row["id"]} for row in reversed(rows)]
        except Exception: return auth.response({"error":"通報保存先を確認できません"},503)
        return auth.response({"reports":saved,"players":[{"id":uid,"name":p["name"],"resident":bool(p.get("registered"))} for uid,p in players.items()],"tv_suspended":tv_suspended,"blocked_videos":list(blocked_videos),"blocked_residents":list(blocked_residents)})
    if request.headers.get("Origin") not in (request.scheme+"://"+request.host,"https://"+request.host):
        return auth.response({"error":"Invalid origin"},403)
    try:
        d=await request.json()
        if not isinstance(d,dict): raise ValueError()
    except Exception: return auth.response({"error":"入力を確認してください"},400)
    action=d.get("action"); sockets=[]
    async with lock:
        if action=="dismiss":
            try:
                rid=str(uuid.UUID(str(d.get("id"))))
                await auth.db("PATCH","tamariba_reports",{"id":"eq."+rid},{"reviewed":True})
            except Exception: return auth.response({"error":"確認済みを保存できません"},503)
        elif action in ("kick","ban"):
            target=d.get("id"); p=players.get(target) if isinstance(target,str) else None
            if not p: return auth.response({"error":"対象はすでに退出しています"},404)
            if str(p.get("resident_id"))==ADMIN_ID: return auth.response({"error":"管理者は対象にできません"},400)
            rid=p.get("resident_id")
            if action=="ban" and rid is not None:
                blocked_residents.add(str(rid))
                sockets=[q["ws"] for q in players.values() if q.get("resident_id")==rid]
            else: sockets=[p["ws"]]
        elif action=="unban":
            blocked_residents.discard(str(d.get("id")))
        elif action=="stop_tv":
            p=current_program()
            blocked_videos.add(p["video_id"])
            tv_changed()
            queue[:]=[q for q in queue if q["video_id"] not in blocked_videos]
            tv_suspended=True
            notice("管理者が放送を一時停止しました。")
        elif action=="resume_tv":
            tv_suspended=False
            notice("通常放送を再開しました。")
        elif action=="unblock_video":
            blocked_videos.discard(str(d.get("id")))
            tv_changed()
        else: return auth.response({"error":"不明な操作"},400)
        await broadcast()
    for sock in sockets:
        await sock.close(code=1008,message=b"Moderation")
    return auth.response({"ok":True})

async def receive_report(uid,p,d):
    now=time.time()
    identity="r:"+str(p["resident_id"]) if p.get("registered") else "g:"+uid
    if now-report_times.get(identity,0)<30: return "通報は30秒に1回までです。"
    kind=d.get("kind");reason=str(d.get("reason","")).strip()[:200]
    if not reason: return "理由を入力してください。"
    if kind=="player":
        target=d.get("target")
        q=players.get(target) if isinstance(target,str) else None
        if not q or target==uid: return "対象が見つかりません。"
        item={"target":target,"name":q["name"],"resident_id":q.get("resident_id"),"messages":[m["text"] for m in q["messages"] if m["until"]>now]}
    elif kind=="video":
        q=current_program()
        if d.get("video_id")!=q["video_id"]: return "番組が切り替わりました。"
        item={"video_id":q["video_id"],"name":q["title"]}
    else: return "通報対象が不正です。"
    report_times[identity]=now
    for k,v in list(report_times.items()):
        if now-v>3600: report_times.pop(k,None)
    rid=str(uuid.uuid4())
    payload={"kind":kind,"reason":reason,"time":now,"reporter_resident_id":p.get("resident_id"),"reporter_session":uid,**item}
    try:
        await auth.db("POST","tamariba_reports",body={"id":rid,"payload":payload})
    except Exception:
        report_times.pop(identity,None)
        return "通報を保存できませんでした。時間をおいて再度お試しください。"
    return "通報を保存しました。"

async def television(request):
    return web.json_response(tv_program(),headers={'Cache-Control':'no-store'})

ACTIONS = {"wave":2,"clap":3,"laugh":2,"surprise":1,"bow":2,"sit":0,"lie":0,"doze":0}
lock = asyncio.Lock()

def snapshot():
    now = time.time()
    return {k: {**{a: b for a, b in p.items() if a not in ("ws", "last_move", "last_chat", "messages", "resident_id", "last_like")},
                "messages": [m for m in p["messages"] if m["until"] > now]}
            for k, p in players.items()}

# Shared plaza pets. Send timed paths so clients need no per-frame traffic.
pets = [dict(x=x, y=y, toX=x, toY=y, start=0, end=0, next=0,
             heart=0, pose="sit") for x,y in [(150,415),(546,454),(530,326),(277,440)]]

def pet_path(pet, x, y, now, speed, pose, rest):
    pet["x"], pet["y"] = pet["toX"], pet["toY"]
    duration = math.hypot(x-pet["x"], y-pet["y"])/speed
    pet.update(toX=x, toY=y, start=now, end=now+duration,
               next=now+duration+rest, pose=pose)

def plan_pets(now):
    hour = time.gmtime(now+9*3600).tm_hour
    people = [(p["x"]*720, p["y"]*520) for p in players.values()]
    if not people:
        return False
    # Prefer the visitor with the most space around them.
    def space(a):
        return min((math.dist(a,b) for b in people if b is not a), default=999)
    changed = False
    for i,pet in enumerate(pets):
        if now < pet["next"]:
            continue
        changed = True
        sleep = hour < 5 or (i == 1 and 11 <= hour < 15)
        x, y = random.randint(100,620), random.randint(310,470)
        if i == 3 or (i < 2 and random.random() < (.8 if hour >= 16 else .55)):
            a,b = max(people,key=space) if i == 3 else random.choice(people)
            x = a + (65 if a < 360 else -65)
            y = min(475,max(270,b+8))
        for _ in range(8):
            if all(other is pet or math.hypot(x-other["toX"],y-other["toY"])>62 for other in pets):
                break
            x,y = random.randint(100,620),random.randint(310,470)
        pose = "sleep" if sleep or i == 3 or random.random()<.18 else "sit"
        pet_path(pet,round(x),round(y),now,65 if 5<=hour<10 else 42,
                 pose,random.uniform(40,85) if sleep else random.uniform(5,16))
    return changed

async def pet_lifecycle(app):
    async def patrol():
        while True:
            await asyncio.sleep(1)
            if plan_pets(time.time()):
                await send_room({"type":"pets","pets":pets,"now":time.time()})
    task = asyncio.create_task(patrol())
    yield
    task.cancel()
    await asyncio.gather(task,return_exceptions=True)

async def broadcast():
    data = {"type": "state", "players": snapshot(), "puzzleCount":len(puzzle.members), "pets": pets, "now": time.time(), "tv": tv_program()}
    await send_room(data)

async def send_room(data):
    async def send(p):
        try:
            await asyncio.wait_for(p["ws"].send_json(data), 1)
        except (Exception,):
            pass
    await asyncio.gather(*(send(p) for p in list(players.values())))

CHARACTER_SHEETS={"front":"Pair.png","female":"女性.png","male":"男性.png","drop":"しずくの妖精.png","cotton":"わたげの妖精.png"}
async def character_sheet(request):
    filename=CHARACTER_SHEETS.get(request.match_info["sheet"])
    if not filename: raise web.HTTPNotFound()
    return web.FileResponse(Path(__file__).with_name(filename),headers={"Cache-Control":"public, max-age=3600"})

async def index(request):
    return web.FileResponse(Path(__file__).with_name("index.html"))

async def health(request):
    return web.Response(text="ok")

async def socket(request):
    last_pet = 0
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
                if kind == "tv_like":
                    if uid not in players: continue
                    program=current_program()
                    vid=str(d.get("video_id",""))
                    if program.get("genre")=="リクエスト" or tv_suspended or program["video_id"] in blocked_videos or vid!=program["video_id"] or d.get("started_at")!=program["started_at"]:
                        await ws.send_json({"type":"tv_like_result","video_id":vid,"ok":False,"message":"番組が切り替わりました。"})
                        continue
                    if now-p.get("last_like",-100)<2: continue
                    p["last_like"]=now
                    token=str(d.get("guest_key",""))
                    if p.get("registered"):
                        voter=auth.digest("tv:resident:"+str(p["resident_id"]))
                    elif re.fullmatch(r"[a-f0-9]{32}",token):
                        voter=auth.digest("tv:guest:"+token)
                    else:
                        await ws.send_json({"type":"tv_like_result","video_id":vid,"ok":False,"message":"評価を記録できません。"})
                        continue
                    ok=False
                    try:
                        await auth.db("POST","tamariba_tv_likes",body={"video_id":vid,"voter_key":voter,"title":program["title"],"genre":program["genre"],"broadcast_started_at":program["started_at"]})
                        ok=True
                    except ValueError:
                        # Primary-key conflict: this viewer has already liked this video.
                        ok=True
                    except Exception:
                        pass
                    await ws.send_json({"type":"tv_like_result","video_id":vid,"ok":ok,"message":"いいねを記録しました。" if ok else "保存できませんでした。もう一度お試しください。"})
                    continue
                if kind == "report":
                    if uid in players:
                        result=await receive_report(uid,p,d)
                        await ws.send_json({"type":"report_result","message":result})
                    continue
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
                            if str(resident["id"]) in blocked_residents:
                                await ws.close(code=1008,message=b"Moderation")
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
                    elif kind == "puzzle":
                        if now-puzzle.last.get(uid,-1)<.025 and d.get("op")=="hold":
                            continue
                        if d.get("op")=="place" and now-puzzle.last.get((uid,"place"),-1)<.06:
                            continue
                        if d.get("op")=="hold":
                            puzzle.last[uid] = now
                        if d.get("op")=="place":
                            puzzle.last[uid,"place"] = now
                        if puzzle.handle(uid,d,now):
                            await puzzle.publish(players,send_room,d.get("op") in ("join","leave"))
                        continue
                    elif kind == "pet":
                        idx = d.get("id")
                        if type(idx) is not int or not 0 <= idx < len(pets):
                            continue
                        stamp = time.time()
                        if now-last_pet < 1 or stamp-pets[idx]["heart"] < .45:
                            continue
                        last_pet = now
                        pets[idx]["heart"] = stamp
                        await send_room({"type":"pets","pets":pets,"now":stamp})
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
                        if not isinstance(action,str) or action not in ACTIONS:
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
            puzzle.leave(uid)
            puzzle.last.pop((uid,"place"),None)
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

async def tv_status_page(request):
    return web.Response(text="<!doctype html><html lang=\"ja\"><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width,initial-scale=1\"><title>TAMARIBA TV 番組収集状況</title><style>\n*{box-sizing:border-box}body{margin:0;background:#f7f3e9;color:#403c32;font:15px system-ui,sans-serif}main{max-width:1000px;margin:auto;padding:24px 16px}h1{color:#527965;font-size:23px;letter-spacing:2px}h2{font-size:17px;color:#527965}small{color:#746d60}a{color:#527965}button{font:inherit;border:1px solid #a7b9a9;background:#fffdf7;border-radius:8px;padding:8px 14px;color:#42604e;cursor:pointer}.head{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(145px,1fr));gap:10px}.card,section{background:#fffdf8;border:1px solid #e0d8c8;border-radius:12px;padding:16px}.card strong{display:block;font-size:27px;color:#527965;margin-top:6px}section{margin-top:14px}progress{width:100%;height:14px;accent-color:#658e7b}.barrow{display:grid;grid-template-columns:minmax(100px,140px) 1fr 38px;align-items:center;gap:10px;margin:9px 0}.track{height:11px;background:#eee9dd;border-radius:8px;overflow:hidden}.bar{height:100%;background:#85a48c;border-radius:8px}.num{text-align:right;font-variant-numeric:tabular-nums}.zero{color:#817b71}summary{cursor:pointer;color:#527965;font-weight:600}#recent{display:flex;gap:6px;flex-wrap:wrap}.chip{background:#e9eee4;border-radius:12px;padding:5px 9px}#status{font-size:12px;color:#716b60}\n</style><main><div class=\"head\"><div><small>番組ライブラリー / 読み取り専用</small><h1>TAMARIBA TV</h1></div><button id=\"refresh\">更新する</button></div><p id=\"status\" role=\"status\">取得中…</p><div class=\"cards\" id=\"cards\"></div><section><h2>収集目標への進捗</h2><progress id=\"progress\" max=\"100\" value=\"0\"></progress><p id=\"progressText\"></p></section><section><h2>大分類別の保有本数</h2><div id=\"groups\"></div></section><section><h2>最近放送した題材</h2><div id=\"recent\"></div></section><section><details><summary>小分類別の保有本数</summary><div id=\"topics\"></div></details></section><section><h2>収集・保存の状態</h2><div id=\"health\"></div></section><p><a href=\"/\">TAMARIBAへ戻る</a> · <a href=\"/api/tv/library\">元のJSONデータ</a></p></main><script>\nconst $=id=>document.getElementById(id);\nfunction el(tag,value,cls){const n=document.createElement(tag);if(value!==undefined)n.textContent=value;if(cls)n.className=cls;return n}\nfunction card(label,value){const n=el('div',undefined,'card');n.append(el('small',label),el('strong',value));return n}\nfunction bars(id,obj){const root=$(id);root.replaceChildren();const entries=Object.entries(obj||{}).sort((a,b)=>b[1]-a[1]);const max=Math.max(1,...entries.map(x=>x[1]));for(const [name,count] of entries){const row=el('div',undefined,'barrow');const track=el('div',undefined,'track'),bar=el('div',undefined,'bar');bar.style.width=(100*count/max)+'%';track.append(bar);row.append(el('span',name,count?'':'zero'),track,el('span',count+'本','num'));root.append(row)}if(!entries.length)root.append(el('p','まだデータがありません'))}\nfunction date(t){return t?new Date(t*1000).toLocaleString('ja-JP',{timeZone:'Asia/Tokyo'}):'記録なし'}\nasync function refresh(){ $('refresh').disabled=true;try{const res=await fetch('/api/tv/library',{cache:'no-store'});if(!res.ok)throw Error('HTTP '+res.status);const d=await res.json();const count=d.count||0,target=d.target||1000,errors=Object.values(d.collection_errors||{}).reduce((a,b)=>a+Number(b),0);$('cards').replaceChildren(card('現在の保有数',count+'本'),card('直近の追加数',d.added==null?'記録なし':d.added+'本'),card('放送履歴の動画数',(d.history_count||0)+'本'),card('収集対象の小分類',(d.topic_catalogue_count||0)+'種類'));$('progress').value=100*count/target;$('progressText').textContent=count+' / '+target+'本（'+(100*count/target).toFixed(1)+'%）';bars('groups',d.group_counts);bars('topics',d.topic_counts);$('recent').replaceChildren(...(d.recent_topics||d.recent_groups||[]).map(x=>el('span',x,'chip')));$('health').replaceChildren(...['永続保存：'+(d.persistent?'有効':'未接続'),'収集状態：'+({ready:'準備完了',fallback:'初期表示状態',collecting:'収集中'}[d.state]||d.state||'不明'),'最終収集：'+date(d.last_collect),'記録されたエラー：'+errors+'件','再試行予定：'+date(d.retry_after),'エラー詳細：'+(Object.entries(d.collection_errors||{}).map(x=>x.join(' × ')).join('、')||'なし')].map(x=>el('p',x)));$('status').textContent='表示更新：'+new Date().toLocaleString('ja-JP',{timeZone:'Asia/Tokyo'})+'（日本時間）';}catch(e){$('status').textContent='取得できませんでした。更新ボタンで再試行してください。'}finally{$('refresh').disabled=false}}\n$('refresh').onclick=refresh;refresh();\n</script></html>", content_type="text/html", headers={"Cache-Control":"no-store"})

async def puzzle_lifecycle(app):
    async def timer():
        while True:
            await asyncio.sleep(.25)
            if puzzle.members:
                async with lock:
                    if puzzle.tick(time.monotonic()):
                        await puzzle.publish(players,send_room)
    task = asyncio.create_task(timer())
    yield
    task.cancel()
    await asyncio.gather(task,return_exceptions=True)

app = web.Application()
app.cleanup_ctx.append(puzzle_lifecycle)
app["profile_changed"] = profile_changed
app.router.add_get("/", index)
app.router.add_get("/characters/{sheet}.png", character_sheet)
app.router.add_get("/ws", socket)
app.router.add_get("/health", health)
app.router.add_get("/api/tv", television)
app.router.add_get("/api/tv/library", library_info)
app.router.add_get("/tv/status", tv_status_page)
app.router.add_get("/api/moderation", moderation)
app.router.add_post("/api/moderation", moderation)
app.cleanup_ctx.append(library_lifecycle)
app.cleanup_ctx.append(pet_lifecycle)
auth.setup(app)
if __name__ == "__main__":
    web.run_app(app,host="0.0.0.0",port=int(os.environ.get("PORT","8000")))
