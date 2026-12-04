import copy
import datetime as dt
import http.server
import importlib.util
import io
import json
import os
import re
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
import types
import urllib.error
import urllib.request

SOURCE = sys.argv[1]
results = []
FIXTURE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "event-page.html")
with open(FIXTURE, encoding="utf-8") as f:
    PAGE = f.read()
CAPTURED_AT = dt.datetime.fromisoformat(re.search(r" at (\S+) -->", PAGE).group(1).replace("Z", "+00:00"))
clock = [CAPTURED_AT]


class FrozenDatetime(dt.datetime):
    @classmethod
    def now(cls, tz=None):
        return clock[0].astimezone(tz) if tz else clock[0].astimezone().replace(tzinfo=None)


FROZEN_DT = types.SimpleNamespace(datetime=FrozenDatetime, timezone=dt.timezone, timedelta=dt.timedelta)


def load():
    spec = importlib.util.spec_from_file_location("watch", SOURCE)
    w = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(w)
    return w


def record(name, ok, detail=""):
    results.append(bool(ok))
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  [{detail}]" if detail else ""), flush=True)


def iso(t):
    return t.isoformat(timespec="milliseconds").replace("+00:00", "Z")


class Run:
    def __init__(self, calls, popens, state, error):
        self.calls, self.popens, self.state, self.error = calls, popens, state, error

    def said(self):
        return any(c[0] == "/usr/bin/say" for c in self.calls)

    def opened(self):
        return any(c[0] == "/usr/bin/open" for c in self.calls)

    def titles(self):
        return [json.loads(re.search(r'with title (".*?") sound name', c[2]).group(1))
                for c in self.calls if c[0] == "/usr/bin/osascript"]

    def launchctl(self):
        return [c[1] for c in self.calls if c[0] == "/bin/launchctl"]

    def alerts(self):
        return [c for c in self.calls if c[0] in ("/usr/bin/osascript", "/usr/bin/say", "/usr/bin/open")]


class Scenario:
    def __init__(self, state=None):
        clock[0] = CAPTURED_AT
        d = tempfile.mkdtemp()
        self.path = os.path.join(d, "state.json")
        if state is not None:
            with open(self.path, "w") as f:
                json.dump(state, f)

    def run(self, fetch, json_module=None):
        w = load()
        calls, popens = [], []
        w.subprocess = types.SimpleNamespace(run=lambda a, **k: calls.append(list(a)),
                                             Popen=lambda a, **k: popens.append(list(a)))
        w.STATE = self.path
        w.dt = FROZEN_DT
        if json_module:
            w.json = json_module

        def fake_fetch():
            if isinstance(fetch, Exception):
                raise fetch
            return copy.deepcopy(fetch)

        w.fetch_event = fake_fetch
        error = None
        try:
            w.main()
        except Exception as e:
            error = e
        try:
            with open(self.path) as f:
                state = json.load(f)
        except (OSError, ValueError) as e:
            state = e
        return Run(calls, popens, state, error)


w0 = load()
real_urlopen = urllib.request.urlopen
urllib.request.urlopen = lambda req, timeout=None: io.BytesIO(PAGE.encode("utf-8"))
SAVED = w0.fetch_event()
urllib.request.urlopen = real_urlopen
now = CAPTURED_AT


def saved(**event_changes):
    ev = copy.deepcopy(SAVED)
    ev.update(event_changes)
    return ev


def with_release(ev, ticket=0, amount=1):
    ev["tickets"][ticket]["inventories"][0]["amount"] = amount
    return ev


def second_batch(**ticket_changes):
    ev = saved()
    t = copy.deepcopy(ev["tickets"][0])
    t.update(title="第二波", startedAt=iso(now + dt.timedelta(days=1)), published=True, isShow=True, buyable=True)
    for inv in t["inventories"]:
        inv["amount"] = 6
    t.update(ticket_changes)
    ev["tickets"].append(t)
    return ev


r = Scenario().run(saved())
record("saved sold-out page raises no alert", r.alerts() == [] and r.error is None, str(r.alerts()))

r = Scenario().run(with_release(saved()))
record("a real 0 -> 1 release alerts, speaks and opens the page", r.said() and r.opened(), str(r.titles()))

