"""Los encargos claros se entienden aquí, sin modelo: «factura a Lucía 3 tazas», «¿quién me debe dinero?».

`entender` devuelve una orden {"hacer": …} o None. Las piezas (clientes, líneas, precios) salen siempre
del texto: nunca se inventa un nombre ni un importe. Lo que no se ve claro lo interpreta el modelo.
"""

import re
import unicodedata
from decimal import Decimal

from . import fiscal, fechas
from .fechas import plano

VACIAS = set("el la los las un una unos unas de del a al en con por para y o mi mis su sus lo que se es sl sa slu cb".split())
NUMEROS = {**fechas._NUM, "media": Decimal("0.5"), "cuarenta": 40, "cincuenta": 50, "sesenta": 60, "setenta": 70, "ochenta": 80,
           "noventa": 90, "cien": 100, "doscientos": 200, "doscientas": 200, "trescientos": 300, "trescientas": 300,
           "cuatrocientos": 400, "quinientos": 500, "quinientas": 500, "seiscientos": 600, "setecientos": 700,
           "ochocientos": 800, "novecientos": 900, "mil": 1000}
N = r"(?:\d+(?:[.,]\d+)*|" + "|".join(sorted(NUMEROS, key=len, reverse=True)) + r")"
DINERO = rf"({N}) ?(?:€|euros?|eur|pavos)"
CODIGO = re.compile(r"\b([fpvrc])[ -]?(20\d\d)-(\d{1,5})\b")
PREGUNTA = re.compile(r"\?|^(?:que|cual|cuales|quien|quienes|cuanto|cuanta|cuantos|cuantas|como|donde|cuando|hay|tengo|ver|dime|ensename|"
                      r"muestra|muestrame|lista|listame|saca|sacame|dame|busca|ultim[oa]s)\b")


def normal(texto):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", str(texto or ""))).strip()


def valor(t):
    t = str(t).strip()
    if t in NUMEROS:
        return Decimal(NUMEROS[t])
    return fiscal.importe_texto(t)


def raiz(p):
    """Singular y plural dan lo mismo: «cafés» y «café», «talleres» y «taller»."""
    return re.sub(r"e?s?$", "", p) if len(p) > 3 else p


def palabras(t):
    return [raiz(p) for p in re.findall(r"[a-z0-9]+", plano(t)) if p not in VACIAS]


# ── nombres ────────────────────────────────────────────────────────────

def casar(registros, dicho, minimo=0.5):
    """Los registros cuyo nombre encaja mejor con lo dicho; varios si empatan."""
    pide = palabras(dicho)
    if not pide:
        return []
    exacto = [r for r in registros if palabras(r["nombre"]) == pide]
    if exacto:
        return exacto[:1]
    notas = []
    for r in registros:
        suyas = palabras(r["nombre"])
        n = sum(1 for p in pide if any(p == s or (len(p) > 3 and s.startswith(p)) for s in suyas))
        if n and n / len(pide) >= minimo:
            notas.append((n, r))
    mejor = max((n for n, _ in notas), default=0)
    return [r for n, r in notas if n == mejor]


def tras_preposicion(texto, registros, preps="a|para|de|del|con|al"):
    """Busca «a Café Central» en el texto → (registros que encajan, inicio, fin). Se queda con el más largo."""
    t, mejor = plano(texto), ([], 0, 0, 0)
    for m in re.finditer(rf"\b(?:{preps}) (?:(?:la|el|los|las|cliente|proveedor|empleado|empleada) )*", t):
        toks = [(raiz(x[0]), m.end() + x.start(), m.end() + x.end()) for x in re.finditer(r"[a-z0-9.&'-]+", t[m.end():])]
        for r in registros:
            suyas, n, fin = palabras(r["nombre"]), 0, m.end()
            for p, _, f in toks:
                p = p.strip(".")
                if p in VACIAS and n:
                    continue
                if any(p == s or (len(p) > 3 and s.startswith(p)) for s in suyas):
                    n, fin = n + 1, f
                else:
                    break
            if n > mejor[3]:
                mejor = ([r], m.start(), fin, n)
            elif n and n == mejor[3] and m.start() == mejor[1] and r not in mejor[0]:
                mejor[0].append(r)
    return mejor[:3]


def nombre_nuevo(texto, preps="a|para"):
    """Un nombre que no conocemos, con mayúscula, detrás de la preposición → (nombre, inicio, fin) o None."""
    m = re.search(rf"\b(?:{preps})\s+(?:(?:la|el|los|las)\s+)?([A-ZÁÉÍÓÚÑ][\wÀ-ÿ.&'-]*(?:\s+(?:(?:de|del|la|las|los|y|e)\s+)*[A-ZÁÉÍÓÚÑ][\wÀ-ÿ.&'-]*)*)", texto)
    return (m[1].rstrip("."), m.start(), m.end()) if m else None


# ── líneas de un documento ─────────────────────────────────────────────

COLA_PRECIO = re.compile(rf"\s*(?:,\s*)?\b(a|por|de|son) ({N}) ?(?:€|euros?|eur)?(?: ?(?:/|la |el |por |cada )?(?:un[oa]|cada un[oa]|hora|h|unidad|ud|mes|kilo|kg|cada|pieza))?(?= |$|\.)\.?")


