"""Проверки модуля без интерфейса QGIS. Запуск: tests/run_tests.sh

Настройки QGIS уводятся во временный профиль tests/_profile.
"""

import math
import os
import re
import shutil
import sys
import unittest
import warnings

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from qgis.PyQt.QtCore import QCoreApplication, QSettings  # noqa: E402

PROFILE = os.path.join(HERE, "_profile")
shutil.rmtree(PROFILE, ignore_errors=True)
QSettings.setDefaultFormat(QSettings.Format.IniFormat)
QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, PROFILE)
ORG = "project-utm-crs-tests"
QCoreApplication.setOrganizationName(ORG)
QCoreApplication.setApplicationName(ORG)

from qgis.core import (  # noqa: E402
    Qgis,
    QgsApplication,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsCoordinateTransformContext,
    QgsPointXY,
    QgsProject,
    QgsRectangle,
    QgsVectorLayer,
)
from qgis.gui import QgsMapCanvas  # noqa: E402
from qgis.PyQt import sip  # noqa: E402
from qgis.PyQt.QtCore import QEvent  # noqa: E402
from qgis.PyQt.QtNetwork import QNetworkReply  # noqa: E402
from qgis.PyQt.QtWidgets import QMainWindow, QMenu, QPushButton, QToolBar  # noqa: E402

app = QgsApplication([], True, PROFILE)
if os.environ.get("QGIS_PREFIX_PATH"):
    app.setPrefixPath(os.environ["QGIS_PREFIX_PATH"], True)
app.initQgis()
# initQgis() переносит настройки в профиль default организации: возвращаем во временный
QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, PROFILE)
assert QSettings().fileName().startswith(PROFILE), QSettings().fileName()

with warnings.catch_warnings():
    warnings.simplefilter("error", DeprecationWarning)
    import project_utm_crs  # noqa: E402
    from project_utm_crs import dialog as dialog_module, gost, msk, utm  # noqa: E402
    from project_utm_crs.plugin import ProjectUtmCrsPlugin  # noqa: E402

CTX = QgsCoordinateTransformContext()


class ZoneTest(unittest.TestCase):
    def test_known_points(self):
        cases = [
            ((37.62, 55.75), 32637, "Москва"),
            ((82.92, 55.03), 32644, "Новосибирск"),
            ((30.32, 59.94), 32636, "Санкт-Петербург"),
            ((135.07, 48.48), 32653, "Хабаровск"),
            ((-58.38, -34.60), 32721, "Буэнос-Айрес"),
            ((151.21, -33.87), 32756, "Сидней"),
            ((-0.13, 51.51), 32630, "Лондон"),
            ((0.0, 0.0), 32631, "0°, 0°"),
            ((36.0, 50.0), 32637, "граница зон 36/37"),
            ((-180.0, 10.0), 32601, "180° з. д."),
            ((180.0, 10.0), 32601, "180° в. д. = 180° з. д."),
            ((179.99, 10.0), 32660, "зона 60"),
            ((5.32, 60.39), 32632, "Берген: исключение, зона 32"),
            ((2.0, 60.0), 32631, "Шетланды: без исключения"),
            ((15.63, 78.22), 32633, "Шпицберген, Лонгйир: 33"),
            ((25.0, 78.0), 32635, "Шпицберген: 35"),
            ((40.0, 80.0), 32637, "Земля Франца-Иосифа: 37"),
            ((50.0, 80.0), 32639, "восточнее 42°: обычная зона"),
        ]
        for (lon, lat), epsg, name in cases:
            with self.subTest(name):
                self.assertEqual(utm.epsg_for(lon, lat), epsg)

    def test_point_in_other_crs(self):
        # Москва в Web Mercator
        merc = QgsCoordinateReferenceSystem("EPSG:3857")
        p = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:4326"), merc, CTX) \
            .transform(QgsPointXY(37.62, 55.75))
        crs, err = utm.crs_for_point(p, merc, CTX)
        self.assertIsNone(err)
        self.assertEqual(crs.authid(), "EPSG:32637")
        # Та же точка в UTM 36N остаётся зоной 37
        u36 = QgsCoordinateReferenceSystem("EPSG:32636")
        p = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:4326"), u36, CTX) \
            .transform(QgsPointXY(37.62, 55.75))
        self.assertEqual(utm.crs_for_point(p, u36, CTX)[0].authid(), "EPSG:32637")

    def test_polar_and_invalid(self):
        wgs = QgsCoordinateReferenceSystem("EPSG:4326")
        crs, err = utm.crs_for_point(QgsPointXY(30, 85), wgs, CTX)
        self.assertIsNone(crs)
        self.assertIn("84", err)
        crs, err = utm.crs_for_point(QgsPointXY(30, -81), wgs, CTX)
        self.assertIsNone(crs)
        crs, err = utm.crs_for_point(QgsPointXY(0, 0), QgsCoordinateReferenceSystem(), CTX)
        self.assertIsNone(crs)
        self.assertTrue(err)


