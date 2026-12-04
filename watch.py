#!/usr/bin/python3 -I
"""Poll an oen.tw event page and alert when tickets become available."""
import datetime as dt
import json
import os
import re
import signal
import subprocess
import sys
import urllib.request

URL = "https://staywmountain.oen.tw/events/3LzMOHOoJexPxhBb6KaEvZLxBWi"
LABEL = "local.ticket-watch"
HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, "state.json")
FAIL_ALERT_AFTER = 15
FETCH_DEADLINE = 45
REMINDER_RUNS = (6, 11, 16)
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/130.0 Safari/537.36")


def log(msg):
    print(f"{dt.datetime.now():%Y-%m-%d %H:%M:%S} {msg}", flush=True)


def notify(title, body, sound="Glass"):
    script = (f"display notification {json.dumps(body, ensure_ascii=False)} "
              f"with title {json.dumps(title, ensure_ascii=False)} "
              f"sound name {json.dumps(sound)}")
    subprocess.run(["/usr/bin/osascript", "-e", script], check=False)


def alert(title, body, speech):
    notify(title, body)
    subprocess.run(["/usr/bin/say", "-v", "Meijia", speech], check=False)


def load_state():
    try:
        with open(STATE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"open_runs": 0, "failures": 0, "fail_alerted": False, "ended": False}


def save_state(state):
    tmp = STATE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(state, f)
    os.replace(tmp, STATE)


def stop_watching():
    target = f"gui/{os.getuid()}/{LABEL}"
    subprocess.run(["/bin/launchctl", "disable", target], check=False)
    subprocess.run(["/bin/launchctl", "bootout", target], check=False)


def keep_awake():
    subprocess.Popen(["/usr/bin/caffeinate", "-i", "-t", "90"], start_new_session=True)


def on_fetch_timeout(signum, frame):
    raise TimeoutError(f"no complete response within {FETCH_DEADLINE}s")


def fetch_event():
    req = urllib.request.Request(URL, headers={"User-Agent": UA, "Accept-Language": "zh-TW"})
    signal.signal(signal.SIGALRM, on_fetch_timeout)
    signal.alarm(FETCH_DEADLINE)
    try:
        html = urllib.request.urlopen(req, timeout=30).read().decode("utf-8")
    finally:
        signal.alarm(0)
    chunks = re.findall(r'streamController\.enqueue\(("(?:[^"\\]|\\.)*")\);', html, re.S)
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


def parse_time(s):
    s = re.sub(r"\.(\d+)", lambda m: "." + m.group(1)[:6].ljust(6, "0"), s.replace("Z", "+00:00"))
    return dt.datetime.fromisoformat(s)


def purchasable(ticket, now):
    start, end = ticket.get("startedAt"), ticket.get("endedAt")
    return (ticket.get("isShow") is not False and ticket.get("published") is not False
            and ticket.get("buyable")
            and not (start and now < parse_time(start))
            and not (end and now >= parse_time(end)))


def check(event, now):
    if not event["tickets"]:
        raise ValueError("event lists no tickets")
    open_zones = []
    ends = []
    for t in event["tickets"]:
        ends.append(t.get("endedAt") and parse_time(t["endedAt"]))
        if not purchasable(t, now):
            continue
        for inv in t.get("inventories") or []:
            if (inv.get("amount") or 0) > 0:
                open_zones.append(f"{inv.get('spec', '?')} {inv.get('specPrice', '?')} 元（剩 {inv['amount']}）")
    closes_at = max(ends) if all(ends) else None
    return event.get("ticketStatus"), open_zones, closes_at


def main():
    state = load_state()
    if state.get("ended"):
        stop_watching()
        return
    keep_awake()
    now = dt.datetime.now(dt.timezone.utc)

    try:
        status, zones, closes_at = check(fetch_event(), now)
    except Exception as e:  # network/parse failures are counted, not fatal
        state["failures"] = state.get("failures", 0) + 1
        log(f"ERROR ({state['failures']}): {e!r}")
        if state["failures"] >= FAIL_ALERT_AFTER and not state.get("fail_alerted"):
            notify("購票監看異常", f"已連續 {state['failures']} 次讀不到頁面，請看 log", "Basso")
            state["fail_alerted"] = True
        last_close = state.get("closes_at")
        sales_over = bool(last_close) and dt.datetime.fromisoformat(last_close) < now
    else:
        if state.get("fail_alerted"):
            notify("購票監看恢復", "頁面又讀得到了，繼續監看中")
        state["failures"] = 0
        state["fail_alerted"] = False
        log(f"status={status} available={bool(zones)} zones={zones}")
        sales_over = status == "ticketSalesEnded" or bool(closes_at and closes_at < now)

        open_runs = state.get("open_runs", 0) + 1 if zones else 0
        if open_runs == 1:
            alert("🎟️ 有票了！眺高 NYE PARTY", "、".join(zones), "眺高跨年有票了，快去買")
            subprocess.run(["/usr/bin/open", URL], check=False)
        elif open_runs in REMINDER_RUNS:
            alert("🎟️ 還有票！眺高 NYE PARTY", "、".join(zones), "眺高跨年還有票，快去買")
        elif not zones and state.get("open_runs") and not sales_over:
            notify("又售完了", "眺高 NYE PARTY 剛剛又被買走了", "Basso")
        state["open_runs"] = open_runs
        state["closes_at"] = closes_at and closes_at.isoformat()

    if sales_over:
        state["ended"] = True
        notify("購票監看結束", "售票期已截止，停止監看")
        log("sales ended; stopping")
    save_state(state)
    if sales_over:
        stop_watching()


if __name__ == "__main__":
    sys.exit(main())