def lineas(texto):
    """«3 tazas a 12 € y 2 horas de diseño por 80» → [{concepto, cantidad, precio, descuento}]."""
    t = texto.strip(" .,:;")
    if not t:
        return []
    con_iva = bool(re.search(r"iva inclu|con iva", plano(t)))
    t = re.sub(r"(?i),?\s*(?:\(?iva inclu\w*\)?|con iva|(?:más|mas|\+) iva|sin iva)", "", t)
    trozos = re.split(rf"\s*;\s*|\s*,\s+(?:y\s+)?|\s+(?:y|e|más|mas)\s+(?={N}\b)|\s+\+\s+", t, flags=re.I)
    salida = []
    for trozo in trozos:
        trozo = re.sub(r"(?i)^(?:y|de|con|por|que sea[n]?|son|:|-)\s+", "", trozo.strip(" .")).strip()
        if not trozo:
            continue
        p = plano(trozo)
        ln = {"concepto": "", "cantidad": Decimal(1), "precio": None, "descuento": Decimal(0), "iva": None}
        m = re.search(r",?\s*(?:con |menos )?(?:un )?(\d{1,2}(?:[.,]\d+)?) ?% (?:de )?(?:descuento|dto\.?)", p)
        if m:
            ln["descuento"] = valor(m[1])
            trozo, p = trozo[:m.start()] + trozo[m.end():], p[:m.start()] + p[m.end():]
        m = re.search(r"\s*(?:con |al )?(?:iva (?:del |al )?)(21|10|4|0) ?%?", p)
        if m:
            ln["iva"] = m[1]
            trozo, p = trozo[:m.start()] + trozo[m.end():], p[:m.start()] + p[m.end():]
        precios = [m for m in COLA_PRECIO.finditer(p) if m[1] != "de" or "€" in m[0] or "eur" in m[0]]
        total = False
        if precios:
            m = precios[-1]
            ln["precio"] = valor(m[2])
            total = m[1] == "por" and not re.search(r"cada|hora|unidad|/|la |ud", m[0][m[0].find(m[2]) + len(m[2]):])
            trozo, p = (trozo[:m.start()] + trozo[m.end():]).strip(), (p[:m.start()] + p[m.end():]).strip()
        else:
            m = re.search(rf"\s*\b{DINERO}\s*$", p)
            if m:
                ln["precio"], total = valor(m[1]), True
                trozo, p = trozo[:m.start()].strip(), p[:m.start()].strip()
        m = re.match(rf"({N})(?: ?(?:x|uds?\.?|unidades)\b)?(?: de(?= ))? ", p)
        if m and len(p) > m.end():
            ln["cantidad"] = valor(m[1]) or Decimal(1)
            trozo = trozo[m.end():]
        ln["concepto"] = re.sub(r"(?i)^(?:un|una|el|la|los|las)\s+", "", trozo.strip(" .,:")).strip()
        if not re.search(r"[a-zA-ZÀ-ÿ]", ln["concepto"]):
            continue
        if ln["precio"] is not None and total and ln["cantidad"] > 1:
            ln["precio"] = ln["precio"] / ln["cantidad"]
        if ln["precio"] is not None and con_iva:
            ln["precio"] = ln["precio"] / (1 + Decimal(ln["iva"] or 21) / 100)
        if ln["precio"] is not None:
            ln["precio"] = ln["precio"].quantize(Decimal("0.0001"))
        salida.append(ln)
    return salida


# ── datos sueltos ──────────────────────────────────────────────────────

