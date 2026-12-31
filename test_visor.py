# /// script
# requires-python = ">=3.12"
# dependencies = ["segno==1.6.6"]
# ///
"""Проверка без реальных действий на ПК. Запуск: uv run test_visor.py"""
import io
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

import visor as app


class Test(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for name in ("press", "powershell", "os.startfile", "subprocess.run", "threading.Timer", "ctypes.windll", "browser_window", "active_window", "windows"):
            p = patch(f"{app.__name__}.{name}")
            setattr(self, name.split(".")[-1], p.start())
            self.addCleanup(p.stop)
        for name, value in {"DIR": Path(folder.name), "SHORTCUTS": [(Path(folder.name), "*")]}.items():
            p = patch.object(app, name, value)
            p.start()
            self.addCleanup(p.stop)

    def test_commands(self):
        app.command("Громче.")
        self.assertEqual(self.press.call_count, 5)
        app.command("Найди на ютубе котики & собаки")
        self.assertTrue(self.startfile.call_args[0][0].endswith("search_query=" + app.quote_plus("котики & собаки")))
        app.command("Открой Ютуб")
        self.startfile.assert_called_with("https://www.youtube.com")
        app.command("Запиши Купить молоко")
        self.assertIn("Купить молоко", (app.DIR / "notes.txt").read_text("utf-8"))
        app.command("Напечатай Привет, Мир")
        self.assertEqual(self.powershell.call_args[0][1], "Привет, Мир")
        self.run.assert_not_called()
        for text, args in {"Выключи компьютер": ["/s", "/t", "60"], "выключи комп через полчаса": ["/s", "/t", "1800"],
                           "перезагрузи компьютер через 1 час и 20 минут": ["/r", "/t", "4800"]}.items():
            self.assertIn("отмени", app.command(text))
            self.assertEqual(self.run.call_args[0][0], ["shutdown", *args])
        self.run.reset_mock()
        for bad in ("", "выключи", "выключи музыку", "открой сейф", "выключи компьютер через 99 часов", "выключи компьютер через никогда"):
            app.command(bad)
        self.run.assert_not_called()

    def test_open_shortcut(self):
        for name in ("Steam Support.url", "Steam.lnk", "FACEIT AC.lnk", "Uninstall Zoom.lnk", "Dota 2.txt"):
            (app.DIR / name).touch()
        for text, name in {"Открой стим": "Steam.lnk", "запусти steam": "Steam.lnk", "Открой faceit": "FACEIT AC.lnk"}.items():
            app.command(text)
            self.startfile.assert_called_with(app.DIR / name)
        self.startfile.reset_mock()
        for text in ("Открой доту", "Открой zoom", r"Открой C:\Windows\notepad.exe", "Открой file://x"):
            app.command(text)
        self.startfile.assert_not_called()

    def test_open_site(self):
        for text, url in {"открой в браузере сайт chess.com": "https://chess.com",
                          "Открой Chess.com.": "https://chess.com",
                          "открой сайт chess точка ком": "https://chess.com",
                          "открой ютуб в браузере": "https://www.youtube.com",
                          "открой сайт чесс": "https://chess.com",
                          "открой вкладку чесс точка ком": "https://chess.com",
                          "открой в браузере вкладку faceit": "https://www.faceit.com",
                          "зайди на твич": "https://www.twitch.tv",
                          "открой сайт абракадабра": "https://www.google.com/search?q=" + app.quote_plus("абракадабра")}.items():
            app.command(text)
            self.startfile.assert_called_with(url)
        self.startfile.reset_mock()
        for text in ("открой http://chess.com", "открой chess.com/x", r"открой \\chess.com\x", "открой user@chess.com"):
            app.command(text)
        self.startfile.assert_not_called()

    def test_tabs(self):
        for text in ("Закрой вкладку", "закрой текущую вкладку в браузере", "закрой вкладку которая сейчас открыта"):
            app.command(text)
            self.windll.user32.PostMessageW.assert_called_once_with(self.browser_window.return_value, 0x112, 34015, 0)
            self.windll.user32.PostMessageW.reset_mock()
        for text, code in {"Открой вкладку": 34014, "открой новую вкладку в браузере": 34014, "новая вкладка": 34014,
                           "открой следующую вкладку": 34016, "предыдущую вкладку": 34017}.items():
            app.command(text)
            self.windll.user32.PostMessageW.assert_called_once_with(self.browser_window.return_value, 0x112, code, 0)
            self.windll.user32.PostMessageW.reset_mock()
        self.startfile.assert_not_called()
        app.command("открой вкладку chess.com")
        self.startfile.assert_called_once_with("https://chess.com")
        self.browser_window.return_value = None
        self.assertIn("Не нашёл", app.command("закрой вкладку"))
        self.windll.user32.PostMessageW.assert_not_called()

    def test_phrases(self):
        tables = [app.KEYS, app.WINDOW, app.FULLSCREEN, app.POWER, app.SKIP_AD, app.MODES, app.PLAYER, app.NOTES]
        words = [word for table in tables for word in table]
        self.assertEqual(len(words), len(set(words)), "одна фраза в двух таблицах")
        for word in [*words, *app.APPS, *app.SITES]:
            self.assertEqual(word, word.strip().lower().replace("ё", "е"))
        with patch.object(app, "find_shortcut", return_value="ярлык"), patch.object(app.time, "sleep"):
            buttons = [text for groups in app.PANELS.values() for items in groups.values() for _, text in items]
            for word in [*buttons, *(text for text, _ in app.catalog())]:
                app.execute(word)  # кнопка с неизвестной командой упадёт с Unclear
        self.windll.user32.IsIconic.return_value = False
        for word in app.WINDOW:  # каждую фразу должно быть слышно целиком, после всех замен
            self.assertEqual(app.command(word), "Готово", word)
            self.assertEqual(self.windll.user32.PostMessageW.call_args[0][2], app.WINDOW[word], word)
        for word in app.KEYS:
            self.press.reset_mock()
            self.assertEqual(app.command(word), "Готово", word)
            self.assertEqual((self.press.call_args[0], self.press.call_count), app.KEYS[word], word)

    def test_open_system(self):
        for text, target in {"открой проводник": "explorer.exe", "Открой папку загрузки": "shell:Downloads",
                             "открой мне пожалуйста настройки": "ms-settings:",
                             "открой телеграм": "https://web.telegram.org"}.items():  # программы нет, есть сайт
            app.command(text)
            self.startfile.assert_called_with(target)
        for name in ("Google Chrome.lnk", "FACEIT.lnk", "FACEIT AC.lnk", "Telegram.lnk"):
            (app.DIR / name).touch()
        for text in ("открой телеграмм в веб версии", "Открой веб-версию телеграма", "открой веб телеграм", "открой телеграм web"):
            app.command(text)  # даже когда программа установлена
            self.startfile.assert_called_with("https://web.telegram.org")
        for text, name in {"открой браузер": "Google Chrome.lnk", "открой Chrome": "Google Chrome.lnk",
                           "открой фейсит": "FACEIT.lnk", "открой в браузере": "Google Chrome.lnk"}.items():
            app.command(text)
            self.startfile.assert_called_with(app.DIR / name)

    def test_search(self):
        for text, start in {"открой на ютубе котики": "https://www.youtube.com/results", "загугли котики": "https://www.google.com/search?q=",
                            "найди в картинках котики": "https://www.google.com/search?tbm=isch", "найди в москве котики": "https://www.google.com/search?q=",
                            "переведи котики": "https://translate.google.com/?sl=auto&tl=en"}.items():
            app.command(text)
            self.assertTrue(self.startfile.call_args[0][0].startswith(start), text)

    def test_close_window(self):
        self.windows.return_value = [(1, "South Korea"), (2, "Discord - Google Chrome"), (3, "#чат - Discord")]
        self.assertEqual(app.WINDOW["закрытая вкладка"], 34028)  # «открой закрытую вкладку»
        for text, window in {"закрой дискорд": 3, "закрой хром": 2}.items():
            app.command(text)
            self.windll.user32.PostMessageW.assert_called_with(window, 0x112, 0xF060, 0)
        self.windll.user32.PostMessageW.reset_mock()
        for text in ("закрой ea", "закрой вкладку ютуб", "закрой стим"):
            self.assertIn("Не нашёл", app.command(text))
        self.active_window.return_value = None
        self.assertIn("Нет", app.command("закрой окно"))
        self.windll.user32.PostMessageW.assert_not_called()

    def test_skip_ad(self):
        self.browser_window.return_value = 42
        self.assertEqual(app.command("Пропусти рекламу."), "Пропустил")
        script, window = self.powershell.call_args[0]
        self.assertIn("-match 'ytp-(skip-ad|ad-skip)-button'", script)
        self.assertEqual(window, "42")
        self.powershell.side_effect = app.subprocess.CalledProcessError(3, "powershell")
        self.assertIn("нет", app.command("пропусти рекламу"))

    def test_fullscreen(self):
        post, style = self.windll.user32.PostMessageW, self.windll.user32.GetWindowLongW
        self.browser_window.return_value = 42
        style.return_value = 0x16CF0000  # обычное окно
        self.assertIn("не включён", app.command("обратно"))
        self.windows.return_value = [(42, "Котики - YouTube - Google Chrome")]
        self.assertEqual(app.command("Во весь экран"), "Готово")
        self.assertIn("ytp-fullscreen-button", self.powershell.call_args[0][0])
        post.assert_not_called()
        self.windows.return_value = [(42, "Chess.com - Google Chrome")]
        app.command("во весь экран")
        self.powershell.assert_called_once()
        post.assert_called_once_with(42, 0x112, 34030, 0)
        style.return_value = 0x16000000  # на весь экран
        self.assertIn("Уже", app.command("на весь экран"))
        post.assert_called_once()
        app.command("выйди из полного экрана")
        self.assertEqual(post.call_count, 2)

    def test_guess(self):
        for text, phrase in {"вкладку следующую": "следующая вкладка", "перелистни на следующую вкладку": "следующая вкладка",
                             "след вкладка": "следующая вкладка", "следущая вкладка": "следующая вкладка",
                             "закрыть вкладку": "закрой вкладку", "вкладку закрой": "закрой вкладку",
                             "сделай видео на весь экран": "на весь экран", "весь экран": "во весь экран",
                             "выйти из полного экрана": "выйди из полного экрана", "пропускай рекламу": "пропусти рекламу",
                             "открой дискорт": "открой дискорд", "ютуб": "открой ютуб", "открой мой стим": "открой стим",
                             "страницу обнови": "обнови страницу", "сделай погромче звук": "погромче"}.items():
            with self.subTest(text):
                said = app.guess(text)
                self.assertIsNotNone(said)
                tables = {**app.KEYS, **app.WINDOW, **app.FULLSCREEN, **dict.fromkeys(app.SKIP_AD, "ad")}
                self.assertEqual(tables.get(said, said), tables.get(phrase, phrase))
        for text in ("купить молоко", "не закрывай вкладку", "закрой вкладку ютуб", "выключи", "выключи компьютор",
                     "перезагрузи", "закрой игрушку", "открой сейф", "закрой окошко", "", "на"):
            with self.subTest(text):
                self.assertIsNone(app.guess(text))
        self.assertEqual(app.command("Ну давай вкладку следующую"), "Понял как «следующая вкладка». Готово")
        app.command("Сири, можешь открыть-ка мне пожалуйста ютуб")
        self.startfile.assert_called_once_with("https://www.youtube.com")
        app.command("хочу посмотреть твич")
        self.startfile.assert_called_with("https://www.twitch.tv")
        for text in ("запиши закрой вкладку следующую", "напечатай ну давай на весь экран"):  # чужой текст не трогаем
            self.assertNotIn("Понял как", app.command(text))
        self.assertEqual(self.powershell.call_args[0][1], "ну давай на весь экран")
        self.run.assert_not_called()

    def test_split(self):
        for text, parts in {"Сири, открой ютуб и сделай погромче": ["открой ютуб", "сделай погромче"],
                            "сначала сверни все, а потом открой стим": ["сверни все", "открой стим"],
                            "открой ютуб, пожалуйста": ["открой ютуб"],
                            "открой стим и запиши купить хлеб и молоко": ["открой стим", "запиши купить хлеб и молоко"],
                            "найди борщ и салат": ["найди борщ и салат"],
                            "таймер на 1 час и 20 минут": ["таймер на 1 час и 20 минут"],
                            "закрой вкладку, которая открыта": ["закрой вкладку, которая открыта"],
                            "": [""], "пожалуйста": [""]}.items():
            self.assertEqual(app.split(text), parts, text)
        for table in (app.KEYS, app.WINDOW, app.FULLSCREEN, app.POWER, app.SKIP_AD, app.MODES, app.APPS, app.SITES):
            for phrase in table:
                self.assertEqual(app.split(phrase), [phrase])

    @patch(f"{app.__name__}.time.sleep")
    def test_several(self, sleep):
        self.assertEqual(app.command("открой ютуб и громкость 50 и запиши его и ее"), "Открываю ютуб. Громкость 50. Записал")
        sleep.assert_called_once()
        self.assertIn("его и ее", (app.DIR / "notes.txt").read_text("utf-8"))
        self.windows.return_value = [(1, "Discord"), (2, "Вкладка - Google Chrome")]
        app.command("закрой хром и дискорд")
        self.assertEqual([call[0][0] for call in self.windll.user32.PostMessageW.call_args_list], [2, 1])
        for mode in app.MODES:
            self.assertNotIn("Не ", app.command(mode))
        self.run.assert_not_called()

    @patch(f"{app.__name__}.move_window", return_value="Перенёс")
    def test_move(self, move):
        self.windows.return_value = [(1, "Discord"), (2, "Вкладка - Google Chrome")]
        self.active_window.return_value = 3
        for text, call in {"перенеси хром на второй монитор": (2, "втор"), "Перекинь окно хрома на левый экран": (2, "лев"),
                           "перенеси на другой мониот дискорд": (1, "друг"), "перенеси одно окно на второй монитор": (3, "втор"),
                           "перенеси его на главный монитор": (3, "главн")}.items():
            self.assertEqual(app.command(text), "Перенёс", text)
            move.assert_called_with(*call)
        post = self.windll.user32.PostMessageW
        for text, window in {"перенеси хром на второй монитор и разверни его": 2, "перенеси одно окно на второй монитор и разверни его": 3,
                             "разверни дискорд на весь экран": 1}.items():
            app.command(text)
            post.assert_called_with(window, 0x112, 0xF030, 0)
        for text in ("перенеси хром на второй монитор и дискорд", "перенеси хром на левый монитор и дискорд на второй монитор"):
            app.command(text)
            move.assert_called_with(1, "втор")
        move.reset_mock()
        self.assertIn("Не нашёл", app.command("перенеси стим на второй монитор"))
        move.assert_not_called()

    def test_restore(self):
        user32, hidden = self.windll.user32, set()
        user32.IsIconic.side_effect = lambda window: window in hidden
        self.addCleanup(app.minimized.clear)
        self.windows.return_value = [(1, "Discord"), (2, "Вкладка - Google Chrome"), (3, "Steam")]
        self.active_window.return_value = 3
        for text, window in {"сверни окно": 3, "сверни хром": 2}.items():
            app.command(text)
            user32.PostMessageW.assert_called_with(window, 0x112, 0xF020, 0)
            hidden.add(window)
        self.active_window.return_value = 1  # активным стало другое окно
        for window in (2, 3):  # возвращаем в обратном порядке
            self.assertEqual(app.command("разверни окно"), "Готово")
            user32.PostMessageW.assert_called_with(window, 0x112, 0xF120, 0)
            hidden.remove(window)
        app.command("разверни окно")
        user32.PostMessageW.assert_called_with(1, 0x112, 0xF030, 0)
        self.active_window.return_value = None
        self.assertIn("Нет", app.command("разверни окно"))
        hidden.add(1)  # свернули мышкой
        app.command("разверни окно")
        user32.PostMessageW.assert_called_with(1, 0x112, 0xF120, 0)

    def test_player(self):
        post = self.windll.user32.PostMessageW
        self.windll.user32.MapVirtualKeyW.return_value = 1
        self.browser_window.return_value = 42
        self.windows.return_value = [(42, "Котики - YouTube - Google Chrome")]
        for text, keys in {"перемотай на 30 секунд": (0x4C, 3), "назад на минуту": (0x4A, 6), "вперед на 10 секунд": (0x4C, 1),
                           "отмотай на 20 секунд": (0x4A, 2), "перемотай видео назад": (0x4A, 1), "перемотай на полминуты назад": (0x4A, 3),
                           "вперёд": (0x4C, 1), "субтитры": (0x43, 1), "включи видео сначала": (0x30, 1)}.items():
            post.reset_mock()
            self.assertEqual(app.command(text), "Готово", text)
            self.assertEqual((post.call_args[0][2], post.call_count / 2), keys, text)
        post.reset_mock()
        self.windows.return_value = [(42, "Почта - Google Chrome")]
        self.assertIn("не Ютуб", app.command("перемотай на 30 секунд"))
        post.assert_not_called()

    def test_remind_and_notes(self):
        for text in ("напомни через 20 минут проверить духовку и суп", "Напомни мне проверить духовку и суп через 20 минут"):
            self.assertIn("20 мин", app.command(text))
            seconds, ring, (message,) = self.Timer.call_args[0]
            self.assertEqual((seconds, ring), (1200, app.ring))
            self.assertEqual(message, "проверить духовку и суп")
        self.Timer.reset_mock()
        self.assertIn("Не понял", app.command("напомни завтра позвонить"))
        self.Timer.assert_not_called()
        self.assertIn("нет", app.command("прочитай заметки"))
        app.command("запиши купить молоко")
        app.command("запиши позвонить")
        self.assertEqual(app.command("прочитай заметки"), "Последние заметки: купить молоко; позвонить")

    def test_pick_monitor(self):
        main, left, right = screens = [((x, 0, x + 100, 100), None, x == 0) for x in (0, -100, 100)]
        for where, screen in {"главн": main, "втор": left, "лев": left, "прав": right, "друг": left}.items():
            self.assertEqual(app.pick_monitor(screens, main, where), screen)
        self.assertEqual(app.pick_monitor(screens, right, "друг"), main)

    def test_volume(self):
        app.command("громкость на 30%")
        self.assertEqual([call[0][0] for call in self.press.call_args_list], [0xAE] * 50 + [0xAF] * 15)

    def test_timer(self):
        for text, seconds in {"таймер на 20 минут": 1200, "таймер на минуту": 60, "таймер на полчаса": 1800,
                              "таймер на 1 час 20 минут": 4800, "таймер на 1,5 часа": 5400}.items():
            app.command(text)
            self.assertEqual(self.Timer.call_args[0][0], seconds, text)
        self.Timer.reset_mock()
        for text in ("таймер", "таймер на полтора часа", "таймер на 999 часов"):
            self.assertIn("Не понял", app.command(text))
        self.Timer.assert_not_called()

    def test_server(self):
        server = app.make_server("127.0.0.1", 0, "k" * 16)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        def post(key, path, data):
            url = f"http://127.0.0.1:{server.server_port}/{key}/{path}"
            try:
                with urllib.request.urlopen(url, data) as r:
                    return r.status
            except urllib.error.HTTPError as e:
                e.close()
                return e.code

        body = json.dumps({"text": "пауза"}).encode()
        self.assertEqual(post("wrong", "cmd", body), 404)
        self.press.assert_not_called()
        self.assertEqual(post("k" * 16, "cmd", body), 200)
        self.press.assert_called_once()
        self.assertEqual(post("k" * 16, "cmd", b"x" * 20_001), 413)
        self.assertEqual(post("k" * 16, "photo", b"MZ not a photo"), 500)
        self.assertEqual(list((app.DIR / "photos").iterdir()), [])
        self.assertEqual(post("k" * 16, "photo", b"\xff\xd8\xff data"), 200)
        self.startfile.assert_called_once()
        video = b"\0\0\0\x14ftypqt  " + b"v" * 3_000_000
        self.assertEqual(post("k" * 16, "photo", video), 200)
        self.startfile.assert_called_once()
        saved = {path.suffix: path.read_bytes() for path in (app.DIR / "photos").iterdir()}
        self.assertEqual(saved, {".jpg": b"\xff\xd8\xff data", ".mov": video})
        self.assertEqual(post("k" * 16, "save", b"\xff\xd8\xff data"), 200)
        self.startfile.assert_called_once()
        with self.assertRaises(ConnectionError):
            app.save_media(io.BytesIO(video), len(video) + 1, True)
        self.assertEqual(len(list((app.DIR / "photos").iterdir())), 3)


if __name__ == "__main__":
    unittest.main()
