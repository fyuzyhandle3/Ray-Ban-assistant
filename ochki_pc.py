"""Голосовой пульт для ПК: очки -> айфон -> Wi-Fi -> этот компьютер. Запуск: py ochki_pc.py"""
import ctypes
import hmac
import json
import os
import queue
import re
import secrets
import socket
import subprocess
import sys
import threading
import time
import tkinter as tk
import winsound
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tkinter import messagebox, ttk
from urllib.parse import quote_plus

PORT = 8765
# В собранном .exe __file__ указывает на временную папку, поэтому заметки и ключ храним рядом с .exe.
DIR = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
ICON = Path(__file__).resolve().parent / "icon.ico"
MAX_PHOTO = 30_000_000

# Свои сайты, игры и программы добавляй сюда: "что говоришь": "ссылка или путь к файлу"
OPEN = {
    "ютуб": "https://www.youtube.com",
    "музыку": "https://music.youtube.com",
    "почту": "https://mail.google.com",
    "дискорд": "discord://",
    "стим": "steam://open/main",
    "калькулятор": "calc.exe",
}

# слово: (код клавиши Windows, сколько раз нажать)
KEYS = {
    "пауза": (0xB3, 1), "продолжи": (0xB3, 1),
    "дальше": (0xB0, 1), "назад": (0xB1, 1),
    "громче": (0xAF, 5), "тише": (0xAE, 5), "без звука": (0xAD, 1),
}


def press(*codes):
    for code in codes:
        ctypes.windll.user32.keybd_event(code, 0, 0, 0)
    for code in reversed(codes):
        ctypes.windll.user32.keybd_event(code, 0, 2, 0)


def powershell(script, value):
    # Значение идёт через переменную среды, чтобы продиктованный текст не выполнился как код.
    subprocess.run(["powershell", "-NoProfile", "-STA", "-Command", "$ErrorActionPreference='Stop';" + script],
                   env={**os.environ, "OCHKI": value}, check=True, timeout=20,
                   creationflags=subprocess.CREATE_NO_WINDOW)


def ring():
    for _ in range(3):
        winsound.Beep(1000, 400)
    ctypes.windll.user32.MessageBoxW(0, "Время вышло!", "Таймер", 0x11040)  # поверх всех окон


def start_timer(text):
    units = {"сек": 1, "мин": 60, "час": 3600}
    found = re.findall(r"(\d+(?:[.,]\d+)?|\bна)\s+(сек|мин|час)", text)
    seconds = sum((1 if n == "на" else float(n.replace(",", "."))) * units[u] for n, u in found)
    if "полчаса" in text:
        seconds += 1800
    if not 0 < seconds <= 86400:
        return "Не понял время. Скажи, например: таймер на 20 минут"
    # shortcut: таймер пропадёт, если закрыть программу; хранить в файле, если понадобятся долгие
    timer = threading.Timer(seconds, ring)
    timer.daemon = True
    timer.start()
    return f"Таймер на {seconds / 60:g} мин" if seconds >= 60 else f"Таймер на {seconds:g} сек"


