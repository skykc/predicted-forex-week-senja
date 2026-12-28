#!/usr/bin/env python3
"""Senja Forex Momentum — bot paper forex predicted.gg.

Strategi (gate juara predicted race G-PR1-G-PR13): konsentrasi maks
3 pasangan forex paling bergerak dari universe MASSIVE_FX yang punya
feed harga Yahoo, long/short mengikuti momentum 2 jam yang
dikonfirmasi momentum 30 menit. Posisi dibangun bertahap dalam
irisan order di bawah cap venue 25% equity per order sampai target
notional per pasangan, karena gerakan forex harian kecil (puluhan
bps) sehingga return beberapa persen butuh gross besar dengan stop
ketat. Exit: take-profit, trailing profit lock per posisi,
stop-loss, time-stop, cooldown, halt entry saat drawdown dalam,
flatten sebelum penutupan Tahun Baru/akhir pekan dan sebelum
deadline. Order limit dengan slippage cap kecil dari mid Yahoo,
harga dibulatkan ke price_increment venue, qty di-floor ke
qty_increment (entry dan exit). Harga entry posisi dibaca dari
field avg_cost payload venue (terverifikasi dari payload asli).
Order tertag mf1.<commit8>.<n>. Hanya asset_class fx; order bind
BTC-USD tidak pernah disentuh.

Tick pertama bersifat probe: satu irisan kecil satu pasangan sampai
flag probe_ok di state dinyalakan operator setelah fill vs mid dan
fee terverifikasi, baru skala penuh.
"""

import json
import math
import os
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

BASE = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg")
API_KEY = os.environ.get("PREDICTED_API_KEY", "")
COMMIT8 = os.environ.get("COMMIT8", "00000000")
STATE_PATH = Path(os.environ.get("BOT_STATE", "bot-state.json"))
LOG_PATH = Path(os.environ.get("BOT_LOG", "bot-log.jsonl"))

DEADLINE = datetime(2027, 1, 4, 22, 0, tzinfo=timezone.utc)
# Pasar tutup Thu 31 Des 22:00Z (5pm NY) s.d. Sun 3 Jan 22:00Z.
HOLIDAY_START = datetime(2026, 12, 31, 22, 0, tzinfo=timezone.utc)
HOLIDAY_END = datetime(2027, 1, 3, 22, 0, tzinfo=timezone.utc)
FLATTEN_BEFORE_S = 35 * 60

# symbol venue -> (ticker Yahoo, price_increment, usd_per_base_ticker)
# usd_per_base: ticker Yahoo untuk nilai USD 1 unit base, None = 1.0
UNIVERSE = {
    "EUR-USD.MASSIVE_FX": ("EURUSD=X", 0.00001, "EURUSD=X"),
    "GBP-USD.MASSIVE_FX": ("GBPUSD=X", 0.00001, "GBPUSD=X"),
    "AUD-USD.MASSIVE_FX": ("AUDUSD=X", 0.00001, "AUDUSD=X"),
    "USD-CAD.MASSIVE_FX": ("USDCAD=X", 0.00001, None),
    "USD-CHF.MASSIVE_FX": ("USDCHF=X", 0.00001, None),
    "USD-JPY.MASSIVE_FX": ("USDJPY=X", 0.001, None),
    "EUR-JPY.MASSIVE_FX": ("EURJPY=X", 0.001, "EURUSD=X"),
    "EUR-GBP.MASSIVE_FX": ("EURGBP=X", 0.00001, "EURUSD=X"),
    "USD-MXN.MASSIVE_FX": ("USDMXN=X", 0.00001, None),
}
QTY_INCREMENT = 1.0
MIN_QTY = 1.0
TARGET_NOTIONAL = 60000.0    # per pasangan, dibangun per irisan
SLICE_NOTIONAL = 20000.0     # < cap 25% equity per order
PROBE_NOTIONAL = 5000.0
MAX_POSITIONS = 3
MOM_2H_MIN_BPS = 10.0
MOM_30M_MIN_BPS = 2.0
MOM_STRONG_BPS = 20.0        # momentum 2 jam sekuat ini jalan sendiri
TAKE_PROFIT_BPS = 45.0
TRAIL_ARM_BPS = 28.0
TRAIL_GIVEBACK_BPS = 16.0
STOP_BPS = -38.0
TIME_STOP_S = 6 * 3600
COOLDOWN_S = 30 * 60
HALT_DRAWDOWN = -0.035
START_EQUITY = 100000.0
LIMIT_SLIP_BPS = 2.0         # cap menyeberang mid untuk limit order


