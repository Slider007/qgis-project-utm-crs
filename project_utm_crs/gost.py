"""Переходы СК-42 и ГСК-2011 по ГОСТ 32453-2017 в проекте QGIS. Без GUI.

QGIS по умолчанию берет для СК-42 в градусах и в зонах 4, 8–14 другую операцию EPSG (расхождение
с ГОСТ 1,5–2,8 м), а для ГСК-2011 не учитывает сдвиг (14–20 см). Здесь нужные операции
прописываются в проект (Свойства проекта → Преобразования), ими пользуются карта и модули.
СК-95 и МСК (параметры +towgs84 в самой системе) QGIS считает верно, кроме пар с ГСК-2011.
"""

from qgis.core import Qgis, QgsCoordinateReferenceSystem, QgsDatumTransform

WGS84 = "EPSG:4326"
ALWAYS = (WGS84, "EPSG:3857")
# цели модулей (каталог в ГСК-2011): переход нужен, даже если слоя в этой системе нет
SOURCES = ("EPSG:4284", "EPSG:7683")
_SK42 = "23.57,-140.95,-79.8,0,0.35,0.79,-0.22"  # ГОСТ 32453-2017, EPSG:5044
# ГСК-2011 → WGS 84: ГОСТ 32453-2017 прил. А.5 и Г.1, те же числа, что в калькуляторе координат
_HELMERT = ("+proj=helmert +x=0.013 +y=-0.092 +z=-0.03 +rx=0.001738 +ry=-0.003559 "
            "+rz=0.004263 +s=0.0074 +convention=coordinate_frame")


_found = {}  # разбор систем и пар: перебор операций QGIS долгий, а слоев в проекте — сотни


def _cached(key, work):
    if key not in _found:
        _found[key] = work()
    return _found[key]


def _sk42(src, dst):
    """Операция с EPSG:5044 (параметры ГОСТ) для пары систем или None."""
    for op in QgsDatumTransform.operations(src, dst):
        if op.isAvailable and op.proj and any(
                d.authority in ("EPSG", "DERIVED_FROM(EPSG)") and d.code == "5044"
                for d in op.operationDetails):
            return op.proj
    return None


def datum(crs):
    """"sk42" или "gsk", если система на этом датуме и без своих параметров перехода; иначе ""."""
    if not crs.isValid():
        return ""
    proj = crs.toProj()
    if "+pm=" in proj:  # свой начальный меридиан строка перехода не учтет
        return ""
    # +towgs84 в toProj() QGIS приписывает и сам (3.40, системы из .prj);
    # заданный в самой системе переход виден только по BOUNDCRS
    if "BOUNDCRS" in crs.toWkt(Qgis.CrsWktVariant.Preferred):
        return ""
    if "+ellps=GSK2011" in proj:
        return "gsk"
    # на эллипсоиде Красовского есть и СК-95: у СК-42 среди операций есть EPSG:5044
    if "+ellps=krass" in proj and _sk42(crs, QgsCoordinateReferenceSystem(WGS84)):
        return "sk42"
    return ""


def _step(crs, source):
    """Шаг PROJ между градусами или метрами системы и радианами на ее эллипсоиде."""
    # свою СК +proj=longlat с +towgs84 isGeographic() градусной не считает
    if "+proj=longlat" in crs.toProj():
        units = ("deg", "rad") if source else ("rad", "deg")
        return "+step +proj=unitconvert +xy_in=%s +xy_out=%s" % units
    words = [w.replace("+datum=WGS84", "+ellps=WGS84") for w in crs.toProj().split()
             if not w.startswith(("+no_defs", "+type", "+nadgrids", "+wktext", "+towgs84"))]
    return "+step " + ("+inv " if source else "") + " ".join(words)


def _end(dst, kind):
    """Шаги от WGS 84 до системы dst или None, если ее переход неизвестен."""
    if dst.authid() == "EPSG:3857":
        return ["+step +proj=webmerc +ellps=WGS84"]
    proj = dst.toProj()
    words = dict(w[1:].split("=", 1) for w in proj.split() if "=" in w)
    if "pm" in words or "nadgrids" in words or words.get("proj") == "geocent":
        return None
    wgs = words.get("datum") == "WGS84" or words.get("ellps") == "WGS84"
    shift = _SK42 if kind == "sk42" else words.get("towgs84", "0,0,0" if wgs else "")
    if not shift:
        return None
    values = [float(v) for v in shift.split(",")]
    values += [0.0] * (7 - len(values))
    if not any(values):
        return [_step(dst, False)] if wgs else None
    ellps = [w for w in proj.split() if w.startswith(("+ellps=", "+a=", "+b=", "+rf="))]
    if not ellps:
        return None
    helmert = "+x=%r +y=%r +z=%r +rx=%r +ry=%r +rz=%r +s=%r" % tuple(values)
    return ["+step +inv +proj=helmert %s +convention=position_vector" % helmert,
            "+step +inv +proj=cart " + " ".join(ellps), "+step +proj=pop +v_3", _step(dst, False)]


def _gsk(src, dst, kind):
    """ГСК-2011 → WGS 84 → система dst. Строка своя: в QGIS 3.40 операции EPSG:9773 нет."""
    end = _end(dst, kind)
    if end is None:
        return None
    head = ["+proj=pipeline", _step(src, True), "+step +proj=push +v_3",
            "+step +proj=cart +ellps=GSK2011", "+step " + _HELMERT]
    if end[0].startswith("+step +inv +proj=helmert"):
        return " ".join(head + end)
    return " ".join(head + ["+step +inv +proj=cart +ellps=WGS84", "+step +proj=pop +v_3"] + end)


def apply(project):
    """Дописывает в проект операции по ГОСТ для его систем; выбранные пользователем не трогает.

    Возвращает число добавленных пар."""
    crss = [project.crs()] + [layer.crs() for layer in project.mapLayers().values()]
    crss += [QgsCoordinateReferenceSystem(code) for code in ALWAYS + SOURCES]
    used = {}
    for crs in crss:
        if crs.isValid():
            used.setdefault(crs.authid() + crs.toProj(), crs)
    kinds = {key: _cached(key, lambda: datum(crs)) for key, crs in used.items()}
    context = project.transformContext()
    added = 0
    for skey, src in used.items():
        if not kinds[skey]:
            continue
        for key, dst in used.items():
            # пару с ГСК-2011 строим только от нее
            if kinds[key] == kinds[skey] or (kinds[skey] == "sk42" and kinds[key] == "gsk"):
                continue
            if context.hasTransform(src, dst) or context.hasTransform(dst, src):
                continue
            if kinds[skey] == "gsk":
                operation = _cached((skey, key), lambda: _gsk(src, dst, kinds[key]))
            else:
                operation = _cached((skey, key), lambda: _sk42(src, dst))
            if operation and context.addCoordinateOperation(src, dst, operation, False):
                added += 1
    if added:
        project.setTransformContext(context)
    return added