def command(text):
    text = " ".join(text.split()).strip(" .!?")
    low = text.lower()
    if low in KEYS:
        code, times = KEYS[low]
        for _ in range(times):
            press(code)
        return "Готово"
    if low.startswith("таймер"):
        return start_timer(low)
    if low in ("заблокируй", "заблокируй компьютер"):
        ctypes.windll.user32.LockWorkStation()
        return "Заблокировал"
    if low in ("выключи компьютер", "выключи комп"):
        subprocess.run(["shutdown", "/s", "/t", "60"], check=True, creationflags=subprocess.CREATE_NO_WINDOW)
        return "Выключу через минуту. Чтобы отменить, скажи: отмени"
    if low in ("отмени", "отмена"):
        cancelled = subprocess.run(["shutdown", "/a"], capture_output=True,
                                   creationflags=subprocess.CREATE_NO_WINDOW).returncode == 0
        return "Выключение отменено" if cancelled else "Выключение не запланировано"

    verb, _, rest = text.partition(" ")
    verb = verb.lower().strip(",:")
    if not rest:
        return f"Не знаю команду: {text}" if text else "Ничего не услышал"
    if verb == "найди":
        youtube = re.match(r"(?:на|в) (?:ютубе?|youtube) (.+)", rest, re.I)
        if youtube:
            os.startfile("https://www.youtube.com/results?search_query=" + quote_plus(youtube[1]))
        else:
            os.startfile("https://www.google.com/search?q=" + quote_plus(rest))
        return "Открыл поиск"
    if verb in ("открой", "включи", "запусти"):
        if rest.lower() not in OPEN:
            return f"Не знаю, как открыть: {rest}"
        os.startfile(OPEN[rest.lower()])
        return f"Открываю {rest}"
    if verb == "запиши":
        with open(DIR / "notes.txt", "a", encoding="utf-8") as notes:
            notes.write(f"{time.strftime('%Y-%m-%d %H:%M')}  {rest}\n")
        return "Записал"
    if verb == "напечатай":
        powershell("Set-Clipboard -Value $env:OCHKI", rest)
        press(0x11, 0x56)  # Ctrl+V
        return "Напечатал"
    return f"Не знаю команду: {text}"


def save_photo(data):
    if not data.startswith(b"\xff\xd8\xff"):
        raise ValueError("это не JPEG")
    folder = DIR / "photos"
    folder.mkdir(exist_ok=True)
    path = folder / f"{time.strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(2)}.jpg"
    path.write_bytes(data)
    powershell("Add-Type -AssemblyName System.Windows.Forms,System.Drawing;"
               "[Windows.Forms.Clipboard]::SetImage([Drawing.Image]::FromFile($env:OCHKI))", str(path))
    os.startfile(path)
    return "Фото на компьютере, вставляй через Ctrl+V"


PAGE = """<!doctype html><html lang="ru"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Пульт</title>
<style>
:root{color-scheme:light dark}
body{font:18px system-ui;max-width:480px;margin:auto;padding:16px}
#keys{display:grid;grid-template-columns:1fr 1fr;gap:10px}
button,input{font:inherit;padding:14px;width:100%;box-sizing:border-box}
form,label{display:block;margin-top:18px}
</style>
<h1>Пульт</h1><p id="status" role="status">Связь есть</p>
<div id="keys"></div>
<form><label>Команда<input id="text" autocomplete="off"></label><button>Отправить</button></form>
<label>Фото с очков<input id="photo" type="file" accept="image/*"></label>
<script>
const $ = id => document.getElementById(id);
async function send(path, body) {
  $("status").textContent = "Отправляю…";
  try { $("status").textContent = await (await fetch(path, {method: "POST", body})).text(); }
  catch { $("status").textContent = "Нет связи с компьютером"; }
}
const say = text => send("cmd", JSON.stringify({text}));
for (const text of ["Пауза", "Дальше", "Громче", "Тише", "Без звука", "Заблокируй"]) {
  const b = document.createElement("button");
  b.textContent = text; b.onclick = () => say(text); $("keys").append(b);
}
document.forms[0].onsubmit = e => { e.preventDefault(); say($("text").value); };
$("photo").onchange = async e => {
  const file = e.target.files[0];
  if (!file) return;
  try {
    // Через canvas: HEIC становится JPEG, а поворот снимка применяется сразу.
    const img = new Image();
    img.src = URL.createObjectURL(file);
    await img.decode();
    const k = Math.min(1, 4000 / Math.max(img.naturalWidth, img.naturalHeight));
    const c = document.createElement("canvas");
    c.width = img.naturalWidth * k; c.height = img.naturalHeight * k;
    c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
    URL.revokeObjectURL(img.src);
    await send("photo", await new Promise(done => c.toBlob(done, "image/jpeg", 0.92)));
  } catch { $("status").textContent = "Не смог прочитать фото"; }
  e.target.value = "";
};
</script></html>"""


