"""Fechas y horas dichas en español → fecha y hora exactas. Lo hace el código porque los modelos
pequeños se equivocan contando días."""

import re
import unicodedata
from calendar import monthrange
from datetime import date, datetime, timedelta

DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
         "noviembre", "diciembre"]
_NUM = {"un": 1, "una": 1, "uno": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6, "siete": 7, "ocho": 8,
        "nueve": 9, "diez": 10, "once": 11, "doce": 12, "quince": 15, "veinte": 20, "treinta": 30}
_N = r"(\d{1,3}|" + "|".join(sorted(_NUM, key=len, reverse=True)) + ")"
_DIAS = r"(lunes|martes|miercoles|jueves|viernes|sabado|domingo)"
_MESES = r"(enero|febrero|marzo|abril|mayo|junio|julio|agosto|sep?tiembre|octubre|noviembre|diciembre)"


def plano(texto):
    t = unicodedata.normalize("NFD", str(texto or "").lower())
    return re.sub(r"\s+", " ", "".join(c for c in t if unicodedata.category(c) != "Mn")).strip()


def _num(t):
    return int(t) if t.isdigit() else _NUM[t]


def _fecha(a, m, d):
    try:
        return date(a, m, d)
    except ValueError:
        return None


def _hora(t):
    """(«HH:MM», texto sin la hora) o (None, texto)."""
    franja = re.search(r"\b(?:de|por|en) la (manana|tarde|noche|madrugada)\b|\besta (tarde|noche|manana)\b|\b(tarde|noche)\b", t)
    franja = next((g for g in franja.groups() if g), None) if franja else None
    m = (re.search(rf"\b(?:a|sobre|para|hacia|desde) las? {_N}(?:[:.h](\d\d))?(?: y (media|cuarto|{_N[1:-1]})| menos (cuarto|{_N[1:-1]}))?\b(?: ?(am|pm)\b)?", t)
         or re.search(r"\b(\d{1,2})[:h](\d\d)()()\b ?(am|pm)?", t)
         or re.search(r"\b(\d{1,2}) ?()()()(am|pm|h)\b", t))
    if not m:
        m2 = re.search(r"\b(?:al? )?(mediodia|medianoche)\b", t)
        if m2:
            return ("12:00" if m2[1] == "mediodia" else "00:00"), t.replace(m2[0], " ")
        return None, t
    h, minutos = _num(m[1]), int(m[2] or 0)
    mas, menos, sufijo = m[3], m[4], m[5]
    if mas:
        minutos = {"media": 30, "cuarto": 15}.get(mas) or _num(mas)
    if h > 23 or minutos > 59:
        return None, t
    if sufijo == "pm" or franja in ("tarde", "noche"):
        if h < 12 and not (franja == "noche" and h < 5):
            h += 12
        elif h == 12 and franja == "noche":
            h = 0
    elif sufijo == "am" or franja in ("manana", "madrugada"):
        h = 0 if h == 12 else h
    elif 1 <= h <= 7 and not (m[2] and len(m[1]) == 2):   # «a las 5» a secas es por la tarde
        h += 12
    total = h * 60 + minutos
    if menos:
        total -= 15 if menos == "cuarto" else _num(menos)
    total %= 1440
    return f"{total // 60:02d}:{total % 60:02d}", t[:m.start()] + " " + t[m.end():]


