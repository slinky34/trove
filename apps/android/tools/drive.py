"""Drives the app in the emulator by what's on screen.
  drive.py tap "Read" | type "text" | see | shot name | at 0.8 0.5 | back | wait "text" | swipe up
Several steps can follow each other, separated by commas."""
import re, subprocess, sys, time, xml.etree.ElementTree as ET
S = ["adb", "-s", __import__("os").environ.get("DEVICE", "emulator-5580")]; OUT = __import__("os").environ.get("SHOTS", ".").rstrip("/") + "/"
def sh(*a, raw=False):
    r = subprocess.run([*S, *a], capture_output=True); return r.stdout if raw else r.stdout.decode(errors="replace")
def tree():
    for _ in range(4):
        x = sh("exec-out", "uiautomator", "dump", "/dev/tty"); m = re.search(r"<hierarchy.*</hierarchy>", x, re.S)
        if m: return ET.fromstring(m[0])
        time.sleep(.5)
    raise SystemExit("no screen tree: " + x[:200])
def nodes():
    for n in tree().iter("node"):
        t = n.get("text") or n.get("content-desc"); b = list(map(int, re.findall(r"\d+", n.get("bounds"))))
        if t or n.get("class", "").endswith("EditText"): yield t, b, n
def find(q):
    all_ = list(nodes()); return next((x for x in all_ if x[0] == q), None) or next((x for x in all_ if q.lower() in x[0].lower()), None)
def tap(x, y): sh("shell", "input", "tap", str(x), str(y)); time.sleep(.9)
W, H = map(int, re.findall(r"(\d+)x(\d+)", sh("shell", "wm", "size"))[-1])
for step in " ".join(sys.argv[1:]).split(" , "):
    cmd, _, arg = step.strip().partition(" ")
    if cmd in ("tap", "wait"):
        for _ in range(12 if cmd == "wait" else 5):
            f = find(arg)
            if f: break
            time.sleep(.6)
        if not f: print("NOT FOUND", arg, [t for t, *_ in nodes()]); sys.exit(1)
        if cmd == "tap": b = f[1]; tap((b[0] + b[2]) // 2, (b[1] + b[3]) // 2)
    elif cmd == "field": e = [x for x in nodes() if x[2].get("class", "").endswith("EditText")][int(arg)]; b = e[1]; tap((b[0] + b[2]) // 2, (b[1] + b[3]) // 2)
    elif cmd == "type": sh("shell", "input", "text", arg.replace(" ", "%s")); time.sleep(.5)
    elif cmd == "enter": sh("shell", "input", "keyevent", "66"); time.sleep(1.2)
    elif cmd == "back": sh("shell", "input", "keyevent", "4"); time.sleep(.9)
    elif cmd == "at": x, y = map(float, arg.split()); tap(int(W * x), int(H * y))
    elif cmd == "swipe": a = {"up": (.5, .8, .5, .3), "down": (.5, .3, .5, .8), "left": (.8, .5, .2, .5), "right": (.2, .5, .8, .5)}[arg]; sh("shell", "input", "swipe", *[str(int(v * (W, H)[i % 2])) for i, v in enumerate(a)], "250"); time.sleep(1)
    elif cmd == "sleep": time.sleep(float(arg))
    elif cmd == "see": print("|", " | ".join(t for t, *_ in nodes()))
    elif cmd == "shot": open(OUT + arg + ".png", "wb").write(sh("exec-out", "screencap", "-p", raw=True))
