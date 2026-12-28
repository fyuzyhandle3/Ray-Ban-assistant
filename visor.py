# /// script
# requires-python = ">=3.12"
# dependencies = ["segno==1.6.6"]
# ///
"""Голосовой пульт для ПК: очки -> айфон -> Wi-Fi -> этот компьютер. Запуск: uv run visor.py"""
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
from ctypes import wintypes
import winsound
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tkinter import messagebox
from urllib.parse import quote_plus

import segno

PORT = 8765
# В собранном .exe __file__ указывает на временную папку, поэтому заметки и ключ храним рядом с .exe.
DIR = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
ICON = Path(__file__).resolve().parent / "visor.ico"
MAX_MEDIA = 2_000_000_000  # видео
BLACK, WHITE, GREY, RED = "#0b0b0b", "#f4f1ec", "#a09c96", "#c8101a"

# Кнопки «Открыть» и слова для голоса. "что говоришь": "ссылка, путь или имя ярлыка из меню «Пуск» или с рабочего стола"
OPEN = {
    "ютуб": "https://www.youtube.com",
    "музыку": "https://music.youtube.com",
    "браузер": "Google Chrome",
    "дискорд": "Discord",
    "стим": "Steam",
    "контру": "Counter-Strike 2",
    "доту": "Dota 2",
    "валорант": "VALORANT",
    "фортнайт": "Fortnite",
    "роблокс": "Roblox Player",
    "почту": "https://mail.google.com",
    "фото": str(DIR / "photos"),
}
START_MENU = r"Microsoft\Windows\Start Menu"
SHORTCUTS = [  # (папка, шаблон): рабочий стол без вложенных папок, меню «Пуск» целиком
    (Path.home() / "Desktop", "*"), (Path(os.environ["PUBLIC"]) / "Desktop", "*"),
    (Path(os.environ["APPDATA"]) / START_MENU, "**/*"), (Path(os.environ["PROGRAMDATA"]) / START_MENU, "**/*"),
]

# слово: (код клавиши Windows, сколько раз нажать)
KEYS = {
    "пауза": (0xB3, 1), "продолжи": (0xB3, 1),
    "дальше": (0xB0, 1), "назад": (0xB1, 1),
    "громче": (0xAF, 5), "тише": (0xAE, 5), "без звука": (0xAD, 1),
}

# команда: её номер внутри Chromium (chrome/app/chrome_command_ids.h)
# shortcut: только браузеры на Chromium, для Firefox понадобятся сочетания клавиш
TABS = {
    "закрой вкладку": 34015, "верни вкладку": 34028,
    "предыдущая вкладка": 34017, "следующая вкладка": 34016,
    "новая вкладка": 34014, "обнови страницу": 33002,
}
BROWSERS = ("chrome.exe", "msedge.exe", "opera.exe", "browser.exe", "brave.exe")


def press(*codes):
    for code in codes:
        ctypes.windll.user32.keybd_event(code, 0, 0, 0)
    for code in reversed(codes):
        ctypes.windll.user32.keybd_event(code, 0, 2, 0)


def program(window):
    pid = wintypes.DWORD()
    ctypes.windll.user32.GetWindowThreadProcessId(window, ctypes.byref(pid))
    process = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
    path, size = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
    ctypes.windll.kernel32.QueryFullProcessImageNameW(process, 0, path, ctypes.byref(size))
    ctypes.windll.kernel32.CloseHandle(process)
    return os.path.basename(path.value).lower()


def browser_window():
    """Верхнее несвёрнутое окно браузера или None."""
    user32, windows = ctypes.windll.user32, []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(window, _):  # Windows перечисляет окна сверху вниз
        if (user32.IsWindowVisible(window) and not user32.IsIconic(window) and user32.GetWindowTextLengthW(window)
                and program(window) in BROWSERS):
            windows.append(window)
        return not windows

    user32.EnumWindows(visit, 0)
    return windows[0] if windows else None


