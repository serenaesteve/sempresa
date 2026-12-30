"""Cada orden (de la gramática o del modelo) se cumple aquí y devuelve una respuesta: lo que se dice,
las tarjetas que se enseñan y de qué se está hablando ahora (el foco)."""

from datetime import date, datetime, timedelta
from decimal import Decimal

from . import fiscal
from .cuentas import ZONA, ErrorApi
from .entender import casar, categoria
from .fechas import MESES, _hora
from .gestion import CERO, CLASES_AUSENCIA, NOMBRE_DOC, corto, dias_laborables, fecha_corta, hoy, minutos
from .periodos import dia_pasado

eur = fiscal.euros
PLURAL = {"factura": "facturas", "presupuesto": "presupuestos", "pedido": "pedidos"}
NOMBRE = {"cliente": "clientes", "proveedor": "proveedores", "empleado": "personas en el equipo", "producto": "productos"}


def num(d):
    """Decimal → «1.250» o «2,5» para leer."""
    d = fiscal.numero(d, Decimal(0))
    entero, _, dec = eur(d, False).partition(",")
    return entero + ("," + corto(abs(d) % 1)[2:] if d % 1 else "")


def horas(m):
    return f"{m // 60} h" + (f" {m % 60:02d} min" if m % 60 else "")


def cuantos(n, uno, varios):
    return f"{'una' if uno.endswith('a') and n == 1 else 'un' if n == 1 else n} {uno if n == 1 else varios}"


def en(per):
    """« en noviembre», « hoy», « esta semana»…"""
    p = per[2]
    return f" {p}" if p in ("hoy", "ayer") or p.startswith(("esta ", "este ", "la semana")) or per[0] == per[1] else f" en {p}"


def de(per):
    p = per[2]
    return " de" + ("l " + p[3:] if p.startswith("el ") else " " + p)


class R:
    def __init__(self, texto="", tarjetas=(), foco=None, sugerencias=()):
        self.texto, self.tarjetas, self.foco, self.sugerencias = texto, list(tarjetas), foco or {}, list(sugerencias)


def tabla(titulo, columnas, filas, total=None):
    """columnas: [(título, formato)]; filas: [(celdas, (tipo, id) o None)]."""
    return {"tipo": "tabla", "titulo": titulo, "columnas": [{"t": t, "f": f} for t, f in columnas],
            "filas": [{"c": [format(x, "f") if isinstance(x, Decimal) else x for x in c], "ir": list(ir) if ir else None} for c, ir in filas[:300]],
            "total": [format(x, "f") if isinstance(x, Decimal) else x for x in total] if total else None}


def periodo_o(per, defecto="mes"):
    if per:
        return tuple(per)
    h = hoy()
    if defecto == "mes":
        return h.replace(day=1).isoformat(), h.isoformat(), "este mes"
    if defecto == "trimestre":
        q = (h.month - 1) // 3
        return date(h.year, q * 3 + 1, 1).isoformat(), h.isoformat(), "este trimestre"
    return f"{h.year}-01-01", h.isoformat(), "este año"


