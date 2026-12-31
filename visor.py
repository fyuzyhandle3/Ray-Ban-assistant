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
from difflib import SequenceMatcher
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


def phrases(table):
    """{что сделать: "фраза, фраза"} -> {фраза: что сделать}. Фразы пишем строчными и без «ё»."""
    return {phrase: action for action, line in table.items() for phrase in line.split(", ")}


# Кнопки на телефоне. раздел: {группа: "подпись=команда"}. Остальные команды находит поиск, в нём есть всё
PANELS = {
    "Пульт": {  # порядок важен: по нему страница раскладывает кнопки разного размера
        "": "−10 сек=назад на 10 секунд, Пауза=пауза, +10 сек=вперед на 10 секунд, Тише=тише, Без звука=без звука, "
            "Громче=громче, Пропустить рекламу=пропусти рекламу, Во весь экран=во весь экран, Обратно=обратно, "
            "Субтитры=субтитры, Следующее видео=следующее видео",
    },
    "Окна": {
        "Активное окно": "Свернуть=сверни окно, Развернуть=разверни окно, Другое окно=другое окно",
        "Перенести окно": "На второй монитор=на второй монитор, На главный монитор=на главный монитор",
        "Все окна": "Свернуть все=сверни все, Вернуть все=верни окна, Скриншот=скриншот",
    },
    "Браузер": {
        "Вкладки": "Предыдущая=предыдущая вкладка, Новая=новая вкладка, Следующая=следующая вкладка, "
                   "Закрыть=закрой вкладку, Вернуть=верни вкладку, Инкогнито=инкогнито",
        "Страница": "Назад=вернись назад, Обновить=обнови страницу, Вперёд=страница вперед, Вверх=листай вверх, "
                    "Вниз=листай вниз, История=история, Мельче=уменьши, Крупнее=увеличь, Закладки=закладки",
    },
    "Открыть": {
        "Режимы": "Кино=режим кино, Игры=игровой режим",
        "Сайты": "Ютуб=открой ютуб, Музыка=открой музыку, Chess.com=открой chess.com, Твич=открой твич, "
                 "Телеграм=открой телеграм, Почта=открой почту",
        "Программы": "Браузер=открой браузер, Дискорд=открой дискорд, Стим=открой стим, Фейсит=открой фейсит, "
                     "Блокнот=открой блокнот, Калькулятор=открой калькулятор",
        "Игры": "Контра=открой контру, Дота=открой доту, Валорант=открой валорант, Фортнайт=открой фортнайт, "
                "Роблокс=открой роблокс, ГТА=открой гта",
        "Компьютер": "Проводник=открой проводник, Загрузки=открой загрузки, Снимки=открой фото, "
                     "Настройки=открой настройки, Диспетчер=открой диспетчер задач, Корзина=открой корзину",
    },
}
PANELS = {title: {group: [item.split("=") for item in line.split(", ")] for group, line in groups.items()}
          for title, groups in PANELS.items()}

# "имя ярлыка, программа .exe, путь или адрес Windows": "что говоришь"
APPS = phrases({
    "Google Chrome": "браузер, хром, chrome, гугл хром, google chrome",
    "Microsoft Edge": "эдж, edge, майкрософт эдж",
    "Discord": "дискорд, discord",
    "Telegram": "телеграм, телеграмм, телегу, telegram",
    "WhatsApp": "ватсап, вацап, whatsapp",
    "Zoom Workplace": "зум, zoom",
    "Spotify": "спотифай, spotify",
    "Steam": "стим, steam",
    "Epic Games Launcher": "эпик, эпик геймс, epic games",
    "EA": "еа, иэй, ea, origin",
    "Ubisoft Connect": "юбисофт, ubisoft",
    "Riot Client": "райот, риот, riot",
    "Rockstar Games Launcher": "рокстар, rockstar",
    "Counter-Strike 2": "контру, контра, кс, кс 2, кс2, cs, cs 2, cs2, каэс, контр страйк, counter strike",
    "Dota 2": "доту, дота, доту 2, dota, dota 2",
    "VALORANT": "валорант, валик, valorant",
    "Fortnite": "фортнайт, форточку, fortnite",
    "Roblox Player": "роблокс, roblox",
    "Roblox Studio": "роблокс студио, роблокс студию, roblox studio",
    "FACEIT": "фейсит, фэйсит, faceit",
    "FACEIT AC": "античит, фейсит античит, faceit ac",
    "PUBG BATTLEGROUNDS": "пубг, пабг, pubg",
    "Grand Theft Auto V": "гта, гта 5, gta, gta 5",
    "Forza Horizon": "форзу, форза, forza",
    "TLauncher": "майнкрафт, minecraft, тлаунчер",
    "Soundpad": "саундпад, soundpad",
    "Wallpaper Engine": "обои, wallpaper engine",
    "Blender": "блендер, blender",
    "PyCharm": "пайчарм, pycharm",
    "Visual Studio Code": "вс код, vs code, visual studio code, редактор кода",
    "NVIDIA App": "нвидиа, nvidia",
    "MSI Afterburner": "афтербернер, afterburner",
    "Razer Synapse": "рейзер, razer",
    "explorer.exe": "проводник, explorer, папки, файлы",
    "notepad.exe": "блокнот, notepad",
    "calc.exe": "калькулятор",
    "mspaint.exe": "паинт, пейнт, paint",
    "taskmgr.exe": "диспетчер задач, диспетчер",
    "control.exe": "панель управления",
    "osk.exe": "экранную клавиатуру",
    "shell:MyComputerFolder": "мой компьютер, этот компьютер, диски",
    "shell:Downloads": "загрузки, скачанное",
    "shell:Personal": "документы, мои документы",
    "shell:My Pictures": "картинки, изображения",
    "shell:Screenshots": "скриншоты",
    "shell:My Video": "видео",
    "shell:RecycleBinFolder": "корзину, корзина, мусорку, мусор",
    str(DIR / "photos"): "фото, фотки, снимки, снимки с очков",
    "ms-settings:": "настройки, параметры, настройки компьютера",
    "ms-settings:sound": "настройки звука",
    "ms-settings:display": "настройки экрана",
    "ms-settings:network": "настройки интернета, настройки сети",
    "ms-settings:appsfeatures": "установленные программы",
    "ms-settings:windowsupdate": "обновления, обновления windows",
})
# Сайты: их же открывает «сайт …», «вкладку …» и «… в браузере», даже если есть такая программа
SITES = phrases({
    "www.youtube.com": "ютуб, ютюб, youtube",
    "www.youtube.com/feed/subscriptions": "подписки",
    "music.youtube.com": "музыку, музыка, ютуб музыку, youtube music",
    "www.google.com": "гугл, google",
    "ya.ru": "яндекс, yandex",
    "mail.google.com": "почту, почта, гмейл, джимейл, gmail",
    "drive.google.com": "гугл диск, google диск, google drive",
    "docs.google.com": "гугл документы, google документы, google docs",
    "sheets.google.com": "гугл таблицы, google таблицы",
    "calendar.google.com": "календарь, гугл календарь",
    "photos.google.com": "гугл фото, google фото",
    "translate.google.com": "переводчик, гугл переводчик",
    "www.google.com/maps": "карты, карту, гугл карты, google maps",
    "chess.com": "чесс, чес, chess, шахматы",
    "lichess.org": "личес, личесс, lichess",
    "www.faceit.com": "фейсит, фэйсит, faceit",
    "store.steampowered.com": "стим, steam, магазин стим",
    "www.hltv.org": "хлтв, hltv",
    "www.twitch.tv": "твич, twitch",
    "kick.com": "кик, kick",
    "discord.com/app": "дискорд, discord",
    "web.telegram.org": "телеграм, телеграма, телеграмма, телеграмм, телегу, telegram",
    "web.whatsapp.com": "ватсап, вацап, whatsapp",
    "vk.com": "вк, вконтакте, контакт, vk",
    "www.instagram.com": "инстаграм, инстаграмм, инсту, instagram",
    "www.tiktok.com": "тикток, тик ток, tiktok",
    "x.com": "твиттер, икс, twitter",
    "www.facebook.com": "фейсбук, facebook",
    "www.reddit.com": "реддит, reddit",
    "www.pinterest.com": "пинтерест, pinterest",
    "www.netflix.com": "нетфликс, netflix",
    "www.kinopoisk.ru": "кинопоиск",
    "open.spotify.com": "спотифай, spotify",
    "soundcloud.com": "саундклауд, soundcloud",
    "www.roblox.com": "роблокс, roblox",
    "create.roblox.com": "роблокс креатор",
    "github.com": "гитхаб, гит хаб, github",
    "stackoverflow.com": "стак оверфлоу, stack overflow",
    "chatgpt.com": "чат гпт, чат джипити, chatgpt, chat gpt",
    "claude.ai": "клод, claude",
    "gemini.google.com": "гемини, джемини, gemini",
    "ru.wikipedia.org": "википедию, википедия, вики, wikipedia",
    "www.amazon.com": "амазон, amazon",
    "www.aliexpress.com": "алиэкспресс, али, aliexpress",
    "www.speedtest.net": "спидтест, скорость интернета, speedtest",
    "www.google.com/search?q=погода": "погоду, погода",
    "www.google.com/search?q=курс+доллара": "курс доллара, курс валют",
    "news.google.com": "новости",
})
# Где искать: «найди на ютубе …». Начало слова, чтобы подошёл любой падеж
SEARCH = {
    "https://www.youtube.com/results?search_query=": ("ютуб", "ютюб", "youtube"),
    "https://www.google.com/search?tbm=isch&q=": ("картинк",),
    "https://www.google.com/maps/search/": ("карт",),
    "https://www.google.com/search?q=": ("гугл", "google", "интернет"),
    "https://ru.wikipedia.org/w/index.php?search=": ("вики", "wiki"),
    "https://www.twitch.tv/search?term=": ("твич", "twitch"),
    "https://store.steampowered.com/search/?term=": ("стим", "steam"),
}
SKIP_AD = ("пропусти рекламу", "пропусти", "скипни рекламу", "скипни", "скип", "убери рекламу", "промотай рекламу",
           "выключи рекламу", "реклама")