class Handler(BaseHTTPRequestHandler):
    timeout = 30

    def reply(self, status, text, kind="text/plain"):
        body = text.encode()
        self.send_response(status)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(body)

    def route(self):
        """Часть адреса после ключа или None, если ключ неверный."""
        _, key, *rest = (self.path + "/").split("/", 2)
        return rest[0].strip("/") if hmac.compare_digest(key.encode(), self.server.key.encode()) else None

    def do_GET(self):
        if self.route() == "":
            self.reply(200, PAGE, "text/html")
        else:
            self.reply(404, "Не найдено")

    def do_POST(self):
        action = self.route()
        if action not in ("cmd", "photo"):
            return self.reply(404, "Не найдено")
        size = self.headers.get("Content-Length", "")
        if not size.isdecimal() or int(size) > (MAX_PHOTO if action == "photo" else 20_000):
            return self.reply(413, "Слишком большой запрос")
        data = self.rfile.read(int(size))
        try:
            text = "Фото" if action == "photo" else str(json.loads(data)["text"])
            answer = save_photo(data) if action == "photo" else command(text)
        except Exception as error:
            self.server.log.put(f"Ошибка: {error!r}")
            return self.reply(500, "Не получилось, подробности в окне на компьютере")
        self.server.log.put(f"{text} → {answer}")
        self.reply(200, answer)

    def log_message(self, *args):
        pass  # в стандартном журнале был бы виден ключ


class Server(ThreadingHTTPServer):
    allow_reuse_address = False  # иначе Windows даст запустить две копии на одном порту


def make_server(host, port, key):
    server = Server((host, port), Handler)
    server.key = key
    server.log = queue.SimpleQueue()
    return server


def load_key():
    key_file = DIR / "key.txt"
    if not key_file.exists():
        key_file.write_text(secrets.token_urlsafe(16))
    key = key_file.read_text().strip()
    if len(key) < 16:
        raise ValueError("key.txt испорчен: удали его и запусти программу снова")
    return key


def local_ip():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.connect(("192.0.2.1", 80))  # ничего не отправляет, только узнаёт свой адрес в сети
        return probe.getsockname()[0]


def show_window(server):
    root = tk.Tk()
    root.title("Пульт для очков")
    root.iconbitmap(ICON)
    root.minsize(560, 380)
    frame = ttk.Frame(root, padding=16)
    frame.pack(fill="both", expand=True)
    frame.columnconfigure(0, weight=1)
    frame.rowconfigure(5, weight=1)

    base = f"http://{server.server_address[0]}:{server.server_port}/{server.key}/"
    for row, (title, url) in enumerate((("Открой на айфоне в Safari", base),
                                        ("Адрес для приложения «Команды»", base + "cmd"))):
        ttk.Label(frame, text=title).grid(row=row * 2, column=0, sticky="w")
        field = ttk.Entry(frame)
        field.insert(0, url)
        field.configure(state="readonly")
        field.grid(row=row * 2 + 1, column=0, sticky="ew", pady=(2, 12))

        def copy(url=url):
            root.clipboard_clear()
            root.clipboard_append(url)

        ttk.Button(frame, text="Копировать", command=copy).grid(row=row * 2 + 1, column=1, padx=(8, 0), pady=(2, 12))
    ttk.Label(frame, text="Никому не показывай адреса: с ними можно управлять этим компьютером.").grid(
        row=4, column=0, columnspan=2, sticky="w")
    history = tk.Listbox(frame)
    history.grid(row=5, column=0, columnspan=2, sticky="nsew", pady=(12, 0))
    history.insert("end", "Жду команды с айфона…")

    def poll():  # tkinter можно трогать только из главного потока, поэтому сервер пишет в очередь
        while not server.log.empty():
            history.insert("end", time.strftime("%H:%M  ") + server.log.get())
            history.see("end")
        root.after(200, poll)

    poll()
    root.mainloop()


def main():
    ctypes.windll.shcore.SetProcessDpiAwareness(1)  # чёткий текст на экранах с масштабом
    try:
        server = make_server(local_ip(), PORT, load_key())
    except (OSError, ValueError) as error:
        tk.Tk().withdraw()
        messagebox.showerror("Пульт для очков", f"Не удалось запустить. Возможно, программа уже открыта "
                                                f"или нет сети.\n\n{error}")
        return
    threading.Thread(target=server.serve_forever, daemon=True).start()
    show_window(server)


if __name__ == "__main__":
    main()
