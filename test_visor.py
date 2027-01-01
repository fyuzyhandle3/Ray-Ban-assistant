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
from unittest.mock import Mock, patch

import visor as app


# Настоящие функции: в тестах вместо них заглушки
BROWSERS, ACTIVE_WINDOW, START_TIMER = app.browsers, app.active_window, app.start_timer


SCREENS = [((0, 0, 2560, 1440), (0, 0, 2560, 1400), True), ((-1920, 0, 0, 1080), (-1920, 0, 0, 1040), False)]  # главный монитор и второй, слева от него


class Test(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for name in ("press", "powershell", "os.startfile", "subprocess.run", "start_timer", "ctypes.windll", "browsers",
                     "active_window", "every_window"):
            p = patch(f"{app.__name__}.{name}")
            setattr(self, name.split(".")[-1], p.start())
            self.addCleanup(p.stop)
        self.windows, self.browsers.return_value, self.second = self.every_window, [7], set()  # second: окна на втором мониторе
        self.windll.user32.IsIconic.return_value = False
        self.windll.user32.MonitorFromWindow.side_effect = lambda window, _: window in self.second
        for name, value in {"DIR": Path(folder.name), "SHORTCUTS": [(Path(folder.name), "*")], "store_apps": dict, "asked": None,
                            "monitors": lambda: SCREENS, "monitor": lambda number: SCREENS[number]}.items():
            p = patch.object(app, name, value)
            p.start()
            self.addCleanup(p.stop)

    def desktop(self, windows, active, second=()):
        """Открытые окна [(окно, заголовок)]. Какие из них браузеры и какое активное, решает настоящий код."""
        user32, self.windows.return_value = self.windll.user32, windows
        self.second.update(second)
        user32.GetForegroundWindow.return_value, user32.GetWindow.return_value = active, 0
        self.browsers.side_effect, self.active_window.side_effect = BROWSERS, ACTIVE_WINDOW
        p = patch.object(app, "program", lambda window, full=False: "chrome.exe" if "Chrome" in dict(windows)[window] else "other.exe")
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
        for bad in ("", "выключи", "выключи музыку", "открой сейф", "выключи компьютер, если я усну", "выключи компьютер через 99 часов", "выключи компьютер через никогда"):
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
                          "открой ютубчик": "https://www.youtube.com",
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
            self.windll.user32.PostMessageW.assert_called_once_with(self.browsers.return_value[0], 0x112, 34015, 0)
            self.windll.user32.PostMessageW.reset_mock()
        for text, code in {"Открой вкладку": 34014, "открой новую вкладку в браузере": 34014, "новая вкладка": 34014,
                           "открой следующую вкладку": 34016, "предыдущую вкладку": 34017}.items():
            app.command(text)
            self.windll.user32.PostMessageW.assert_called_once_with(self.browsers.return_value[0], 0x112, code, 0)
            self.windll.user32.PostMessageW.reset_mock()
        self.startfile.assert_not_called()
        app.command("открой вкладку chess.com")
        self.startfile.assert_called_once_with("https://chess.com")
        self.browsers.return_value = []
        self.assertIn("Не нашёл", app.command("закрой вкладку"))
        self.windll.user32.PostMessageW.assert_not_called()
        (app.DIR / "Google Chrome.lnk").touch()
        app.command("открой вкладку")  # браузер закрыт, поэтому открываем его
        self.startfile.assert_called_with(app.DIR / "Google Chrome.lnk")

    def test_phrases(self):
        tables = [app.KEYS, app.WINDOW, app.FULLSCREEN, app.POWER, app.SKIP_AD, app.MODES, app.SUBTITLES, app.RESTART, app.NOTES,
                  app.CANCEL, app.NO_TIMER, app.LOCK]
        words = [word for table in tables for word in table]
        self.assertEqual(len(words), len(set(words)), "одна фраза в двух таблицах")
        for word in [*words, *app.APPS, *app.SITES]:
            self.assertEqual(word, word.strip().lower().replace("ё", "е"))
        with patch.object(app, "find_program", return_value=("имя", "ярлык")), patch.object(app.time, "sleep"):
            buttons = [text for groups in app.PANELS.values() for items in groups.values() for _, text in items]
            for word in [*buttons, *(text for text, _ in app.catalog())]:
                if app.located(word):
                    self.assertNotRegex(app.command(word), "Не знаю|Не уверен|Понял как")
                else:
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
            self.assertRegex(app.command(text), "Не нашёл|Не вижу")
        self.active_window.return_value = None
        self.assertIn("Нет", app.command("закрой окно"))
        for text in ("закрой это", "закрой", "закрепи вкладку"):
            app.command(text)
        self.windll.user32.PostMessageW.assert_not_called()
        self.windows.return_value, self.browsers.return_value = [(2, "Discord | Друзья - Google Chrome")], [2]
        app.command("закрой дискорд")  # открыт сайтом: закрываем вкладку, а не весь браузер
        self.windll.user32.PostMessageW.assert_called_once_with(2, 0x112, 34015, 0)
        self.windll.user32.PostMessageW.return_value = 0
        self.assertIn("администратора", app.command("закрой хром"))

    def test_skip_ad(self):
        self.browsers.return_value = [42]
        self.assertEqual(app.command("Пропусти рекламу."), "Пропустил")
        script, window = self.powershell.call_args[0]
        self.assertIn("-match 'ytp-(skip-ad|ad-skip)-button'", script)
        self.assertEqual(window, "42")
        self.powershell.return_value = False
        self.assertIn("нет", app.command("пропусти рекламу"))

    @patch(f"{app.__name__}.time.sleep")
    def test_fullscreen(self, sleep):
        post, style = self.windll.user32.PostMessageW, self.windll.user32.GetWindowLongW
        self.windll.user32.MapVirtualKeyW.return_value = 1
        self.browsers.return_value, self.windll.user32.GetForegroundWindow.return_value = [42], 42
        style.return_value = 0x16CF0000  # обычное окно
        self.assertIn("не включён", app.command("обратно"))
        self.windows.return_value = [(42, "Котики - YouTube - Google Chrome")]
        self.assertEqual(app.command("Во весь экран"), "Готово")  # клавиша F не помогла, нажали кнопку плеера
        self.assertEqual([call[0][1:3] for call in post.call_args_list], [(0x100, 0x46), (0x101, 0x46)])
        self.assertIn("ytp-fullscreen-button", self.powershell.call_args[0][0])
        post.reset_mock()
        self.windows.return_value = [(42, "Chess.com - Google Chrome")]
        self.powershell.return_value = False  # плеера нет или открыто поле ввода: «f» попала бы в текст
        app.command("во весь экран")
        self.powershell.assert_called_with(app.PLAYER, "42")
        post.assert_called_once_with(42, 0x112, 34030, 0)
        style.return_value = 0x16000000  # на весь экран
        self.assertIn("Уже", app.command("на весь экран"))
        post.assert_called_once()
        app.command("выйди из полного экрана")
        self.assertEqual(post.call_count, 2)
        post.reset_mock()  # Киного: развёрнут браузер, а не видео, и впереди другое окно
        self.powershell.return_value, self.windll.user32.GetForegroundWindow.return_value = True, 7
        style.side_effect = [0x16000000, 0x16CF0000, 0x16000000]
        self.assertEqual(app.command("во весь экран"), "Готово")
        self.assertEqual([call[0][1:3] for call in post.call_args_list], [(0x112, 34030), (0x6, 1), (0x100, 0x46), (0x101, 0x46), (0x6, 0)])
        post.reset_mock()  # сверху Телеграм, а эфир на Твиче идёт в окне под ним
        self.browsers.return_value, style.side_effect = [7, 42], [0x16CF0000, 0x16000000]
        self.powershell.side_effect = lambda script, window: "$best" in script or window == "42"  # F можно нажать в обоих окнах
        self.assertEqual(app.command("во весь экран"), "Готово")
        self.assertEqual({call[0][0] for call in post.call_args_list}, {42})

    def test_understand(self):
        for text, phrase in {"вкладку следующую": "следующая вкладка", "следущая вкладка": "следующая вкладка", "весь экран": "во весь экран",
                             "громкость сорок пять": "громкость 45", "выруби комп через час двадцать": "выключи компьютер через 1 час 20 минут",
                             "открой стим сверни все": "открой стим и сверни все", "буквы слишком маленькие": "увеличь шрифт"}.items():
            self.assertEqual(app.understand(text), (phrase, 1), text)
        for text in ("купить молоко", "не закрывай вкладку", "выключи", "открой сейф", "", "на"):
            self.assertLess(app.understand(text)[1], 0.75, text)
        self.assertEqual(app.command("Перелистни на следующую вкладку"), "Готово")
        self.assertEqual(app.command("Включи мне погромче звук бро"), "Понял как «погромче звук». Готово")
        app.command("Сири, можешь открыть-ка мне пожалуйста ютуб")
        self.startfile.assert_called_once_with("https://www.youtube.com")
        for text in ("запиши закрой вкладку следующую", "напечатай ну давай на весь экран"):  # чужой текст не трогаем
            self.assertNotIn("Понял как", app.command(text))
        self.assertEqual(self.powershell.call_args[0][1], "ну давай на весь экран")
        self.run.assert_not_called()

    def test_confirm(self):
        post, said = self.windll.user32.PostMessageW, "Открой то что закрыл"
        self.assertEqual(app.command("да"), "Не знаю команду: да")  # ни о чём не спрашивали
        self.assertEqual(app.command(said), "Не уверен. Верни вкладку? Скажи: да")
        post.assert_not_called()
        self.assertEqual(app.command("Нет."), "Ладно. Научи меня на странице")
        app.command(said)
        app.command("пауза")  # другая команда снимает вопрос
        app.command("да")
        post.assert_not_called()
        app.command(said)
        app.command("Нет, закрой вкладку")
        post.assert_called_once_with(self.browsers.return_value[0], 0x112, 34015, 0)
        post.reset_mock()
        self.assertEqual(app.command(said + " и погромче звук бро"), "Готово. Не уверен. Верни вкладку? Скажи: да")
        self.assertEqual(app.command("Да, верни."), "Готово")
        self.assertEqual(app.command(said), "Готово")  # запомнил
        self.assertEqual([call[0][2] for call in post.call_args_list], [34028, 34028])
        app.command("абракадабра")
        app.command("да")
        self.startfile.assert_called_once_with("https://www.google.com/search?q=" + app.quote_plus("абракадабра"))
        app.command("включи мистера биста")
        app.command("да")
        self.assertIn("youtube.com/results", self.startfile.call_args[0][0])
        app.command("выключи комп если я усну")
        self.run.assert_not_called()
        app.command("да")
        self.assertEqual(self.run.call_args[0][0][:2], ["shutdown", "/s"])
        self.assertEqual(app.learned(), {"открой то что закрыл": "верни вкладку"})  # выключение и поиск не запоминаем
        (app.DIR / "learned.json").write_text("испорчен", "utf-8")
        self.assertEqual(app.command("пауза"), "Готово")

    def test_teach(self):
        def missed():
            return [said for said, phrase in app.learned().items() if not phrase]

        post, said = self.windll.user32.PostMessageW, "абракадабра налево"
        app.command("Абракадабра налево!")
        app.command("нет")
        self.assertEqual(missed(), [said])
        app.learn(said, "закрой вкладку")
        for text in (said, "Ну налево абракадабра, пожалуйста", "громче и абракадабра налево"):
            self.assertTrue(app.command(text).endswith("Готово"), text)
        self.assertEqual([call[0][2] for call in post.call_args_list], [34015] * 3)
        for text in ("да", "неа", "закрой", "закрой дискорд", "следующая вкладка", "а" * 200):  # тут учить нечему
            app.command(text)
        self.assertEqual(missed(), [])
        for number in range(7):
            app.command(f"абракадабра {number}")
        self.assertEqual(missed(), [f"абракадабра {number}" for number in range(2, 7)])
        self.assertEqual(app.learned()[said], "закрой вкладку")

    def test_forget_clear(self):
        """После обновления VISOR понял старую фразу: просьба научить его пропадает сама."""
        (app.DIR / "Wallpaper Engine.url").touch()
        for said in ("запусти wall pepper engine", "сделай погромче", "абракадабра", "открой то не знаю что"):
            app.learn(said, "")
        app.learn("сделай красиво", "пауза")
        app.forget_clear()
        self.assertEqual(app.learned(), {"абракадабра": "", "открой то не знаю что": "", "сделай красиво": "пауза"})

    def test_autostart(self):
        key = r"Software\VISOR-test"
        self.addCleanup(app.winreg.DeleteKey, app.winreg.HKEY_CURRENT_USER, key)
        with patch.object(app, "RUN", key):
            self.assertEqual([app.autostart(on) for on in (None, True, None, False, False)], [False, True, True, False, False])

    def test_already_open(self):
        with patch.object(app, "make_server") as make_server:
            app.main()  # окно VISOR уже есть: заглушка FindWindowW его «нашла»
        make_server.assert_not_called()
        self.windll.user32.SetForegroundWindow.assert_called_once_with(self.windll.user32.FindWindowW.return_value)

    def test_find_program(self):
        for name in ("Microsoft Excel", "Adobe Photoshop 2025", "Internet Explorer", "Soft"):
            (app.DIR / f"{name}.lnk").touch()
        with patch.object(app, "store_apps", return_value={"Spotify": "shell:AppsFolder\\Spotify!App"}):
            for name, found in {"эксель": "Microsoft Excel", "фотошоп": "Adobe Photoshop 2025", "спотифай": "Spotify", "soft": "Soft"}.items():
                self.assertEqual(app.find_program(name)[0], found)
            app.command("открой фотошоп")  # это программа, а не папка с фото
            self.startfile.assert_called_with(app.DIR / "Adobe Photoshop 2025.lnk")
            app.command("открой спотифай")
            self.startfile.assert_called_with("shell:AppsFolder\\Spotify!App")
            for name in ("свет", "дверь", "сейф", ""):
                self.assertIsNone(app.find_program(name))

    def test_wallpaper_engine(self):
        """Диктовка пишет название как попало, а ярлык ведёт в Steam, который запускает программу без окна."""
        link, exe = app.DIR / "Wallpaper Engine.url", app.DIR / "wallpaper64.exe"
        link.touch()
        with patch.object(app.winreg, "OpenKey"), patch.object(app.winreg, "QueryValueEx", return_value=(str(exe), 1)):
            app.command("открой обои")
            self.startfile.assert_called_once_with(link)  # сам файл удалили
            exe.touch()
            app.learn("запусти wall pepper engine", "")
            for text in ("Запусти wall pepper engine.", "открой вол пейпер энджин", "открой wolf paper engine", "открой обои", "Запусти Well Pepper Orange",
                         "wall pepper engine запусти", "Wall pepper engine", "открой wallpaper engine в стиме"):
                self.startfile.reset_mock()
                app.command(text)
                self.startfile.assert_called_once_with(str(exe), arguments="-showbrowse")
            self.assertEqual(app.learned(), {})  # понял, значит, учить больше не просит
            self.desktop([(1, "Сериал - Google Chrome")], 1)
            with patch.object(app, "move_window") as move, patch.object(app.time, "sleep") as sleep:
                app.command("открой обои на втором мониторе")
                move.assert_not_called()  # окно так и не появилось, чужое не трогаем
                sleep.reset_mock()
                sleep.side_effect = lambda _: sleep.call_count == 5 and self.windows.return_value.append((9, "Wallpaper Engine"))
                app.command("открой обои на втором мониторе")
                move.assert_called_once_with(9, "втор")
        (app.DIR / "Control Panel.lnk").touch()
        (app.DIR / "Counter-Strike 2.url").touch()
        self.startfile.reset_mock()
        app.command("понял")  # звучит как Panel
        self.startfile.assert_not_called()
        self.assertIsNone(app.find_program("кинотеатр"))

    def test_windows(self):
        """Всплывашка «Закладка добавлена» и окно самого VISOR командам не цель."""
        user32 = self.windll.user32
        user32.IsIconic.return_value = False
        user32.GetWindow.side_effect = lambda window, _: window == 1
        self.windows.return_value = [(1, "Закладка добавлена"), (2, "Вкладка - Google Chrome")]
        with patch.object(app, "program", return_value="chrome.exe"):
            self.assertEqual(BROWSERS(), [2])
        user32.GetForegroundWindow.return_value = 9

        def owner(window, pid):
            pid._obj.value = app.os.getpid() if window == 9 else 0

        user32.GetWindowThreadProcessId.side_effect = owner
        self.assertEqual(ACTIVE_WINDOW(), 1)
        user32.SetForegroundWindow.assert_called_once_with(1)

    def test_said(self):
        """Каждая фраза из phrases.txt делает то же, что её команда. После «-» фразы, на которые VISOR ничего не делает."""
        for name in {*app.APPS.values()} - {"Telegram"}:  # установлено всё, кроме Телеграма: он откроется сайтом
            if ":" not in name:
                (app.DIR / f"{name}.lnk").touch()
        user32, timer = self.windll.user32, threading.Timer(9, print)
        user32.MapVirtualKeyW.return_value = 1
        self.desktop([(1, "Discord"), (2, "Котики - YouTube - Google Chrome"), (3, "Steam"), (4, "Почта - Google Chrome")], 3, {4})
        notes = app.DIR / "notes.txt"

        def effects(text):
            """Что команда сделала бы с ПК."""
            app.asked = None
            notes.write_text("2026-12-31 10:00  молоко\n", "utf-8")
            answer = app.command(text)
            done = [mock.call_args_list[:] for mock in mocks] + [notes.read_text("utf-8")[25:].strip()[18:]]
            for mock in mocks:
                mock.reset_mock()
            return done if any(done) else "заметки" if "Последние заметки" in answer else None

        same = {"друг": "втор", "сосед": "втор", "перв": "главн", "основн": "главн"}  # когда мониторов два
        move = Mock(return_value="Перенёс")
        with (patch.object(app.time, "sleep"), patch.object(app, "move_window", lambda window, where: move(window, same.get(where, where))),
              patch.object(timer, "cancel") as cancel, patch.object(app.threading, "enumerate", return_value=[timer])):
            mocks = (self.press, self.powershell, self.startfile, self.run, self.start_timer, user32.PostMessageW, user32.LockWorkStation, move, cancel)
            for line in Path(__file__).with_name("phrases.txt").read_text("utf-8").splitlines():
                wanted, texts = line.split(" = ")
                user32.GetWindowLongW.return_value = 0 if "обратно" in wanted else 0xC00000
                expected = effects(wanted) if wanted != "-" else None
                self.assertEqual(expected is None, wanted == "-", wanted)
                for text in texts.split("; "):
                    if effects(text) != expected:
                        with self.subTest(text):
                            self.fail(f"это не «{wanted}»: {effects(text)}")

    def test_bring(self):
        """Фразы из журнала: диктовка искажает слова, а Хром открыт на обоих мониторах."""
        post = self.windll.user32.PostMessageW
        self.desktop([(1, "Стример - Twitch - Google Chrome"), (4, "Telegram Web - Google Chrome"), (5, "Discord"), (6, "Wallpaper UI")], 1, {4, 5})
        (app.DIR / "Wallpaper Engine.lnk").touch()
        for text, moves in {"Выведи браузер на первый монитор": [(4, "перв")], "выйди браузер на первый монитор": [(4, "перв")],
                            "выведи браузер на второй монитор": [(1, "втор")], "Перенеси Chrome Tchum на второй монитор": [(1, "втор")],
                            "перенеси твич на первый монитор": [(1, "перв")], "Принеси хром и Twitch": [(1, "друг")],
                            "Wallpaper сверни и браузер выстави на в первой монитор": [(4, "перв")],
                            "Алло дура браузер выведи": [], "не выводи браузер на первый монитор": [],
                            "Перенеси первую вкладку Chrome на второй монитор": []}.items():
            post.reset_mock()
            with self.subTest(text), patch.object(app, "move_window", return_value="Перенёс") as move, patch.object(app.time, "sleep"):
                app.asked = None
                app.command(text)
                self.assertEqual([call.args for call in move.call_args_list], moves)
                self.assertEqual([call.args[0] for call in post.call_args_list], [6] if "Wallpaper" in text else [])
        for text, windows in {"Сверни Val Paper Range": [6], "Wall Pepper engine сверни\nWall Pepper engine сверни": [6], "сверни обои": [6], "закрой обои": [6], "Закрой Wolf Pepper Ranch": [],
                              "Сильнее всего окна на втором мониторе": [4, 5]}.items():
            post.reset_mock()
            with self.subTest(text):
                app.asked = None
                app.command(text)
                self.assertEqual([call.args[0] for call in post.call_args_list], windows)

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

    @patch(f"{app.__name__}.time.sleep")
    def test_two_browsers(self, sleep):
        """Два Хрома на двух мониторах: команда попадает в тот, о котором сказали."""
        user32, post, hidden = self.windll.user32, self.windll.user32.PostMessageW, set()
        self.desktop([(1, "Сериал - Google Chrome"), (2, "Котики - YouTube - Google Chrome"), (3, "Discord")], 1, {2, 3})
        user32.IsIconic.side_effect = lambda window: window in hidden
        self.addCleanup(app.minimized.clear)

        def sent(text):
            """Кому и какую команду послал VISOR."""
            post.reset_mock()
            self.answer = app.command(text)
            return [(call[0][0], call[0][2]) for call in post.call_args_list if call[0][1] == 0x112]

        for text, calls in {"сверни хром на втором мониторе": [(2, 0xF020)], "сверни хром на первом мониторе": [(1, 0xF020)], "сверни хром": [(1, 0xF020)],
                            "Закрой Хром, который справа.": [(1, 0xF060)], "закрой второй хром": [(2, 0xF060)], "сверни хром на 2 мониторе": [(2, 0xF020)],
                            "сверни окно на втором мониторе": [(2, 0xF020)], "сверни дискорд на другом мониторе": [(3, 0xF020)],
                            "закрой вкладку на втором мониторе": [(2, 34015)], "закрой вкладку": [(1, 34015)], "закрой ютуб": [(2, 34015)],
                            "сверни оба хрома": [(1, 0xF020), (2, 0xF020)], "сверни хром и на первом и на втором мониторе": [(1, 0xF020), (2, 0xF020)],
                            "сверни все на втором мониторе": [(2, 0xF020), (3, 0xF020)], "закрой хром и дискорд на втором мониторе": [(2, 0xF060), (3, 0xF060)],
                            "сверни хром на первом и закрой на втором": [(1, 0xF020), (2, 0xF060)], "закрой другое окно хрома": [(2, 0xF060)],
                            "закрой дискорд на первом мониторе": [], "закрой хром на дальнем мониторе": []}.items():
            self.assertEqual(sent(text), calls, text)
        self.assertEqual(sent("закрой стим на втором мониторе"), [])
        self.assertIn("на втором мониторе", self.answer)
        self.assertIn("на каком мониторе", app.command("закрой хром на дальнем мониторе"))
        self.assertEqual(sent("закрой второе окно"), [])
        self.assertEqual(self.answer, "Не уверен. Закрой окно на втором мониторе? Скажи: да")
        self.assertEqual(sent("да"), [(2, 0xF060)])
        hidden.add(2)
        self.assertEqual(sent("разверни хром"), [(2, 0xF120)])  # один свёрнут, его и просят вернуть
        hidden.clear()
        sent("пропусти рекламу")
        self.assertEqual(self.powershell.call_args[0][1], "2")  # сверху другой Хром, а реклама на Ютубе
        app.command("открой чат гпт на втором мониторе")
        self.startfile.assert_called_with("chrome.exe", arguments="https://chatgpt.com")
        with patch.object(app, "move_window", return_value="Перенёс") as move:
            app.command("перенеси хром со второго монитора на первый")
            move.assert_called_with(2, "перв")
            self.second.clear()  # на втором мониторе пусто
            move.reset_mock()
            self.assertEqual(sent("покажи второй хром"), [])
            move.assert_not_called()
            app.command("разверни хром на втором мониторе")
            move.assert_called_with(1, "втор")
            app.command("открой дискорд на втором мониторе")
            move.assert_called_with(3, "втор")
        with patch.object(app, "monitors", return_value=SCREENS[:1]):
            self.assertEqual(sent("сверни хром на втором мониторе"), [])
            self.assertEqual(self.answer, "Не вижу второго монитора")
        self.assertEqual([app.pick_monitor(SCREENS, SCREENS[0], where) for where in ("больш", "маленьк")], SCREENS)

    def test_rewind(self):
        post = self.windll.user32.PostMessageW
        self.windll.user32.MapVirtualKeyW.return_value = 1
        self.browsers.return_value, self.windll.user32.GetForegroundWindow.return_value = [42], 42
        self.windows.return_value = [(42, "Фильм - Кинопоиск - Google Chrome")]
        for text, seconds in {"перемотай на 30 секунд": 30, "назад на минуту": -60, "вперед на 10 секунд": 10, "отмотай на 20 секунд": -20,
                              "перемотай видео назад": -10, "перемотай на полминуты назад": -30, "мотни на 45": 45, "включи видео сначала": -86400}.items():
            self.assertEqual(app.command(text), "Готово", text)
            script, value = self.powershell.call_args[0]
            self.assertEqual((script, float(value)), (app.SHIFT, seconds), text)
        post.assert_not_called()
        for text, code in {"назад": 33000, "вперёд": 33001}.items():  # не на Ютубе это страница, а не видео
            app.command(text)
            post.assert_called_with(42, 0x112, code, 0)
        post.reset_mock()
        self.powershell.return_value = False  # Windows не видит видео
        self.assertIn("Не нашёл", app.command("перемотай на 30 секунд"))
        self.assertIn("только на Ютубе", app.command("субтитры"))
        post.assert_not_called()
        self.windows.return_value = [(42, "Котики - YouTube - Google Chrome")]
        for text, keys in {"перемотай на 30 секунд": (0x4C, 3), "назад на минуту": (0x4A, 6), "назад": (0x4A, 1), "субтитры": (0x43, 1)}.items():
            post.reset_mock()
            self.assertEqual(app.command(text), "Готово", text)
            self.assertEqual((post.call_args[0][2], post.call_count / 2), keys, text)

    def test_remind_and_notes(self):
        for text in ("напомни через 20 минут проверить духовку и суп", "Напомни мне проверить духовку и суп через 20 минут"):
            self.assertIn("20 минут", app.command(text))
            self.start_timer.assert_called_with(1200, "проверить духовку и суп")
        self.start_timer.reset_mock()
        self.assertIn("Не понял", app.command("напомни завтра позвонить"))
        self.start_timer.assert_not_called()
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
        for text, seconds in {"таймер на 20 минут": 1200, "таймер на минуту": 60, "таймер на полчаса": 1800, "таймер на 1 час 20 минут": 4800,
                              "таймер на 1,5 часа": 5400, "таймер на полтора часа": 5400, "таймер на час двадцать": 4800, "таймер на 5": 300,
                              "таймер на сто двадцать минут": 7200, "поставь таймер минут на сорок": 2400, "таймер на минуту тридцать": 90,
                              "таймер на два с половиной часа": 9000}.items():
            self.assertEqual(app.command(text), "Таймер на " + app.spoken(seconds), text)
            self.start_timer.assert_called_with(seconds)
        self.start_timer.reset_mock()
        for text in ("таймер", "поставь таймер"):
            self.assertIn("Не понял время", app.command(text))
        app.command("таймер на 999 часов")
        self.start_timer.assert_not_called()
        self.assertEqual([app.spoken(seconds) for seconds in (3600, 7260, 1260, 75.4)], ["1 час", "2 часа 1 минуту", "21 минуту", "1 минуту 15 секунд"])
        self.assertEqual(app.command("отмени таймер"), "Таймеров нет")
        START_TIMER(100)
        self.assertEqual(app.command("отмени таймер"), "Таймер отменён")

    def test_new_address(self):
        old = app.load_key()
        server = app.make_server("127.0.0.1", 0, old)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        def ask(key, data=None):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{server.server_port}/{key}/{'cmd' if data else ''}", data) as r:
                    return r.status, r.read().decode()
            except urllib.error.HTTPError as e:
                with e:
                    return e.code, e.read().decode()

        page, body = ask(old)[1], json.dumps({"text": "пауза"}).encode()
        for title, steps in app.GUIDE.items():
            self.assertTrue(title in page and all(step in page for step in steps), title)
        self.assertNotRegex(page, "_JSON|GUIDE_HTML")
        server.key = app.new_key()
        self.assertEqual([ask(old), ask(old, body)], [(404, app.STALE)] * 2)
        self.press.assert_not_called()
        self.assertEqual(ask(server.key, body), (200, "Готово"))
        self.assertEqual(app.load_key(), server.key)  # останется и после перезапуска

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

        def missed():
            with urllib.request.urlopen(f"http://127.0.0.1:{server.server_port}/{'k' * 16}/missed") as r:
                return json.load(r)

        app.command("абракадабра")
        app.command("тарабарщина")
        self.assertEqual(missed(), ["тарабарщина", "абракадабра"])
        for said, text in (("тарабарщина", "пауза"), ("абракадабра", None)):
            self.assertEqual(post("wrong", "teach", json.dumps({"said": said, "text": text}).encode()), 404)
            self.assertEqual(post("k" * 16, "teach", json.dumps({"said": said, "text": text}).encode()), 200)
        self.assertEqual((missed(), app.learned()), ([], {"тарабарщина": "пауза"}))
        self.assertEqual(post("k" * 16, "teach", json.dumps({"said": "тарабарщина", "text": ""}).encode()), 200)  # передумал
        self.assertEqual(missed(), ["тарабарщина"])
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