# Режим: несколько команд одной фразой. "команда и команда": "что говоришь"
MODES = phrases({
    "сверни все и открой ютуб и громкость 50": "режим кино, включи режим кино, киношный режим, кино, включи кино, смотреть кино, посмотреть кино, киношку",
    "открой дискорд и открой стим": "игровой режим, включи игровой режим, режим игры, играть, пора играть, будем играть",
})

# Слова, которые значат одно и то же, когда с них начинается команда
VERBS = phrases({
    "открой": "открой, открыть, открывай, откройте, запусти, запустить, запускай, включи, включить, включай, вруби, "
              "зайди, зайти, перейди, перейти, покажи, показать, посмотреть, посмотрим, поиграть, поиграем, послушать, погнали",
    "закрой": "закрой, закрыть, закрывай, закройте, выключи, выключить, выруби",
    "найди": "найди, найти, поищи, загугли, погугли",
    "запиши": "запиши, записать, запомни",
    "напечатай": "напечатай, напечатать, напиши, написать",
    "переведи": "переведи, перевести",
    "напомни": "напомни, напомнить",
})
# Синонимы для угадывания: слово, которое так начинается, считаем словом слева
SAME = {
    "видео": ("ролик", "видос", "фильм", "сери", "клип"),
    "полный": ("весь", "всего", "цел", "полн", "фулскрин"),
    "звук": ("громкост",),
    "громче": ("погромч",),
    "тише": ("потиш",),
    "увеличь": ("увелич", "прибав", "добав", "подним", "повыс", "больш", "побольш", "крупн", "покрупн", "приблиз"),
    "уменьши": ("уменьш", "убав", "сниз", "опуст", "пониз", "меньш", "поменьш", "маленьк", "мельч", "помельч", "отдали"),
    "выйди": ("выйт", "выход"),
    "разверни": ("развер", "раскр", "растян"),
    "сверни": ("сверн", "спряч", "скрой", "скрыт"),
    "пропусти": ("пропус", "скип", "проскоч"),
    "пауза": ("пауз", "останов", "приостанов", "стоп", "тормоз", "притормоз"),
    "продолжи": ("продолж", "возобнов", "играй", "воспроизв"),
    "предыдущий": ("предыдущ", "прошл"),
    "следующий": ("следующ", "следущ", "след"),
    "верни": ("верн", "восстанов"),
    "субтитры": ("субтитр", "сабы", "титр"),
    "вверх": ("выше", "повыше", "наверх"),
    "вниз": ("ниже", "пониже"),
    "листай": ("листа", "пролист", "полист", "прокру", "скрол", "проскрол", "крути"),
    "новый": ("новая", "новую", "новой", "новое"),
    "скриншот": ("скрин", "заскрин"),
    "вкладка": ("вкладк", "вкладоч"),
    "обнови": ("обнов",),
    "окно": ("окош",),
}
SAME = {start: word for word, starts in SAME.items() for start in starts}
NUMBERS = {word: number for number, word in enumerate(
    "ноль один два три четыре пять шесть семь восемь девять десять одиннадцать двенадцать тринадцать четырнадцать "
    "пятнадцать шестнадцать семнадцать восемнадцать девятнадцать".split())}
NUMBERS |= {word: 10 * ten for ten, word in enumerate(
    "двадцать тридцать сорок пятьдесят шестьдесят семьдесят восемьдесят девяносто сто".split(), 2)}
NUMBERS |= {"одну": 1, "одна": 1, "две": 2, "пару": 2, "полтора": 1.5, "полторы": 1.5}

FILLER = r"(?:сири|привет|визор|эй|ну|давай|слушай|пожалуйста|короче|типа|блин|плиз|можешь|можно|хочу|я|надо|нужно|нужен|нужна|мне|а|так|ок|окей|сначала|потом|затем)"
FREE_TEXT = ("запиши", "напечатай", "найди", "переведи", "напомни")  # после них идёт любой текст, его не делим и не меняем
# Перед числом не делим: «таймер на 1 час и 20 минут»
NEXT = r"(?:[,;.]?\s(?:(?:и|а)\s)?(?:потом|затем|после этого)\s|[,;.]?\s(?:и|а также)\s|[,;.]\s)(?!\d|котор)"
MOVE = (r"(?:(?:перенеси|перенести|перемести|переместить|перекинь|передвинь|перетащи|закинь|отправь|поставь)"
        r"(?: (.+?))? )?на (перв|главн|основн|втор|друг|сосед|лев|прав)\w* (?:мон|экран|диспле)\w*(?: (.+))?")
STOP = set("в во на и с со к из до мне ну давай пожалуйста сделай поставь можешь хочу надо чтобы "
           "сейчас быстро там тут мой мою мои сайт программу приложение игру папку "
           "бы же ли уже плиз чуть немного чуточку короче типа блин этот эта эту это этого нам себе сделать поставить "
           "прошу где теперь нужно я визор сири".split())

START_MENU = r"Microsoft\Windows\Start Menu"
SHORTCUTS = [  # (папка, шаблон): рабочий стол без вложенных папок, меню «Пуск» целиком
    (Path.home() / "Desktop", "*"), (Path(os.environ["PUBLIC"]) / "Desktop", "*"),
    (Path(os.environ["APPDATA"]) / START_MENU, "**/*"), (Path(os.environ["PROGRAMDATA"]) / START_MENU, "**/*"),
]