class MessageBar:
    def __init__(self):
        self.messages = []

    def pushMessage(self, title, text, level, duration):
        self.messages.append((text, level))


class Iface:
    alive = []  # окна живут до конца прогона, как главное окно QGIS: иначе на 4.4 segfault

    def __init__(self):
        self.alive.append(self)
        self.window = QMainWindow()
        self.canvas = QgsMapCanvas(self.window)
        self.bar = MessageBar()
        self.menu = []
        self.plugin_menu = QMenu("Модули")

    def mainWindow(self): return self.window
    def mapCanvas(self): return self.canvas
    def messageBar(self): return self.bar
    def addToolBar(self, name):
        # как в настоящем QGIS: панель в окне, но владеет ею Python
        bar = QToolBar(name)
        self.window.addToolBar(bar)
        sip.transferback(bar)
        return bar
    def pluginMenu(self): return self.plugin_menu
    def addPluginToMenu(self, m, a): self.menu.append((m, a.text()))
    def removePluginMenu(self, m, a): self.menu.remove((m, a.text()))


def toolbars(iface):
    app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    return [b for b in iface.window.findChildren(QToolBar) if b.objectName() == "AltanEcoToolbar"]


def reverse_answer(iso, state):
    return {"address": {"state": state, "ISO3166-2-lvl4": iso, "country": "Россия",
                        "country_code": "ru"}}


class Reply:
    """Ответ сети для проверки разбора: QgsNetworkReplyContent нам не создать."""

    def __init__(self, error, content):
        self._error, self._content = error, content

    def error(self): return self._error

    def content(self): return self._content


class NetworkTest(unittest.TestCase):
    def test_timeout_reads_as_no_connection(self):
        """Истёкший срок: у ответа ошибка и пустое тело — это «нет связи», а не «непонятный ответ»."""
        reply = Reply(QNetworkReply.NetworkError.OperationCanceledError, b"")
        answer, error = msk._answer_from_reply(reply)
        self.assertIsNone(answer)
        self.assertEqual(error, msk.NO_ANSWER)

    def test_empty_body_reads_as_no_connection(self):
        answer, error = msk._answer_from_reply(Reply(QNetworkReply.NetworkError.NoError, b"  "))
        self.assertIsNone(answer)
        self.assertEqual(error, msk.NO_ANSWER)

    def test_broken_body(self):
        answer, error = msk._answer_from_reply(Reply(QNetworkReply.NetworkError.NoError, b"<html>"))
        self.assertIsNone(answer)
        self.assertIn("ответил непонятно", error)

    def test_good_body(self):
        reply = Reply(QNetworkReply.NetworkError.NoError, b'{"address": {"country_code": "ru"}}')
        answer, error = msk._answer_from_reply(reply)
        self.assertIsNone(error)
        self.assertEqual(answer["address"]["country_code"], "ru")

    def test_shared_texts_without_buttons(self):
        """msk.py копируется в другие модули: названий кнопок этого окна в нём быть не должно."""
        for text in (msk.NO_ANSWER,
                     msk._answer_from_reply(Reply(QNetworkReply.NetworkError.NoError, b"<html>"))[1]):
            self.assertNotIn("Определить заново", text)
            self.assertNotIn("нажмите", text.lower())

    def test_request_waits_ten_seconds(self):
        """Свой срок ожидания: общий таймаут сети QGIS — 60 с, столько ждать незачем."""
        request = msk._request(39.7, 47.2)
        self.assertEqual(request.transferTimeout(), msk.TIMEOUT_MS)
        self.assertLessEqual(msk.TIMEOUT_MS, 15000)
        self.assertIn(b"project_utm_crs", bytes(request.rawHeader(b"User-Agent")))
        self.assertIn("lat=47.200&", request.url().toString())  # три знака — решение 2026-10-01


