"""Discount Favourite Basket (family C) for predicted-predictions-week-01.

Idea: MPPM with gamma=10 punishes variance hard, so this bot does not chase
longshots. It buys a wide basket of clear favourites priced 0.75-0.90 on
Polymarket (either side of a market, whichever side is the favourite),
spread over distinct events, for a total of roughly 28% of paper equity.
Each favourite is bought at a discount to its $1 settlement value; the
basket harvests that discount as prices converge, while diversification
and modest sizing keep daily swings small.

Every race order is a prediction contract tagged mf1.<commit8>.<n>.
Each position is entered in two tranches, which also keeps the fill
count comfortably above the minimum without concentrating risk.
"""
import hashlib
import http.client
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

API = (os.environ.get("PREDICTED_API_URL") or "https://api.predicted.gg").rstrip("/")
KEY = os.environ.get("CT_API_KEY", "").strip()
COMMIT8 = os.environ.get("RACE_COMMIT8", "").strip().lower()
UA = "discount-favourite-basket/1.0"

PRICE_LO = 0.75          # favourite band, lower edge (bigger discount)
PRICE_HI = 0.90          # favourite band, upper edge
# The listed universe is thin (a few dozen markets, most priced far above
# the band), so if fewer than BASKET contracts sit inside 0.75-0.90 the
# basket is filled with the nearest favourites above the band, up to 0.97,
# sized smaller the thinner their discount. Core band picks always rank
# first and carry the largest weights.
FILL_HI = 0.97
BASKET = 9               # distinct events held at once
TOTAL_FRAC = 0.28        # share of equity deployed (inside the 20-35% band)
MAX_SPREAD = 0.035       # only liquid books
MIN_VOLUME_24H = 20000   # only markets with real flow
TRANCHES = 2             # entry split per position
# Prefer markets resolving during or shortly after the race window so the
# discount is realised inside the scoring period, not months later.
END_MIN = datetime(2026, 12, 28, tzinfo=timezone.utc).timestamp()
END_MAX = datetime(2027, 8, 1, tzinfo=timezone.utc).timestamp()


def fetch(url, payload=None, auth=False):
    # curl first when present: some proxies truncate large chunked bodies
    # for urllib, while curl reads the same responses intact.
    if shutil.which("curl"):
        cmd = ["curl", "-sS", "--max-time", "30", "-H", "Accept: application/json",
               "-H", "Content-Type: application/json", "-H", f"User-Agent: {UA}"]
        if auth:
            cmd += ["-H", f"Authorization: Bearer {KEY}"]
        if payload is not None:
            cmd += ["-X", "POST", "--data-binary", json.dumps(payload)]
        cmd.append(url)
        attempts = 4 if payload is None else 1
        for attempt in range(attempts):
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=40)
            try:
                doc = json.loads(proc.stdout)
            except ValueError:
                doc = None
            if proc.returncode == 0 and doc is not None and not (isinstance(doc, dict) and doc.get("error")):
                return doc
            if attempt + 1 == attempts:
                raise RuntimeError(f"curl {url}: rc={proc.returncode} {proc.stdout[:300]} {proc.stderr[:200]}")
            time.sleep(2 * (attempt + 1))
    data = None if payload is None else json.dumps(payload).encode()
    headers = {"Accept": "application/json", "Content-Type": "application/json", "User-Agent": UA}
    if auth:
        headers["Authorization"] = f"Bearer {KEY}"
    req = Request(url, data=data, headers=headers, method="POST" if payload is not None else "GET")
    # GETs are safe to retry on a truncated body; order POSTs are not, since
    # a retry could double-place, so they get exactly one attempt.
    attempts = 4 if payload is None else 1
    for attempt in range(attempts):
        try:
            with urlopen(req, timeout=30) as resp:
                return json.loads(resp.read().decode())
        except HTTPError as exc:
            raise RuntimeError(f"HTTP {exc.code} {url}: {exc.read().decode(errors='replace')[:300]}") from exc
        except (OSError, ValueError, http.client.HTTPException):
            if attempt + 1 == attempts:
                raise
            time.sleep(2 * (attempt + 1))


def symbol_for(slug, side, token):
    """predicted.gg symbol for one side of a Polymarket market."""
    suffix = f"_{side}.POLYMARKET"
    name = re.sub(r"[^A-Z0-9]+", "_", slug.upper()).strip("_")
    room = 64 - len(suffix)
    if len(name) > room:
        digest = hashlib.sha256(f"{name}:{token}".encode()).hexdigest()[:8].upper()
        name = f"{name[:room - 9].rstrip('_')}_{digest}"
    return name + suffix


def open_symbols():
    listed, cursor = set(), ""
    while True:
        path = "/v1/instruments?asset_class=prediction&resolution_status=open&limit=100"
        if cursor:
            path += f"&cursor={quote(cursor, safe='')}"
        page = fetch(API + path, auth=True)
        for item in page.get("items", []):
            if item.get("tradable") and not item.get("close_only"):
                listed.add(item["symbol"])
        cursor = page.get("next_cursor") if page.get("has_more") else ""
        if not cursor:
            return listed


def gamma_markets():
    markets = []
    for offset in range(0, 400, 100):
        url = ("https://gamma-api.polymarket.com/markets?active=true&closed=false"
               f"&order=volume24hr&ascending=false&limit=100&offset={offset}")
        batch = fetch(url)
        if not batch:
            break
        markets.extend(batch)
    return markets