s = Scenario()
r = s.run(second_batch())
record("announced batch that starts tomorrow does not alert", not r.alerts(), str(r.titles()))
r = s.run(second_batch(startedAt=iso(now - dt.timedelta(minutes=1))))
record("that batch alerts when its sale actually starts", r.said() and r.opened(), str(r.titles()) or "no alert")

for name, change in [("hidden", {"isShow": False}), ("unpublished", {"published": False}), ("not buyable", {"buyable": False})]:
    r = Scenario().run(second_batch(startedAt=iso(now - dt.timedelta(minutes=1)), **change))
    record(f"{name} ticket with stock does not alert", not r.said(), str(r.titles()))

ev = with_release(saved(ticketStatus="ticketSalesEnded"))
ev["tickets"][0]["endedAt"] = iso(now - dt.timedelta(minutes=1))
r = Scenario().run(ev)
record("leftover stock after the sale closed does not alert, watcher stops",
       not r.said() and r.launchctl() == ["disable", "bootout"], f"titles={r.titles()} launchctl={r.launchctl()}")

r = Scenario().run(saved(ticketStatus=None))
record("ticketStatus null with no stock does not alert", not r.alerts(), str(r.titles()))
ev = saved()
del ev["ticketStatus"]
r = Scenario().run(ev)
record("ticketStatus missing with no stock does not alert", not r.alerts(), str(r.titles()))

ev = with_release(saved())
del ev["tickets"][0]["inventories"][0]["spec"], ev["tickets"][0]["inventories"][0]["specPrice"]
r = Scenario().run(ev)
record("zone without spec/specPrice still alerts", r.said(), repr(r.error) if r.error else str(r.titles()))

s = Scenario()
spoken, opened = [], []
for n in range(1, 18):
    r = s.run(with_release(saved()))
    if r.said():
        spoken.append(n)
    if r.opened():
        opened.append(n)
r = s.run(saved())
record("open tickets are re-announced at runs 6, 11, 16 without reopening the page",
       spoken == [1, 6, 11, 16] and opened == [1], f"spoken={spoken} opened={opened}")
record("sold out again after an opening is announced", "又售完了" in r.titles(), str(r.titles()))

s = Scenario()
ev = saved()
ev["tickets"][0]["endedAt"] = iso(clock[0] + dt.timedelta(seconds=3))
s.run(ev)
clock[0] += dt.timedelta(seconds=3.5)
r = s.run(urllib.error.URLError("page gone"))
record("deadline passing while the page is unreachable still stops the watcher",
       r.launchctl() == ["disable", "bootout"] and "購票監看結束" in r.titles(), f"launchctl={r.launchctl()} titles={r.titles()}")

s = Scenario({"failures": 14, "fail_alerted": False, "ended": False})
r1 = s.run(urllib.error.URLError("down"))
r2 = s.run(saved())
record("15th failure alerts once, recovery is announced",
       r1.titles() == ["購票監看異常"] and r2.titles() == ["購票監看恢復"], f"{r1.titles()} {r2.titles()}")

r = Scenario({"ended": True}).run(saved())
record("ended state disables then boots out", r.launchctl() == ["disable", "bootout"], str(r.launchctl()))

before = {"open_runs": 0, "failures": 2, "fail_alerted": False, "ended": False}
s = Scenario(before)


def dump_then_crash(obj, f):
    f.write('{"open')
    raise OSError("simulated crash mid-write")


fake_json = types.SimpleNamespace(load=json.load, loads=json.loads, dumps=json.dumps, dump=dump_then_crash)
r = s.run(saved(), json_module=fake_json)
record("a crash while saving leaves the previous state readable", r.state == before, repr(r.state))

r = Scenario().run(saved())
cmd = next((p for p in r.popens if p[0] == "/usr/bin/caffeinate"), None)
kind = "no caffeinate spawned"
if cmd:
    proc = subprocess.Popen(cmd)
    time.sleep(1)
    lines = subprocess.run(["/usr/bin/pmset", "-g", "assertions"], capture_output=True, text=True).stdout.splitlines()
    proc.kill()
    mine = [l for l in lines if f"pid {proc.pid}(caffeinate)" in l]
    kind = mine[0].split("]")[1].split()[1] if mine else "no assertion found"