class Encargos:
    def __init__(self, libro, texto=""):
        self.l, self.dicho = libro, texto

    def cumplir(self, o):
        return getattr(self, "h_" + o["hacer"])(o)

    # ── piezas ─────────────────────────────────────────────────────

    def _elegir(self, pregunta, registros, dicho):
        """Hay varios que encajan: se ofrecen, y al pulsar uno se repite la frase con su nombre entero."""
        ops = []
        for r in registros[:8]:
            frase = self.dicho
            i = self.dicho.lower().find(str(dicho).lower()) if dicho else -1
            frase = self.dicho[:i] + r["nombre"] + self.dicho[i + len(dicho):] if i >= 0 else f"{self.dicho} ({r['nombre']})"
            ops.append({"texto": r["nombre"], "decir": frase})
        return R(pregunta, [{"tipo": "elegir", "opciones": ops}])

    def _lineas(self, lineas, compra=False):
        """Líneas dichas → líneas del documento, con el producto y su precio si está en el catálogo."""
        salida, sin_precio, productos = [], [], self.l.lista("producto")
        for ln in lineas:
            halla = casar(productos, ln["concepto"], 0.6)
            if len(halla) > 1:
                return None, self._elegir(f"Tienes varios productos que encajan con «{ln['concepto']}». ¿Cuál es?", halla, ln["concepto"]), []
            p = halla[0] if halla else None
            c = ln["concepto"]
            x = {"producto_id": p["id"] if p else None, "concepto": p["nombre"] if p else c[0].upper() + c[1:], "cantidad": ln["cantidad"],
                 "precio": ln["precio"], "iva": ln["iva"] or (p["iva"] if p else self.l.empresa()["iva"]), "descuento": ln["descuento"]}
            if x["precio"] is None:
                x["precio"] = Decimal(p["coste" if compra else "precio"]) if p else CERO
            if not x["precio"]:
                sin_precio.append(x["concepto"])
            salida.append(x)
        return salida, None, sin_precio

    # ── ventas ─────────────────────────────────────────────────────

    def h_documento(self, o):
        l, notas = self.l, []
        if o["cliente"] and len(o["cliente"]) > 1:
            cs = [l.leer(i) for i in o["cliente"]]
            comun = next((p for p in cs[0]["nombre"].split() if p.lower() in self.dicho.lower() and len(p) > 2), "")
            return self._elegir("¿Para cuál de estos clientes?", cs, comun)
        lineas, duda, sin_precio = self._lineas(o["lineas"])
        if duda:
            return duda
        cid = o["cliente"][0] if o["cliente"] else None
        if not cid and o["nombre"]:
            nombre = o["nombre"][0].upper() + o["nombre"][1:]
            cid = l.guardar_ficha("cliente", {"nombre": nombre})["id"]
            notas.append(f"{nombre} no estaba en tus clientes: lo he dado de alta.")
        d = l.nuevo_documento(o["clase"], cid, lineas)
        fem = o["clase"] == "factura"
        texto = f"Aquí tienes {'la' if fem else 'el'} {o['clase']}{' para ' + l.leer(cid)['nombre'] if cid else ''}, en borrador"
        texto += f": {eur(d['totales']['total'])} con IVA." if Decimal(d["totales"]["total"]) else "."
        if not lineas:
            notas.append("Añade las líneas en la tarjeta o dímelas aquí: «añade 3 …».")
        if sin_precio:
            notas.append(f"No sé el precio de {' ni de '.join(sin_precio)}: ponlo en la tarjeta.")
        if not cid:
            notas.append("Falta elegir el cliente.")
        if o["clase"] != "presupuesto":
            for nombre, hay, pide in l.faltan(d):
                notas.append(f"Ojo: de {nombre} quedan {num(hay)} y aquí van {num(pide)}.")
        if not notas:
            notas.append("Revísala y emítela cuando esté bien." if fem else "Revísalo y guárdalo cuando esté bien.")
        return R(" ".join([texto, *notas]), [{"tipo": "documento", "id": d["id"]}], {"documento": d["id"], "cliente": cid})

    def h_anadir_lineas(self, o):
        d = self.l.leer(o["id"], "documento")
        lineas, duda, sin_precio = self._lineas(o["lineas"])
        if duda:
            return duda
        d = self.l.cambiar_documento(o["id"], {"lineas": d["lineas"] + lineas})
        texto = f"Añadido: {', '.join(num(x['cantidad']) + ' × ' + x['concepto'] for x in lineas)}. El total queda en {eur(d['totales']['total'])}."
        if sin_precio:
            texto += f" Falta el precio de {' y de '.join(sin_precio)}."
        return R(texto, [{"tipo": "documento", "id": o["id"]}], {"documento": o["id"]})

    def h_descuento(self, o):
        d = self.l.leer(o["id"], "documento")
        d = self.l.cambiar_documento(o["id"], {"lineas": [{**ln, "descuento": o["valor"]} for ln in d["lineas"]]})
        return R(f"Un {num(o['valor'])} % de descuento en todas las líneas. El total queda en {eur(d['totales']['total'])}.",
                 [{"tipo": "documento", "id": o["id"]}], {"documento": o["id"]})

    def h_confirmar(self, o):
        d = self.l.confirmar(o["id"])
        if d["clase"] in ("factura", "rectificativa"):
            self.l.cambios.clear()           # una factura emitida no se deshace: se rectifica
            texto = f"Emitida: {d['codigo']}, {eur(d['totales']['total'])}." + (f" Vence el {fecha_corta(d['vencimiento'])}." if d["vencimiento"] else "")
        else:
            texto = f"Guardado: {d['codigo']}, {eur(d['totales']['total'])}."
        return R(texto, [{"tipo": "documento", "id": d["id"]}], {"documento": d["id"]})

    def _convertir(self, o, clase):
        origen = self.l.leer(o["id"])
        if clase == "factura" and origen.get("clase") == "factura":
            return self.h_ver_uno({**o, "tipo": "documento"})
        d = self.l.convertir(o["id"], clase)
        if d["estado"] != "borrador":
            return R(f"{origen['codigo']} ya se convirtió en {d['codigo']}.", [{"tipo": "documento", "id": d["id"]}], {"documento": d["id"]})
        return R(f"{'La factura' if clase == 'factura' else 'El pedido'} a partir de {origen['codigo']}, en borrador: {eur(d['totales']['total'])}.",
                 [{"tipo": "documento", "id": d["id"]}], {"documento": d["id"]})

    def h_convertir_factura(self, o):
        return self._convertir(o, "factura")

    def h_convertir_pedido(self, o):
        return self._convertir(o, "pedido")

    def h_rectificar(self, o):
        d = self.l.rectificar(o["id"])
        return R(f"Una factura emitida no se borra: se anula con otra. Esta rectificativa deja {d['rectifica']['codigo']} a cero"
                 + (" y devuelve el género al almacén" if any(x["producto_id"] for x in d["lineas"]) else "") + ". Emítela si es lo que quieres.",
                 [{"tipo": "documento", "id": d["id"]}], {"documento": d["id"]})

    def h_rechazar(self, o):
        d = self.l.rechazar(o["id"])
        return R(f"{d['codigo']}, rechazado.", [{"tipo": "documento", "id": d["id"]}], {"documento": d["id"]})

    def h_servir(self, o):
        d = self.l.servir(o["id"])
        return R(f"{d['codigo']}, servido. He descontado el género del almacén.", [{"tipo": "documento", "id": d["id"]}], {"documento": d["id"]},
                 [f"Convierte {d['codigo']} en factura"])

    def h_recibir(self, o):
        if not self.l.existe(o["id"], "compra"):
            raise ErrorApi(409, "Solo se reciben las compras a proveedores.")
        c = self.l.recibir(o["id"])
        return R(f"{c['codigo']}, recibida. El género ya está en el almacén.", [{"tipo": "compra", "id": c["id"]}])

    def h_pdf(self, o):
        if not self.l.existe(o["id"], "documento"):
            return R("De las compras no hay PDF: el documento lo hace tu proveedor.", [{"tipo": "compra", "id": o["id"]}])
        d = self.l.leer(o["id"])
        return R("Aquí está. El PDF se descarga con el botón de la tarjeta." if d["codigo"] else "Está en borrador, así que el PDF sale marcado como borrador.",
                 [{"tipo": "documento", "id": o["id"]}], {"documento": o["id"]})

    def h_ver_uno(self, o):
        r = self.l.leer(o["id"])
        return R(f"{r['codigo']}, del {fecha_corta(r['fecha'])}: {eur(r['totales']['total'])}.",
                 [{"tipo": o["tipo"], "id": o["id"]}], {"documento": o["id"]} if o["tipo"] == "documento" else {})

    def h_cobrar(self, o):
        l = self.l
        if o.get("id"):
            d = l.cobrar(o["id"])
        else:
            c = l.leer(o["cliente"], "cliente")
            debe = sorted((d for d in l.por_cobrar() if d["cliente_id"] == c["id"]), key=lambda d: (d["vencimiento"] or "", d["id"]))
            if o.get("importe"):
                justas = [d for d in debe if Decimal(d["totales"]["total"]) == fiscal.dinero(o["importe"])]
                if not justas and debe:
                    return self._pendientes(debe, f"{c['nombre']} no tiene ninguna factura de {eur(o['importe'])} por cobrar. Estas son las suyas:")
                debe = justas[:1] or debe
            if not debe:
                return R(f"{c['nombre']} no tiene facturas pendientes de cobro.", [], {"cliente": c["id"]})
            if len(debe) > 1:
                return R(f"{c['nombre']} tiene {len(debe)} facturas por cobrar. ¿Cuál ha pagado?",
                         [{"tipo": "elegir", "opciones": [{"texto": f"{d['codigo']} · {eur(d['totales']['total'])}", "decir": f"{d['codigo']} cobrada"} for d in debe[:8]]}],
                         {"cliente": c["id"]})
            d = l.cobrar(debe[0]["id"])
        queda = sum((Decimal(x["totales"]["total"]) for x in l.por_cobrar()), CERO)
        return R(f"Cobrada {d['codigo']}, de {d['cliente']['nombre']}: {eur(d['totales']['total'])}. "
                 + (f"Te quedan {eur(queda)} por cobrar en total." if queda else "No te queda nada por cobrar."),
                 [{"tipo": "documento", "id": d["id"]}], {"documento": d["id"], "cliente": d["cliente_id"]})

    def _pendientes(self, docs, texto, titulo="Por cobrar"):
        h = hoy()
        filas = [((d["codigo"], d["cliente"]["nombre"], d["vencimiento"],
                   ["mal", f"Vencida hace {(h - date.fromisoformat(d['vencimiento'])).days} días".replace("hace 1 días", "ayer")] if d["vencimiento"] and d["vencimiento"] < h.isoformat()
                   else ["ojo", "Por cobrar"], Decimal(d["totales"]["total"])), ("documento", d["id"]))
                 for d in sorted(docs, key=lambda d: d["vencimiento"] or "9")]
        total = sum((f[0][4] for f in filas), CERO)
        return R(texto, [tabla(titulo, [("Número", "texto"), ("Cliente", "texto"), ("Vence", "fecha"), ("Estado", "estado"), ("Importe", "dinero")],
                               filas, ("Total", "", "", "", total))])

    def h_recordatorio(self, o):
        l, c = self.l, self.l.leer(o["cliente"], "cliente")
        debe = sorted((d for d in l.por_cobrar() if d["cliente_id"] == c["id"]), key=lambda d: d["vencimiento"] or "9")
        venc = [d for d in debe if d["vencimiento"] and d["vencimiento"] < hoy().isoformat()]
        if not debe:
            return R(f"{c['nombre']} no debe nada: no hace falta recordarle nada.", [], {"cliente": c["id"]})
        lista, emp = venc or debe, l.empresa()
        total = sum((Decimal(d["totales"]["total"]) for d in lista), CERO)
        una = len(lista) == 1
        cuerpo = "Hola:\n\n" + (f"Os escribo porque {'la siguiente factura ya ha vencido y sigue pendiente' if una else 'las siguientes facturas ya han vencido y siguen pendientes'} de pago:" if venc
                                else f"Os recuerdo que {'está pendiente esta factura' if una else 'están pendientes estas facturas'}:") + "\n\n"
        cuerpo += "\n".join(f"· {d['codigo']}, del {fecha_corta(d['fecha'])}: {eur(d['totales']['total'])} ({'venció' if d in venc else 'vence'} el {fecha_corta(d['vencimiento'])})" for d in lista)
        cuerpo += ("" if una else f"\n\nEn total son {eur(total)}.") + (f"\n\nPodéis hacer la transferencia a esta cuenta: {emp['iban']}." if emp.get("iban") else "")
        cuerpo += "\n\nSi ya habéis hecho el pago, no tengáis en cuenta este mensaje.\n\nGracias y un saludo,\n" + (emp.get("nombre") or self.l.yo["nombre"])
        asunto = f"{'Factura' if una else 'Facturas'} {'pendiente' if una else 'pendientes'} de pago: {', '.join(d['codigo'] for d in lista[:3])}"
        return R(f"Aquí tienes el recordatorio para {c['nombre']}. Yo no lo envío: cópialo o ábrelo en tu correo.",
                 [{"tipo": "carta", "para": c.get("correo", ""), "asunto": asunto, "texto": cuerpo}], {"cliente": c["id"]})

    def h_ver_documentos(self, o):
        l, clase, estado = self.l, o["clase"], o["estado"]
        nombre = f" de {l.leer(o['cliente'])['nombre']}" if o.get("cliente") else ""
        foco = {"cliente": o["cliente"]} if o.get("cliente") else {}
        if estado in ("cobrar", "vencida") or (clase == "factura" and estado == "pendiente"):
            debe = [d for d in l.por_cobrar() if (not o.get("cliente") or d["cliente_id"] == o["cliente"])
                    and (not o.get("periodo") or o["periodo"][0] <= d["fecha"] <= o["periodo"][1])]
            venc = [d for d in debe if d["vencimiento"] and d["vencimiento"] < hoy().isoformat()]
            debe = venc if estado == "vencida" else debe
            if not debe:
                return R(f"No hay facturas {'vencidas' if estado == 'vencida' else 'por cobrar'}{nombre}. Todo al día.", [], foco)
            tot = sum((Decimal(d["totales"]["total"]) for d in debe), CERO)
            tv = sum((Decimal(d["totales"]["total"]) for d in venc), CERO)
            r = self._pendientes(debe, f"{'Tienes' if not nombre else 'Hay'} {eur(tot)} {'vencidos' if estado == 'vencida' else 'por cobrar'}{nombre}, en {cuantos(len(debe), 'factura', 'facturas')}"
                                 + (f". De eso, {eur(tv)} ya {'ha' if tv == 1 else 'han'} vencido." if venc and estado != "vencida" else "."),
                                 "Facturas vencidas" if estado == "vencida" else "Por cobrar")
            r.foco = foco
            return r
        docs = [d for d in l.lista("documento") if (clase is None or d["clase"] == clase or (clase == "factura" and d["clase"] == "rectificativa"))
                and (not o.get("cliente") or d["cliente_id"] == o["cliente"])
                and (not o.get("periodo") or o["periodo"][0] <= d["fecha"] <= o["periodo"][1])]
        docs = [d for d in docs if (d["estado"] == "borrador") == (estado == "borrador" or (clase is None))]
        if estado == "cobrada":
            docs = [d for d in docs if d["cobrado_en"]]
        elif estado == "pendiente":
            docs = [d for d in docs if d["estado"] == "pendiente"]
        plural = "borradores" if estado == "borrador" or clase is None else PLURAL[clase]
        adj = {"cobrada": " cobradas", "pendiente": " pendientes"}.get(estado, "")
        if not docs:
            return R(f"No hay {plural}{adj}{nombre}{en(o['periodo']) if o.get('periodo') else ''}.", [], foco)
        docs.sort(key=lambda d: (d["fecha"], d["id"]), reverse=True)
        if estado == "ultimo":
            d = docs[0]
            return R(f"{'La última' if clase == 'factura' else 'El último'} es {d['codigo']}, de {d['cliente']['nombre']}: {eur(d['totales']['total'])}.",
                     [{"tipo": "documento", "id": d["id"]}], {"documento": d["id"], **foco})
        total = sum((Decimal(d["totales"]["total"]) for d in docs), CERO)
        filas = [((d["codigo"] or "Borrador", (l.leer(d["cliente_id"])["nombre"] if d.get("cliente_id") and l.existe(d["cliente_id"]) else "Sin cliente") if not d.get("cliente") else d["cliente"]["nombre"],
                   d["fecha"], list(l.estado_doc(d)), Decimal(d["totales"]["total"])), ("documento", d["id"])) for d in docs]
        cola = de(o["periodo"]) if o.get("periodo") else ""
        t = tabla((plural + adj + nombre + cola).capitalize() if not nombre else plural.capitalize() + adj + nombre + cola,
                  [("Número", "texto"), ("Cliente", "texto"), ("Fecha", "fecha"), ("Estado", "estado"), ("Total", "dinero")], filas, ("Total", "", "", "", total))
        n = len(docs)
        sing = {"facturas": "factura", "presupuestos": "presupuesto", "pedidos": "pedido", "borradores": "borrador"}[plural]
        return R(f"{'Hay' if nombre else 'Tienes'} {cuantos(n, sing, plural)}{adj if n > 1 else adj.rstrip('s')}{nombre}{en(o['periodo']) if o.get('periodo') else ''}, {eur(total)} en total.", [t], foco)

    # ── almacén ────────────────────────────────────────────────────

    def h_mover(self, o):
        l = self.l
        ps = [l.leer(i, "producto") for i in o["productos"]]
        if len(ps) > 1:
            return self._elegir("¿De cuál?", ps, o["dicho"])
        p, n = ps[0], Decimal(o["cantidad"])
        if p["servicio"]:
            return R(f"{p['nombre']} es un servicio: no tiene existencias.")
        antes = l.existencias()[p["id"]]
        delta = n if o["como"] == "entra" else -n if o["como"] == "sale" else n - antes
        if o["como"] == "ajusta" and not delta:
            return R(f"Cuadra: de {p['nombre']} ya constan {num(n)}.", [{"tipo": "ficha", "clase": "producto", "id": p["id"]}], {"producto": p["id"]})
        l.mover(p["id"], delta, o["motivo"] or {"entra": "Entrada", "sale": "Salida", "ajusta": "Recuento"}[o["como"]])
        queda = antes + delta
        texto = f"{'Entran' if delta > 0 else 'Salen'} {num(abs(delta))} de {p['nombre']}: quedan {num(queda)}."
        if queda < 0:
            texto += " Está en negativo, así que falta alguna entrada por apuntar."
        elif Decimal(p["minimo"]) and queda <= Decimal(p["minimo"]):
            texto += f" Está en el mínimo ({num(p['minimo'])}): toca reponer."
        return R(texto, [{"tipo": "ficha", "clase": "producto", "id": p["id"]}], {"producto": p["id"]})

    def h_precio(self, o):
        ps = [self.l.leer(i, "producto") for i in o["productos"]]
        if len(ps) > 1:
            return self._elegir("¿A cuál le cambio el precio?", ps, o["dicho"])
        p = self.l.guardar_ficha("producto", {"precio": o["precio"]}, ps[0]["id"])
        return R(f"{p['nombre']} pasa de {eur(ps[0]['precio'])} a {eur(p['precio'])} sin IVA.", [{"tipo": "ficha", "clase": "producto", "id": p["id"]}], {"producto": p["id"]})

    def h_precios(self, o):
        ps = self.l.lista("producto")
        if not ps:
            return R("Todavía no tienes productos.")
        k = 1 + Decimal(o["porcentaje"]) / 100
        filas = []
        for p in ps:
            n = self.l.guardar_ficha("producto", {"precio": fiscal.txt(Decimal(p["precio"]) * k)}, p["id"])
            filas.append(((p["nombre"], Decimal(p["precio"]), Decimal(n["precio"])), ("producto", p["id"])))
        return R(f"{'Subidos' if k > 1 else 'Bajados'} un {num(abs(Decimal(o['porcentaje'])))} % los {len(ps)} precios. Las facturas y presupuestos ya hechos no cambian.",
                 [tabla("Precios nuevos", [("Producto", "texto"), ("Antes", "dinero"), ("Ahora", "dinero")], filas)])

    def h_ver_productos(self, o):
        l, s = self.l, self.l.existencias()
        ps = l.bajos() if o["bajo"] else [p for p in l.lista("producto") if not o.get("ids") or p["id"] in o["ids"]]
        if not ps:
            return R("De todo queda por encima del mínimo." if o["bajo"] and l.lista("producto") else "Todavía no tienes productos.",
                     sugerencias=[] if l.lista("producto") else ["Nuevo producto Taza esmaltada a 12 €, coste 5, stock 20"])
        filas = []
        for p in sorted(ps, key=lambda p: p["nombre"].lower()):
            q = s[p["id"]]
            estado = ["gris", "Servicio"] if p["servicio"] else ["mal", "Agotado"] if q <= 0 else ["ojo", "Reponer"] if Decimal(p["minimo"]) and q <= Decimal(p["minimo"]) else ["bien", "Bien"]
            filas.append(((p["nombre"], "" if p["servicio"] else q, estado, Decimal(p["coste"]), Decimal(p["precio"])), ("producto", p["id"])))
        valor = sum((max(s[p["id"]], 0) * Decimal(p["coste"]) for p in ps if not p["servicio"]), CERO)
        t = tabla("Hay que reponer" if o["bajo"] else "Productos", [("Producto", "texto"), ("Quedan", "numero"), ("Estado", "estado"), ("Coste", "dinero"), ("Precio", "dinero")], filas)
        if o["bajo"]:
            return R(f"{cuantos(len(ps), 'producto está', 'productos están').capitalize()} en el mínimo o por debajo.", [t])
        bajos = len(l.bajos())
        return R(f"Tienes {cuantos(len(ps), 'producto', 'productos')}; lo que hay en el almacén te costó {eur(valor)}." + (f" {bajos} por reponer." if bajos else ""), [t],
                 sugerencias=["¿Qué hay que reponer?"] if bajos else [])

    # ── compras y gastos ───────────────────────────────────────────

    def h_compra(self, o):
        l, notas = self.l, []
        if o["proveedor"] and len(o["proveedor"]) > 1:
            return self._elegir("¿A cuál de estos proveedores?", [l.leer(i) for i in o["proveedor"]], "")
        lineas, duda, sin_precio = self._lineas(o["lineas"], True)
        if duda:
            return duda
        pid = o["proveedor"][0] if o["proveedor"] else None
        if not pid and o["nombre"]:
            pid = l.guardar_ficha("proveedor", {"nombre": o["nombre"]})["id"]
            notas.append(f"He dado de alta a {o['nombre']} como proveedor.")
        c = l.nueva_compra(pid, lineas)
        texto = f"Compra {c['codigo']}{' a ' + l.leer(pid)['nombre'] if pid else ''}: {eur(c['totales']['total'])} con IVA. Cuando llegue, márcala como recibida y entra en el almacén."
        nuevos = [ln["concepto"] for ln in lineas if not ln["producto_id"]]
        if nuevos:
            notas.append(f"{' y '.join(nuevos)} no {'está' if len(nuevos) == 1 else 'están'} en tus productos, así que no {'sumará' if len(nuevos) == 1 else 'sumarán'} existencias.")
        if sin_precio:
            notas.append(f"No sé el coste de {' ni de '.join(sin_precio)}: si lo dices en la frase, lo apunto.")
        return R(" ".join([texto, *notas]), [{"tipo": "compra", "id": c["id"]}])

    def h_ver_compras(self, o):
        l = self.l
        cs = [c for c in l.lista("compra") if (not o["pendientes"] or c["estado"] == "pendiente") and (not o.get("periodo") or o["periodo"][0] <= c["fecha"] <= o["periodo"][1])]
        if not cs:
            return R("No hay compras" + (" pendientes de recibir." if o["pendientes"] else " apuntadas."), sugerencias=["Compra 20 tazas a Cerámicas Sol a 4 €"] if not l.lista("compra") else [])
        cs.sort(key=lambda c: c["fecha"], reverse=True)
        total = sum((Decimal(c["totales"]["total"]) for c in cs), CERO)
        filas = [((c["codigo"], l.leer(c["proveedor_id"])["nombre"] if c["proveedor_id"] and l.existe(c["proveedor_id"]) else "Sin proveedor", c["fecha"],
                   list(l.estado_doc(c)), Decimal(c["totales"]["total"])), ("compra", c["id"])) for c in cs]
        return R(f"{cuantos(len(cs), 'compra', 'compras').capitalize()}, {eur(total)} en total.",
                 [tabla("Compras" + (" pendientes" if o["pendientes"] else ""), [("Número", "texto"), ("Proveedor", "texto"), ("Fecha", "fecha"), ("Estado", "estado"), ("Total", "dinero")],
                        filas, ("Total", "", "", "", total))])

    def h_gasto(self, o):
        cat = o.get("categoria") or categoria(o["concepto"])
        g = self.l.guardar_ficha("gasto", {"concepto": o["concepto"], "total": o["importe"], "iva": o["iva"] if o["iva"] is not None else "0" if cat in ("seguros", "bancos") else "21",
                                           "categoria": cat, "fecha": dia_pasado(o["cuando"], hoy())})
        return R(f"Gasto apuntado: {g['concepto']}, {eur(g['total'])}, del {fecha_corta(g['fecha'])}. Lo he puesto en «{fiscal.CATEGORIAS[g['categoria']]}» con el {num(g['iva'])} % de IVA; cámbialo si no es así.",
                 [{"tipo": "ficha", "clase": "gasto", "id": g["id"]}])

    def h_ver_gastos(self, o):
        per = periodo_o(o.get("periodo"))
        gs = [g for g in self.l.lista("gasto") if per[0] <= g["fecha"] <= per[1] and (not o.get("categoria") or g["categoria"] == o["categoria"])]
        cat = f" de {fiscal.CATEGORIAS[o['categoria']].lower()}" if o.get("categoria") else ""
        if not gs:
            return R(f"No hay gastos{cat} apuntados{en(per)}.", sugerencias=["Gasto de 45 € en gasolina"] if not self.l.lista("gasto") else ["Gastos de este año"])
        gs.sort(key=lambda g: g["fecha"], reverse=True)
        total = sum((Decimal(g["total"]) for g in gs), CERO)
        por = {}
        for g in gs:
            por[g["categoria"]] = por.get(g["categoria"], CERO) + Decimal(g["total"])
        mayor = max(por, key=por.get)
        texto = f"{eur(total)} en gastos{cat}{en(per)}."
        if len(por) > 1:
            texto += f" Lo que más pesa es {fiscal.CATEGORIAS[mayor].lower()}: {eur(por[mayor])}."
        return R(texto, [tabla("Gastos" + de(per), [("Concepto", "texto"), ("Categoría", "texto"), ("Fecha", "fecha"), ("Total", "dinero")],
                               [((g["concepto"], fiscal.CATEGORIAS[g["categoria"]], g["fecha"], Decimal(g["total"])), ("gasto", g["id"])) for g in gs], ("Total", "", "", total))])

    # ── equipo ─────────────────────────────────────────────────────

    def h_fichar(self, o):
        e = self.l.leer(o["empleado"], "empleado")
        hora, _ = _hora(o["cuando"])
        if not hora:
            import re
            m = re.search(r"\b(\d{1,2})[:.](\d\d)\b", o["cuando"])
            hora = f"{int(m[1]):02d}:{m[2]}" if m and int(m[1]) < 24 and int(m[2]) < 60 else None
        elif o["que"] == "entrada" and "tarde" not in o["cuando"] and "noche" not in o["cuando"] and 18 <= int(hora[:2]) <= 19:
            hora = f"{int(hora[:2]) - 12:02d}{hora[2:]}"       # «entra a las 7» es por la mañana
        hora = hora or datetime.now(ZONA).strftime("%H:%M")
        f = self.l.fichar(e["id"], o["que"], dia_pasado(o["cuando"], hoy()), hora)
        if o["que"] == "entrada":
            texto = f"{e['nombre']}, entrada a las {hora}" + (f" del {fecha_corta(f['fecha'])}" if f["fecha"] != hoy().isoformat() else "") + "."
        else:
            texto = f"{e['nombre']}, salida a las {hora}: {horas(minutos(f))} de jornada."
        return R(texto, [{"tipo": "ficha", "clase": "fichaje", "id": f["id"]}], {"empleado": e["id"]})

    def h_turno(self, o):
        e = self.l.leer(o["empleado"], "empleado")
        f = self.l.turno(e["id"], dia_pasado(o["cuando"], hoy()), o["entrada"], o["salida"])
        return R(f"{e['nombre']}, {fecha_corta(f['fecha'])}, de {f['entrada']} a {f['salida']}: {horas(minutos(f))}.",
                 [{"tipo": "ficha", "clase": "fichaje", "id": f["id"]}], {"empleado": e["id"]})

    def h_ver_horas(self, o):
        l, per = self.l, periodo_o(o.get("periodo"))
        equipo = [e for e in l.lista("empleado") if not o.get("empleado") or e["id"] == o["empleado"]]
        if not equipo:
            return R("Todavía no hay nadie en el equipo.", sugerencias=["Nueva empleada Marta Ruiz, dependienta, 30 horas"])
        fs = [f for f in l.lista("fichaje") if per[0] <= f["fecha"] <= per[1]]
        cols_total = [("Horas", "texto")]
        if o.get("empleado"):
            e = equipo[0]
            fs = sorted((f for f in fs if f["empleado_id"] == e["id"]), key=lambda f: (f["fecha"], f["entrada"]), reverse=True)
            m = sum(minutos(f) for f in fs)
            if not fs:
                return R(f"{e['nombre']} no tiene fichajes{en(per)}.", [], {"empleado": e["id"]})
            return R(f"{e['nombre']} ha hecho {horas(m)}{en(per)}, en {len({f['fecha'] for f in fs})} días.",
                     [tabla(f"Horas de {e['nombre']}", [("Día", "fecha"), ("Entrada", "texto"), ("Salida", "texto"), *cols_total],
                            [((f["fecha"], f["entrada"], f["salida"] or "Sin salida", horas(minutos(f)) if f["salida"] else ""), ("fichaje", f["id"])) for f in fs],
                            ("Total", "", "", horas(m)))], {"empleado": e["id"]})
        filas = []
        for e in equipo:
            suyos = [f for f in fs if f["empleado_id"] == e["id"]]
            filas.append(((e["nombre"], len({f["fecha"] for f in suyos}), horas(sum(minutos(f) for f in suyos)), ["bien", "Dentro"] if any(not f["salida"] for f in l.lista("fichaje") if f["empleado_id"] == e["id"]) else ["gris", "Fuera"]), ("empleado", e["id"])))
        return R(f"El equipo ha hecho {horas(sum(minutos(f) for f in fs))}{en(per)}.", [tabla("Horas" + de(per), [("Persona", "texto"), ("Días", "numero"), *cols_total, ("Ahora", "estado")], filas)])

    def h_ausencia(self, o):
        e = self.l.leer(o["empleado"], "empleado")
        a = self.l.ausentar(e["id"], o["clase"], o["desde"], o["hasta"])
        n = dias_laborables(a["desde"], a["hasta"])
        texto = f"{CLASES_AUSENCIA[a['clase']]} de {e['nombre']}, " + (f"el {fecha_corta(a['desde'])}" if a["desde"] == a["hasta"] else f"del {fecha_corta(a['desde'])} al {fecha_corta(a['hasta'])}") + f": {n} día{'s' if n != 1 else ''} laborable{'s' if n != 1 else ''}."
        if a["clase"] == "vacaciones":
            usados, tocan = self.l.vacaciones_de(e["id"], int(a["desde"][:4]))
            texto += f" Lleva {usados} de {tocan} en {a['desde'][:4]}." + (" Se pasa de los que le tocan." if usados > tocan else "")
        return R(texto, [{"tipo": "ficha", "clase": "ausencia", "id": a["id"]}], {"empleado": e["id"]})

    def h_ver_ausencias(self, o):
        h = hoy().isoformat()
        aus = sorted((a for a in self.l.lista("ausencia") if a["hasta"] >= h and (not o.get("empleado") or a["empleado_id"] == o["empleado"])), key=lambda a: a["desde"])
        fuera = [self.l.leer(a["empleado_id"])["nombre"] for a in aus if a["desde"] <= h]
        extra = ""
        if o.get("empleado"):
            u, t = self.l.vacaciones_de(o["empleado"], hoy().year)
            extra = f" {self.l.leer(o['empleado'])['nombre']} lleva {u} de {t} días de vacaciones este año."
        if not aus:
            return R("No hay ausencias por delante." + extra)
        return R((f"Hoy no está{'n' if len(fuera) > 1 else ''} {' ni '.join(fuera)}." if fuera else "Hoy está todo el mundo.") + extra,
                 [tabla("Ausencias", [("Persona", "texto"), ("Motivo", "texto"), ("Desde", "fecha"), ("Hasta", "fecha"), ("Laborables", "numero")],
                        [((self.l.leer(a["empleado_id"])["nombre"], CLASES_AUSENCIA[a["clase"]], a["desde"], a["hasta"], dias_laborables(a["desde"], a["hasta"])), ("ausencia", a["id"])) for a in aus])])

    # ── fichas ─────────────────────────────────────────────────────

    def h_alta(self, o):
        l, tipo, datos = self.l, o["tipo"], dict(o["datos"])
        stock = datos.pop("stock", None)
        aviso = ""
        if datos.get("nif") and not fiscal.nif_valido(datos["nif"]):
            aviso = f" El NIF {datos.pop('nif')} no es correcto, así que no lo he guardado."
        r = l.guardar_ficha(tipo, datos)
        if stock and tipo == "producto":
            l.mover(r["id"], Decimal(stock), "Existencias iniciales")
        texto = {"cliente": "Cliente nuevo", "proveedor": "Proveedor nuevo", "producto": "Producto nuevo", "empleado": "Ya está en el equipo"}[tipo] + f": {r['nombre']}."
        if tipo == "producto":
            texto += f" Se vende a {eur(r['precio'])} más IVA." if Decimal(r["precio"]) else " Le falta el precio."
        elif tipo == "cliente" and not r.get("nif"):
            texto += " Puedes completar sus datos en la ficha; el NIF y la dirección hacen falta para facturas de más de 400 €."
        return R(texto + aviso, [{"tipo": "ficha", "clase": tipo, "id": r["id"]}], {tipo: r["id"]})

    def h_ficha(self, o):
        r = self.l.leer(o["id"], o["tipo"])
        tarjetas = [{"tipo": "ficha", "clase": o["tipo"], "id": r["id"]}]
        texto = f"{r['nombre']}."
        if o["tipo"] == "cliente":
            f = [d for d in self.l.facturas() if d["cliente_id"] == r["id"]]
            debe = sum((Decimal(d["totales"]["total"]) for d in self.l.por_cobrar() if d["cliente_id"] == r["id"]), CERO)
            total = sum((Decimal(d["totales"]["base"]) for d in f), CERO)
            texto = f"{r['nombre']}: {eur(total)} facturados sin IVA" + (f" y {eur(debe)} por cobrar." if debe else ", y no debe nada.") if f else f"{r['nombre']} todavía no tiene facturas."
        elif o["tipo"] == "producto" and not r["servicio"]:
            texto = f"De {r['nombre']} quedan {num(self.l.existencias()[r['id']])}. Se vende a {eur(r['precio'])} más IVA."
        elif o["tipo"] == "producto":
            texto = f"{r['nombre']}: {eur(r['precio'])} más IVA."
        return R(texto, tarjetas, {o["tipo"]: r["id"]})

    def h_elegir_ficha(self, o):
        return R("Hay varios que encajan. ¿Cuál?", [{"tipo": "elegir", "opciones": [{"texto": self.l.leer(i)["nombre"], "decir": f"Ficha de {self.l.leer(i)['nombre']}"} for i in o["ids"][:8]]}])

    def h_empresa(self, o):
        falta = not self.l.empresa().get("nif")
        return R("Estos son los datos que salen en tus facturas." + (" Rellénalos para poder emitir." if falta else ""), [{"tipo": "ficha", "clase": "empresa", "id": self.l.empresa().get("id")}])

    def h_ver_fichas(self, o):
        l, tipo = self.l, o["tipo"]
        rs = sorted(l.lista(tipo), key=lambda r: r["nombre"].lower())
        if not rs:
            ej = {"cliente": "Nuevo cliente Café Central, 600 123 123", "proveedor": "Nuevo proveedor Cerámicas Sol", "empleado": "Nueva empleada Marta Ruiz, dependienta, 30 horas"}
            return R({"cliente": "Todavía no tienes clientes.", "proveedor": "Todavía no tienes proveedores.", "empleado": "Todavía no hay nadie en el equipo."}[tipo], sugerencias=[ej[tipo]])
        if tipo == "cliente":
            f, debe = {}, {}
            for d in l.facturas():
                f[d["cliente_id"]] = f.get(d["cliente_id"], CERO) + Decimal(d["totales"]["base"])
            for d in l.por_cobrar():
                debe[d["cliente_id"]] = debe.get(d["cliente_id"], CERO) + Decimal(d["totales"]["total"])
            t = tabla("Clientes", [("Nombre", "texto"), ("Ciudad", "texto"), ("Facturado", "dinero"), ("Debe", "dinero")],
                      [((r["nombre"], r.get("ciudad", ""), f.get(r["id"], CERO), debe.get(r["id"], CERO)), (tipo, r["id"])) for r in rs])
        elif tipo == "proveedor":
            t = tabla("Proveedores", [("Nombre", "texto"), ("Teléfono", "texto"), ("Compras", "numero")],
                      [((r["nombre"], r.get("telefono", ""), sum(c["proveedor_id"] == r["id"] for c in l.lista("compra"))), (tipo, r["id"])) for r in rs])
        else:
            anio, h = hoy().year, hoy().isoformat()
            filas = []
            for r in rs:
                u, tocan = l.vacaciones_de(r["id"], anio)
                falta = next((a for a in l.lista("ausencia") if a["empleado_id"] == r["id"] and a["desde"] <= h <= a["hasta"]), None)
                dentro = any(not f["salida"] for f in l.lista("fichaje") if f["empleado_id"] == r["id"])
                filas.append(((r["nombre"], r["puesto"], f"{num(r['jornada'])} h", f"{u} de {tocan}", ["ojo", CLASES_AUSENCIA[falta["clase"]]] if falta else ["bien", "Dentro"] if dentro else ["gris", "Fuera"]), (tipo, r["id"])))
            t = tabla("Equipo", [("Nombre", "texto"), ("Puesto", "texto"), ("Semana", "texto"), ("Vacaciones", "texto"), ("Ahora", "estado")], filas)
        return R(f"Tienes {cuantos(len(rs), {'cliente': 'cliente', 'proveedor': 'proveedor', 'empleado': 'persona en el equipo'}[tipo], NOMBRE[tipo])}.", [t])

    def h_borrar(self, o):
        if len(o["ids"]) > 1:
            return R("Hay varios con ese nombre; ábrelo y bórralo desde su ficha.", [{"tipo": "elegir", "opciones": [{"texto": self.l.leer(i)["nombre"], "decir": f"Ficha de {self.l.leer(i)['nombre']}"} for i in o["ids"][:8]]}])
        r = self.l.borrar(o["ids"][0])
        return R(f"Borrado: {r.get('nombre') or r.get('codigo') or r.get('concepto') or 'el borrador'}.")

    # ── cuentas ────────────────────────────────────────────────────

    def h_resumen(self, o):
        l, per = self.l, periodo_o(o.get("periodo"))
        n = l.numeros(per[0], per[1])
        d1, d2 = date.fromisoformat(per[0]), min(date.fromisoformat(per[1]), hoy())
        dias = (d2 - d1).days + 1
        if d1.day == 1 and per[0] != per[1]:       # un mes se compara con los mismos días del anterior
            meses = (d2.year - d1.year) * 12 + d2.month - d1.month + 1
            k = d1.year * 12 + d1.month - 1 - meses
            a1 = date(k // 12, k % 12 + 1, 1)
            a2 = d1 - timedelta(days=1) if (d2 + timedelta(days=1)).day == 1 else min(a1 + timedelta(days=dias - 1), d1 - timedelta(days=1))
        else:
            a1, a2 = d1 - timedelta(days=dias), d1 - timedelta(days=1)
        a = l.numeros(a1.isoformat(), a2.isoformat())
        debe = l.por_cobrar()
        tot = sum((Decimal(d["totales"]["total"]) for d in debe), CERO)
        venc = [d for d in debe if d["vencimiento"] and d["vencimiento"] < hoy().isoformat()]
        if not n["ventas"] and not n["gastos"] and not n["compras"]:
            return R(f"No hay movimiento{en(per)}.", sugerencias=["¿Cómo va el año?"] if l.facturas() else ["Hazme una factura"])
        res = n["resultado"]
        texto = f"{'Has' if per[2].startswith(('est', 'hoy')) else 'Hubo'} {'vendido' if per[2].startswith(('est', 'hoy')) else 'ventas por'} {eur(n['ventas'])}{en(per)}, en {cuantos(n['facturas'], 'factura', 'facturas')}. " \
                f"Quitando compras y gastos {'quedan' if res >= 0 else 'pierdes'} {eur(abs(res))}."
        if a["ventas"]:
            dif = (n["ventas"] - a["ventas"]) / a["ventas"] * 100
            texto += f" Las ventas {'suben' if dif >= 0 else 'bajan'} un {num(round(abs(dif)))} % respecto al periodo anterior ({fecha_corta(a1.isoformat())[:5]} al {fecha_corta(a2.isoformat())[:5]})."
        if venc:
            texto += f" Tienes {cuantos(len(venc), 'factura vencida', 'facturas vencidas')} sin cobrar."
        return R(texto, [{"tipo": "cifras", "titulo": per[2][0].upper() + per[2][1:], "cifras": [
            {"t": "Ventas", "v": str(n["ventas"])}, {"t": "Compras", "v": str(n["compras"])}, {"t": "Gastos", "v": str(n["gastos"])},
            {"t": "Resultado", "v": str(res), "fuerte": True}], "pie": f"Sin IVA. Por cobrar ahora mismo: {eur(tot)}."}],
            sugerencias=[*(["¿Quién me debe dinero?"] if debe else []), "Ventas mes a mes", "Lo más vendido"])

    def h_grafico(self, o):
        h = hoy()
        if o.get("periodo"):
            a, b = date.fromisoformat(o["periodo"][0]), min(date.fromisoformat(o["periodo"][1]), h)
            n = max((b.year - a.year) * 12 + b.month - a.month + 1, 1)
            fin = b
        else:
            fechas_ = [x["fecha"] for x in self.l.facturas() + self.l.lista("gasto")]
            fin = h
            n = 6
            if fechas_:
                p = date.fromisoformat(min(fechas_))
                n = min(max((h.year - p.year) * 12 + h.month - p.month + 1, 3), 12)
        meses = []
        for i in range(n - 1, -1, -1):
            k = fin.year * 12 + fin.month - 1 - i
            ini = date(k // 12, k % 12 + 1, 1)
            sig = date((k + 1) // 12, (k + 1) % 12 + 1, 1)
            x = self.l.numeros(ini.isoformat(), (sig - timedelta(days=1)).isoformat())
            meses.append({"mes": MESES[ini.month - 1], "anio": ini.year, "ventas": str(x["ventas"]), "salidas": str(x["compras"] + x["gastos"])})
        if not any(Decimal(m["ventas"]) or Decimal(m["salidas"]) for m in meses):
            return R("Aún no hay ventas ni gastos para hacer un gráfico.")
        mejor = max(meses, key=lambda m: Decimal(m["ventas"]))
        return R(f"El mejor mes de ventas fue {mejor['mes']}{' de ' + str(mejor['anio']) if mejor['anio'] != h.year else ''}, con {eur(mejor['ventas'])}."
                 + (f" {MESES[h.month - 1].capitalize()} todavía no ha terminado." if fin.month == h.month and fin.year == h.year and (h + timedelta(days=1)).month == h.month else ""),
                 [{"tipo": "grafico", "titulo": "Ventas y salidas por mes, sin IVA", "meses": meses}])

    def h_ranking(self, o):
        per = periodo_o(o.get("periodo"), "anio")
        v = self.l.vendido(per[0], per[1], o["por"])[:10]
        if not v:
            return R(f"No hay ventas{en(per)}.")
        producto = o["por"] == "producto"
        total = sum((x[3] for x in self.l.vendido(per[0], per[1], o["por"])), CERO)
        filas = [((nom, u, t), (o["por"], i) if i and self.l.existe(i) else None) for i, nom, u, t in v]
        pct = round(v[0][3] / total * 100) if total else 0
        return R(f"{'Lo que más vendes' if producto else 'Quien más te compra'}{en(per)} es {v[0][1]}: {eur(v[0][3])}, el {pct} % de las ventas.",
                 [{**tabla(("Lo más vendido" if producto else "Mejores clientes") + ", " + per[2].removeprefix("el "), [("Producto" if producto else "Cliente", "texto"), ("Unidades" if producto else "Facturas", "numero"), ("Ventas", "barra")], filas)}])

    def h_ventas_de(self, o):
        per = periodo_o(o.get("periodo"), "anio")
        filas = [((n, u, t), ("producto", i)) for i, n, u, t in self.l.vendido(per[0], per[1], "producto") if i in o["ids"]]
        nombre = self.l.leer(o["ids"][0])["nombre"]
        if not filas:
            return R(f"No has vendido {nombre if len(o['ids']) == 1 else 'ninguno'}{en(per)}.", [], {"producto": o["ids"][0]} if len(o["ids"]) == 1 else {})
        if len(o["ids"]) == 1:
            todo = self.l.vendido(per[0], per[1], "producto")
            puesto = [i for i, *_ in todo].index(o["ids"][0]) + 1
            return R(f"De {nombre} has vendido {num(filas[0][0][1])}{en(per)}, {eur(filas[0][0][2])} sin IVA. Es el {puesto}.º de {len(todo)} en ventas.",
                     [{"tipo": "ficha", "clase": "producto", "id": o["ids"][0]}], {"producto": o["ids"][0]})
        total = sum((f[0][2] for f in filas), CERO)
        return R(f"En total, {eur(total)} sin IVA{en(per)}.", [tabla("Ventas" + de(per), [("Producto", "texto"), ("Unidades", "numero"), ("Ventas", "barra")], filas)])

    def h_iva(self, o):
        per = periodo_o(o.get("periodo"), "trimestre")
        n = self.l.numeros(per[0], per[1])
        dif = n["iva_repercutido"] - n["iva_soportado"]
        return R(f"{'Te sale a pagar' if dif >= 0 else 'Te sale a tu favor'} {eur(abs(dif))} de IVA{en(per)}, con lo que hay apuntado. Es una estimación: contrástala con tu gestoría antes de presentar nada.",
                 [{"tipo": "cifras", "titulo": "IVA" + de(per), "cifras": [{"t": "Cobrado en ventas", "v": str(n["iva_repercutido"])},
                   {"t": "Pagado en compras y gastos", "v": str(n["iva_soportado"])}, {"t": "Diferencia", "v": str(dif), "fuerte": True}], "pie": "Cuenta las facturas emitidas, las compras recibidas y los gastos."}])

    # ── lo demás ───────────────────────────────────────────────────

    def h_decir(self, o):
        return R(o["texto"])

    def h_saludo(self, o):
        l = self.l
        venc = [d for d in l.por_cobrar() if d["vencimiento"] and d["vencimiento"] < hoy().isoformat()]
        cosas = ([cuantos(len(venc), "factura vencida", "facturas vencidas") + " sin cobrar"] if venc else []) + ([cuantos(len(l.bajos()), "producto", "productos") + " por reponer"] if l.bajos() else [])
        return R("Hola. " + (f"Tienes {' y '.join(cosas)}. ¿Por dónde empezamos?" if cosas else "¿Qué hacemos?"),
                 sugerencias=(["Facturas vencidas"] if venc else []) + ["¿Cómo va el mes?"])

    def h_ayuda(self, o):
        return R("Pídeme las cosas como se las dirías a alguien de la oficina. Por ejemplo:\n\n"
                 "- **Ventas:** «Factura a Café Central 3 tazas y 2 horas de montaje a 30 €», «Convierte P2026-001 en factura», «¿Quién me debe dinero?»\n"
                 "- **Almacén:** «Han llegado 20 tazas», «Se han roto 2 platos», «¿Qué hay que reponer?»\n"
                 "- **Compras y gastos:** «Compra 50 tazas a Cerámicas Sol a 4 €», «He pagado 62,40 € de luz»\n"
                 "- **Equipo:** «Marta entra a las 9», «Vacaciones de Marta del 3 al 14 de agosto», «Horas de este mes»\n"
                 "- **Cuentas:** «¿Cómo va el mes?», «Ventas mes a mes», «IVA del trimestre»\n\n"
                 "Las facturas salen siempre en borrador, para que las revises antes de emitir. Lo demás se puede deshacer.",
                 sugerencias=["¿Cómo va el mes?", "Datos de mi empresa"])


__all__ = ["Encargos", "R", "NOMBRE_DOC", "num", "horas"]