class MskDataTest(unittest.TestCase):
    def test_set(self):
        data = msk.items()
        self.assertEqual(len(data), 257)
        self.assertEqual(len({i["name"] for i in data}), len(data))
        self.assertEqual(len({i["code"] for i in data}), 81)
        # Крым (90): Nominatim отдаёт его с country_code ua и без ISO3166-2-lvl4
        known = set(msk.ISO_TO_CODE.values()) | {90}
        for item in data:
            with self.subTest(item["name"]):
                self.assertIn(item["code"], known)
                self.assertTrue(QgsCoordinateReferenceSystem.fromProj(item["proj"]).isValid())
                self.assertIsNotNone(msk.central_meridian(item))

    def test_region(self):
        self.assertEqual(msk.region_from_reverse(reverse_answer("RU-MOS", "Московская область")),
                         (50, "Московская область"))
        self.assertEqual(msk.region_from_reverse(reverse_answer("RU-MOW", "Москва"))[0], 77)
        self.assertEqual(msk.region_from_reverse(reverse_answer("RU-YAN", "ЯНАО"))[0], 89)
        # без ISO-кода — по названию субъекта
        self.assertEqual(msk.region_from_reverse(reverse_answer("", "Тюменская область"))[0], 72)
        answer = {"address": {"country": "Казахстан", "country_code": "kz", "state": "x"}}
        self.assertEqual(msk.region_from_reverse(answer), (None, "Казахстан"))
        self.assertEqual(msk.region_from_reverse(None)[0], None)

    def test_zone_choice(self):
        self.assertEqual(msk.zones_for(50, 38.3)[0]["name"], "МСК-50 зона 2 Московская область")
        self.assertEqual(msk.zones_for(50, 35.8)[0]["name"], "МСК-50 зона 1 Московская область")
        zones = msk.zones_for(72, 68.0)  # несколько вариантов: основной первым
        self.assertEqual(zones[0]["variant"], "")
        self.assertEqual(len(zones), 14)
        self.assertEqual(msk.zones_for(17, 94.0), [])  # Тывы в наборе нет

    def test_short_name_and_item_for_crs(self):
        item = msk.zones_for(50, 36.6)[0]
        self.assertEqual(msk.short_name(item), "МСК-50 зона 1")
        exact = QgsCoordinateReferenceSystem.fromProj(item["proj"])
        self.assertEqual(msk.item_for_crs(exact), item)
        # пользовательская СК из набора узнаётся по строке PROJ
        self.assertEqual(msk.item_for_crs(msk.crs_for(item)), item)
        self.assertIsNone(msk.item_for_crs(QgsCoordinateReferenceSystem("EPSG:4326")))
        self.assertIsNone(msk.item_for_crs(QgsCoordinateReferenceSystem()))

    def test_crs_registered_once(self):
        item = [i for i in msk.items() if i["name"].startswith("МСК-50 зона 2")][0]
        registry = QgsApplication.coordinateReferenceSystemRegistry()
        before = len(registry.userCrsList())
        crs = msk.crs_for(item)
        self.assertTrue(crs.authid().startswith("USER:"), crs.authid())
        self.assertEqual(crs.description(), item["name"])
        self.assertEqual(msk.crs_for(item), crs)
        self.assertEqual(len(registry.userCrsList()), before + 1)
        wgs = QgsCoordinateReferenceSystem("EPSG:4326")
        exact = QgsCoordinateReferenceSystem.fromProj(item["proj"])
        a = QgsCoordinateTransform(wgs, crs, CTX).transform(QgsPointXY(38.3, 55.9))
        b = QgsCoordinateTransform(wgs, exact, CTX).transform(QgsPointXY(38.3, 55.9))
        self.assertLess(a.distance(b), 0.001)

    @unittest.skipUnless(os.environ.get("MSK_ONLINE", "1") == "1", "без интернета")
    def test_live_nominatim(self):
        answer, error = msk.reverse_geocode(38.5, 55.9)
        if error:
            self.skipTest(error)
        self.assertEqual(msk.region_from_reverse(answer), (50, "Московская область"))

    def test_request_rounds_coordinates(self):
        """Во внешний сервис уходит ~100 м, а не 10 см: для субъекта хватает, закрытый объект не раскрывается."""
        url = msk._request(38.123456, 55.987654).url().toString()
        self.assertIn("lat=55.988", url)
        self.assertIn("lon=38.123", url)
        self.assertNotIn("55.987654", url)
        self.assertNotIn("38.123456", url)