# (клавиши Windows, сколько раз нажать): "что говоришь"
# Enter здесь нет намеренно: с «напечатай» он позволил бы выполнить на ПК любую команду.
KEYS = phrases({
    ((0xB3,), 1): "пауза, продолжи, стоп, играй, поставь на паузу, сними с паузы, выключи музыку, останови музыку, "
                  "останови, останови видео, выключи видео, поставь видео на паузу, продолжи видео",
    ((0xB0,), 1): "дальше, следующее видео, включи следующее видео, следующий трек, следующая песня, следующую песню, включи следующую песню",
    ((0xB1,), 1): "назад, предыдущее видео, включи предыдущее видео, предыдущий трек, предыдущая песня, предыдущую песню, включи предыдущую песню",
    ((0xAF,), 5): "громче, сделай громче, погромче, погромче звук, не слышно, ничего не слышно, музыку погромче, прибавь музыку, прибавь звук, прибавь громкость, увеличь громкость, плохо слышно",
    ((0xAE,), 5): "тише, сделай тише, потише, потише звук, музыку потише, убавь музыку, убавь звук, убавь громкость, уменьши громкость, слишком громко",
    ((0xAF,), 50): "громкость на максимум, максимальная громкость, звук на максимум, звук на полную",
    ((0xAF,), 1): "включи звук, верни звук",  # в Windows «громче» снимает беззвучный режим
    ((0xAD,), 1): "без звука, выключи звук, убери звук, отключи звук, выруби звук, вырубить звук, замьють, мьют",
    ((0x5B, 0x4D), 1): "сверни все, сверни все окна, убери все окна, рабочий стол, покажи рабочий стол, открой рабочий стол",
    ((0x5B, 0x10, 0x4D), 1): "разверни все, разверни все окна, верни окна, верни все, верни все окна",
    ((0x5B, 0x2C), 1): "скриншот, скриншот экрана, сфоткай экран, сделай скриншот, снимок экрана, сделай снимок экрана",
    ((0x12, 0x09), 1): "другое окно, переключи окно, предыдущее окно",
    ((0x22,), 1): "вниз, листай вниз, пролистай вниз, прокрути вниз, страницу вниз, листай, ниже",
    ((0x21,), 1): "вверх, листай вверх, пролистай вверх, прокрути вверх, страницу вверх, выше",
    ((0x11, 0x24), 1): "в начало, в начало страницы",
    ((0x11, 0x23), 1): "в конец, в конец страницы",
    ((0x11, 0x41), 1): "выдели все",
    ((0x11, 0x43), 1): "скопируй, копируй",
    ((0x11, 0x56), 1): "вставь",
    ((0x11, 0x5A), 1): "отмени действие, верни как было",
    ((0x11, 0x53), 1): "сохрани, сохрани файл",
})

# номер команды окна. До 0xF000: внутри Chromium (chrome/app/chrome_command_ids.h), дальше: системные, для активного окна
# shortcut: вкладки только в браузерах на Chromium, для Firefox понадобятся сочетания клавиш
WINDOW = phrases({
    34015: "закрой вкладку, убери вкладку",
    34028: "верни вкладку, верни закрытую вкладку, закрытая вкладка",
    34017: "предыдущая вкладка, прошлая вкладка, вернись на прошлую вкладку, вкладку назад, переключи вкладку назад",
    34016: "следующая вкладка, вкладку вперед, дальше вкладку, переключи вкладку, переключи вкладку вперед",
    34014: "новая вкладка, пустая вкладка, открой вкладку, создай вкладку, открой еще одну вкладку",
    34018: "первая вкладка",
    34019: "вторая вкладка",
    34020: "третья вкладка, третью вкладку, открой третью вкладку",
    34026: "последняя вкладка, последнюю вкладку, открой последнюю вкладку",
    34027: "дублируй вкладку, продублируй вкладку",
    33000: "страница назад, предыдущая страница, вернись назад, вернись на страницу назад",
    33001: "страница вперед, следующая страница",
    33002: "обнови страницу, обнови, обнови вкладку, перезагрузи страницу",
    34000: "новое окно, открой новое окно, открой новое окно браузера",
    34001: "инкогнито, открой инкогнито, режим инкогнито, открой режим инкогнито",
    35000: "добавь в закладки, сохрани в закладки",
    38001: "увеличь, увеличь масштаб, увеличь страницу, крупнее",
    38003: "уменьши, уменьши масштаб, уменьши страницу, мельче",
    38002: "обычный масштаб, верни масштаб",
    40010: "история, история браузера, открой историю, покажи историю",
    40011: "закладки, открой закладки, покажи закладки",
    40012: "загрузки браузера, открой загрузки браузера",
    0xF060: "закрой окно, закрой программу, закрой игру",
    0xF020: "сверни окно, сверни, сверни программу, сверни игру",
    0xF030: "разверни окно, разверни, верни окно",
})
FULLSCREEN = phrases({
    True: "во весь экран, вовесь экран, на весь экран, полный экран, включи полный экран, полноэкранный режим, "
          "включи полноэкранный режим, разверни на весь экран, разверни во весь экран, открой на весь экран, "
          "открой во весь экран, разверни видео, большой экран, увеличь видео, растяни видео, фулскрин",
    False: "обратно, верни экран, верни обратно экран, выйди, выйди из полного экрана, выйди из полноэкранного режима, убери полный экран, "
           "выключи полный экран, выключи полноэкранный режим, убери полноэкранный режим, обычный экран, сверни видео, маленький экран, уменьши видео",
})
# клавиша плеера YouTube: "что говоришь"
PLAYER = phrases({
    0x43: "субтитры, включи субтитры, добавь субтитры, выключи субтитры, убери субтитры",
    0x30: "видео сначала, включи видео сначала, в начало видео",
})
SEEK = (r"(?:(перемотай|перемотать|промотай|мотай|отмотай|отмотать))?(?: ?видео)?(?: ?(вперед|назад))?"
        r"(?: ?(на .+?))?(?: (вперед|назад))?")
NOTES = ("прочитай заметки", "зачитай заметки", "покажи заметки", "открой заметки", "какие заметки", "что я записал",
         "прочитай записи", "прочти записи", "мои записи", "прочти заметки", "заметки", "мои заметки", "что в заметках", "какие у меня заметки")
AFTER = (r"\s*\bчерез\s+(?:полчаса|полминуты|(?:[\w.,]+\s+){0,2}?(?:сек|мин|час)\w*"
         r"(?:\s+(?:и\s+)?(?:\d+|\w+ть|\w+ть \w+)\s+(?:сек|мин)\w*)?)")
POWER = phrases({
    "/s": "выключи компьютер, выключи комп, выключи пк, выключить компьютер, выруби компьютер, выруби комп",
    "/r": "перезагрузи компьютер, перезагрузи комп, перезагрузи пк, перезапусти компьютер",
})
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


def windows():
    """Видимые окна [(окно, заголовок)] сверху вниз."""
    user32, found = ctypes.windll.user32, []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(window, _):
        title = ctypes.create_unicode_buffer(512)
        if user32.IsWindowVisible(window) and user32.GetWindowTextW(window, title, 512):
            found.append((window, title.value.strip()))
        return True

    user32.EnumWindows(visit, 0)
    return [(window, title) for window, title in found if title != "Program Manager"]  # это сам рабочий стол


def browser_window():
    """Верхнее несвёрнутое окно браузера или None."""
    return next((window for window, _ in windows()
                 if not ctypes.windll.user32.IsIconic(window) and program(window) in BROWSERS), None)


def active_window():
    """Активное окно или None, если это рабочий стол или сам VISOR: без него пульт перестанет работать."""
    active, pid = ctypes.windll.user32.GetForegroundWindow(), wintypes.DWORD()
    ctypes.windll.user32.GetWindowThreadProcessId(active, ctypes.byref(pid))
    return active if pid.value != os.getpid() and any(window == active for window, _ in windows()) else None


