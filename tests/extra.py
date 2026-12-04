import calendar, importlib.util, io, json, os, subprocess, sys, tempfile, types, urllib.request
SRC = sys.argv[1]
def load():
    spec = importlib.util.spec_from_file_location("watch", SRC); w = importlib.util.module_from_spec(spec); spec.loader.exec_module(w); return w
def page(fields):
    arr = [{"_1": 2}, "loaderData", {"_3": 4}, "routes/events.$eventId._index", {"_5": 6}, "event", {}]
    for k, v in fields.items():
        arr.append(k); ki = len(arr) - 1; arr.append(v); arr[6][f"_{ki}"] = len(arr) - 1
    return f"<script>streamController.enqueue({json.dumps(json.dumps(arr, ensure_ascii=False) + chr(10))});</script>".encode()
def fetch(html):
    w = load(); real = urllib.request.urlopen
    urllib.request.urlopen = lambda req, timeout=None: io.BytesIO(html)
    try: return w.fetch_event()
    finally: urllib.request.urlopen = real
ev = fetch(page({"note": '詳見備註");'}))
print("PASS" if ev["note"] == '詳見備註");' else "FAIL", ' text containing ");" parses')
ms = calendar.timegm((2026, 12, 20, 15, 59, 59)) * 1000 + 999
ev = fetch(page({"endedAt": ["D", ms], "later": ["P", 1]}))
print("PASS" if ev["endedAt"] == "2026-12-20T15:59:59.999Z" and ev["later"] is None else "FAIL", " Date/Promise typed values decode", ev)
w = load(); calls = []
w.subprocess = types.SimpleNamespace(run=lambda a, **k: calls.append(list(a)), Popen=lambda a, **k: None)
w.alert("t", "b", "眺高跨年有票了，快去買"); w.alert("t", "b", "眺高跨年還有票，快去買")
for say in [c for c in calls if c[0] == "/usr/bin/say"]:
    out = tempfile.mktemp(suffix=".aiff"); subprocess.run(say + ["-o", out], check=True)
    d = float(subprocess.run(["/usr/bin/afinfo", out], capture_output=True, text=True).stdout.split("estimated duration: ")[1].split()[0]); os.unlink(out)
    print("PASS" if d > 1 else "FAIL", f" speech audible {d:.2f}s", say[1:])