class Cs63Test(unittest.TestCase):
    def test_table_matches_epsg(self):
        for code, label, lon0 in msk.CS63:
            with self.subTest(label):
                crs = QgsCoordinateReferenceSystem("EPSG:%d" % code)
                self.assertTrue(crs.isValid())
                self.assertEqual(crs.description(), "Pulkovo 1942 / CS63 zone " + label)
                got = float(re.search(r"\+lon_0=(\S+)", crs.toProj()).group(1))
                self.assertAlmostEqual(got, lon0, places=5)

    def test_nearby_zones(self):
        # Херсон: своя зона X4, рядом X5 и X3
        zones = msk.cs63_near(32.617)
        self.assertEqual([z[1] for z in zones], ["X4", "X5", "X3"])
        self.assertEqual(msk.cs63_name(zones[0]), "СК-63 район X зона 4 (EPSG:7828)")
        self.assertEqual(msk.cs63_crs(zones[0]).authid(), "EPSG:7828")
        self.assertEqual([z[1] for z in msk.cs63_near(50.6)], ["A4", "K2", "A3", "K3"])
        self.assertEqual(msk.cs63_near(151.2), [])  # Сидней: СК-63 там нет


class PluginTest(unittest.TestCase):
    def setUp(self):
        QgsProject.instance().clear()
        self.iface = Iface()
        self.plugin = project_utm_crs.classFactory(self.iface)
        self.plugin.initGui()
        self._reverse = msk.reverse_geocode
        self.set_region("RU-MOS", "Московская область")

    def tearDown(self):
        msk.reverse_geocode = self._reverse
        self.plugin.unload()
        QgsProject.instance().clear()

    def set_region(self, iso, state):
        msk.reverse_geocode = lambda lon, lat: (reverse_answer(iso, state), None)

    def show(self, crs_id, rect):
        crs = QgsCoordinateReferenceSystem(crs_id)
        QgsProject.instance().setCrs(crs)
        self.iface.canvas.setDestinationCrs(crs)
        self.iface.canvas.setExtent(rect)

    def open(self):
        self.plugin.action.trigger()
        return self.plugin.dialog

    def rows(self, dlg):
        return [dlg.list.item(i).text() for i in range(dlg.list.count())]

    def test_button_and_menu(self):
        bars = toolbars(self.iface)
        self.assertEqual(len(bars), 1)
        self.assertIn(self.plugin.action, bars[0].actions())
        self.assertEqual(self.iface.menu, [("&Альтан-Эко", self.plugin.action.text())])
        self.assertFalse(self.plugin.action.icon().isNull())

    def test_buttons_are_russian(self):
        """Стандартные кнопки Qt не переводятся — все подписи окна пишем сами."""
        self.show("EPSG:4326", QgsRectangle(38.2, 55.85, 38.5, 55.95))
        dlg = self.open()
        labels = [b.text() for b in dlg.findChildren(QPushButton)]
        self.assertIn("Закрыть", labels)
        latin = [t for t in labels if re.search("[A-Za-z]", t)]
        self.assertEqual(latin, [], "английские подписи на кнопках: %s" % latin)

    def test_utm_and_msk_rows(self):
        self.show("EPSG:4326", QgsRectangle(38.2, 55.85, 38.5, 55.95))
        dlg = self.open()
        self.assertIsInstance(dlg, dialog_module.CrsDialog)
        rows = self.rows(dlg)
        self.assertEqual(rows[0], "WGS 84 / UTM zone 37N (EPSG:32637)")
        self.assertEqual(rows[1], "МСК-50 зона 2")
        self.assertEqual(rows[2], "МСК-50 зона 1")
        # субъект назван один раз, в подписи над списком; подробности — в подсказке строки
        self.assertIn("Московская область", dlg.list.item(1).toolTip())
        self.assertIn("осевой меридиан", dlg.list.item(1).toolTip())
        self.assertTrue(dlg.list.item(1).font().bold())
        self.assertIn("Московская область (50)", dlg.info.text())
        self.assertEqual(dlg.list.currentRow(), 0)
        # повторное нажатие поднимает то же окно
        self.assertIs(self.open(), dlg)

    def test_previous_crs_shown(self):
        """После назначения видно, что было до него."""
        self.show("EPSG:4326", QgsRectangle(38.2, 55.85, 38.5, 55.95))
        dlg = self.open()
        dlg.list.setCurrentRow(1)
        dlg.apply()
        self.assertIn("было: WGS 84", dlg.info.text())
        self.assertIn("Сейчас у проекта: МСК-50 зона 2", dlg.info.text())

    def test_info_label_fits_text(self):
        """Подписи хватает высоты на перенесённый текст — иначе строки срезает."""
        self.show("EPSG:4326", QgsRectangle(38.2, 55.85, 38.5, 55.95))
        dlg = self.open()
        dlg.layout().activate()
        width = max(dlg.info.width(), 1)
        self.assertGreaterEqual(dlg.info.minimumHeight(), dlg.info.heightForWidth(width))

    def test_apply_utm(self):
        self.show("EPSG:4326", QgsRectangle(37.0, 55.5, 38.2, 56.0))
        dlg = self.open()
        dlg.apply_btn.click()
        self.assertEqual(QgsProject.instance().crs().authid(), "EPSG:32637")
        text, level = self.iface.bar.messages[-1]
        self.assertEqual(level, Qgis.MessageLevel.Success)
        self.assertIn("EPSG:32637", text)
        self.assertIn("Сейчас у проекта: WGS 84 / UTM zone 37N", dlg.info.text())
        dlg.apply_btn.click()
        self.assertEqual(self.iface.bar.messages[-1][1], Qgis.MessageLevel.Info)

    def test_apply_msk(self):
        self.show("EPSG:4326", QgsRectangle(38.2, 55.85, 38.5, 55.95))
        dlg = self.open()
        dlg.list.setCurrentRow(1)
        dlg.apply_btn.click()
        self.assertEqual(QgsProject.instance().crs().description(), "МСК-50 зона 2 Московская область")

    def test_south_from_mercator(self):
        msk.reverse_geocode = lambda lon, lat: (
            {"address": {"country": "Австралия", "country_code": "au"}}, None)
        merc = QgsCoordinateReferenceSystem("EPSG:3857")
        c = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:4326"), merc, CTX) \
            .transform(QgsPointXY(151.21, -33.87))
        self.show("EPSG:3857", QgsRectangle(c.x() - 5000, c.y() - 5000, c.x() + 5000, c.y() + 5000))
        dlg = self.open()
        self.assertEqual(self.rows(dlg), ["WGS 84 / UTM zone 56S (EPSG:32756)"])
        self.assertIn("относит это место к: Австралия", dlg.info.text())
        dlg.apply_btn.click()
        self.assertEqual(QgsProject.instance().crs().authid(), "EPSG:32756")

    def test_polar_no_utm(self):
        self.show("EPSG:4326", QgsRectangle(10, 85, 20, 88))
        msk.reverse_geocode = lambda lon, lat: ({}, None)
        dlg = self.open()
        self.assertEqual(self.rows(dlg), ["Для этого места система координат не подобрана"])
        self.assertFalse(dlg.apply_btn.isEnabled())
        dlg.apply()                      # по строке-подсказке ничего не происходит
        self.assertEqual(self.iface.bar.messages, [])
        self.assertIn("84", dlg.info.text())
        self.assertEqual(QgsProject.instance().crs().authid(), "EPSG:4326")

    def test_offline_keeps_utm(self):
        msk.reverse_geocode = lambda lon, lat: (None, "Нет ответа от сервиса адресов OpenStreetMap.")
        self.show("EPSG:4326", QgsRectangle(38.2, 55.85, 38.5, 55.95))
        dlg = self.open()
        # без ответа сервиса не знаем, есть ли для места МСК: СК-63 не показываем
        self.assertEqual(self.rows(dlg), ["WGS 84 / UTM zone 37N (EPSG:32637)"])
        self.assertIn("Пока показана только зона UTM", dlg.info.text())

    def test_cs63_for_kherson(self):
        # OpenStreetMap отдаёт Украину: МСК нет, показываем СК-63
        msk.reverse_geocode = lambda lon, lat: (
            {"address": {"state": "Херсонская область", "ISO3166-2-lvl4": "UA-65",
                         "country": "Украина", "country_code": "ua"}}, None)
        self.show("EPSG:4326", QgsRectangle(32.5, 46.55, 32.75, 46.7))
        dlg = self.open()
        rows = self.rows(dlg)
        self.assertEqual(rows[0], "WGS 84 / UTM zone 36N (EPSG:32636)")
        self.assertEqual(rows[1], "СК-63 район X зона 4 (EPSG:7828)")
        self.assertIn("32.50", dlg.list.item(1).toolTip())
        self.assertTrue(rows[2].startswith("СК-63 район X зона 5"))
        self.assertTrue(rows[3].startswith("СК-63 район X зона 3"))
        self.assertTrue(dlg.list.item(1).font().bold())
        self.assertIn("Украина", dlg.info.text())
        dlg.list.setCurrentRow(1)
        dlg.apply_btn.click()
        self.assertEqual(QgsProject.instance().crs().authid(), "EPSG:7828")

    def test_no_cs63_where_msk_exists(self):
        self.show("EPSG:4326", QgsRectangle(38.2, 55.85, 38.5, 55.95))
        dlg = self.open()
        self.assertFalse([r for r in self.rows(dlg) if "СК-63" in r])

    def test_region_without_msk(self):
        self.set_region("RU-TY", "Республика Тыва")
        self.show("EPSG:4326", QgsRectangle(93.9, 51.6, 94.1, 51.8))
        dlg = self.open()
        rows = self.rows(dlg)
        self.assertEqual(rows[0], "WGS 84 / UTM zone 46N (EPSG:32646)")
        # Тывы в наборе МСК нет: показываются зоны СК-63 рядом
        self.assertTrue(all("СК-63" in r for r in rows[1:]), rows)
        self.assertIn("нет МСК", dlg.info.text())

    def test_unload_leaves_nothing(self):
        self.open()
        self.plugin.unload()
        self.assertEqual(toolbars(self.iface), [])
        self.assertEqual(self.iface.menu, [])
        self.assertIsNone(self.plugin.dialog)
        self.plugin.initGui()  # для tearDown