minimized = []  # окна, свёрнутые через VISOR, последнее в конце


def minimized_window():
    """Последнее свёрнутое через VISOR окно, а если таких нет и активного тоже нет, то любое свёрнутое."""
    iconic = ctypes.windll.user32.IsIconic
    while minimized:
        window = minimized.pop()
        if iconic(window):
            return window
    return None if active_window() else next((window for window, _ in windows() if iconic(window)), None)


def app_window(name):
    """Верхнее окно программы: заголовок кончается её именем («Вкладка - Google Chrome») или None."""
    if name.endswith(".exe"):
        return next((window for window, _ in windows() if program(window) == name), None)
    return next((window for window, title in windows()
                 if re.search(rf"(?:^|\W){re.escape(name)}$", title, re.I)), None)


def named_window(name):
    """Окно по имени программы в любом падеже («хрома»), а без имени активное."""
    name = re.sub(r"\b(?:одно|активное|открытое|окно|окошко|программу|приложение|игру)\b", "", name).strip()
    if not name:
        return active_window()
    alias = max(APPS, key=lambda alias: similar(name, alias))
    return app_window(APPS[alias] if similar(name, alias) else name)


class MonitorInfo(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("full", wintypes.RECT), ("work", wintypes.RECT), ("primary", wintypes.DWORD)]


def box(rect):
    return rect.left, rect.top, rect.right, rect.bottom


def monitor(handle):
    info = MonitorInfo(ctypes.sizeof(MonitorInfo))
    ctypes.windll.user32.GetMonitorInfoW(handle, ctypes.byref(info))
    return box(info.full), box(info.work), info.primary


def monitors():
    """Мониторы [(весь экран, без панели задач, главный ли)], главный первым."""
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.c_void_p, wintypes.LPARAM)
    def visit(handle, *_):
        found.append(monitor(handle))
        return True

    ctypes.windll.user32.EnumDisplayMonitors(None, None, visit, 0)
    return sorted(found, key=lambda screen: not screen[2])


def pick_monitor(screens, current, where):
    if where in ("перв", "главн", "основн"):
        return screens[0]
    if where == "втор":
        return screens[1]
    if where in ("лев", "прав"):
        return (min if where == "лев" else max)(screens, key=lambda screen: screen[0][0])
    return screens[(screens.index(current) + 1) % len(screens)]


def move_window(window, where):
    user32, rect = ctypes.windll.user32, wintypes.RECT()
    user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))  # точные координаты, когда у мониторов разный масштаб
    screens = monitors()
    if len(screens) < 2:
        return "Не вижу второго монитора"
    current = monitor(user32.MonitorFromWindow(window, 2))
    target = pick_monitor(screens, current, where)
    if target == current:
        return "Окно уже на этом мониторе"
    user32.GetWindowRect(window, ctypes.byref(rect))
    if box(rect) == current[0]:
        return "Окно открыто на весь экран, сначала скажи: обратно"
    maximized = user32.IsZoomed(window)
    if maximized or user32.IsIconic(window):
        user32.ShowWindow(window, 9)  # развёрнутое окно Windows не двигает
        user32.GetWindowRect(window, ctypes.byref(rect))
    left, top, right, bottom = target[1]
    width, height = min(rect.right - rect.left, right - left), min(rect.bottom - rect.top, bottom - top)
    moved = user32.SetWindowPos(window, None, (left + right - width) // 2, (top + bottom - height) // 2,
                                width, height, 0x14)  # не менять порядок окон и не забирать фокус
    if maximized:
        user32.ShowWindow(window, 3)
    return "Перенёс" if moved else "Windows не дала перенести это окно"


def powershell(script, value):
    # Значение идёт через переменную среды, чтобы продиктованный текст не выполнился как код.
    subprocess.run(["powershell", "-NoProfile", "-STA", "-Command", "$ErrorActionPreference='Stop';" + script],
                   env={**os.environ, "VISOR": value}, check=True, timeout=20,
                   creationflags=subprocess.CREATE_NO_WINDOW)


# Кнопку ищем по классу из вёрстки YouTube, поэтому язык сайта не важен. Ждём её до 8 секунд: она появляется не сразу.
CLICK = """
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
$window = [Windows.Automation.AutomationElement]::FromHandle([IntPtr][long]$env:VISOR)
$buttons = New-Object Windows.Automation.PropertyCondition(
    [Windows.Automation.AutomationElement]::ControlTypeProperty, [Windows.Automation.ControlType]::Button)
$end = (Get-Date).AddSeconds(8)
do {
    foreach ($button in $window.FindAll('Descendants', $buttons)) {
        if ($button.Current.ClassName -match 'BUTTON') {
            $button.GetCurrentPattern([Windows.Automation.InvokePattern]::Pattern).Invoke()
            exit 0
        }
    }
    Start-Sleep -Milliseconds 300
} while ((Get-Date) -lt $end)
exit 3
"""


def click_youtube(window, button):
    """Нажать кнопку плеера YouTube. False, если она так и не появилась."""
    try:
        powershell(CLICK.replace("BUTTON", button), str(window))
    except subprocess.CalledProcessError as error:
        if error.returncode != 3:
            raise
        return False
    return True


def fullscreen(window, on):
    if on == (not ctypes.windll.user32.GetWindowLongW(window, -16) & 0xC00000):  # без заголовка = уже на весь экран
        return "Уже на весь экран" if on else "Полный экран не включён"
    # На YouTube разворачиваем само видео, на других сайтах окно браузера, как F11. Выход общий: IDC_FULLSCREEN.
    if not (on and "YouTube" in dict(windows()).get(window, "") and click_youtube(window, "ytp-fullscreen-button")):
        ctypes.windll.user32.PostMessageW(window, 0x112, 34030, 0)
    return "Готово"


def player_key(window, code, times=1):
    """Нажать клавишу плеера прямо в окне браузера: фокус не меняется, игра не сворачивается."""
    user32 = ctypes.windll.user32
    if "YouTube" not in dict(windows()).get(window, ""):
        return "Сейчас в браузере открыт не Ютуб"
    scan = user32.MapVirtualKeyW(code, 0) << 16 | 1
    for _ in range(times):
        user32.PostMessageW(window, 0x100, code, scan)
        user32.PostMessageW(window, 0x101, code, scan | 0xC0000000)
    return "Готово"


def ring(message):
    for _ in range(3):
        winsound.Beep(1000, 400)
    ctypes.windll.user32.MessageBoxW(0, message, "VISOR", 0x11040)  # поверх всех окон


def digits(text):
    """Числа словами -> цифрами: «двадцать пять» -> «25»."""
    out = []
    for word in text.split():
        number = NUMBERS.get(word)
        if number is None:
            out.append(word)
        elif out and out[-1] in range(20, 100, 10) and number in range(1, 10):
            out[-1] += number
        else:
            out.append(number)
    return " ".join(map(str, out))


def duration(text):
    """Секунды из «на 1 час 20 минут» или «через полчаса». None, если не понял или больше суток."""
    text = digits(text)
    units = {"сек": 1, "мин": 60, "час": 3600}
    found = re.findall(r"(\d+(?:[.,]\d+)?|\b(?:на|через))\s+(сек|мин|час)", text)
    seconds = sum((1 if n in ("на", "через") else float(n.replace(",", "."))) * units[u] for n, u in found)
    if "полчаса" in text:
        seconds += 1800
    if "полминуты" in text:
        seconds += 30
    return seconds if 0 < seconds <= 86400 else None


def spoken(seconds):
    return f"{seconds / 60:g} мин" if seconds >= 60 else f"{seconds:g} сек"


def start_timer(seconds, message="Время вышло!"):
    # shortcut: таймер пропадёт, если закрыть программу; хранить в файле, если понадобятся долгие
    timer = threading.Timer(seconds, ring, (message,))
    timer.daemon = True
    timer.start()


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