record("each run holds an idle-sleep assertion, which also applies on battery",
       kind == "PreventUserIdleSystemSleep", kind)

s = Scenario()
ev = saved()
ev["tickets"][0]["endedAt"] = iso(clock[0] + dt.timedelta(seconds=3))
s.run(ev)
clock[0] += dt.timedelta(seconds=3.5)
r = s.run(saved(tickets=[]))
record("page that lists no tickets after the deadline still stops the watcher",
       r.launchctl() == ["disable", "bootout"], f"launchctl={r.launchctl()} state={r.state}")

r = Scenario().run(saved(tickets=[]))
record("page that lists no tickets counts as a failure, not as sold out",
       isinstance(r.state, dict) and r.state.get("failures") == 1 and not r.alerts(), str(r.state))

for label, fraction in [("1-digit", "9"), ("7-digit", "9999999")]:
    ev = saved()
    ev["tickets"][0]["startedAt"] = f"2026-11-26T09:00:00.{fraction}Z"
    ev["tickets"][0]["endedAt"] = f"2026-12-20T15:59:59.{fraction}Z"
    r = Scenario().run(ev)
    record(f"{label} fractional seconds parse", isinstance(r.state, dict) and r.state.get("failures") == 0, str(r.state))

ev = saved()
inv0 = ev["tickets"][0]["inventories"][0]
inv0.update(unlimited=True, amount=0)
r = Scenario().run(ev)
record("unlimited zone with amount 0 does not alert (site shows it sold out)", not r.said(), str(r.titles()))

for flag in ("isOnSale", "isShow"):
    ev = with_release(saved(), amount=2)
    ev["tickets"][0]["inventories"][0][flag] = False
    r = Scenario().run(ev)
    record(f"zone with {flag}=False and stock alerts (site still offers it)", r.said(), str(r.titles()))

s = Scenario()
ev = with_release(saved())
ev["tickets"][0]["endedAt"] = iso(clock[0] + dt.timedelta(seconds=3))
s.run(ev)
clock[0] += dt.timedelta(seconds=3.5)
r = s.run(ev)
record("sale closing during an open streak says only that watching ended", r.titles() == ["購票監看結束"], str(r.titles()))

CHILD = r'''
import importlib.util, io, sys, urllib.request
spec = importlib.util.spec_from_file_location("watch", sys.argv[1]); w = importlib.util.module_from_spec(spec); spec.loader.exec_module(w)
mode = sys.argv[2]
if mode == "regex":
    html = open(sys.argv[3], "rb").read()
    urllib.request.urlopen = lambda req, timeout=None: io.BytesIO(html)
else:
    w.URL = sys.argv[3]
    w.FETCH_DEADLINE = 3
try:
    w.fetch_event(); print("returned")
except Exception as e:
    print(repr(e))
'''


def child(mode, arg, limit):
    t = time.monotonic()
    try:
        out = subprocess.run([sys.executable, "-I", "-c", CHILD, SOURCE, mode, arg],
                             capture_output=True, text=True, timeout=limit).stdout.strip()
        return f"{out} after {time.monotonic() - t:.1f}s", True
    except subprocess.TimeoutExpired:
        return f"still running after {limit}s", False


html = PAGE
payload = re.findall(r'streamController\.enqueue\(("[^"\\]*(?:\\.[^"\\]*)*")\);', html, re.S)[0]
fn = tempfile.mktemp(suffix=".html")
with open(fn, "w") as f:
    f.write(html.replace(payload + ");", payload + "\n);", 1))
detail, ok = child("regex", fn, 15)
record("page whose string is not followed by ); is rejected quickly", ok, detail)


class Drip(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Length", "1000000")
        self.end_headers()
        try:
            while True:
                self.wfile.write(b"x")
                self.wfile.flush()
                time.sleep(1)
        except OSError:
            pass

    def log_message(self, *a):
        pass


server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Drip)
server.daemon_threads = True
threading.Thread(target=server.serve_forever, daemon=True).start()
detail, ok = child("drip", f"http://127.0.0.1:{server.server_address[1]}/", 12)
record("a server trickling one byte per second cannot stall the fetch", ok and "TimeoutError" in detail, detail)

print(f"{sum(results)} passed, {len(results) - sum(results)} failed")
sys.exit(0 if all(results) else 1)