def candidates(listed):
    """Favourite sides in band, one per event, ranked by discount quality."""
    seen_events, rows = set(), []
    for market in gamma_markets():
        slug = market.get("slug") or ""
        tokens = market.get("clobTokenIds") or []
        if isinstance(tokens, str):
            tokens = json.loads(tokens)
        prices = market.get("outcomePrices") or []
        if isinstance(prices, str):
            prices = json.loads(prices)
        volume = float(market.get("volume24hr") or 0)
        if not slug or len(tokens) != 2 or len(prices) != 2 or volume < MIN_VOLUME_24H:
            continue
        try:
            ends = datetime.fromisoformat(str(market["endDate"]).replace("Z", "+00:00")).timestamp()
        except (KeyError, ValueError):
            continue
        if not (END_MIN <= ends <= END_MAX):
            continue
        event = (market.get("events") or [{}])[0].get("slug") or slug
        for side, token, raw in zip(("YES", "NO"), tokens, prices):
            price = float(raw)
            if not (PRICE_LO <= price <= FILL_HI) or event in seen_events:
                continue
            symbol = symbol_for(slug, side, token)
            if symbol not in listed:
                continue
            # Core band first; then discount per unit of variance, boosted by
            # flow and by resolving sooner (discount realised in-window).
            days = max((ends - time.time()) / 86400.0, 1.0)
            score = ((1.0 - price) / max(price * (1.0 - price), 1e-6)
                     * math.log10(volume) / math.sqrt(days))
            if price > PRICE_HI:
                score *= 0.25  # fill picks never outrank a core-band favourite
            # Gamma quotes the YES book; the NO book is its mirror image.
            yes_bid = float(market.get("bestBid") or 0)
            yes_ask = float(market.get("bestAsk") or 0)
            if side == "YES":
                bid, ask = yes_bid, yes_ask
            else:
                bid, ask = 1.0 - yes_ask, 1.0 - yes_bid
            rows.append({"symbol": symbol, "token": str(token), "price": price,
                         "bid": bid, "ask": ask,
                         "volume": volume, "ends": ends, "event": event, "score": score})
            seen_events.add(event)
    # Every core-band favourite ranks ahead of every fill pick.
    rows.sort(key=lambda r: (r["price"] > PRICE_HI, -r["score"]))
    return rows


def main():
    if not KEY or not re.fullmatch(r"[0-9a-f]{8}", COMMIT8):
        raise SystemExit("CT_API_KEY and RACE_COMMIT8 (8 hex) are required")
    account = fetch(API + "/v1/account", auth=True)
    equity = float(account.get("equity") or 0)
    if equity <= 0:
        raise SystemExit(f"no equity in account reply: {sorted(account)}")
    held = {p["symbol"] for p in fetch(API + "/v1/positions", auth=True).get("items", [])
            if float(p.get("qty") or 0) > 0}
    print(f"equity={equity:.2f} held={sorted(held)}")

    picks = []
    for row in candidates(open_symbols()):
        if row["symbol"] in held:
            continue
        picks.append(row)
        if len(picks) >= BASKET * 4:  # keep spares for spread/theme filtering
            break
    final = []
    theme_count: dict[str, int] = {}
    for row in picks:
        bid, ask = row["bid"], row["ask"]
        if bid <= 0 or ask <= bid:
            continue
        mid = (bid + ask) / 2
        if ask - bid > MAX_SPREAD or not (PRICE_LO - 0.02 <= mid <= FILL_HI + 0.005):
            continue
        # Cap shared-theme exposure: at most three positions may share a
        # significant symbol word (one geopolitical theme, one shock).
        themes = {w for w in row["symbol"].split("_") if len(w) >= 4 and w.isalpha()}
        if any(theme_count.get(t, 0) >= 3 for t in themes):
            continue
        for theme in themes:
            theme_count[theme] = theme_count.get(theme, 0) + 1
        row["mid"] = mid
        final.append(row)
        if len(final) >= BASKET:
            break
    if len(final) < 6:
        raise SystemExit(f"only {len(final)} favourites passed filters; not trading a thin basket")

    # Weight by discount, floored so fill picks still matter and capped so
    # no single event dominates the basket.
    weights = [min(max(1.0 - row["mid"], 0.04), 0.22) for row in final]
    total_weight = sum(weights)
    seq = int(os.environ.get("ORDER_SEQ_START", "1"))
    placed = 0
    for tranche in range(TRANCHES):
        for row, weight in zip(final, weights):
            notional = equity * TOTAL_FRAC * weight / total_weight / TRANCHES
            order = {
                "client_order_id": f"mf1.{COMMIT8}.{seq}",
                "symbol": row["symbol"],
                "asset_class": "prediction",
                "side": "buy",
                "type": "market",
                "notional": f"{notional:.2f}",
                "time_in_force": "gtc",
            }
            seq += 1
            try:
                reply = fetch(API + "/v1/orders", order, auth=True)
            except RuntimeError as exc:
                print(f"REFUSED {row['symbol']}: {exc}", file=sys.stderr)
                continue
            placed += 1
            status = (reply.get("order") or {}).get("status", "?")
            print(f"tranche{tranche + 1} buy ${notional:.2f} {row['symbol']} "
                  f"mid={row['mid']:.3f} ask={row['ask']:.3f} -> {status} {order['client_order_id']}")
            time.sleep(1.5)
        if tranche + 1 < TRANCHES:
            time.sleep(20)
    print(f"placed={placed} next_seq={seq}")
    print(json.dumps(fetch(API + "/v1/account", auth=True), indent=1)[:800])


if __name__ == "__main__":
    main()
