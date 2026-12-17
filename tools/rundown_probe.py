import json, os, time, urllib.request
K = os.environ["RUNDOWN_KEY"]; B = "https://therundown.io/api/v2"
def get(p):
    r = urllib.request.urlopen(urllib.request.Request(B + p, headers={"X-TheRundown-Key": K}), timeout=30)
    print("HEADERS:", {k: v for k, v in r.headers.items() if "limit" in k.lower() or "remain" in k.lower() or "point" in k.lower()})
    return json.load(r)
s = get("/sports"); print("SPORTS:", json.dumps(s)[:1500]); time.sleep(1.2)
d = time.strftime("%Y-%m-%d", time.gmtime(time.time() - 5*3600))
e = get(f"/sports/4/events/{d}?market_ids=1,2,3&affiliate_ids=19,22,23&main_line=true&hide_closed=true&offset=300")
print("TOPKEYS:", list(e.keys()) if isinstance(e, dict) else type(e))
evs = e.get("events", e) if isinstance(e, dict) else e
print("NEVENTS:", len(evs))
print("EVENT0:", json.dumps(evs[0], indent=1)[:9000] if evs else None)
