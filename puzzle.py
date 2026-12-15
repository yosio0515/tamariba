"""One cooperative board per plaza, using the same process as the room."""
import asyncio
import random
import time

LEVELS = [(6,5),(8,6),(10,8),(12,10),(15,12),(18,14),(20,16),
          (25,18),(30,20),(32,25),(40,25),(50,30),(50,40)]

class Puzzle:
    def __init__(self):
        self.members = set()
        self.rnd = self.level = 0
        self.board = []
        self.holds = {}
        self.phase = "idle"
        self.until = 0
        self.last = {}

    def start(self, now, level):
        self.rnd += 1
        self.level = level
        self.phase = "play"
        self.until = now + 180
        self.holds.clear()
        self.cols, self.rows = LEVELS[level]
        self.board = list(range(self.cols*self.rows))
        random.shuffle(self.board)
        for i,v in enumerate(self.board):
            if i == v:
                j = (i+1)%len(self.board)
                self.board[i], self.board[j] = self.board[j], self.board[i]

    def tick(self, now):
        expired = [u for u,(_,end) in self.holds.items() if now>=end]
        for u in expired:
            del self.holds[u]
        if self.members and now >= self.until:
            if self.phase == "play":
                self.phase = "timeout"
                self.holds.clear()
                self.until = now+4
            else:
                self.start(now, min(self.level+1,len(LEVELS)-1) if self.phase=="clear" else 0)
            return True
        return bool(expired)

    def leave(self, uid):
        self.last.pop(uid,None)
        if uid not in self.members:
            return False
        self.members.remove(uid)
        self.holds.pop(uid,None)
        if not self.members:
            self.phase = "idle"
            self.board = []
            self.until = 0
        return True

    def handle(self, uid, d, now):
        op = d.get("op")
        if op == "leave":
            return self.leave(uid)
        if op == "join":
            if uid in self.members:
                return False
            self.members.add(uid)
            if self.phase == "idle":
                self.start(now,0)
            return True
        if uid not in self.members or self.phase!="play" or now>=self.until or d.get("round")!=self.rnd:
            return False
        if op == "release":
            return self.holds.pop(uid,None) is not None
        a,b = d.get("a"),d.get("b")
        if type(a)!=int or not 0<=a<len(self.board) or a==self.board[a] or self.board[a]!=d.get("piece"):
            return False
        busy = {i for u,(i,t) in self.holds.items() if u!=uid and t>now}
        if a in busy:
            return False
        if op == "hold":
            self.holds[uid] = (a,now+7)
            return True
        if op!="swap" or type(b)!=int or not 0<=b<len(self.board) or a==b:
            return False
        self.holds.pop(uid,None)
        if b in busy or b==self.board[b] or self.board[b]!=d.get("other"):
            return True
        self.board[a],self.board[b] = self.board[b],self.board[a]
        if all(i==v for i,v in enumerate(self.board)):
            self.phase = "clear"
            self.until = now+4
            self.holds.clear()
        return True

    async def publish(self,players,send_room,announce=False):
        if announce:
            await send_room(dict(type="puzzle_count",count=len(self.members)))
        if not self.members:
            return
        packet = dict(type="puzzle",round=self.rnd,phase=self.phase,
                      level=self.level+1,cols=self.cols,rows=self.rows,
                      board=self.board[:],holds={i:u for u,(i,_) in self.holds.items()},
                      left=max(0,self.until-time.monotonic()))
        async def deliver(ws):
            try:
                await asyncio.wait_for(ws.send_json(packet),1)
            except (ConnectionError,RuntimeError,asyncio.TimeoutError):
                pass
        await asyncio.gather(*(deliver(players[u]["ws"]) for u in self.members if u in players))