def contacto(texto):
    """Correo, teléfono, NIF, dirección y ciudad que vienen en la frase, y la frase sin ellos."""
    d, t = {}, texto
    m = re.search(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", t)
    if m:
        d["correo"] = m[0]
        t = t.replace(m[0], " ")
    nif = next(iter(fiscal.nifs_en(t)), None)
    m = re.search(r"(?i)\b(?:nif|cif|dni)\W{0,3}([A-Z0-9][A-Z0-9.\- ]{7,11})", t)
    if nif or m:
        d["nif"] = nif[0] if nif else fiscal.limpiar_nif(m[1])[:9]
        t = re.sub(r"(?i)\b(?:con )?(?:el )?(?:nif|cif|dni)\b:?", " ", t)
        t = re.sub(r"(?i)" + r"[\s.\-]?".join(d["nif"]), " ", t)
    m = re.search(r"(?i)(?:tel[eé]fono|tel[.:]?|m[oó]vil|tlf\.?)?\s*:?\s*(\+?\d(?:[ .-]?\d){8,11})\b", t)
    if m:
        d["telefono"] = re.sub(r"[.-]", " ", m[1])
        t = t.replace(m[0], " ")
    m = re.search(r"(?i)\b(?:direcci[oó]n:?\s*)?((?:calle|c/|avda\.?|avenida|plaza|pza\.?|paseo|camino|carrer|ronda|pol[ií]gono)\s[^,]+(?:,\s*(?:n[ºo.]*\s*)?\d{1,4}[a-zA-Z]?(?!\d))?)", t)
    if m:
        d["direccion"] = m[1].strip()
        resto = t[m.end():]
        c = re.match(r"\s*,?\s*(\d{5})\s*([A-ZÁÉÍÓÚÑ][\wÀ-ÿ' -]*)?", resto)
        if c:
            d["cp"] = c[1]
            if c[2]:
                d["ciudad"] = c[2].strip()
            resto = resto[c.end():]
        t = t[:m.start()] + resto
    m = re.search(r"\b(?:de|en)\s+((?:[A-ZÁÉÍÓÚÑ][\wÀ-ÿ]+\s?)+)$", t.strip(" .,")) if "ciudad" not in d else None
    if m and len(t.strip(" .,")[:m.start()].split()) >= 1 and m[0].startswith("en"):
        d["ciudad"] = m[1].strip()
        t = t.strip(" .,")[:m.start()]
    t = re.sub(r"(?i)\b(?:correo|email|e-mail|tel[eé]fono|m[oó]vil|con)\b:?", " ", t)
    return d, re.sub(r"\s*,\s*(?:,\s*)*", ", ", re.sub(r"\s+", " ", t)).strip(" ,.;:-")


CATEGORIA = [("suministros", r"\b(luz\b|agua\b|gas\b|electric|iberdrola|endesa)"), ("telefono", r"\b(telefon|movil|internet|fibra|movistar|vodafone)"),
             ("software", r"\b(software|suscripcion|licencia|dominio|hosting|programa|adobe)"),
             ("transporte", r"\b(gasolin|diesel|gasoil|combustible|parking|peaje|taxi|envio|mensajer|transporte|furgoneta)"),
             ("viajes", r"\b(viaje|hotel|avion|tren|vuelo|alojamiento)"), ("comidas", r"\b(comida|cena|restaurante|menu|cafe|dieta)"),
             ("alquiler", r"\b(alquiler|renta|local)\b"), ("formacion", r"\b(curso|formacion|libro)"),
             ("profesionales", r"\b(gestor|abogad|asesor|notari)"), ("publicidad", r"\b(publicidad|anuncio|marketing|cartel|flyer|folleto)"),
             ("seguros", r"\bseguro"), ("bancos", r"\b(banco|comision|interes)"), ("equipos", r"\b(ordenador|impresora|maquina|mueble|herramienta)"),
             ("material", r"\b(material|papel|boli|tinta|oficina|embalaje|caja)")]


def categoria(t):
    return next((c for c, patron in CATEGORIA if re.search(patron, plano(t))), "otros")


# ── la gramática ───────────────────────────────────────────────────────

CREA = (r"(?:haz(?:me|le|les|selo)?|hacer(?:le)?|crea(?:me|le|r)?|prepara(?:me|le|r)?|genera(?:me|r)?|quiero|necesito|nuev[oa]|emite|emitir|"
        r"apunta(?:me)?|anota|pon(?:me|le)?|envia(?:le)?|manda(?:le)?|vamos a|hay que|redacta)")
ALTA = r"(?:crea(?:me|r)?|anade(?:me)?|anadir|da de alta(?: a)?|dar de alta(?: a)?|alta de|apunta(?:me)?|registra(?:r)?|guarda(?:r)?|nuev[oa]s?|agrega|mete|pon(?:me)?|tengo)"
DOC = {"factura": r"facturas?", "presupuesto": r"presupuestos?|ofertas?", "pedido": r"pedidos?|encargos?"}


def _corta(texto, ini, fin):
    return normal(texto[:ini] + " " + texto[fin:])


def _documento(texto, t, clase, libro):
    """El resto de la frase, sin el arranque, da el cliente y las líneas."""
    m = re.match(rf"^(?:oye,? |por favor,? |hola,? )?(?:{CREA} )?(?:un |una |el |la |otro |otra )?(?:nuev[oa] )?(?:{DOC[clase]})\b|^(?:{CREA} )?(?:factura|presupuesta)(?:le|r|rle)\b", t)
    if not m:
        return None
    resto = texto[m.end():].strip(" :,")
    clientes = libro.lista("cliente")
    halla, ini, fin = tras_preposicion(resto, clientes, "a|para|al")
    o = {"hacer": "documento", "clase": clase, "cliente": None, "nombre": ""}
    if halla:
        o["cliente"] = [c["id"] for c in halla]
        resto = _corta(resto, ini, fin)
    else:
        nuevo = nombre_nuevo(resto)
        if nuevo:
            o["nombre"] = nuevo[0]
            resto = _corta(resto, nuevo[1], nuevo[2])
        elif re.search(rf"\b(?:a|para) (?!{N}\b)\w", plano(resto)):
            return None                 # hay un destinatario que no se reconoce: que lo lea el modelo
    o["lineas"] = lineas(resto)
    if len(resto.split()) > 45 or any(len(ln["concepto"].split()) > 14 for ln in o["lineas"]):
        return None
    return o


def entender(texto, libro, foco):
    texto = normal(texto)
    t = plano(texto)
    if len(t) != len(texto):
        texto = t
    sin = t.strip(" ¿?¡!.,")
    pregunta = bool(PREGUNTA.search(sin)) or "?" in t
    doc = foco.get("documento") if foco.get("documento") and libro.existe(foco["documento"], "documento") else None
    borrador = doc and libro.leer(doc)["estado"] == "borrador"

    # ── lo general ──
    if re.search(r"^(deshaz|deshacer|deshazlo|deshaz eso|vuelve atras)\b", sin):
        return {"hacer": "deshacer"}
    if re.fullmatch(r"(hola|buen[oa]s|buen[oa]s (dias|tardes|noches)|hey|que tal|hola,? (que tal|buenas|buenos dias))", sin):
        return {"hacer": "saludo"}
    if re.fullmatch(r"(muchas |mil )?gracias|perfecto|genial|vale|ok|de acuerdo|estupendo", sin):
        return {"hacer": "decir", "texto": "A ti. Cuando necesites otra cosa, aquí estoy."}
    if re.search(r"\b(recordatorio|reclama\w*|recuerdale|recordar\w*)\b", t) and re.search(r"\b(pag\w+|cobr\w+|factura\w*|deuda|debe|vencid\w+|recordatorio|reclama\w*)\b", t):
        halla = tras_preposicion(texto, libro.lista("cliente"), "a|para|al|de")[0]
        if len(halla) == 1:
            return {"hacer": "recordatorio", "cliente": halla[0]["id"]}
    if re.search(r"^(?:me |puedes |podrias )*(escrib\w*|redact\w*|traduc\w*|explic\w*|resume este|corrige|que me aconsejas|aconsej\w*|dame ideas|como (puedo|podria|consigo|hago))\b", sin):
        return {"hacer": "charla"}
    if re.search(r"^(ayuda|que (sabes|puedes) hacer|que puedo (hacer|pedirte|pedir)|como funcionas?|como va esto)$", sin):
        return {"hacer": "ayuda"}
    if re.search(r"\b(datos|perfil|ficha|nif|iban|direccion) (fiscales )?(de )?(la|mi) empresa\b|^(mi )?empresa$", sin):
        return {"hacer": "empresa"}

    # ── un documento por su código ──
    m = CODIGO.search(t)
    if m:
        codigo = f"{m[1].upper()}{m[2]}-{int(m[3]):03d}"
        for tipo in ("documento", "compra"):
            d = next((x for x in libro.lista(tipo) if x["codigo"] == codigo), None)
            if d:
                return _sobre_documento(d["id"], tipo, d, t, True)
        return {"hacer": "decir", "texto": f"No encuentro {codigo}."}
    if doc and len(t.split()) <= 9:
        d = libro.leer(doc)
        o = _sobre_documento(doc, "documento", d, t, False)
        if o:
            return o
    if borrador:
        if re.match(rf"^{N} \w", t) and len(t.split()) <= 25:
            ls = lineas(texto)
            if ls and all(x["precio"] is not None or casar(libro.lista("producto"), x["concepto"], 0.6) for x in ls):
                return {"hacer": "anadir_lineas", "id": doc, "lineas": ls}
        m = re.match(r"^(?:y )?(?:anade(?:le)?|anadir|sumale|suma|pon(?:le)?|mete(?:le)?|agrega(?:le)?|incluye|y tambien|tambien) ", t)
        if m and not re.search(r"\b(cliente|producto|proveedor|empleado|stock|almacen|gasto)\b", t):
            ls = lineas(re.sub(r"(?i)\s+(?:a|en) (?:la|el|esa|ese) (?:factura|presupuesto|pedido|borrador)", "", texto[m.end():]))
            if ls and all(x["concepto"] for x in ls) and "descuento" not in plano(ls[0]["concepto"]):
                return {"hacer": "anadir_lineas", "id": doc, "lineas": ls}
        m = re.search(r"(\d{1,2}(?:[.,]\d+)?) ?% ?(?:de )?(?:descuento|dto)|descuento (?:de |del )?(\d{1,2}(?:[.,]\d+)?)", t)
        if m and not re.search(r"\bfactura a\b|presupuesto (a|para)\b", t):
            return {"hacer": "descuento", "id": doc, "valor": str(valor(m[1] or m[2]))}

    from .periodos import periodo          # aquí dentro para no cargarlo si la frase ya está resuelta
    from .gestion import hoy
    per = periodo(t, hoy())

    # ── cobros ──
    if re.search(r"\b(quien(es)? (me )?debe|me deben?|cuanto (me |nos )?deben?|sin cobrar|por cobrar|pendientes? de (cobro|cobrar|pago)|facturas? (vencidas?|pendientes?|impagadas?)|impagos|morosos?|cobros pendientes)", t):
        halla = tras_preposicion(texto, libro.lista("cliente"), "de|a|debe")[0]
        return {"hacer": "ver_documentos", "clase": "factura", "estado": "vencida" if "vencid" in t or "moros" in t else "cobrar",
                "cliente": halla[0]["id"] if len(halla) == 1 else None, "periodo": per}
    importe = re.search(DINERO, t)
    if re.search(r"\b(me )?(ha|han) pagado\b|\b(he|hemos) cobrado\b|\b(cobrada|cobradas|marca\w* como cobrada|registra\w* el cobro)\b", t) and not pregunta:
        clientes = libro.lista("cliente")
        halla = tras_preposicion(texto, clientes, "a|de|la de")[0]
        if not halla:
            m = re.search(r"^(?:ya )?(.{2,60}?) (?:ya )?(?:me |nos )?(?:ha|han) pagado", t) or re.search(r"(?:ha|han) pagado (?:ya )?(.{2,60})$", t)
            halla = casar(clientes, re.sub(rf"\b(factura|la|ya|{DINERO})\b", "", m[1])) if m else []
        if halla:
            return {"hacer": "cobrar", "cliente": halla[0]["id"], "importe": str(valor(importe[1])) if importe else None}
        if not re.search(r"\b(he|hemos) pagado\b", t):
            return None

    # ── gastos ──
    if not pregunta and importe and re.search(r"\b(gastos?|he pagado|hemos pagado|he gastado|pague|pagamos|gaste|gastamos|hemos gastado|me he gastado|tique|ticket|recibo de)\b", t):
        resto = texto[:importe.start()] + " " + texto[importe.end():]
        p = plano(resto)
        concepto = re.search(r"(?:\b(?:de|en|del|por|para|al?)\s+)((?:la |el |los |las )?\w.*)$", re.sub(r"\b(?:gastos? de|gastos?)\b(?= \w)", lambda x: " " * len(x[0]) if x.end() > len(p) - 3 else x[0], p))
        c = resto[concepto.start(1):] if concepto and len(p) == len(resto) else resto
        c = re.sub(r"(?i)\b(?:ayer|hoy|anteayer|este mes|el (?:lunes|martes|mi[eé]rcoles|jueves|viernes|s[aá]bado|domingo)|el (?:d[ií]a )?\d{1,2}(?: de \w+)?|apunta|anota|un gasto|gastos?|me he gastado|h(?:e|emos) (?:pagado|gastado)|pagu[eé]|pagamos|gast[eé]|gastamos|con iva|sin iva|iva incluido|iva (?:del? )?\d+ ?%?)\b", " ", c)
        c = re.sub(r"(?i)^(?:\s*(?:de|en|por|del|para|a|la|el|los|las|,)\s+)+", "", re.sub(r"\s+", " ", c).strip(" .,") + " ").strip(" .,")
        c = re.sub(r"(?i)\s+(?:de|en|por|a)$", "", c)
        if c and len(c.split()) <= 8:
            iva = re.search(r"\biva (?:del? )?(21|10|4|0)\b|\b(sin iva)\b", t)
            return {"hacer": "gasto", "concepto": c[0].upper() + c[1:], "importe": str(valor(importe[1])), "iva": (iva[1] or "0") if iva else None,
                    "cuando": t}
        return None

    # ── equipo ──
    equipo = libro.lista("empleado")
    m = re.match(rf"^(?:{ALTA} )?(?:he contratado a|hemos contratado a|contrata a|contrato a|(?:un |una |al |a la )?(?:nuev[oa] )?(?:emplead[oa]|trabajador[a]?))(?: nuev[oa])?:? ", t)
    if m and not pregunta:
        resto = texto[m.end():]
        d, limpio = contacto(resto)
        h = re.search(r"(?i),?\s*(?:con )?(\d{1,2}(?:[.,]\d)?) ?(?:h\b|horas)(?: (?:a la semana|semanales))?", limpio)
        if h:
            d["jornada"] = h[1]
            limpio = limpio[:h.start()] + limpio[h.end():]
        partes = re.split(r",\s*|\s+(?:como|de|para) (?=[a-zà-ÿ])", limpio, maxsplit=1)
        if partes[0].strip():
            return {"hacer": "alta", "tipo": "empleado", "datos": {**d, "nombre": partes[0].strip(" ,."), "puesto": partes[1].strip(" ,.").capitalize() if len(partes) > 1 else ""}}
    if re.search(r"\b(vacaciones|de baja|permiso|ausencias?|quien (falta|libra|no viene))\b", t):
        quien = _empleado(texto, equipo)
        from .periodos import rango
        from datetime import datetime
        from .cuentas import ZONA
        r = rango(t, datetime.now(ZONA))
        if quien and r and not pregunta:
            return {"hacer": "ausencia", "empleado": quien, "clase": "baja" if "baja" in t else "permiso" if "permiso" in t else "vacaciones", "desde": r[0], "hasta": r[1]}
        if pregunta or len(t.split()) <= 4:
            return {"hacer": "ver_ausencias", "empleado": quien}
        return None
    m = re.search(r"\b(ficha(?:r|je)?(?!s? de)|entra(?:da)?|ha entrado|ha llegado|empieza|sale|salida|ha salido|se va|termina|trabajado)\b", t)
    m = m or re.search(r"\bde \d{1,2}(?:[:.]\d\d)? a \d{1,2}(?:[:.]\d\d)?\b(?! (?:€|eur|de ))", t)
    if m and equipo and not pregunta:
        quien = _empleado(texto, equipo)
        turno = re.search(r"\b(?:de|desde las) (\d{1,2}(?:[:.]\d\d)?) (?:a|hasta las) (\d{1,2}(?:[:.]\d\d)?)\b", t)
        if quien and turno:
            return {"hacer": "turno", "empleado": quien, "entrada": _hhmm(turno[1]), "salida": _hhmm(turno[2]), "cuando": t}
        if quien:
            return {"hacer": "fichar", "empleado": quien, "que": "salida" if re.search(r"\b(sale|salid|se va|termin)", t) else "entrada", "cuando": t}
    if re.search(r"\b(horas|fichajes|jornadas?)\b", t) and (pregunta or len(t.split()) <= 7) and not re.search(DOC["factura"] + r"|presupuesto|pedido", t):
        return {"hacer": "ver_horas", "empleado": _empleado(texto, equipo), "periodo": per}

    # ── altas ──
    m = re.match(rf"^(?:{ALTA} )(?:(?:un |una |el |la |al |a la |como )?(?:nuev[oa] )?)?(cliente|clienta|proveedor|proveedora)(?: nuev[oa])?(?: llamad[oa]| que se llama)?:? ?(?:a )?", t)
    m = m or re.match(r"^(cliente|clienta|proveedor|proveedora) (?:nuev[oa])?:? ?", t) if not pregunta else None
    if m and texto[m.end():].strip():
        d, resto = contacto(texto[m.end():])
        nombre = resto.split(",")[0].strip()
        if nombre and len(nombre.split()) <= 8:
            return {"hacer": "alta", "tipo": "proveedor" if m[1].startswith("prov") else "cliente", "datos": {**d, "nombre": nombre}}
    m = re.match(rf"^(?:{ALTA} )(?:(?:un |una |el |la )?(?:nuev[oa] )?)?(producto|servicio|articulo)(?: nuev[oa])?(?: llamado)?:? ?", t) if not pregunta else None
    if m and texto[m.end():].strip():
        return _alta_producto(texto[m.end():], m[1] == "servicio")

    # ── precios y almacén ──
    productos = libro.lista("producto")
    m = re.search(r"\b(sube|subir|baja|bajar|incrementa|rebaja)\w*\b.*?(\d{1,2}(?:[.,]\d+)?) ?%", t)
    if m and "precio" in t and re.search(r"\btod[oa]s?\b", t):
        return {"hacer": "precios", "porcentaje": str(valor(m[2]) * (-1 if m[1].startswith(("baja", "rebaj")) else 1))}
    m = re.search(rf"\b(?:cambia|sube|baja|pon|actualiza)\w*\b.*\bprecio (?:de |del )?(?:la |el |los |las )?(.+?) a ({N})\b", t)
    if m:
        halla = casar(productos, m[1])
        if halla:
            return {"hacer": "precio", "productos": [p["id"] for p in halla], "precio": str(valor(m[2])), "dicho": m[1]}
    m = re.match(r"^(?:compra|compramos|comprar|pide|pedir|encarga|encargar|haz(?:me)? (?:un pedido|una compra)|nueva compra|pedido de compra|he comprado|pedido al? proveedor)\b", t)
    if m and not pregunta:
        resto = texto[m.end():].strip(" :,")
        o = {"hacer": "compra", "proveedor": None, "nombre": ""}
        halla, ini, fin = tras_preposicion(resto, libro.lista("proveedor"), "a|al|de|con")
        if halla:
            o["proveedor"] = [p["id"] for p in halla]
            resto = _corta(resto, ini, fin)
        elif (nuevo := nombre_nuevo(resto, "a|al")):
            o["nombre"] = nuevo[0]
            resto = _corta(resto, nuevo[1], nuevo[2])
        o["lineas"] = lineas(resto)
        return o if o["lineas"] and (o["proveedor"] or o["nombre"]) else None
    m = re.search(rf"\b(han llegado|ha llegado|entran|entrada de|recibid[oa]s?|repon(?:er)?|anade|suma|mete|se han roto|se ha roto|rot[oa]s|quita|resta|salen|salida de|merma de|he perdido|hay|quedan|ajusta|deja)\b(?: en (?:el )?(?:almacen|stock))? ({N}) (?:mas )?(?:uds?\.? |unidades )?(?:de )?(.+)$", sin)
    if m and productos and "?" not in t and not (borrador and re.match("anade|suma|mete|quita", m[1])):
        que = re.sub(r"\b(en |al |del )?(el )?(almacen|stock|inventario)\b|\bmas\b", "", m[3]).strip()
        halla = casar(productos, que)
        if halla:
            como = "entra" if re.match(r"han lleg|ha lleg|entra|recib|repon|anade|suma|mete", m[1]) else "ajusta" if re.match(r"hay|quedan|ajusta|deja", m[1]) else "sale"
            return {"hacer": "mover", "como": como, "productos": [p["id"] for p in halla], "cantidad": str(valor(m[2])), "dicho": que,
                    "motivo": "Rotura" if "rot" in m[1] else "Merma" if "merma" in m[1] or "perdid" in m[1] else ""}
    m = re.match(r"^borra(?:r|me)?\b|^elimina(?:r)?\b|^quita a\b", t)
    if m:
        resto = re.sub(r"^\s*(?:a |al |el |la |los |las )*(cliente|producto|proveedor|empleado|empleada|gasto)?\s*(?:de |a )?", "", t[m.end():]).strip(" .")
        for tipo in ("cliente", "producto", "proveedor", "empleado"):
            halla = casar(libro.lista(tipo), resto, 1) if resto else []
            if halla and (tipo[:5] in t or not re.search(r"\b(cliente|producto|proveedor|emplead)", t)):
                return {"hacer": "borrar", "ids": [x["id"] for x in halla], "dicho": resto}
        return None

    # ── documentos nuevos ──
    if not pregunta or re.match(r"^¿?(me |puedes )", t):
        limpio = re.sub(r"^¿?(?:me puedes|puedes|podrias|me) ", "", t)
        tx = texto[len(t) - len(limpio):].rstrip("?")
        limpio = limpio.rstrip("?")
        for clase in ("presupuesto", "pedido", "factura"):
            if re.match(rf"^(?:oye,? |por favor,? |hola,? )?(?:{CREA} )?(?:un |una |el |la |otro |otra )?(?:nuev[oa] )?(?:{DOC[clase]})\b", limpio) or \
                    (clase != "pedido" and re.match(rf"^(?:{CREA} )?{clase[:-1]}\w?(?:le|r|rle)\b", limpio)):
                plural = re.match(rf"^{clase}s\b", limpio)
                solo = re.fullmatch(rf"(?:{DOC[clase]})(?: (?:de|del|en|este|esta|el) .*)?", limpio)
                if plural or (solo and not importe and not re.search(rf"\b{N} \w", limpio)):
                    break
                o = _documento(tx, limpio, clase, libro)
                if o:
                    return o
                return None

    # ── consultas ──
    if re.match(r"^quien (?!.*\b(compra|debe|me)\b)", sin):
        puesto = [e for e in equipo if set(palabras(e["puesto"])) & set(palabras(sin))]
        if len(puesto) == 1:
            return {"hacer": "ficha", "tipo": "empleado", "id": puesto[0]["id"]}
    if re.search(r"\b(vend\w+|ventas|sale|salen)\b", t) and not re.search(r"\bmas vend|vender\b|que mas\b|mejor", t):
        que = re.sub(rf"\b(cuant\w*|que tal|como|se|esta|estan|he|hemos|ha|han|vend\w+|ventas?|sale|salen|va|van|{fechas._MESES[1:-1]}|mes|ano|pasado|este|esta|semana|hoy|ayer|trimestre|hay|unidades|\d+)\b", " ", t)
        halla = casar(productos, que, 1)
        if halla:
            return {"hacer": "ventas_de", "ids": [p["id"] for p in halla], "periodo": per}
    if re.search(r"\b(graf\w+|evolucion|mes a mes|por mes(es)?|compara\w*)\b", t):
        return {"hacer": "grafico", "periodo": per if per and per[2] not in ("hoy", "ayer", "este mes") else None}
    if re.search(r"\b(mas vendid[oa]s?|que (se vende|vendo) mas|mejores productos|top (de )?productos|ranking de productos)\b", t):
        return {"hacer": "ranking", "por": "producto", "periodo": per}
    if re.search(r"\b(mejores clientes|clientes? que mas|mejor cliente|top (de )?clientes|ranking de clientes|quien (me )?compra mas)\b", t):
        return {"hacer": "ranking", "por": "cliente", "periodo": per}
    if re.search(r"\b(iva|modelo 303|303)\b", t) and (pregunta or len(t.split()) <= 6):
        return {"hacer": "iva", "periodo": per}
    if re.search(r"\b(como (va|vamos|voy|ha ido|fue|estamos|esta)( (la|el|mi))? ?(empresa|negocio|mes|ano|semana|trimestre|todo|cosas?)?|resumen|balance|(?:las|mis|nuestras) cuentas|beneficios?|resultados?|cuanto ((he|hemos) (vendido|ganado|facturado)|vendi|vendimos|gane|ganamos|facture|facturamos)|facturacion|ventas)\b", t) \
            and len(t.split()) <= 12 and not re.search(r"\b(aconsej|recomiend|por que|deberia)", t):
        halla = tras_preposicion(texto, libro.lista("cliente"), "a|de")[0]
        if len(halla) == 1:
            return {"hacer": "ficha", "tipo": "cliente", "id": halla[0]["id"]}
        return {"hacer": "resumen", "periodo": per}
    if re.search(r"\b(stock|existencias|almacen|inventario|catalogo|productos?|articulos?|servicios?|tarifas?|precios|(que|cuant\w+) .*(quedan?|falta|reponer|hay que pedir)|reponer|bajo minimos?)\b", t) and len(t.split()) <= 12:
        bajo = bool(re.search(r"\b(falta|reponer|bajo|minimos?|acab\w+|agot\w+|poc[oa]s?|hay que pedir|se esta)\b", t))
        que = re.sub(r"\b(que|cuant[oa]s?|stock|existencias|almacen|inventario|catalogo|productos?|articulos?|servicios?|tarifas?|precios?|quedan?|hay|tengo|tenemos|"
                     r"en|de|del|el|la|los|las|mi|mis|nuestro|ver|dime|ensename|muestrame|lista|todos?|todas?|cual|es|son|como|esta|a|cuesta|vale)\b|[¿?.,]", " ", t).strip()
        halla = casar(productos, que) if que and not bajo else []
        if len(halla) == 1:
            return {"hacer": "ficha", "tipo": "producto", "id": halla[0]["id"]}
        return {"hacer": "ver_productos", "bajo": bajo, "ids": [p["id"] for p in halla] or None}
    if re.search(r"\bcompras?\b|\bpedidos? (a|de) proveedor", t) and len(t.split()) <= 9:
        return {"hacer": "ver_compras", "pendientes": bool(re.search(r"pendient|sin recibir|por llegar", t)), "periodo": per}
    for clase, patron in DOC.items():
        if re.search(rf"\b(?:{patron}|borradores)\b", t) and len(t.split()) <= 14:
            halla = tras_preposicion(texto, libro.lista("cliente"), "a|de|del|para|con")[0]
            estado = "borrador" if "borrador" in t else "cobrada" if "cobrad" in t else "pendiente" if "pendient" in t or "sin servir" in t else None
            if re.search(r"\bultima?\b|\bultimo\b", t):
                estado = "ultimo"
            return {"hacer": "ver_documentos", "clase": None if "borradores" in t else clase, "estado": estado, "cliente": halla[0]["id"] if len(halla) == 1 else None, "periodo": per}
    if re.search(r"\bgastos?\b|\bgastado\b", t) and len(t.split()) <= 10:
        c = categoria(t)
        return {"hacer": "ver_gastos", "periodo": per, "categoria": c if c != "otros" else None}
    for tipo, patron in (("cliente", r"clientes"), ("proveedor", r"proveedores"), ("empleado", r"equipo|empleados|trabajadores|plantilla")):
        if re.search(rf"\b({patron})\b", t) and len(t.split()) <= 7:
            return {"hacer": "ver_fichas", "tipo": tipo}

    # ── un nombre conocido, sin más ──
    suelto = re.sub(r"^¿?(?:(?:que|quien|cuanto|como|dime|ver|abre|ensename|muestrame|busca|ficha|datos|sabes|es|tengo|hay|cuesta|vale|la|el|los|las|de|del|sobre|cliente|producto|proveedor|"
                    r"cuesta|telefono|correo|direccion|precio) )*", "", sin)
    if suelto and len(suelto.split()) <= 6:
        for tipo in ("cliente", "producto", "proveedor", "empleado"):
            halla = casar(libro.lista(tipo), suelto, 1)
            if len(halla) == 1:
                return {"hacer": "ficha", "tipo": tipo, "id": halla[0]["id"]}
            if len(halla) > 1:
                return {"hacer": "elegir_ficha", "ids": [x["id"] for x in halla]}
    return None


def _sobre_documento(rid, tipo, d, t, nombrado):
    """Qué hacer con un documento del que ya se sabe cuál es. Sin nombrarlo, solo si la orden es clara («cóbrala»)."""
    hacer = [("pdf", r"\bpdf\b|descarg|imprim"),
             ("rectificar", r"rectific|\banula"),
             ("convertir_factura", r"(convier|pasa|pasal|haz|convert|transform).*\bfactura\b|^factura(lo|r|la)\b|^factura el|^factura [pv]20"),
             ("convertir_pedido", r"(convier|pasa|pasal|haz|convert|acept).*\bpedido\b|\bacept"),
             ("rechazar", r"\brechaz"),
             ("cobrar", r"\bcobr|\bpagad[oa]|ha pagado|han pagado"),
             ("servir", r"\b(servid|entregad|sirve|entrega|servir|enviad)"),
             ("recibir", r"\b(recib|ha llegado|han llegado|llego)"),
             ("confirmar", r"^(emitela|emitelo|emite|emitir|confirma|confirmalo|confirmala|guardalo|guardala)\b"),
             ("borrar", r"\b(borra|elimina|descarta)(r|la|lo|me)?\b|\bquita(la|lo)\b")]
    for que, patron in hacer:
        if re.search(patron, t):
            if not nombrado and not re.search(r"^\w+(la|lo|selo|sela)\b|\b(la|el|esta|este|esa|ese) (factura|presupuesto|pedido|borrador)$|\b(pdf|a factura|en factura|a pedido|en pedido)\b|^\w+$", t.strip(" .!?¿¡")):
                continue
            return {"hacer": que, "id": rid} if que != "borrar" else {"hacer": "borrar", "ids": [rid], "dicho": d.get("codigo") or "el borrador"}
    return {"hacer": "ver_uno", "id": rid, "tipo": tipo} if nombrado else None


def _hhmm(x):
    h, _, m = x.replace(".", ":").partition(":")
    return f"{int(h) % 24:02d}:{int(m or 0) % 60:02d}"


def _empleado(texto, equipo):
    halla = tras_preposicion(texto, equipo, "a|de|para|con")[0]
    if not halla:
        t = plano(texto)
        halla = [e for e in equipo if re.search(rf"\b{re.escape(plano(e['nombre']).split()[0])}\b", t)]
    return halla[0]["id"] if len(halla) == 1 else None


def _alta_producto(texto, servicio):
    p = plano(texto)
    d = {"servicio": servicio}

    def saca(patron, campo):
        nonlocal texto, p
        m = re.search(patron, p)
        if m:
            d[campo] = str(valor(next(g for g in m.groups() if g)))
            texto, p = texto[:m.start()] + texto[m.end():], p[:m.start()] + p[m.end():]
    saca(rf",? ?(?:y )?(?:con |de )?(?:un )?coste (?:de |es )?({N}) ?(?:€|euros?|eur)?|,? ?(?:y )?(?:me |nos )?cuesta ({N})", "coste")
    saca(rf",? ?(?:y )?(?:con )?(?:un )?minimo (?:de )?({N})|,? ?avisa(?:me)? (?:si|cuando) (?:quedan? )?(?:menos de )?({N})", "minimo")
    saca(rf",? ?(?:y )?(?:con |tengo |hay )?({N}) (?:uds?\.?|unidades|en (?:el )?(?:stock|almacen))(?: en (?:el )?(?:stock|almacen))?", "stock")
    saca(rf",? ?(?:y )?(?:con )?(?:un )?stock (?:de |inicial de )?({N})", "stock")
    saca(r",? ?(?:y )?(?:con |al )?iva (?:del? |al )?(21|10|4|0) ?%?", "iva")
    saca(rf",? ?(?:a|por|precio(?: de)?|que vale|vale) ({N}) ?(?:€|euros?|eur)?(?: ?(?:/|la |por )(?:hora|unidad|ud|h))?(?= |,|$|\.)", "precio")
    if "precio" not in d:
        saca(rf",? ?{DINERO}", "precio")
    nombre = re.sub(r"\s+", " ", texto).strip(" ,.;:")
    nombre = re.sub(r"(?i)\s+(?:y|con|de|a)$", "", nombre).strip(" ,.;:")
    if not nombre or len(nombre.split()) > 10:
        return None
    return {"hacer": "alta", "tipo": "producto", "datos": {**d, "nombre": nombre[0].upper() + nombre[1:]}}