class GostTest(unittest.TestCase):
    """Переходы по ГОСТ 32453-2017; эталоны — независимый расчет 30.12.2026 (verifikaciya калькулятора)."""

    # система, B, L в ней -> B, L в WGS 84
    CASES = [("EPSG:4284", 55.75, 37.6173, 55.750042569, 37.615425800),
             ("EPSG:4284", 43.1, 131.9, 43.100306854, 131.901092975)]

    def setUp(self):
        QgsProject.instance().clear()

    def metres(self, project, src, dst, x, y, lat, lon):
        p = QgsCoordinateTransform(QgsCoordinateReferenceSystem(src), QgsCoordinateReferenceSystem(dst),
                                   project.transformContext()).transform(QgsPointXY(x, y))
        return math.hypot((p.y() - lat) * 111320, (p.x() - lon) * 111320 * math.cos(math.radians(lat)))

    def test_sk42(self):
        project = QgsProject.instance()
        gost.apply(project)
        for src, b, l, lat, lon in self.CASES:
            self.assertLess(self.metres(project, src, "EPSG:4326", l, b, lat, lon), 0.001)

    def test_zone4(self):
        project = QgsProject.instance()
        project.setCrs(QgsCoordinateReferenceSystem("EPSG:28404"))
        gost.apply(project)
        ctx = project.transformContext()
        p = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:4284"),
                                   QgsCoordinateReferenceSystem("EPSG:28404"), ctx).transform(QgsPointXY(20.5, 54.71))
        a = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:4284"),
                                   QgsCoordinateReferenceSystem("EPSG:4326"), ctx).transform(QgsPointXY(20.5, 54.71))
        b = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:28404"),
                                   QgsCoordinateReferenceSystem("EPSG:4326"), ctx).transform(p)
        self.assertLess(math.hypot(a.x() - b.x(), a.y() - b.y()) * 111320, 0.001)

    def test_gsk_both_ways(self):
        project = QgsProject.instance()
        gost.apply(project)
        lat, lon = 55.750001359, 37.617302793  # WGS 84 (55.75, 37.6173) в ГСК-2011
        self.assertLess(self.metres(project, "EPSG:4326", "EPSG:7683", 37.6173, 55.75, lat, lon), 0.001)
        self.assertLess(self.metres(project, "EPSG:7683", "EPSG:4326", lon, lat, 55.75, 37.6173), 0.002)

    def test_keeps_user_choice_and_is_repeatable(self):
        project = QgsProject.instance()
        src, dst = QgsCoordinateReferenceSystem("EPSG:4284"), QgsCoordinateReferenceSystem("EPSG:4326")
        context = project.transformContext()
        context.addCoordinateOperation(src, dst, "+proj=noop", False)
        project.setTransformContext(context)
        self.assertGreater(gost.apply(project), 0)
        self.assertEqual(project.transformContext().calculateCoordinateOperation(src, dst), "+proj=noop")
        self.assertEqual(gost.apply(project), 0)

    def round_trip(self, src, dst, lon, lat):
        """src -> dst по проекту и напрямую через WGS 84 (src -> 4326 -> dst): расхождение в единицах dst."""
        project = QgsProject.instance()
        ctx = project.transformContext()
        def go(a, b, p):
            return QgsCoordinateTransform(a, b, ctx).transform(p)
        wgs = QgsCoordinateReferenceSystem("EPSG:4326")
        start = QgsPointXY(lon, lat)
        return go(src, dst, start).distance(go(wgs, dst, go(src, wgs, start)))

    def test_gsk_to_other_datums(self):
        project = QgsProject.instance()
        codes = ["EPSG:4284", "EPSG:28407", "EPSG:4200", "EPSG:32637"]
        for code in codes:
            project.addMapLayer(QgsVectorLayer("Point?crs=" + code, code, "memory"))
        gost.apply(project)
        src = QgsCoordinateReferenceSystem("EPSG:7683")
        for code in codes:
            dst = QgsCoordinateReferenceSystem(code)
            self.assertLess(self.round_trip(src, dst, 37.6, 55.75), 1e-8 if dst.isGeographic() else 0.002, code)

    def test_units_and_own_shift(self):
        project = QgsProject.instance()
        feet = QgsCoordinateReferenceSystem("EPSG:8035")
        own = QgsCoordinateReferenceSystem.fromProj(
            "+proj=tmerc +lon_0=39 +x_0=500000 +ellps=WGS84 +towgs84=100,0,0,0,0,0,0 +units=km")
        gost.apply(project)
        context = project.transformContext()
        src = QgsCoordinateReferenceSystem("EPSG:7683")
        for dst, lon, lat in ((feet, -63, 40), (own, 37.6, 55.75)):
            plain = QgsCoordinateTransform(src, dst, QgsCoordinateTransformContext()).transform(QgsPointXY(lon, lat))
            project.setCrs(dst)
            gost.apply(project)
            ours = QgsCoordinateTransform(src, dst, project.transformContext()).transform(QgsPointXY(lon, lat))
            scale = 0.001 if dst == own else 3.28084
            self.assertLess(ours.distance(plain), 200 * scale, dst.toProj())

    def test_user_choice_without_code(self):
        project = QgsProject.instance()
        own = QgsCoordinateReferenceSystem()
        own.createFromWkt(QgsCoordinateReferenceSystem.fromProj(
            "+proj=laea +lat_0=60 +lon_0=40 +datum=WGS84").toWkt())
        project.setCrs(own)
        src = QgsCoordinateReferenceSystem("EPSG:7683")
        context = project.transformContext()
        context.addCoordinateOperation(src, own, "+proj=noop", False)
        project.setTransformContext(context)
        gost.apply(project)
        self.assertEqual(project.transformContext().calculateCoordinateOperation(src, own), "+proj=noop")
        self.assertEqual(gost.apply(project), 0)

    def test_own_geographic(self):
        """Свои системы в градусах: ответ в градусах и по числам ГОСТ, а не «туда и обратно»."""
        project = QgsProject.instance()
        sk42 = QgsCoordinateReferenceSystem.fromProj(
            "+proj=longlat +ellps=krass +towgs84=23.57,-140.95,-79.8,0,0.35,0.79,-0.22")
        gsk = QgsCoordinateReferenceSystem.fromProj("+proj=longlat +ellps=GSK2011")
        project.addMapLayer(QgsVectorLayer("Point?crs=EPSG:4284", "a", "memory"))
        project.setCrs(sk42)
        gost.apply(project)
        ctx = project.transformContext()
        go = lambda a, p: QgsCoordinateTransform(a, sk42, ctx).transform(p)
        # WGS 84 -> ГСК-2011 -> своя СК-42 совпадает с WGS 84 -> своя СК-42
        wgs = QgsCoordinateReferenceSystem("EPSG:4326")
        in_gsk = QgsPointXY(37.617302793, 55.750001359)
        self.assertLess(go(QgsCoordinateReferenceSystem("EPSG:7683"), in_gsk).distance(
            go(wgs, QgsPointXY(37.6173, 55.75))), 1e-7)
        project.setCrs(gsk)
        gost.apply(project)
        p = QgsCoordinateTransform(gsk, wgs, project.transformContext()).transform(in_gsk)
        self.assertLess(p.distance(QgsPointXY(37.6173, 55.75)), 1e-7)

    def test_sk42_from_prj(self):
        """СК-42 без кода EPSG (из .prj): QGIS сам приписывает ей +towgs84, это не свой переход."""
        own = QgsCoordinateReferenceSystem()
        own.createFromWkt(
            'PROJCS["x",GEOGCS["Pulkovo 1942",DATUM["Pulkovo_1942",SPHEROID["Krassowsky 1940",6378245,298.3]],'
            'PRIMEM["Greenwich",0],UNIT["degree",0.0174532925199433]],PROJECTION["Transverse_Mercator"],'
            'PARAMETER["latitude_of_origin",0],PARAMETER["central_meridian",38.4],PARAMETER["scale_factor",1],'
            'PARAMETER["false_easting",250000],PARAMETER["false_northing",0],UNIT["metre",1]]')
        self.assertEqual(gost.datum(own), "sk42")
        self.assertEqual(gost.datum(QgsCoordinateReferenceSystem("EPSG:4200")), "")

    def test_signals(self):
        project = QgsProject.instance()
        self.iface = Iface()
        plugin = ProjectUtmCrsPlugin(self.iface)
        plugin.initGui()
        project.addMapLayer(QgsVectorLayer("Point?crs=EPSG:28404", "p", "memory"))
        self.assertTrue(project.transformContext().hasTransform(
            QgsCoordinateReferenceSystem("EPSG:28404"), QgsCoordinateReferenceSystem("EPSG:4326")))
        plugin.unload()


def _leftover_dirs():
    """Папки тестовой организации вне tests/_profile: их создают Qt и initQgis()."""
    from qgis.PyQt.QtCore import QStandardPaths
    base = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.GenericDataLocation)
    found = [os.path.join(base, ORG)]
    path = QgsApplication.qgisSettingsDirPath().rstrip("/")
    while path and os.path.dirname(path) != path:
        if os.path.basename(path) == ORG:
            found.append(path)
        path = os.path.dirname(path)
    return [p for p in found if os.path.basename(p) == ORG and not p.startswith(PROFILE)]


if __name__ == "__main__":
    result = unittest.main(exit=False, verbosity=2).result
    leftovers = _leftover_dirs()
    QgsProject.instance().clear()
    app.exitQgis()
    shutil.rmtree(PROFILE, ignore_errors=True)
    for path in leftovers:
        shutil.rmtree(path, ignore_errors=True)
    sys.exit(0 if result.wasSuccessful() else 1)
