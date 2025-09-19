from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse, PlainTextResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import asyncio
import random
import time

app = FastAPI()

# CORS – dozvoli pristup sa tvoje Android aplikacije (bilo koji domen)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# --- MODELI ---------------------------------------------------------------

class Signal(BaseModel):
    symbol: str          # npr. "BTCUSDT"
    side: str            # "LONG" ili "SHORT"
    pUp: float           # vjerojatnost rasta 0..1
    spot: float          # trenutna spot cijena
    heat: int = 0        # 0..5 (za 🔥 5/5)

class SignalsResponse(BaseModel):
    signals: list[Signal]
    updatedAt: float     # epoch sekunde

# --- PODACI (fake generator za demo) --------------------------------------

_symbols = ["BTCUSDT", "ETHUSDT", "SOLUSDT"]
_data: dict[str, Signal] = {}

def _seed_data():
    global _data
    now = time.time()
    base = {
        "BTCUSDT": 64250.0,
        "ETHUSDT": 2525.0,
        "SOLUSDT": 186.5,
    }
    _data = {
        s: Signal(
            symbol=s,
            side=random.choice(["LONG", "SHORT"]),
            pUp=round(random.uniform(0.45, 0.98), 4),
            spot=round(base[s] * random.uniform(0.98, 1.02), 2),
            heat=random.randint(0, 5),
        )
        for s in _symbols
    }
    return now

_last_updated = _seed_data()

# --- REST -----------------------------------------------------------------

@app.get("/", response_class=PlainTextResponse)
def root():
    return "ID Crypto Signals backend OK"

@app.get("/signals", response_model=SignalsResponse)
def get_signals():
    """Vraća trenutni snapshot svih signala (za prvi load u app-u)."""
    return SignalsResponse(signals=list(_data.values()), updatedAt=_last_updated)

# --- WS (broadcast live tickova) ------------------------------------------

class WSManager:
    def __init__(self):
        self.clients: set[WebSocket] = set()

    async def connect(self, ws: WebSocket):
        await ws.accept()
        self.clients.add(ws)

    def disconnect(self, ws: WebSocket):
        self.clients.discard(ws)

    async def broadcast_signal(self, sig: Signal):
        msg = sig.model_dump_json()
        coros = []
        for ws in list(self.clients):
            coros.append(ws.send_text(msg))
        if coros:
            await asyncio.gather(*coros, return_exceptions=True)

ws_manager = WSManager()

@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    await ws_manager.connect(ws)
    try:
        while True:
            # klijent ništa ne šalje; držimo konekciju
            await asyncio.sleep(60)
    except WebSocketDisconnect:
        ws_manager.disconnect(ws)
    except Exception:
        ws_manager.disconnect(ws)

# --- PERIODIČKI "ALGORITAM" -----------------------------------------------

async def ticker(period_seconds: int = 15):
    global _last_updated
    while True:
        await asyncio.sleep(period_seconds)
        # demo "algoritam": malo pomakni cijene i postotke
        for s in _symbols:
            sig = _data[s]
            drift = random.uniform(-0.7, 0.7)
            sig.spot = round(max(0.0, sig.spot * (1 + drift / 100.0)), 2)
            sig.pUp = min(0.99, max(0.01, sig.pUp + random.uniform(-0.03, 0.03)))
            sig.side = "LONG" if sig.pUp >= 0.5 else "SHORT"
            sig.heat = random.randint(0, 5)
            await ws_manager.broadcast_signal(sig)
        _last_updated = time.time()

@app.on_event("startup")
async def on_startup():
    # pokreni background task koji emitira tickove svake 15s
    asyncio.create_task(ticker(15))
