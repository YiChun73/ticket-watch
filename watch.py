#!/usr/bin/python3 -I
"""Poll an oen.tw event page and alert when tickets become available."""
import datetime as dt
import json
import os
import re
import subprocess
import sys
import urllib.request

URL = "https://staywmountain.oen.tw/events/3LzMOHOoJexPxhBb6KaEvZLxBWi"
LABEL = "local.ticket-watch"
HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, "state.json")
FAIL_ALERT_AFTER = 15
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/130.0 Safari/537.36")


def log(msg):
    print(f"{dt.datetime.now():%Y-%m-%d %H:%M:%S} {msg}", flush=True)


def notify(title, body, sound="Glass"):
    script = (f"display notification {json.dumps(body, ensure_ascii=False)} "
              f"with title {json.dumps(title, ensure_ascii=False)} "
              f"sound name {json.dumps(sound)}")
    subprocess.run(["/usr/bin/osascript", "-e", script], check=False)


def load_state():
    try:
        with open(STATE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"available": False, "failures": 0, "fail_alerted": False, "ended": False}


def save_state(state):
    with open(STATE, "w") as f:
        json.dump(state, f)


def stop_watching():
    target = f"gui/{os.getuid()}/{LABEL}"
    subprocess.run(["/bin/launchctl", "disable", target], check=False)
    subprocess.run(["/bin/launchctl", "bootout", target], check=False)


def fetch_event():
    req = urllib.request.Request(URL, headers={"User-Agent": UA, "Accept-Language": "zh-TW"})
    html = urllib.request.urlopen(req, timeout=30).read().decode("utf-8")
    chunks = re.findall(r'streamController\.enqueue\(("(?:[^"\\]+|\\.)*")\);', html, re.S)
    if not chunks:
        raise ValueError("embedded data not found")
    arr = json.loads("".join(json.loads(c) for c in chunks).split("\n")[0])

    def dec(i):
        if isinstance(i, int) and i < 0:
            return None
        v = arr[i]
        if isinstance(v, dict):
            return {arr[int(k[1:])]: dec(x) for k, x in v.items()}
        if isinstance(v, list):
            if v and isinstance(v[0], str):
                if v[0] != "D":
                    return None
                at = dt.datetime(1970, 1, 1, tzinfo=dt.timezone.utc) + dt.timedelta(milliseconds=v[1])
                return at.isoformat(timespec="milliseconds").replace("+00:00", "Z")
            return [dec(x) for x in v]
        return v

    return dec(0)["loaderData"]["routes/events.$eventId._index"]["event"]


def check(event):
    status = event.get("ticketStatus")
    open_zones = []
    ends = []
    for t in event["tickets"]:
        ends.append(t.get("endedAt"))
        for inv in t.get("inventories") or []:
            if not (inv.get("isShow") and inv.get("isOnSale")):
                continue
            if inv.get("unlimited") or (inv.get("amount") or 0) > 0:
                open_zones.append(f"{inv['spec']} {inv['specPrice']} 元（剩 {'不限' if inv.get('unlimited') else inv['amount']}）")
    available = bool(open_zones) or status in (None, "ticketsSellingFast")
    return status, available, open_zones, ends


def main():
    state = load_state()
    if state.get("ended"):
        stop_watching()
        return

    try:
        event = fetch_event()
        status, available, zones, ends = check(event)
    except Exception as e:  # network/parse failures are counted, not fatal
        state["failures"] = state.get("failures", 0) + 1
        log(f"ERROR ({state['failures']}): {e!r}")
        if state["failures"] >= FAIL_ALERT_AFTER and not state.get("fail_alerted"):
            notify("購票監看異常", f"已連續 {state['failures']} 次讀不到頁面，請看 log", "Basso")
            state["fail_alerted"] = True
        save_state(state)
        return

    if state.get("fail_alerted"):
        notify("購票監看恢復", "頁面又讀得到了，繼續監看中")
    state["failures"] = 0
    state["fail_alerted"] = False
    log(f"status={status} available={available} zones={zones}")

    if available and not state.get("available"):
        body = "、".join(zones) if zones else f"狀態：{status}"
        notify("🎟️ 有票了！眺高 NYE PARTY", body)
        subprocess.run(["/usr/bin/say", "-v", "Meijia", "眺高跨年有票了，快去買"], check=False)
        subprocess.run(["/usr/bin/open", URL], check=False)
    elif not available and state.get("available"):
        notify("又售完了", "眺高 NYE PARTY 剛剛又被買走了", "Basso")
    state["available"] = available

    now = dt.datetime.now(dt.timezone.utc).isoformat()
    sales_over = status == "ticketSalesEnded" or (ends and all(e and e < now for e in ends))
    if sales_over:
        state["ended"] = True
        notify("購票監看結束", "售票期已截止，停止監看")
        log("sales ended; stopping")
    save_state(state)
    if sales_over:
        stop_watching()


if __name__ == "__main__":
    sys.exit(main())
