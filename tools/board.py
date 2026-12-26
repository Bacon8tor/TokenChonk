"""Talk to the board directly over USB: hello, states and frame buffer screenshots.

python tools/board.py COM5 hello
python tools/board.py COM5 shots OUTDIR name:mood:used_k:full_k[:agents[:delay[:hour]]] ...
"""
import base64, json, struct, sys, time
import serial
from PIL import Image


def open_port(port):
    s = serial.Serial()
    s.port, s.baudrate, s.timeout = port, 115200, 2
    s.dtr = s.rts = False
    s.open()
    return s


def send(port, **msg):
    port.write((json.dumps(msg) + "\n").encode())


def ask(s, want, tries=8, **msg):
    for _ in range(tries):
        send(s, **msg)
        end = time.time() + 1
        while time.time() < end:
            line = s.readline().decode(errors="replace").strip()
            if f'"t":"{want}"' in line:
                return json.loads(line)
            if line and "ack" not in line:
                print("board:", line, file=sys.stderr)
    raise SystemExit("board did not answer")


def shot(s, path):
    s.reset_input_buffer()
    send(s, t="shot")
    while not (head := s.readline()).startswith(b"#SHOT"):
        pass
    w, h = map(int, head.split()[1:3])
    img = Image.new("RGB", (w, h))
    out = []
    for _ in range(h):
        raw = base64.b64decode(s.readline().strip())
        row = []
        for n, c in struct.iter_unpack("<HH", raw):
            r, g, b = c >> 11, (c >> 5) & 63, c & 31
            row += [(r * 255 // 31, g * 255 // 63, b * 255 // 31)] * n
        out += (row + [(255, 0, 255)] * w)[:w]
    img.putdata(out)
    img.save(path)


if __name__ == "__main__":
    s = open_port(sys.argv[1])
    print(json.dumps(ask(s, "hello", t="hi")))
    if sys.argv[2] == "shots":
        out, files = sys.argv[3], []
        for spec in sys.argv[4:]:
            f = spec.split(":")
            msg = dict(t="state", s=f[1], l=f[0], d="main.cpp", p="tamaclaude-clone", c=int(f[2]) * 1000,
                       m=int(f[3]) * 1000, n=1, a=int(f[4]) if len(f) > 4 else 0)
            if len(f) > 6:
                msg["w"] = 1798156800 + int(float(f[6]) * 3600)  # Fri 25 Dec 2026
            send(s, **msg)
            time.sleep(float(f[5]) if len(f) > 5 else 1.2)
            path = f"{out}/{f[0]}.png"
            shot(s, path)
            files.append(path)
        cols = 3
        w, h = Image.open(files[0]).size
        sheet = Image.new("RGB", (w * cols, h * -(-len(files) // cols)))
        for i, p in enumerate(files):
            sheet.paste(Image.open(p), (w * (i % cols), h * (i // cols)))
        sheet.save(f"{out}/sheet.png")
        print(json.dumps(ask(s, "hello", t="hi")))
