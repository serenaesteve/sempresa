"""Periodos y fechas en pasado («el mes pasado», «el lunes», «primer trimestre»). `fechas.py` mira
hacia delante, como una agenda; en una empresa casi todo lo que se pregunta ya ha ocurrido."""

import re
from calendar import monthrange
from datetime import date, timedelta

from . import fechas

_M = [m[:3] for m in fechas.MESES]
_MES = fechas._MESES[1:-1]
_DIAS = [fechas.plano(d) for d in fechas.DIAS]


def _mes(a, m):
    while m < 1:
        a, m = a - 1, m + 12
    return date(a, m, 1), date(a, m, monthrange(a, m)[1])


def _trimestre(a, t):
    while t < 1:
        a, t = a - 1, t + 4
    return date(a, t * 3 - 2, 1), _mes(a, t * 3)[1]


def periodo(t, hoy):
    """texto plano → (desde, hasta, cómo se dice) en ISO, o None si no nombra ningún periodo."""
    def r(a, b, como):
        return a.isoformat(), b.isoformat(), como
    anio = re.search(r"\b(?:de|del|en|ano)? ?(20\d\d)\b(?!-)", re.sub(r"\b[fpvrc]20\d\d-\d+", "", t))
    a = int(anio[1]) if anio else hoy.year
    if re.search(r"\bayer\b", t) and not re.search(r"\bdesde\b", t):
        d = hoy - timedelta(days=1 if not re.search(r"antes de ayer|anteayer", t) else 2)
        return r(d, d, "ayer")
    if re.search(r"\bhoy\b", t):
        return r(hoy, hoy, "hoy")
    if re.search(rf"\b(?:el|del|dia) (?:dia )?\d{{1,2}} de (?:{_MES})\b|\b\d{{1,2}}/\d{{1,2}}\b", t) and not re.search(r"\bal? (el )?\d", t):
        d = date.fromisoformat(dia_pasado(t, hoy))
        return r(d, d, f"el {d.day} de {fechas.MESES[d.month - 1]}" + (f" de {d.year}" if d.year != hoy.year else ""))
    lunes = hoy - timedelta(days=hoy.weekday())
    if re.search(r"semana pasada|ultima semana|semana anterior", t):
        return r(lunes - timedelta(days=7), lunes - timedelta(days=1), "la semana pasada")
    if re.search(r"\b(esta|la|de la) semana\b|\bsemanal", t):
        return r(lunes, lunes + timedelta(days=6), "esta semana")
    m = re.search(rf"ultim[oa]s {fechas._N} (dia|semana|mes|ano)", t)
    if m:
        n = fechas._num(m[1])
        if m[2] in ("mes", "ano"):
            meses = n * (12 if m[2] == "ano" else 1)
            return r(_mes(hoy.year, hoy.month - meses + 1)[0], hoy, f"los últimos {meses} meses")
        dias = n * (7 if m[2] == "semana" else 1)
        return r(hoy - timedelta(days=dias - 1), hoy, f"los últimos {dias} días")
    if re.search(r"mes pasado|ultimo mes|mes anterior", t):
        ini, fin = _mes(hoy.year, hoy.month - 1)
        return r(ini, fin, fechas.MESES[ini.month - 1])
    m = re.search(r"\b(primer|segundo|tercer|cuarto|ultimo|1er|1|2|3|4)[o.ºt]* ?trimestre|trimestre (pasado|anterior)|\b([1-4])t\b", t)
    if m:
        q = (hoy.month - 1) // 3 + 1
        if m[2]:
            ini, fin = _trimestre(hoy.year, q - 1)
        else:
            n = {"primer": 1, "segundo": 2, "tercer": 3, "cuarto": 4, "ultimo": q, "1er": 1}.get(m[1]) or int(m[1] or m[3])
            if not anio and n > q:
                a -= 1
            ini, fin = _trimestre(a, n)
        return r(ini, fin, f"el {(ini.month + 2) // 3}.º trimestre de {ini.year}")
    if "trimestre" in t:
        q = (hoy.month - 1) // 3 + 1
        return r(*_trimestre(hoy.year, q), "este trimestre")
    m = re.search(rf"(?<!\d de )\b({_MES})\b", t)
    if m:
        n = _M.index("sep" if m[1].startswith("se") else m[1][:3]) + 1
        if not anio and n > hoy.month:
            a -= 1
        return r(*_mes(a, n), f"{fechas.MESES[n - 1]}" + (f" de {a}" if a != hoy.year else ""))
    if re.search(r"\b(este|el|del|al) mes\b|\bmensual", t):
        return r(*_mes(hoy.year, hoy.month), "este mes")
    if re.search(r"ano pasado|ultimo ano|ano anterior", t):
        return r(date(hoy.year - 1, 1, 1), date(hoy.year - 1, 12, 31), str(hoy.year - 1))
    if anio or re.search(r"\b(este|el|del|al) ano\b|\banual", t):
        return r(date(a, 1, 1), date(a, 12, 31), f"{a}" if anio else "este año")
    return None