def powershell(script, value):
    # Значение идёт через переменную среды, чтобы продиктованный текст не выполнился как код.
    subprocess.run(["powershell", "-NoProfile", "-STA", "-Command", "$ErrorActionPreference='Stop';" + script],
                   env={**os.environ, "VISOR": value}, check=True, timeout=20,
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


def find_shortcut(name):
    """Ярлык с таким именем, а если его нет, то первый, чьё имя с этого начинается."""
    name = name.casefold()
    found = [path for folder, pattern in SHORTCUTS for path in folder.glob(pattern)
             if path.suffix.lower() in (".lnk", ".url") and path.stem.casefold().startswith(name)]
    return min(found, key=lambda path: path.stem.casefold() != name, default=None)


def site_url(name):
    """Адрес сайта из продиктованного имени («chess точка ком») или None. Только https и только домен."""
    name = re.sub(r"\s*(?:\.|\bточка\b)\s*", ".", name.lower())
    name = re.sub(r"\.ком$", ".com", re.sub(r"\.ру$", ".ru", name))
    return "https://" + name if re.fullmatch(r"(?:[a-zа-яё0-9-]+\.)+[a-zа-яё]{2,}", name) else None


def command(text):
    text = " ".join(text.split()).strip(" .!?")
    low = text.lower()
    if low in KEYS:
        code, times = KEYS[low]
        for _ in range(times):
            press(code)
        return "Готово"
    said = re.sub(r"\b(?:эту|текущую) ", "", low)
    said = re.sub(r"^(?:открой|создай) (?:(?:новую|пустую|ещё одну|еще одну) )?вкладку(?: в браузере)?$", "новая вкладка", said)
    said = re.sub(r"^(?:(?:открой|включи|переключи на) )?(следующ|предыдущ)ую вкладку", r"\1ая вкладка", said)
    tab = next((name for name in TABS if said.startswith(name)), None)
    if tab:
        window = browser_window()
        if not window:
            return "Не нашёл открытый браузер"
        # WM_SYSCOMMAND прямо окну: активное окно не меняется, и клавиши не попадут в игру.
        ctypes.windll.user32.PostMessageW(window, 0x112, TABS[tab], 0)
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
        name = " ".join(re.sub(r"\b(?:в браузере|сайт|(?:новую )?вкладку)\b", "", rest, flags=re.I).split())
        if not name:
            name = "браузер"
        # Прямые пути и ссылки берём только из OPEN, а не из присланного текста.
        target = OPEN.get(name.lower(), "")
        if "\\" not in target and "://" not in target:
            target = find_shortcut(target or name) or site_url(name)
        if not target and name != rest:  # просили сайт, но адрес не разобрать: «открой сайт чесс»
            os.startfile("https://www.google.com/search?q=" + quote_plus(name))
            return f"Не понял адрес, ищу {name}"
        if not target:
            return f"Не нашёл на компьютере: {name}"
        os.startfile(target)
        return f"Открываю {name}"
    if verb == "запиши":
        with open(DIR / "notes.txt", "a", encoding="utf-8") as notes:
            notes.write(f"{time.strftime('%Y-%m-%d %H:%M')}  {rest}\n")
        return "Записал"
    if verb == "напечатай":
        powershell("Set-Clipboard -Value $env:VISOR", rest)
        press(0x11, 0x56)  # Ctrl+V
        return "Напечатал"
    return f"Не знаю команду: {text}"


def media_type(head):
    if head.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if head.startswith(b"\x89PNG"):
        return ".png"
    if head[4:8] == b"ftyp":
        if head[8:12] in (b"heic", b"heix", b"mif1", b"msf1"):
            return ".heic"
        return ".mov" if head[8:12] == b"qt  " else ".mp4"
    raise ValueError("это не фото и не видео")


def save_media(stream, size, show):
    folder = DIR / "photos"
    folder.mkdir(exist_ok=True)
    part = folder / f"{time.strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(2)}.part"
    try:
        with open(part, "wb") as out:
            while size:
                chunk = stream.read(min(size, 1 << 20))
                if not chunk:
                    raise ConnectionError("передача оборвалась")
                out.write(chunk)
                size -= len(chunk)
        with open(part, "rb") as saved:
            path = part.with_suffix(media_type(saved.read(12)))
        part.rename(path)
    finally:
        part.unlink(missing_ok=True)
    if path.suffix in (".mov", ".mp4"):
        return "Видео сохранено на компьютер"
    if path.suffix == ".heic":
        return "Фото сохранено на компьютер"
    if not show:
        return "Фото сохранено на компьютер"
    try:
        powershell("Add-Type -AssemblyName System.Windows.Forms,System.Drawing;"
                   "[Windows.Forms.Clipboard]::SetImage([Drawing.Image]::FromFile($env:VISOR))", str(path))
        os.startfile(path)
    except (OSError, subprocess.SubprocessError):  # снимок уже на диске, поэтому это не провал
        return "Фото сохранено на компьютер, но не скопировалось"
    return "Фото сохранено на компьютер, вставляй через Ctrl+V"


PAGE = """<!doctype html><html lang="ru"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>VISOR</title>
<style>
:root{color-scheme:dark}
*{box-sizing:border-box;border-radius:0}
body{margin:0 auto;max-width:480px;background:#0b0b0b;color:#f4f1ec;font:18px "Avenir Next",Bahnschrift,sans-serif}
header{background:#c8101a;padding:max(20px,env(safe-area-inset-top)) 20px 14px}
h1{margin:0;font:700 76px/.85 "DIN Condensed","Bahnschrift Condensed",Impact,sans-serif}
#status{margin:10px 0 0}
h2{margin:0;padding:24px 20px 10px;font-size:18px;font-weight:400;color:#a09c96}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:1px;background:#383634;border:solid #383634;border-width:1px 0}
#keys{border-top:0}
.grid button{background:#0b0b0b;color:inherit;min-height:76px;padding:0 20px;text-align:left}
.grid button:active{background:#c8101a}
.shoot{position:relative;display:block;margin:0 20px 10px;padding:18px 20px;background:#c8101a;color:#f4f1ec}
.shoot input{position:absolute;inset:0;height:100%;margin:0;opacity:0}
.shoot:focus-within{outline:3px solid #f4f1ec;outline-offset:-3px}
button,input{font:inherit;border:0;-webkit-appearance:none;appearance:none}
form,.field{display:block;padding:22px 20px 0}
label{color:#a09c96}
input{display:block;width:100%;margin-top:6px;padding:12px 0;background:none;color:#f4f1ec;border-bottom:2px solid #f4f1ec}
form button{font:inherit;background:#c8101a;color:#f4f1ec;border:0;padding:14px 20px}
form button{width:100%;margin-top:14px;text-align:left}
#url{font-size:16px;border-color:#383634}
:focus-visible{outline:3px solid #f4f1ec;outline-offset:-3px}
</style>
<header><h1>VISOR</h1><p id="status" role="status">Связь есть</p></header>
<div id="keys" class="grid"></div>
<h2>Снять и сохранить на компьютер</h2>
<label class="shoot">Снять фото<input type="file" accept="image/*" capture="environment"></label>
<label class="shoot">Снять видео<input type="file" accept="video/*" capture="environment"></label>
<label class="shoot">Отправить снимки с очков<input type="file" accept="image/*,video/*" multiple></label>
<h2>Браузер</h2><div id="tabs" class="grid"></div>
<h2>Открыть на компьютере</h2><div id="open" class="grid"></div>
<form><label>Команда<input id="text" autocomplete="off"></label><button>Отправить</button></form>
<label class="field">Адрес для «Команд»: выдели и скопируй<input id="url" readonly></label>
<script>
const $ = id => document.getElementById(id);
$("url").value = location.href + "cmd";
async function send(path, body) {
  $("status").textContent = "Отправляю…";
  try {
    const answer = await fetch(path, {method: "POST", body});
    $("status").textContent = await answer.text();
    return answer.ok;
  } catch { $("status").textContent = "Нет связи с компьютером"; }
}
const say = text => send("cmd", JSON.stringify({text}));
function button(box, label, text) {
  const b = document.createElement("button");
  b.textContent = label; b.onclick = () => say(text); $(box).append(b);
}
for (const text of ["Пауза", "Без звука", "Назад", "Дальше", "Тише", "Громче"]) button("keys", text, text);
for (const text of TAB_NAMES) button("tabs", text[0].toUpperCase() + text.slice(1), text);
for (const name of OPEN_NAMES) button("open", name[0].toUpperCase() + name.slice(1), "Открой " + name);
document.forms[0].onsubmit = e => { e.preventDefault(); say($("text").value); };
async function shoot(e) {
  const files = [...e.target.files];
  scrollTo(0, 0);  // статус вверху страницы
  let saved = 0;
  for (const file of files) if (await sendFile(files.length > 1 ? "save" : "photo", file)) saved++;
  if (files.length > 1) $("status").textContent = `Сохранено на компьютер: ${saved} из ${files.length}`;
  e.target.value = "";
}
async function sendFile(path, file) {
  try {
    if (file.type.startsWith("video/")) return await send(path, file);
    // Через canvas: HEIC становится JPEG, а поворот снимка применяется сразу.
    const img = new Image();
    img.src = URL.createObjectURL(file);
    await img.decode();
    const k = Math.min(1, 4000 / Math.max(img.naturalWidth, img.naturalHeight));
    const c = document.createElement("canvas");
    c.width = img.naturalWidth * k; c.height = img.naturalHeight * k;
    c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
    URL.revokeObjectURL(img.src);
    return await send(path, await new Promise(done => c.toBlob(done, "image/jpeg", 0.92)));
  } catch { $("status").textContent = "Не смог прочитать файл"; }
}
for (const input of document.querySelectorAll(".shoot input")) input.onchange = shoot;
</script></html>""".replace("OPEN_NAMES", json.dumps(list(OPEN), ensure_ascii=False)).replace(
    "TAB_NAMES", json.dumps(list(TABS), ensure_ascii=False))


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
        if action not in ("cmd", "photo", "save"):  # save: сохранить, но не открывать на экране
            return self.reply(404, "Не найдено")
        size = self.headers.get("Content-Length", "")
        if not size.isdecimal() or int(size) > (20_000 if action == "cmd" else MAX_MEDIA):
            return self.reply(413, "Слишком большой запрос")
        try:
            if action != "cmd":
                text, answer = "Съёмка", save_media(self.rfile, int(size), show=action == "photo")
            else:
                text = str(json.loads(self.rfile.read(int(size)))["text"])
                answer = command(text)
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


def draw_qr(parent, url, module):
    rows = list(segno.make(url, micro=False).matrix_iter(border=4))
    canvas = tk.Canvas(parent, width=len(rows) * module, height=len(rows) * module, bg="white", highlightthickness=0)
    for y, row in enumerate(rows):
        for x, dark in enumerate(row):
            if dark:
                canvas.create_rectangle(x * module, y * module, (x + 1) * module, (y + 1) * module,
                                        fill="black", width=0)
    return canvas


def show_window(server):
    root = tk.Tk()
    root.title("VISOR")
    root.iconbitmap(ICON)
    root.configure(bg=BLACK)
    root.option_add("*Font", ("Bahnschrift", 11))
    px = root.winfo_fpixels("1i") / 96  # масштаб экрана
    gap = round(24 * px)
    base = f"http://{server.server_address[0]}:{server.server_port}/{server.key}/"

    left = tk.Frame(root, bg=RED, padx=gap, pady=gap)
    left.pack(side="left", fill="y")
    tk.Label(left, text="VISOR", bg=RED, fg=WHITE, font=("Bahnschrift Condensed", 72, "bold")).pack(anchor="w")
    tk.Label(left, text="Наведи камеру айфона", bg=RED, fg=WHITE).pack(side="bottom", anchor="w", pady=(gap // 2, 0))
    draw_qr(left, base, round(7 * px)).pack(side="bottom")

    right = tk.Frame(root, bg=BLACK, padx=gap, pady=gap)
    right.pack(side="left", fill="both", expand=True)
    right.columnconfigure(0, weight=1)
    right.rowconfigure(4, weight=1)
    for row, (title, url) in enumerate((("Пульт в Safari", base), ("Голос через «Команды»", base + "cmd"))):
        tk.Label(right, text=title, bg=BLACK, fg=GREY).grid(row=row * 2, column=0, sticky="w")
        field = tk.Entry(right, width=44, relief="flat", bd=0, fg=WHITE, readonlybackground=BLACK,
                         highlightthickness=1, highlightbackground=BLACK, highlightcolor=WHITE)
        field.insert(0, url)
        field.configure(state="readonly")
        field.grid(row=row * 2 + 1, column=0, sticky="ew", pady=(0, gap))

        def copy(url=url):
            root.clipboard_clear()
            root.clipboard_append(url)

        tk.Button(right, text="Копировать", command=copy, relief="flat", bd=0, bg=RED, fg=WHITE, padx=gap // 2,
                  activebackground=WHITE, activeforeground=BLACK, highlightthickness=0).grid(
            row=row * 2 + 1, column=1, padx=(gap // 2, 0), pady=(0, gap))
    history = tk.Listbox(right, bg=BLACK, fg=WHITE, relief="flat", bd=0, activestyle="none", selectbackground=RED,
                         selectforeground=WHITE, highlightthickness=1, highlightbackground=BLACK, highlightcolor=WHITE)
    history.grid(row=4, column=0, columnspan=2, sticky="nsew")
    history.insert("end", "Жду команды с айфона")
    tk.Label(right, text="Не показывай QR-код и адреса: с ними можно управлять этим компьютером.",
             bg=BLACK, fg=GREY).grid(row=5, column=0, columnspan=2, sticky="w", pady=(gap // 2, 0))

    root.update()
    root.minsize(root.winfo_reqwidth(), root.winfo_reqheight())
    dark = ctypes.c_int(1)  # тёмная рамка окна, атрибут DWMWA_USE_IMMERSIVE_DARK_MODE
    ctypes.windll.dwmapi.DwmSetWindowAttribute(
        ctypes.c_void_p(ctypes.windll.user32.GetParent(root.winfo_id())), 20, ctypes.byref(dark), 4)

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
        (DIR / "photos").mkdir(exist_ok=True)
        server = make_server(local_ip(), PORT, load_key())
    except (OSError, ValueError) as error:
        tk.Tk().withdraw()
        messagebox.showerror("VISOR", f"Не удалось запустить. Возможно, программа уже открыта "
                                                f"или нет сети.\n\n{error}")
        return
    threading.Thread(target=server.serve_forever, daemon=True).start()
    show_window(server)


if __name__ == "__main__":
    main()