def find_target(name, site):
    """Что открыть по имени. site: просили именно сайт, программы не подходят."""
    key = clean(name)
    app = APPS.get(key) or APPS.get(digits(key), "")
    if app and not site:
        # Прямые пути и адреса берём только из APPS, а не из присланного текста.
        target = app if ":" in app or app.endswith(".exe") else find_shortcut(app)
        if target:
            return target
    address = SITES.get(key) or SITES.get(re.sub(r"(?: точка)? (?:com|ком)$", "", key))
    if address:
        return "https://" + address
    return (None if site else find_shortcut(name)) or site_url(name)


class Unclear(Exception):
    """Команду не понял. Аргументы: ответ и ссылка на поиск, если есть что искать."""


def similar(a, b):
    """Насколько похожи два слова. Начало должно совпасть, иначе «включи» сойдёт за «выключи», а «верни» за «сверни»."""
    if a == b:
        return 1
    if a[:2] != b[:2]:
        return 0
    if min(len(a), len(b)) >= 4 and (a.startswith(b) or b.startswith(a)):
        return 0.9
    if len(os.path.commonprefix((a, b))) >= max(4, 0.6 * max(len(a), len(b))):  # разные окончания
        return 0.95
    ratio = SequenceMatcher(None, a, b).ratio()
    return ratio if ratio >= 0.75 else 0


def clean(text):
    """Строчные буквы без «ё» и слова, которые диктовка любит разрывать."""
    text = text.lower().replace("ё", "е")
    for broken, word in {r"\bв кладк": "вкладк", r"\bскрин шот": "скриншот", r"\bю туб": "ютуб", r"\bпол (?=час|мин)": "пол"}.items():
        text = re.sub(broken, word, text)
    return text


def rewrite(said):
    """Команды с числом, монитором или выключением, сказанные в любом порядке, -> привычный вид или None."""
    said = re.sub(r"\b([12]) (?=мон|экран)", lambda m: "первый " if m[1] == "1" else "второй ", digits(said))
    # «минут на 20» -> «на 20 минут», но «1 час 20 минут» не трогаем
    said = re.sub(r"(?<!\d )\b((?:сек|мин|час)\w*) (на |через )?(\d+)\b(?! (?:сек|мин|час))", r"\2\3 \1", said)
    words = re.findall(r"\w+", said)
    if "не" in words:
        return None

    def has(*starts):
        return any(word.startswith(starts) for word in words)

    screen = re.search(r"(?:на |в )?\b(перв|главн|основн|втор|друг|сосед|лев|прав)\w* (?:мон|экран|диспле)\w*", said)
    if screen:
        rest = [word for word in re.findall(r"\w+", said.replace(screen[0], "")) if word not in STOP
                and not word.startswith(("перен", "перем", "перек", "перед", "перет", "закин", "кин", "отправ", "окно", "окошко"))]
        opening = [word for word in rest if VERBS.get(word) == "открой"]
        name = " ".join(word for word in rest if word not in opening)
        return f"открой {name} и на {screen[1]} монитор" if opening and name else f"перенеси {name or 'окно'} на {screen[1]} монитор"
    one = re.search(r"\b(?:секунд|минут|час)(?:у|ку|очку|ик)?\b", said)  # «минуту вперед» без числа и предлога
    seconds = duration(said) or (duration("на " + one[0]) if one and not re.search(r"\w (?:секунд|минут)\b", said) else None)
    if has("таймер", "засек"):
        return f"таймер на {spoken(seconds)}" if seconds else None
    power = "выключи" if has("выключ", "выруб", "отключ", "погас") else "перезагрузи" if has("перезагр", "перезап") else None
    if power and has("комп", "пк", "ноут"):
        if seconds:
            return f"{power} компьютер через {spoken(seconds)}"
        other = [word for word in words if word not in STOP and not word.startswith(
            ("выключ", "выруб", "отключ", "погас", "перезагр", "перезап", "комп", "пк", "ноут"))]
        return None if other else f"{power} компьютер"
    if seconds and has("перемот", "промот", "отмот", "мотн", "мотай", "вперед", "назад"):
        return f"{'назад' if has('назад', 'отмот') else 'вперед'} на {spoken(seconds)}"
    if has("громк", "звук", "громч", "погромч", "тиш", "потиш"):
        level = re.search(r"(?:\b(на|до) )?(\d{1,3})\b", said)
        up, down = has("прибав", "добав", "увелич", "подним", "громч", "погромч"), has("убав", "уменьш", "сниз", "опуст", "тиш", "потиш")
        if level and level[1] != "до" and (up or down):
            return f"{'громче' if up else 'тише'} на {level[2]}"
        if level or has("полов", "наполов"):
            return f"громкость {level[2] if level else 50}"
    return None


def guess(said):
    """Самая похожая из известных фраз или None. Выключение ПК и закрытие окон не угадываем: ошибка там дорогая."""
    def words(text):
        return [VERBS.get(word) or next((same for start, same in SAME.items() if word.startswith(start)), word)
                for word in re.findall(r"\w+", text) if word not in STOP]

    heard = words(said)
    if not heard or "не" in heard:
        return None
    known = {phrase: phrase for phrase in (*KEYS, *FULLSCREEN, *PLAYER, *SKIP_AD, *NOTES, *MODES, *(p for p in WINDOW if WINDOW[p] != 0xF060))}
    for name in (*APPS, *SITES):
        known |= {name: "открой " + name, "открой " + name: "открой " + name}
    best, found = 0, None
    for phrase, action in known.items():
        wanted = words(phrase)
        score = 2 * sum(max(similar(word, other) for other in heard) for word in wanted) / (len(wanted) + len(heard))
        # «закрой вкладку ютуб» не должно закрыть ту вкладку, которая открыта сейчас
        if score > best and score >= (0.85 if phrase.startswith("закрой") else 0.7):
            best, found = score, action
    return found


def open_or_search(name):
    name = re.sub(r"\b(?:в )?(?:веб|web)(?:[- ]?верси\w+)?(?!\w)", "в браузере", name, flags=re.I)
    site = re.search(r"\b(?:в браузере|сайт|вкладку)\b", name, re.I)
    name = re.sub(r"\b(?:в браузере|сайт|(?:новую )?вкладку|на компьютере|на компе|пожалуйста)\b", "", name, flags=re.I)
    name = re.sub(r"^(?:(?:мне|на|в|во|программу|приложение|игру|папку) )+", "", " ".join(name.split()), flags=re.I)
    if not name:
        name, site = "браузер", None
    target = find_target(name, site)
    if target:
        os.startfile(target)
        return f"Открываю {name}"
    if site:  # просили сайт, но адрес не разобрать
        raise Unclear(f"Не понял адрес, ищу {name}", "https://www.google.com/search?q=" + quote_plus(name))
    raise Unclear(f"Не нашёл на компьютере: {name}")


def split(text):
    """«открой ютуб и сделай погромче» -> две команды."""
    text, parts = " ".join(text.split()), []
    while text:
        text = re.sub(rf"^(?:{FILLER}[, ]+)+", "", text, flags=re.I)
        cut = None if VERBS.get(re.split(r"\W", text)[0].lower()) in FREE_TEXT else re.search(NEXT, text, re.I)
        parts.append(text[:cut.start()] if cut else text)
        text = text[cut.end():] if cut else ""
    return [part for part in parts if not re.fullmatch(FILLER + r"?\W*", part, re.I)] or [""]