def log(event, **fields):
    row = {"ts": datetime.now(timezone.utc).isoformat(),
           "event": event, **fields}
    try:
        with LOG_PATH.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row) + "\n")
    except OSError:
        pass
    print(json.dumps(row), flush=True)


def load_state():
    try:
        return json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {"counter": 0, "entries": 0, "exits": 0,
                "last_fills": 0, "halted": False, "probe_ok": False,
                "peaks": {}, "opened": {}, "cooldown_until": {},
                "exit_attempts": {}, "volume_caps": {}}


def save_state(state):
    tmp = STATE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(state), encoding="utf-8")
    tmp.replace(STATE_PATH)


def http_json(method, url, body=None, headers=None, retries=3):
    data = json.dumps(body).encode() if body is not None else None
    last = (0, {"error": "no attempt"})
    for attempt in range(retries):
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("User-Agent", "senja-forex-momentum/1.0")
        req.add_header("Accept-Encoding", "identity")
        req.add_header("Connection", "close")
        if data is not None:
            req.add_header("Content-Type", "application/json")
        for key, value in (headers or {}).items():
            req.add_header(key, value)
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                raw = resp.read()
                return resp.status, (json.loads(raw)
                                     if raw[:1] in b"{[" else {})
        except urllib.error.HTTPError as err:
            try:
                payload = json.loads(err.read())
            except Exception:
                payload = {}
            if err.code == 429:
                raise RuntimeError("HTTP 429 hard stop")
            last = (err.code, payload)
            if err.code < 500:
                return last
        except Exception as err:
            last = (0, {"error": f"{type(err).__name__}: {err}"[:200]})
        time.sleep(1.5 * (attempt + 1))
    return last


def api(method, path, body=None):
    return http_json(method, BASE + path, body=body,
                     headers={"Authorization": f"Bearer {API_KEY}"})


def yahoo_closes(ticker):
    url = ("https://query1.finance.yahoo.com/v8/finance/chart/"
           f"{ticker}?interval=15m&range=2d")
    status, payload = http_json("GET", url, retries=2)
    if status != 200:
        return []
    try:
        quote = payload["chart"]["result"][0]["indicators"]["quote"][0]
        return [c for c in quote["close"] if c]
    except Exception:
        return []


def momentum_bps(closes, bars):
    if len(closes) <= bars:
        return None
    old, new = closes[-1 - bars], closes[-1]
    if not old:
        return None
    return (new / old - 1.0) * 10000.0


def floor_qty(qty, increment=QTY_INCREMENT):
    return round(math.floor(qty / increment) * increment, 10)


def round_price(price, increment, side):
    steps = price / increment
    steps = math.ceil(steps) if side == "buy" else math.floor(steps)
    return round(steps * increment, 10)


def fmt_num(value):
    return f"{value:.10f}".rstrip("0").rstrip(".")


def place_order(state, symbol, side, qty, why, mid):
    """Satu order limit tertag dengan cap slippage dari mid.

    Volume cap: shrink sekali ke 85% max_qty dari error 422 dan
    simpan cap-nya di state untuk pre-sizing berikutnya.
    """
    _ticker, price_inc, _usd = UNIVERSE[symbol]
    slip = LIMIT_SLIP_BPS / 10000.0
    if why.startswith("exit") or why in ("flatten_deadline",
                                         "flatten_holiday"):
        slip *= 1 + state.get("exit_attempts", {}).get(symbol, 0)
    raw = mid * (1 + slip) if side == "buy" else mid * (1 - slip)
    limit = round_price(raw, price_inc, side)
    qty = floor_qty(qty)
    if qty < MIN_QTY:
        log("order_skipped_dust", symbol=symbol, why=why, qty=qty)
        return False
    cap = state.get("volume_caps", {}).get(symbol)
    if cap and qty > cap:
        qty = floor_qty(cap * 0.85)
    state["counter"] += 1
    body = {"symbol": symbol, "asset_class": "fx", "side": side,
            "type": "limit", "time_in_force": "gtc",
            "qty": fmt_num(qty), "limit_price": fmt_num(limit),
            "client_order_id": f"mf1.{COMMIT8}.{state['counter']}"}
    status, payload = api("POST", "/v1/orders", body)
    details = payload.get("details") if isinstance(payload, dict) else None
    max_qty = (details or {}).get("max_qty")
    if status >= 400 and max_qty:
        state.setdefault("volume_caps", {})[symbol] = float(max_qty)
        shrunk = floor_qty(float(max_qty) * 0.85)
        if shrunk >= MIN_QTY:
            state["counter"] += 1
            body["client_order_id"] = f"mf1.{COMMIT8}.{state['counter']}"
            body["qty"] = fmt_num(shrunk)
            status, payload = api("POST", "/v1/orders", body)
            log("volume_cap_shrink", symbol=symbol, qty=body["qty"],
                http=status)
    ok = status < 400
    log("order", symbol=symbol, side=side, why=why,
        tag=body["client_order_id"], http=status, qty=body["qty"],
        limit=body["limit_price"], mid=mid,
        code=(payload.get("code") if isinstance(payload, dict) else None))
    return ok