def entender(texto, ahora):
    """texto + datetime de ahora → {fecha: «AAAA-MM-DD»|None, hora: «HH:MM»|None, hasta: fin del rango|None}."""
    t, hoy = plano(texto), ahora.date()
    f = hasta = None

    m = re.search(rf"\b(?:en|dentro de) (media|{_N[1:-1]}) (minuto|hora)s?( y media)?\b", t)
    if m:
        cant = 0.5 if m[1] == "media" else _num(m[1])
        cuando = ahora + timedelta(minutes=(cant if m[2] == "minuto" else cant * 60) + (30 if m[3] else 0))
        return {"fecha": cuando.date().isoformat(), "hora": cuando.strftime("%H:%M"), "hasta": None}

    # Las fechas con cifras se quitan antes de buscar la hora, para no confundir «el 15» con las 15.
    m = re.search(r"\b(\d{4})-(\d\d)-(\d\d)\b", t)
    if m:
        f = _fecha(int(m[1]), int(m[2]), int(m[3]))
    if not f:
        m = re.search(r"\b(\d{1,2})[/-](\d{1,2})(?:[/-](\d{2,4}))?\b", t)
        if m:
            a = int(m[3]) if m[3] else hoy.year
            f = _fecha(a + 2000 if a < 100 else a, int(m[2]), int(m[1]))
            if f and not m[3] and f < hoy:
                f = _fecha(a + 1, f.month, f.day)
    if not f:
        m = re.search(rf"\b(\d{{1,2}}|uno|primero) de {_MESES}(?: del? (\d{{4}}))?\b", t)
        if m:
            mes = next(i for i, n in enumerate(MESES, 1) if n[:3] == m[2][:3])
            d = 1 if not m[1].isdigit() else int(m[1])
            f = _fecha(int(m[3]) if m[3] else hoy.year, mes, d)
            if f and not m[3] and f < hoy:
                f = _fecha(hoy.year + 1, mes, d)
            if not f:                      # «el 31 de febrero» no existe: mejor sin fecha que otra
                return {"fecha": None, "hora": None, "hasta": None}
    if f:
        t = t.replace(m[0], " ", 1)
    hora, t = _hora(t)

    if not f:
        # «mañana» es el día siguiente salvo en «por/de/esta mañana»
        dia = re.sub(r"\b(?:por|de|en|a) la manana\b|\besta manana\b", " ", t)
        ms = re.search(rf"\b{_DIAS}\b", t)
        if re.search(r"\bpasado manana\b", dia):
            f = hoy + timedelta(days=2)
        elif re.search(r"\bmanana\b", dia):
            f = hoy + timedelta(days=1)
        elif ms:
            n = [plano(d) for d in DIAS].index(ms[1])
            f = hoy + timedelta(days=(n - hoy.weekday()) % 7 or 7)
            if re.search(r"semana que viene|proxima semana|semana proxima", t):
                f = hoy - timedelta(days=hoy.weekday()) + timedelta(days=7 + n)
        elif re.search(r"\b(?:semana que viene|proxima semana|semana proxima)\b", t):
            f = hoy + timedelta(days=7 - hoy.weekday())
            hasta = f + timedelta(days=6)
        elif re.search(r"\besta semana\b", t):
            f, hasta = hoy, hoy + timedelta(days=6 - hoy.weekday())
        elif re.search(r"\bfin(?:de| de semana)\b", t):
            f = hoy if hoy.weekday() > 4 else hoy + timedelta(days=5 - hoy.weekday())
            hasta = hoy + timedelta(days=6 - hoy.weekday())
        elif re.search(r"\b(?:fin(?:al)?(?:es)? de|este) mes\b", t):
            fin = hoy.replace(day=monthrange(hoy.year, hoy.month)[1])
            f, hasta = (hoy, fin) if "este mes" in t else (fin, None)
        elif re.search(r"\bhoy\b|\besta (?:tarde|noche|manana)\b", t):
            f = hoy
        else:
            m = re.search(rf"\b(?:en|dentro de) {_N} (dia|semana|mes)(?:es|s)?\b", t)
            md = re.search(r"\b(?:el|dia) (\d{1,2})\b", t)
            if m and m[2] != "mes":
                f = hoy + timedelta(days=_num(m[1]) * (7 if m[2] == "semana" else 1))
            elif m:
                k = hoy.month - 1 + _num(m[1])
                a, mes = hoy.year + k // 12, k % 12 + 1
                f = date(a, mes, min(hoy.day, monthrange(a, mes)[1]))
            elif md and 1 <= int(md[1]) <= 31:
                a, mes, d = hoy.year, hoy.month, int(md[1])
                for _ in range(12):
                    f = _fecha(a, mes, d)
                    if f and f >= hoy:
                        break
                    a, mes, f = (a + 1, 1, None) if mes == 12 else (a, mes + 1, None)
    if hora == "00:00" and f == hoy:      # «hoy a las 12 de la noche» ya es mañana
        f += timedelta(days=1)
    if hora and not f:
        f = hoy if hora > ahora.strftime("%H:%M") else hoy + timedelta(days=1)
    return {"fecha": f.isoformat() if f else None, "hora": hora, "hasta": hasta.isoformat() if hasta else None}


def en_palabras(fecha, hora, hoy):
    """«mañana a las 10:00», «el jueves 31 de diciembre»."""
    if not fecha:
        return ""
    f = date.fromisoformat(fecha)
    dias = (f - hoy).days
    dicho = {-1: "ayer", 0: "hoy", 1: "mañana", 2: "pasado mañana"}.get(dias)
    if not dicho:
        dicho = f"el {DIAS[f.weekday()]} {f.day} de {MESES[f.month - 1]}" + (f" de {f.year}" if abs(dias) > 300 else "")
    if hora:
        dicho += f" a la{'' if hora[:2] in ('01', '13') else 's'} {int(hora[:2])}:{hora[3:]}"
    return dicho


def larga(d: datetime):
    return f"{DIAS[d.weekday()]}, {d.day} de {MESES[d.month - 1]} de {d.year}, {d:%H:%M}"