def command(text):
    answers, same, name = [], "", ""
    parts = split(text)
    for number, part in enumerate(parts, 1):
        if same and part.lower().replace("ё", "е") in {**APPS, **SITES}:  # «закрой хром и дискорд»
            part = same.format(part)
        elif same.startswith("перенеси") and not re.fullmatch(MOVE, part, re.I) and re.fullmatch(MOVE, "перенеси " + part, re.I):
            part = "перенеси " + part  # «перенеси хром на левый монитор и дискорд на правый монитор»
        first = re.split(r"\W", part)[0].lower()
        first = VERBS.get(first, first)
        if first not in FREE_TEXT:
            if name:  # «перенеси хром на второй монитор и разверни его»
                part = re.sub(r"\b(?:его|е[её])\b", lambda _: name, part, flags=re.I)
            moving = re.fullmatch(MOVE, part, re.I)
            if moving:
                same, name = f"перенеси {{}} на {moving[2]} монитор", moving[1] or moving[3] or "окно"
            elif first in ("открой", "закрой"):
                same, name = first + " {}", part.partition(" ")[2]
        answers.append(single(part))
        if number < len(parts) and "Открываю" in answers[-1]:
            time.sleep(3)  # shortcut: ждём окно на глаз, следить за его появлением, если 3 секунд не хватит
    return ". ".join(answers)


def single(text):
    text = re.sub(r"(?<=\w)-ка\b", "", text.strip(" .!?"))
    try:
        return execute(text)
    except Unclear as unclear:
        answer, *search = unclear.args
    said = clean(text)
    phrase = rewrite(said) or guess(said)
    if phrase and phrase != said:
        return f"Понял как «{phrase}». {command(phrase)}"
    if search:
        os.startfile(search[0])
    return answer


