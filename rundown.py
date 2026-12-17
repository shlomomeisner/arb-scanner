"""
Fast scanner on TheRundown's free plan: DraftKings, FanDuel and BetMGM,
moneyline + spread + total, every ~30 min. Odds are ~5 min delayed.
Paces its 200k monthly data points so they last to month end.
"""
import json, os, time, calendar, urllib.request, urllib.parse
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo
import arb  # reuse fmt() and notify()

KEY = os.environ.get("RUNDOWN_KEY", "")
API = "https://therundown.io/api/v2"
BOOKS = {"19": "DraftKings", "22": "BetMGM", "23": "FanDuel"}
SPORTS = [(4, "NBA"), (6, "NHL"), (2, "NFL"), (1, "NCAAF"), (5, "NCAAB")]  # priority order
SCAN_SLOTS_ET = 24          # every 30 min, 11am-11pm ET (must match workflow)
RUN_RATE = 0.5              # GitHub starts only about half of scheduled runs
EST_COST = 150              # rough data points per sport per scan, refined live
LOOKAHEAD = timedelta(hours=10)

state = {"remaining": None, "last_call": 0.0}

def get(path, params):
    wait = 1.1 - (time.time() - state["last_call"])
    if wait > 0: time.sleep(wait)  # free plan: 1 request per second
    url = f"{API}{path}?{urllib.parse.urlencode(params)}"
    with urllib.request.urlopen(urllib.request.Request(url, headers={"X-TheRundown-Key": KEY}), timeout=30) as r:
        state["last_call"] = time.time()
        rem = r.headers.get("x-datapoints-monthly-remaining")
        if rem and rem.isdigit(): state["remaining"] = int(rem)
        return json.load(r), int(r.headers.get("x-datapoints") or 0)

def allowance():
    """Data points this scan may spend so the monthly pool lasts."""
    rem = state["remaining"]
    if rem is None: return 2 * EST_COST
    et = datetime.now(ZoneInfo("America/New_York"))
    days_left = calendar.monthrange(et.year, et.month)[1] - et.day
    slots_today = max(1, int((23 - max(et.hour, 11)) * 2))
    scans_left = (slots_today + days_left * SCAN_SLOTS_ET) * RUN_RATE
    return rem / max(1, scans_left)

def dec(american):
    a = float(american)
    if abs(a) < 100: return None  # placeholder / off the board
    return 1 + a / 100 if a > 0 else 1 + 100 / abs(a)

def deep_link(ev, aff):
    d = ev.get("affiliate_deep_links") or {}
    v = d.get(aff) if isinstance(d, dict) else None
    if isinstance(v, dict):
        v = next((x for x in v.values() if isinstance(x, str) and x.startswith("http")), None)
    return v if isinstance(v, str) and v.startswith("http") else None

def find_arbs(ev, sport):
    now = datetime.now(timezone.utc)
    start = datetime.fromisoformat(ev["event_date"].replace("Z", "+00:00"))
    status = (ev.get("score") or {}).get("event_status", "")
    if start <= now or start > now + LOOKAHEAD or status not in ("", "STATUS_SCHEDULED"):
        return []
    teams = ev.get("teams") or []
    full = lambda t: f"{t.get('name', '')} {t.get('mascot', '')}".strip()
    home = next((full(t) for t in teams if t.get("is_home")), "")
    away = next((full(t) for t in teams if t.get("is_away")), "")
    out = []
    for m in ev.get("markets") or []:
        if m.get("period_id", 0) != 0 or m.get("market_id") not in (1, 2, 3): continue
        label = {1: "moneyline", 2: "spread", 3: "over/under"}[m["market_id"]]
        groups, links = {}, {}
        for p in m.get("participants") or []:
            for ln in p.get("lines") or []:
                val = ln.get("value")
                try: v = float(val) if val not in (None, "") else None
                except ValueError: continue
                if m["market_id"] == 1: key, name = None, p["name"]
                elif m["market_id"] == 3: key, name = v, f"{p['name']} {v:g}"
                else:
                    if v is None: continue
                    key = v if p["name"] == home else -v
                    name = f"{p['name']} {v:+g}"
                for aff, pr in (ln.get("prices") or {}).items():
                    if aff not in BOOKS or not isinstance(pr, dict): continue
                    if pr.get("is_main_line") is False: continue
                    d = dec(pr.get("price", 0))
                    if not d: continue
                    best = groups.setdefault(key, {})
                    if name not in best or d > best[name][0]:
                        best[name] = (d, BOOKS[aff])
                        links[(key, name)] = deep_link(ev, aff)
        for key, best in groups.items():
            if len(best) != 2: continue
            implied = sum(1 / d for d, _ in best.values())
            if implied >= 1: continue
            profit = (1 / implied - 1) * 100
            if profit < arb.MIN_PROFIT: continue
            bets = [(n, bk, d, arb.BANKROLL * (1 / d) / implied) for n, (d, bk) in best.items()]
            out.append({"game": f"{away} @ {home}", "sport": sport, "market": label, "profit": profit,
                        "payout": arb.BANKROLL / implied, "bets": bets,
                        "links": [(f"{n} at {bk}", links.get((key, n))) for n, (d, bk) in best.items()]})
    return out

def main():
    if not KEY: raise SystemExit("Set RUNDOWN_KEY")
    et = datetime.now(ZoneInfo("America/New_York"))
    dates = [et.date()] + ([et.date() + timedelta(days=1)] if et.hour >= 18 else [])
    params = {"market_ids": "1,2,3", "affiliate_ids": ",".join(BOOKS), "main_line": "true",
              "hide_closed": "true", "offset": int(-et.utcoffset().total_seconds() // 60)}
    spent, budget, arbs, cost_seen = 0, None, [], []
    for sid, sport in SPORTS:
        for d in dates:
            if budget is not None and spent + (max(cost_seen) if cost_seen else EST_COST) > budget:
                print(f"Budget reached ({spent}/{budget:.0f} points). Skipping {sport} {d}."); continue
            try:
                data, cost = get(f"/sports/{sid}/events/{d}", params)
            except Exception as e:
                print(f"{sport} {d}: {e}"); continue
            spent += cost; cost_seen.append(cost)
            if budget is None: budget = allowance()
            evs = data.get("events") or []
            found = [a for ev in evs for a in find_arbs(ev, sport)]
            print(f"{sport} {d}: {len(evs)} games, {cost} points, {len(found)} arbs")
            arbs += found
    print(f"Spent {spent} points. Monthly points left: {state['remaining']}")
    arbs.sort(key=lambda a: -a["profit"])
    if not arbs:
        print("No arbs right now."); return
    for a in arbs: print(arb.fmt(a) + "\n")
    arb.notify("\n\n".join(arb.fmt(a) for a in arbs[:5]), arbs[0].get("links"))

if __name__ == "__main__":
    main()