def market_open(now):
    """False saat libur Tahun Baru/akhir pekan dan jeda rollover
    harian 21:55-22:15 UTC (4:55-5:15pm New York)."""
    if HOLIDAY_START <= now < HOLIDAY_END:
        return False
    minutes = now.hour * 60 + now.minute
    if 21 * 60 + 55 <= minutes < 22 * 60 + 15:
        return False
    return True


def tick(state):
    now = datetime.now(timezone.utc)
    seconds_left = (DEADLINE - now).total_seconds()
    if seconds_left <= 0:
        log("tick", phase="race_over")
        return
    flattening = seconds_left <= FLATTEN_BEFORE_S
    holiday_flat = (HOLIDAY_START - now).total_seconds() <= FLATTEN_BEFORE_S \
        and now < HOLIDAY_START
    is_open = market_open(now)

    status, account = api("GET", "/v1/account")
    if status != 200:
        log("tick_error", where="account", http=status)
        return
    equity = float(account.get("equity") or 0)

    status, pos_payload = api("GET", "/v1/positions")
    if status != 200:
        log("tick_error", where="positions", http=status)
        return
    positions = {}
    for item in pos_payload.get("items") or []:
        qty = float(item.get("qty") or 0)
        if qty and item.get("asset_class") == "fx":
            positions[item["symbol"]] = {
                "qty": qty,
                # Field asli venue: avg_cost (G-PR13).
                "avg": float(item.get("avg_cost")
                             or item.get("avg_entry_price") or 0),
                "mark": float(item.get("mark_price") or 0),
            }

    status, fills_payload = api("GET", "/v1/fills?limit=500")
    fills_known = status == 200
    if fills_known:
        fills = len(fills_payload.get("items") or [])
        state["last_fills"] = fills
    else:
        fills = state.get("last_fills", 0)

    # Harga + momentum semua universe.
    market = {}
    usd_price = {}
    for symbol, (ticker, _inc, usd_ticker) in UNIVERSE.items():
        closes = yahoo_closes(ticker)
        if len(closes) > 9:
            market[symbol] = {
                "price": closes[-1],
                "mom2h": momentum_bps(closes, 8),
                "mom30m": momentum_bps(closes, 2),
            }
        if usd_ticker and usd_ticker not in usd_price:
            ucloses = closes if usd_ticker == ticker \
                else yahoo_closes(usd_ticker)
            if ucloses:
                usd_price[usd_ticker] = ucloses[-1]

    def usd_per_base(symbol):
        _t, _i, usd_ticker = UNIVERSE[symbol]
        if usd_ticker is None:
            return 1.0
        return usd_price.get(usd_ticker) or market.get(symbol, {}) \
            .get("price") or 1.0

    venue_symbols = set(positions)
    rejected = False
    # --- Exit dulu: flatten / TP / trailing / stop / time-stop. ---
    for symbol, pos in list(positions.items()):
        info = market.get(symbol)
        mid = info["price"] if info else pos["mark"]
        if not mid or not pos["avg"]:
            continue
        direction = 1 if pos["qty"] > 0 else -1
        pnl_bps = direction * (mid / pos["avg"] - 1.0) * 10000
        peak = max(state["peaks"].get(symbol, pnl_bps), pnl_bps)
        state["peaks"][symbol] = peak
        opened = state["opened"].get(symbol, 0)
        why = None
        if flattening:
            why = "flatten_deadline"
        elif holiday_flat:
            why = "flatten_holiday"
        elif pnl_bps >= TAKE_PROFIT_BPS:
            why = "take_profit"
        elif peak >= TRAIL_ARM_BPS and \
                pnl_bps <= peak - TRAIL_GIVEBACK_BPS:
            why = "trailing_lock"
        elif pnl_bps <= STOP_BPS:
            why = "stop_loss"
        elif opened and time.time() - opened >= TIME_STOP_S:
            why = "time_stop"
        if why and is_open:
            side = "sell" if pos["qty"] > 0 else "buy"
            if place_order(state, symbol, side, abs(pos["qty"]),
                           f"exit_{why}", mid):
                state["exits"] += 1
                state["exit_attempts"][symbol] = \
                    state["exit_attempts"].get(symbol, 0) + 1
                state["cooldown_until"][symbol] = \
                    time.time() + COOLDOWN_S
                # Meta dibersihkan tick berikut bila posisi benar
                # tertutup; attempts menaikkan slippage bila belum.
                del positions[symbol]
            else:
                rejected = True
    # Bersihkan meta simbol yang sudah tidak dipegang venue di awal
    # tick (bukan yang baru saja di-exit tick ini tapi belum fill,
    # supaya peak/opened tidak hilang sebelum posisi benar tertutup).
    for symbol in list(state["peaks"]):
        if symbol not in venue_symbols:
            state["peaks"].pop(symbol, None)
            state["opened"].pop(symbol, None)
            state["exit_attempts"].pop(symbol, None)

    # --- Entry / tambah irisan: maks 3 pasangan momentum terkuat. ---
    drawdown = equity / START_EQUITY - 1.0
    if drawdown <= HALT_DRAWDOWN:
        state["halted"] = True
    probe = not state.get("probe_ok")
    can_enter = (is_open and not flattening and not holiday_flat
                 and not rejected and fills_known
                 and not state.get("halted"))
    if can_enter:
        ranked = sorted(
            ((abs(m["mom2h"]), s, m) for s, m in market.items()
             if m["mom2h"] is not None and m["mom30m"] is not None),
            reverse=True)
        for _strength, symbol, info in ranked:
            held = positions.get(symbol)
            if held is None and len(positions) >= MAX_POSITIONS:
                continue
            if probe and positions and held is None:
                continue
            if time.time() < state["cooldown_until"].get(symbol, 0) \
                    and held is None:
                continue
            mom2h, mom30m = info["mom2h"], info["mom30m"]
            if abs(mom2h) < MOM_2H_MIN_BPS:
                continue
            strong = abs(mom2h) >= MOM_STRONG_BPS and abs(mom30m) <= 5.0
            if not strong and mom2h > 0 and mom30m < MOM_30M_MIN_BPS:
                continue
            if not strong and mom2h < 0 and mom30m > -MOM_30M_MIN_BPS:
                continue
            side = "buy" if mom2h > 0 else "sell"
            if held is not None and (held["qty"] > 0) != (side == "buy"):
                continue  # momentum berbalik: exit logic yang urus
            current_notional = abs(held["qty"]) * usd_per_base(symbol) \
                if held else 0.0
            target = PROBE_NOTIONAL if probe else TARGET_NOTIONAL
            if current_notional >= target * 0.95:
                continue
            slice_usd = min(SLICE_NOTIONAL, equity * 0.20,
                            target - current_notional)
            qty = floor_qty(slice_usd / usd_per_base(symbol))
            if qty < MIN_QTY:
                continue
            if place_order(state, symbol, side, qty,
                           "probe_entry" if probe else "momentum_entry",
                           info["price"]):
                state["entries"] += 1
                if held is None:
                    state["opened"][symbol] = time.time()
                    state["peaks"][symbol] = 0.0
                    positions[symbol] = {
                        "qty": qty if side == "buy" else -qty,
                        "avg": info["price"], "mark": info["price"]}
                if probe:
                    break
            else:
                break  # rejection pertama: stop entry tick ini

    log("tick", phase="flatten" if flattening else
        "holiday_flat" if holiday_flat else
        "live" if is_open else "market_closed",
        equity=round(equity, 2), fills=fills, fills_known=fills_known,
        positions=len(positions), entries=state["entries"],
        exits=state["exits"], halted=bool(state.get("halted")),
        probe=probe)


def main():
    state = load_state()
    try:
        tick(state)
    finally:
        save_state(state)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