def dia_pasado(t, hoy):
    """El día (ISO) de algo que ya ha ocurrido: «ayer», «el lunes», «el 3 de diciembre». Hoy si no lo dice."""
    if re.search(r"antes de ayer|anteayer", t):
        return (hoy - timedelta(days=2)).isoformat()
    if re.search(r"\bayer\b", t):
        return (hoy - timedelta(days=1)).isoformat()
    m = re.search(rf"\bel (?:pasado )?({'|'.join(_DIAS)})\b(?! \d)", t)
    if m:
        return (hoy - timedelta(days=(hoy.weekday() - _DIAS.index(m[1])) % 7 or 7)).isoformat()
    m = (re.search(rf"\b(\d{{1,2}}) de ({_MES})(?: del? (\d{{4}}))?", t)
         or re.search(r"\b(\d{1,2})[/-](\d{1,2})(?:[/-](\d{2,4}))?\b", t))
    try:
        if m:
            mes = int(m[2]) if m[2].isdigit() else _M.index("sep" if m[2].startswith("se") else m[2][:3]) + 1
            a = int(m[3]) if m[3] else hoy.year
            f = date(a + 2000 if a < 100 else a, mes, int(m[1]))
            return (f if m[3] or f <= hoy else f.replace(year=f.year - 1)).isoformat()
        m = re.search(r"\b(?:el|dia) (?:dia )?(\d{1,2})\b(?! ?(?:%|€|eur|de \w))", t)
        if m:
            d = int(m[1])
            base = hoy if d <= hoy.day else hoy.replace(day=1) - timedelta(days=1)
            return base.replace(day=d).isoformat()
    except ValueError:
        pass
    return hoy.isoformat()


def rango(t, ahora):
    """«del 3 al 14 de agosto», «desde el lunes hasta el viernes», «mañana» → (desde, hasta) mirando adelante."""
    hoy = ahora.date()
    m = re.search(rf"\bdel? (?:dia )?(\d{{1,2}})(?: de ({_MES}))? (?:al?|hasta el) (?:dia )?(\d{{1,2}})(?: de ({_MES}))?(?: del? (\d{{4}}))?", t)
    if m:
        def mes(x):
            return _M.index("sep" if x.startswith("se") else x[:3]) + 1
        m2 = mes(m[4]) if m[4] else mes(m[2]) if m[2] else hoy.month
        m1 = mes(m[2]) if m[2] else m2
        a = int(m[5]) if m[5] else hoy.year
        try:
            d1, d2 = date(a, m1, int(m[1])), date(a, m2, int(m[3]))
            if d2 < d1:
                d2 = d2.replace(year=a + 1)
            if not m[5] and (hoy - d2).days > 60:       # lo reciente puede apuntarse tarde; lo muy viejo es del año que viene
                d1, d2 = d1.replace(year=d1.year + 1), d2.replace(year=d2.year + 1)
            return d1.isoformat(), d2.isoformat()
        except ValueError:
            return None
    partes = re.split(r"\b(?:hasta|al)\b", t, maxsplit=1)
    ini = fechas.entender(partes[0], ahora)
    if ini["fecha"] and not ini["hora"]:
        if len(partes) == 2:
            desde = date.fromisoformat(ini["fecha"])
            fin = fechas.entender("el " + partes[1].removeprefix(" el").strip(), ahora.replace(year=desde.year, month=desde.month, day=desde.day))
            if fin["fecha"]:
                return ini["fecha"], fin["fecha"]
        return ini["fecha"], ini["hasta"] or ini["fecha"]
    return None