def execute(text):
    said = clean(text)
    said = re.sub(r",(?!\d)|\b(?:пожалуйста|эту|это|его|ее|немного|чуть|чуточку|текущую|которая .*|в браузере|на компьютере|на компе)(?!\w)", "", said)
    said = " ".join(said.split())
    said = re.sub(r"^(?:(?:открой|создай|сделай|включи|покажи|переключи на|перейди на) )?(\w+)ую вкладку$", r"\1ая вкладка", said)
    if said in KEYS:
        codes, times = KEYS[said]
        for _ in range(times):
            press(*codes)
        return "Готово"
    if said in WINDOW:
        action = WINDOW[said]
        window = active_window() if action >= 0xF000 else browser_window()
        hidden = minimized_window() if action == 0xF030 else None
        if hidden:
            window, action = hidden, 0xF120  # вернуть таким, каким было до сворачивания
        if not window:
            return "Нет открытого окна" if action >= 0xF000 else "Не нашёл открытый браузер"
        if action == 0xF020:
            minimized.append(window)
        # WM_SYSCOMMAND прямо окну: активное окно не меняется, и клавиши не попадут в игру.
        ctypes.windll.user32.PostMessageW(window, 0x112, action, 0)
        return "Готово"
    if said in SKIP_AD:
        window = browser_window()
        if not window:
            return "Не нашёл открытый браузер"
        if click_youtube(window, "ytp-(skip-ad|ad-skip)-button"):
            return "Пропустил"
        return "Кнопки «Пропустить» нет: рекламы нет или её нельзя пропустить"
    if said in FULLSCREEN:
        window = browser_window()
        return fullscreen(window, FULLSCREEN[said]) if window else "Не нашёл открытый браузер"
    said = digits(said)
    louder = re.fullmatch(r"(громче|тише) на (\d{1,3})(?: ?%| процент\w*)?", said)
    if louder:
        for _ in range(min(int(louder[2]), 100) // 2):
            press(0xAF if louder[1] == "громче" else 0xAE)
        return "Готово"
    volume = re.fullmatch(r"(?:(?:сделай|поставь|установи) )?громкость (?:на |до )?(\d{1,3})(?: ?%| процент\w*)?", said)
    if volume:  # одно нажатие меняет громкость на 2%
        level = min(int(volume[1]), 100)
        for code, times in ((0xAE, 50), (0xAF, level // 2)):
            for _ in range(times):
                press(code)
        return f"Громкость {level}"
    if said in MODES:
        return command(MODES[said])
    moving = re.fullmatch(MOVE, said)
    resizing = re.fullmatch(r"(разверни|сверни) (.+?)(?: (?:на|во) весь экран)?", said)
    if moving or resizing:
        name = (moving[1] or moving[3] or "") if moving else resizing[2]
        window = named_window(name) or (browser_window() if name in SITES and name not in APPS else None)
        if not window:
            raise Unclear(f"Не нашёл окно: {name}" if name else "Нет открытого окна")
        if moving:
            return move_window(window, moving[2])
        if resizing[1] == "сверни":
            minimized.append(window)
        ctypes.windll.user32.PostMessageW(window, 0x112, 0xF030 if resizing[1] == "разверни" else 0xF020, 0)
        return "Готово"
    if re.match(r"(?:(?:поставь|заведи|включи|запусти) )?(?:мне )?таймер|засеки", said):
        seconds = duration(said)
        if not seconds:
            return "Не понял время. Скажи, например: таймер на 20 минут"
        start_timer(seconds)
        return f"Таймер на {spoken(seconds)}"
    seek = re.fullmatch(SEEK, said)
    back = seek and (seek[2] or seek[4] or "") == "назад" or said.startswith("отмот")
    if said in PLAYER or seek and (seek[1] or seek[2] or seek[4]) and (not seek[3] or duration(seek[3])):
        window = browser_window()
        if not window:
            return "Не нашёл открытый браузер"
        if said in PLAYER:
            return player_key(window, PLAYER[said])
        # J и L в плеере это 10 секунд назад и вперёд, больше часа за раз не мотаем
        return player_key(window, 0x4A if back else 0x4C, min(360, max(1, round(duration(seek[3] or "на 10 сек") / 10))))
    if said in NOTES:
        try:
            lines = (DIR / "notes.txt").read_text("utf-8").splitlines()[-5:]
        except FileNotFoundError:
            return "Заметок пока нет"
        return "Последние заметки: " + "; ".join(line[18:] for line in lines)  # без даты в начале строки
    if said in ("заблокируй", "заблокируй компьютер"):
        ctypes.windll.user32.LockWorkStation()
        return "Заблокировал"
    power = re.sub(AFTER, "", said).strip()
    if power in POWER:
        seconds = 60 if power == said else duration(said)
        if not seconds:
            return "Не понял время. Скажи, например: выключи компьютер через час"
        # Прошлое выключение отменяем, иначе Windows откажется назначить новое.
        subprocess.run(["shutdown", "/a"], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
        subprocess.run(["shutdown", POWER[power], "/t", str(round(seconds))], check=True, creationflags=subprocess.CREATE_NO_WINDOW)
        return f"{'Выключу' if POWER[power] == '/s' else 'Перезагружу'} через {spoken(seconds)}. Чтобы отменить, скажи: отмени"
    if said in ("отмени", "отмена"):
        cancelled = subprocess.run(["shutdown", "/a"], capture_output=True,
                                   creationflags=subprocess.CREATE_NO_WINDOW).returncode == 0
        return "Выключение отменено" if cancelled else "Выключение не запланировано"

    verb, _, rest = text.partition(" ")
    verb = VERBS.get(verb.lower().strip(",:"))
    if not text:
        return "Ничего не услышал"
    if not verb or not rest:
        raise Unclear(f"Не знаю команду: {text}")
    opening = verb == "открой"
    if opening or verb == "найди":
        place = re.match(r"(?:на|в) (\S+) (.+)", rest, re.I)
        url = place and next((url for url, names in SEARCH.items() if place[1].lower().startswith(names)), None)
        if opening and not url:
            return open_or_search(rest)
        os.startfile((url or "https://www.google.com/search?q=") + quote_plus(place[2] if url else rest))
        return "Открыл поиск"
    if verb == "переведи":
        rest = re.sub(r"^на (?:английский|русский) ", "", rest, flags=re.I)
        language = "en" if re.search("[а-яё]", rest, re.I) else "ru"
        os.startfile(f"https://translate.google.com/?sl=auto&tl={language}&text=" + quote_plus(rest))
        return "Открыл перевод"
    if verb == "закрой":
        name = said.partition(" ")[2]
        window = app_window(APPS.get(name, name))
        if not window:
            raise Unclear(f"Не нашёл окно: {name}")
        ctypes.windll.user32.PostMessageW(window, 0x112, 0xF060, 0)  # как крестик: программа спросит про несохранённое
        return f"Закрываю {name}"
    if verb == "напомни":
        when = re.search(AFTER, rest, re.I)
        seconds = when and duration(when[0].lower())
        if not seconds:
            return "Не понял, когда. Скажи, например: напомни через 20 минут проверить духовку"
        message = " ".join((rest[:when.start()] + rest[when.end():]).split()).removeprefix("мне").strip(" ,") or "Время вышло!"
        start_timer(seconds, message)
        return f"Напомню через {spoken(seconds)}: {message}"
    if verb == "запиши":
        with open(DIR / "notes.txt", "a", encoding="utf-8") as notes:
            notes.write(f"{time.strftime('%Y-%m-%d %H:%M')}  {rest}\n")
        return "Записал"
    powershell("Set-Clipboard -Value $env:VISOR", rest)  # осталось «напечатай»
    press(0x11, 0x56)  # Ctrl+V
    return "Напечатал"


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


def catalog():
    """Все команды для поиска: [команда, все её названия]."""
    found = {}
    for table, prefix in ((KEYS, ""), (PLAYER, ""), (WINDOW, ""), (FULLSCREEN, ""), (MODES, ""), (APPS, "открой "),
                          (SITES, "открой сайт "), (POWER, "")):
        for phrase, action in table.items():
            found.setdefault((id(table), action), (prefix, []))[1].append(phrase)
    return [[prefix + names[0], ", ".join(names)] for prefix, names in found.values()] + [
        [SKIP_AD[0], ", ".join(SKIP_AD)], ["на второй монитор", "перенеси окно на другой экран"],
        ["на главный монитор", "перенеси окно на первый экран"], ["громкость 50", "звук"],
        ["вперед на 10 секунд", "перемотай видео"], ["назад на 10 секунд", "отмотай видео"],
        ["вперед на 1 минуту", "перемотай видео"], ["назад на 1 минуту", "отмотай видео"], [NOTES[0], ", ".join(NOTES)],
        ["выключи компьютер через 1 час", "сон"], ["напомни через 20 минут", "напоминание"],
        ["таймер на 20 минут", "засеки время"], ["отмени", "отмени выключение компьютера"]]


PAGE = r"""<!doctype html><html lang="ru"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover"><title>VISOR</title>
<style>
:root{color-scheme:dark}
*{box-sizing:border-box;border-radius:0}
[hidden]{display:none!important}
body{margin:0 auto;max-width:480px;padding-bottom:calc(64px + env(safe-area-inset-bottom));background:#0b0b0b;color:#f4f1ec;font:18px "Avenir Next",Bahnschrift,sans-serif}
button,input{font:inherit;border:0;-webkit-appearance:none;appearance:none;touch-action:manipulation}
header{position:sticky;top:0;z-index:1;background:#0b0b0b;border-bottom:1px solid #383634;padding-top:env(safe-area-inset-top)}
.top{display:flex;align-items:center;gap:10px;min-height:36px;padding:0 16px}
h1{margin:0;padding:3px 7px 1px;background:#c8101a;font:700 19px/1 "DIN Condensed","Bahnschrift Condensed",Impact,sans-serif}
#status{flex:1;margin:0;padding:4px 0;font-size:15px;line-height:1.2}
form{display:flex}
#text{flex:1;min-width:0;padding:11px 16px;background:#1b1a19;color:#f4f1ec}
#text::placeholder{color:#a09c96;opacity:1}
form button{padding:0 16px;background:#c8101a;color:#f4f1ec}
h2{margin:0;padding:16px 16px 7px;font-size:15px;font-weight:400;color:#a09c96}
.grid{display:grid;grid-template-columns:repeat(6,1fr);gap:1px;background:#383634;border:solid #383634;border-width:1px 0}
.grid button{grid-column:span 2;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:7px;min-height:80px;padding:6px 4px;background:#0b0b0b;color:#f4f1ec;font-size:15px;line-height:1.15;text-align:center}
.grid button:active{background:#c8101a;color:#f4f1ec}
.grid.two button{grid-column:span 3}
.names button{min-height:54px;font-size:16px}
.names svg{display:none}
#results button{grid-column:span 3;min-height:60px;font-size:17px}
svg{width:26px;height:26px;flex:none;fill:none;stroke:currentColor;stroke-width:2}
.remote{border-top:0}
.remote button:nth-child(-n+3){min-height:104px}
.remote button:nth-child(2){background:#c8101a;font-size:18px}
.remote button:nth-child(2):active{background:#f4f1ec;color:#0b0b0b}
.remote button:nth-child(2) svg{width:40px;height:40px}
.remote button:nth-child(7){grid-column:span 6;flex-direction:row;gap:12px;min-height:60px;background:#f4f1ec;color:#0b0b0b;font-size:18px}
.remote button:nth-child(n+8){grid-column:span 3;min-height:74px}
nav{position:fixed;bottom:0;left:0;right:0;max-width:480px;margin:0 auto;display:grid;grid-auto-flow:column;grid-auto-columns:1fr;background:#0b0b0b;border-top:1px solid #383634;padding-bottom:env(safe-area-inset-bottom)}
nav button{display:flex;flex-direction:column;align-items:center;justify-content:center;gap:3px;min-height:60px;padding:0;background:none;color:#f4f1ec;font-size:14px}
nav svg{width:22px;height:22px}
nav [aria-current=true]{background:#c8101a}
.shoot{position:relative;display:block;margin:0 16px 10px;padding:22px 16px;background:#c8101a}
.shoot input{position:absolute;inset:0;width:100%;height:100%;margin:0;opacity:0}
.shoot:focus-within{outline:3px solid #f4f1ec;outline-offset:-3px}
.field{display:block;padding:22px 16px 0;color:#a09c96}
#url{display:block;width:100%;margin-top:6px;padding:12px 0;background:none;color:#f4f1ec;font-size:16px;border-bottom:2px solid #383634}
:focus-visible{outline:3px solid #f4f1ec;outline-offset:-3px}
</style>
<header>
<div class="top"><h1>VISOR</h1><p id="status" role="status">Связь есть</p></div>
<form><input id="text" type="search" enterkeyhint="send" autocomplete="off" aria-label="Команда или поиск" placeholder="Команда или поиск"><button>Отправить</button></form>
</header>
<main>
<section id="results" hidden><h2 id="found"></h2><div class="grid"></div></section>
<section id="photo" hidden><h2>Снять и сохранить на компьютер</h2>
<label class="shoot">Снять фото<input type="file" accept="image/*" capture="environment"></label>
<label class="shoot">Снять видео<input type="file" accept="video/*" capture="environment"></label>
<label class="shoot">Отправить снимки с очков<input type="file" accept="image/*,video/*" multiple></label>
<label class="field">Адрес для «Команд»: выдели и скопируй<input id="url" readonly></label></section>
</main>
<nav aria-label="Разделы"></nav>
<script>
const $ = id => document.getElementById(id), PANELS = PANELS_JSON, CATALOG = CATALOG_JSON;
const nav = document.querySelector("nav"), search = $("text"), results = $("results");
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
const SPEAKER = "M4 9v6h4l5 4V5L8 9z", SCREEN = "M3 4h18v12H3zM8 20h8M12 16v4", LENS = "M10.5 4a6.5 6.5 0 1 0 0 13 6.5 6.5 0 0 0 0-13zM20 20l-5-5M8 10.5h5";
const CAMERA = "M3 7h4l2-3h6l2 3h4v13H3zM12 10a3.5 3.5 0 1 0 0 7 3.5 3.5 0 0 0 0-7z", CIRCLE = "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z", TWO = "M3 8h12v12H3zM8 8V4h13v12h-6";
const ICONS = {  // контуры 24×24
  "пауза": "M4 5v14l9-7zM16 5v14M20 5v14", "назад на 10 секунд": "M12 6l-8 6 8 6zM20 6l-8 6 8 6z", "вперед на 10 секунд": "M4 6l8 6-8 6zM12 6l8 6-8 6z",
  "тише": SPEAKER + "M16 12h6", "громче": SPEAKER + "M16 12h6M19 9v6", "без звука": SPEAKER + "M17 9l5 6M22 9l-5 6",
  "пропусти рекламу": "M5 5l11 7-11 7zM19 5v14", "во весь экран": "M4 9V4h5M15 4h5v5M20 15v5h-5M9 20H4v-5", "обратно": "M9 4v5H4M20 9h-5V4M15 20v-5h5M4 15h5v5",
  "субтитры": "M3 5h18v14H3zM7 14h4M14 14h3", "следующее видео": "M3 6l7 6-7 6zM11 6l7 6-7 6zM21 6v12",
  "сверни окно": "M5 19h14", "разверни окно": "M4 4h16v16H4zM4 8h16", "другое окно": TWO,
  "на второй монитор": SCREEN + "M10 8c0-2 4-2 4 0 0 1.5-4 3-4 5h4.5", "на главный монитор": SCREEN + "M10.5 8l2-1.5V13",
  "сверни все": "M5 20h14M12 4v11M7 10l5 5 5-5", "верни окна": "M5 20h14M12 15V4M7 9l5-5 5 5", "скриншот": CAMERA,
  "предыдущая вкладка": "M15 5l-7 7 7 7", "следующая вкладка": "M9 5l7 7-7 7", "новая вкладка": "M12 5v14M5 12h14", "закрой вкладку": "M6 6l12 12M18 6L6 18",
  "верни вкладку": "M4 9h11a5 5 0 0 1 0 10H8M8 4L3 9l5 5", "инкогнито": "M3 11h18M6 11l2-6h8l2 6M7 14a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5zM17 14a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5z",
  "вернись назад": "M20 12H4M11 5l-7 7 7 7", "страница вперед": "M4 12h16M13 5l7 7-7 7", "обнови страницу": "M20 12a8 8 0 1 1-2.5-5.8M20 3v5h-5",
  "листай вверх": "M12 20V4M5 11l7-7 7 7", "листай вниз": "M12 4v16M5 13l7 7 7-7", "история": CIRCLE + "M12 7v5l4 2",
  "уменьши": LENS, "увеличь": LENS + "M10.5 8v5", "закладки": "M6 3h12v18l-6-4-6 4z",
  "Пульт": "M7 2h10v20H7zM12 6v3M10 13h4M10 17h4", "Окна": TWO, "Браузер": CIRCLE + "M3 12h18M12 3c-5 5-5 13 0 18M12 3c5 5 5 13 0 18",
  "Открыть": "M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h6v6h-6z", "Фото": CAMERA,
};
function face(b, label, icon) {
  if (ICONS[icon]) b.innerHTML = `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${ICONS[icon]}"/></svg>`;
  b.append(label);
  return b;
}
function full(text) {  // [подпись, команда], подпись понятна и без названия группы
  const label = text.replace(/^открой /, "");
  return [label[0].toUpperCase() + label.slice(1), text];
}
const recent = JSON.parse(localStorage.recent || "[]"), remote = Object.values(PANELS)[0][""].map(([, text]) => text);
function button([label, text]) {
  const b = face(document.createElement("button"), label, text);
  b.setAttribute("aria-label", label + ": " + text);
  b.onclick = () => {
    say(text);
    if (remote.includes(text)) return;
    const old = recent.indexOf(text);
    if (old >= 0) recent.splice(old, 1);
    recent.unshift(text); recent.splice(3);
    localStorage.recent = JSON.stringify(recent);
  };
  return b;
}
function group(section, title, items) {
  const grid = document.createElement("div"), h = document.createElement("h2");
  grid.className = "grid" + (items.length % 3 ? " two" : "") + (items.some(([, text]) => ICONS[text]) ? "" : " names");
  h.textContent = title;
  grid.append(...items.map(button)); section.append(...title ? [h, grid] : [grid]);
  return grid;
}
const sections = {};
for (const [title, groups] of Object.entries(PANELS)) {
  const section = sections[title] = document.createElement("section");
  for (const [name, items] of Object.entries(groups)) group(section, name, items);
  document.querySelector("main").append(section);
}
const home = Object.values(sections)[0], last = document.createElement("div");
home.firstChild.className = "grid remote"; home.append(last);
sections["Фото"] = $("photo");
let current = localStorage.panel in sections ? localStorage.panel : Object.keys(sections)[0];
function show() {
  const words = search.value.toLowerCase().replaceAll("ё", "е").split(/\s+/).filter(Boolean);
  results.hidden = !words.length;
  for (const title in sections) sections[title].hidden = words.length > 0 || title !== current;
  for (const b of nav.children) b.setAttribute("aria-current", b.textContent === current);
  last.replaceChildren();
  if (recent.length) group(last, "Недавние", recent.map(full)).className = "grid names";
  if (!words.length) return;
  const found = CATALOG.filter(([text, names]) => words.every(word => (text + " " + names).includes(word)));
  $("found").textContent = found.length ? "Найдено: " + found.length : "Кнопки нет. Нажми «Отправить», компьютер попробует понять сам";
  results.querySelector(".grid").replaceChildren(...found.map(([text]) => button(full(text))));
}
for (const title in sections) {
  const b = face(document.createElement("button"), title, title);
  b.onclick = () => { localStorage.panel = current = title; search.value = ""; show(); scrollTo(0, 0); };
  nav.append(b);
}
search.oninput = show;
document.forms[0].onsubmit = e => {
  e.preventDefault();
  if (!search.value.trim()) return;
  say(search.value); search.value = ""; search.blur(); show();
};
show();
async function shoot(e) {
  const files = [...e.target.files];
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
</script></html>""".replace("PANELS_JSON", json.dumps(PANELS, ensure_ascii=False)).replace(
    "CATALOG_JSON", json.dumps(catalog(), ensure_ascii=False))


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

    side = tk.Frame(root, bg=BLACK, pady=gap)
    side.pack(side="left", fill="y", padx=(0, gap))
    tk.Label(side, text="Команды: двойной щелчок выполнит", bg=BLACK, fg=GREY).pack(anchor="w")
    commands = tk.Listbox(side, width=32, bg=BLACK, fg=WHITE, relief="flat", bd=0, activestyle="none", selectbackground=RED,
                          selectforeground=WHITE, highlightthickness=1, highlightbackground=BLACK, highlightcolor=WHITE)
    commands.pack(fill="both", expand=True)
    panels = {title: [text for items in groups.values() for _, text in items] for title, groups in PANELS.items()}
    shown = sum(panels.values(), [])
    for title, texts in {**panels, "Ещё": [text for text, _ in catalog() if text not in shown]}.items():
        commands.insert("end", title.upper())
        commands.itemconfig("end", fg=GREY)
        commands.insert("end", *("  " + text for text in texts))

    def run(_):
        text = commands.get("active")
        if not text.startswith("  "):  # заголовок раздела
            return

        def work():
            try:
                answer = command(text)
            except Exception as error:
                answer = f"Ошибка: {error!r}"
            server.log.put(f"{text.strip()} → {answer}")

        threading.Thread(target=work, daemon=True).start()

    commands.bind("<Double-Button-1>", run)
    commands.bind("<Return>", run)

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
