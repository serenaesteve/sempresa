"""Las reglas de la empresa: clientes, ventas, almacén, compras, gastos y equipo.

Aquí no hay lenguaje ni IA: `Libro` tiene todos los registros de una cuenta y sabe lo que se puede
hacer con ellos. Cada cambio se anota en `cambios`, y con eso se puede deshacer lo que hizo un mensaje.
Los importes son Decimal al calcular y texto («12.50») al guardar.
"""

import hashlib
import json
import re
from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal

from . import cifrado, fiscal
from .cuentas import CORREO, ZONA, ErrorApi, ahora
from .fechas import plano

MAX_REGISTROS = 20000
CERO = fiscal.CERO
LETRA = {"factura": "F", "presupuesto": "P", "pedido": "V", "rectificativa": "R", "compra": "C"}
NOMBRE_DOC = {"factura": "la factura", "presupuesto": "el presupuesto", "pedido": "el pedido"}
CLASES_AUSENCIA = {"vacaciones": "Vacaciones", "baja": "Baja médica", "permiso": "Permiso"}

# campo: (nombre que se lee, tipo, largo máximo)
CONTACTO = {"nombre": ("Nombre", "texto", 120), "nif": ("NIF", "nif", 12), "correo": ("Correo", "correo", 120),
            "telefono": ("Teléfono", "texto", 30), "direccion": ("Dirección", "texto", 160),
            "cp": ("Código postal", "texto", 10), "ciudad": ("Ciudad", "texto", 80)}
CAMPOS = {
    "empresa": {**CONTACTO, "iban": ("IBAN", "texto", 40), "iva": ("IVA habitual (%)", "iva", 5),
                "vence_dias": ("Días para pagar", "entero", 3)},
    "cliente": {**CONTACTO, "notas": ("Notas", "texto", 500)},
    "proveedor": {**CONTACTO, "notas": ("Notas", "texto", 500)},
    "producto": {"nombre": ("Nombre", "texto", 120), "precio": ("Precio sin IVA (€)", "dinero", 0),
                 "coste": ("Coste (€)", "dinero", 0), "iva": ("IVA (%)", "iva", 5),
                 "minimo": ("Avisar si quedan menos de", "numero", 0), "servicio": ("Es un servicio, sin existencias", "logico", 0)},
    "gasto": {"concepto": ("Concepto", "texto", 160), "total": ("Total con IVA (€)", "dinero", 0), "iva": ("IVA (%)", "iva", 5),
              "categoria": ("Categoría", "categoria", 0), "fecha": ("Fecha", "fecha", 0)},
    "empleado": {"nombre": ("Nombre", "texto", 120), "puesto": ("Puesto", "texto", 80),
                 "jornada": ("Horas a la semana", "numero", 0), "vacaciones": ("Días de vacaciones al año", "entero", 3),
                 "correo": ("Correo", "correo", 120), "telefono": ("Teléfono", "texto", 30)},
    "fichaje": {"fecha": ("Día", "fecha", 0), "entrada": ("Entrada", "hora", 0), "salida": ("Salida", "hora", 0)},
    "ausencia": {"clase": ("Motivo", "ausencia", 0), "desde": ("Desde", "fecha", 0), "hasta": ("Hasta", "fecha", 0)},
}
DEFECTO = {"producto": {"precio": "0.00", "coste": "0.00", "iva": "21", "minimo": "0", "servicio": False},
           "empresa": {"iva": "21", "vence_dias": 30},
           "empleado": {"puesto": "", "jornada": "40", "vacaciones": 22}}


def hoy():
    return datetime.now(ZONA).date()


def corto(d):
    """Decimal → «3», «2,5» sin ceros de más, como texto con punto."""
    d = fiscal.numero(d, Decimal(0))
    return format(d.normalize(), "f") if d else "0"


def huella(contenido):
    return hashlib.sha256(json.dumps(contenido, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:24] if contenido is not None else None


def dias_laborables(desde, hasta):
    d, n = date.fromisoformat(desde), 0
    fin = date.fromisoformat(hasta)
    while d <= fin:
        n += d.weekday() < 5
        d += timedelta(days=1)
    return n


def minutos(f):
    if not f.get("entrada") or not f.get("salida"):
        return 0
    a, b = (int(x[:2]) * 60 + int(x[3:]) for x in (f["entrada"], f["salida"]))
    return b - a if b >= a else b - a + 1440


def valor_de(tipo, valor, nombre, largo, campo):
    """Lo que llega de un formulario o de una frase → lo que se guarda (o un error que se entiende)."""
    if tipo == "logico":
        return bool(valor)
    t = re.sub(r"[ \t]+", " ", str(valor if valor is not None else "")).strip()
    if tipo in ("texto", "nif", "correo"):
        if len(t) > largo:
            raise ErrorApi(400, f"«{nombre}» es demasiado largo ({largo} caracteres como mucho).", campo)
        if tipo == "nif" and t:
            t = fiscal.limpiar_nif(t)
            if not fiscal.nif_valido(t):
                raise ErrorApi(400, f"El NIF {t} no es correcto: revisa los números y la letra.", campo)
        if tipo == "correo" and t and not CORREO.match(t):
            raise ErrorApi(400, f"El correo «{t}» no parece válido.", campo)
        return t
    if tipo in ("fecha", "hora"):
        if not t:
            return None
        try:
            return date.fromisoformat(t).isoformat() if tipo == "fecha" else datetime.strptime(t, "%H:%M").strftime("%H:%M")
        except ValueError:
            raise ErrorApi(400, f"«{nombre}»: esa {tipo} no es válida.", campo) from None
    if tipo == "categoria":
        return t if t in fiscal.CATEGORIAS else "otros"
    if tipo == "ausencia":
        return t if t in CLASES_AUSENCIA else "vacaciones"
    d = fiscal.dinero(t) if tipo == "dinero" else fiscal.numero(t)
    if t == "" and tipo != "iva":
        d = Decimal(0)
    if d is None or d < 0 or d > Decimal("99999999"):
        raise ErrorApi(400, f"«{nombre}» tiene que ser un número a partir de 0.", campo)
    if tipo == "iva" and d not in [Decimal(x) for x in fiscal.TIPOS_IVA]:
        raise ErrorApi(400, "El IVA puede ser 21, 10, 4 o 0.", campo)
    return fiscal.txt(d) if tipo == "dinero" else int(d) if tipo == "entero" else corto(d)


class Libro:
    """Los registros de una cuenta, abiertos, dentro de una transacción."""

    def __init__(self, con, yo):
        self.con, self.yo, self.cambios = con, yo, []
        self.r = {}
        for f in con.consultar("buscar registros donde usuario_id = ? ordenar id mostrar id, tipo, contenido", [yo["id"]]):
            self.r[f["id"]] = (f["tipo"], cifrado.descifrar_json(yo["_clave"], f["contenido"], self._lugar(f["tipo"])))

    def _lugar(self, tipo):
        return f"registro:{tipo}:{self.yo['id']}"

    # ── leer y escribir ────────────────────────────────────────────

    def lista(self, tipo):
        return [{"id": i, **c} for i, (t, c) in self.r.items() if t == tipo]

    def leer(self, rid, tipo=None):
        t, c = self.r.get(rid, (None, None))
        if t is None or (tipo and t != tipo):
            raise ErrorApi(404, "Eso ya no existe.")
        return {"id": rid, **c}

    def existe(self, rid, tipo=None):
        return rid in self.r and (tipo is None or self.r[rid][0] == tipo)

    def poner(self, tipo, contenido, rid=None):
        contenido = {k: v for k, v in contenido.items() if k != "id"}
        antes = self.r[rid][1] if rid in self.r else None
        sobre = cifrado.cifrar_json(self.yo["_clave"], contenido, self._lugar(tipo))
        if rid is not None and antes is not None:
            self.con.ejecutar("actualizar registros poner contenido = ?, cambiado_en = ? donde id = ? y usuario_id = ?",
                              [sobre, ahora(), rid, self.yo["id"]])
        else:
            if len(self.r) >= MAX_REGISTROS:
                raise ErrorApi(409, "Esta cuenta ha llegado al máximo de registros.")
            if rid is None:
                rid = self.con.ejecutar(
                    "insertar en registros { usuario_id: ?, tipo: ?, contenido: ?, creado_en: ?, cambiado_en: ? } devolver id",
                    [self.yo["id"], tipo, sobre, ahora(), ahora()]).scalar()
            else:       # al deshacer un borrado vuelve con su mismo número
                self.con.ejecutar("insertar en registros { id: ?, usuario_id: ?, tipo: ?, contenido: ?, creado_en: ?, cambiado_en: ? }",
                                  [rid, self.yo["id"], tipo, sobre, ahora(), ahora()])
        self.r[rid] = (tipo, contenido)
        self.cambios.append({"id": rid, "tipo": tipo, "antes": antes, "despues": huella(contenido)})
        return {"id": rid, **contenido}

    def quitar(self, rid):
        tipo, antes = self.r.pop(rid)
        self.con.ejecutar("borrar de registros donde id = ? y usuario_id = ?", [rid, self.yo["id"]])
        self.cambios.append({"id": rid, "tipo": tipo, "antes": antes, "despues": None})

    def deshacer(self, cambios):
        """Vuelve atrás los cambios de un mensaje, si nadie los ha tocado después."""
        final = {}
        for c in cambios:
            final[c["id"]] = c["despues"]
        for rid, h in final.items():
            if huella(self.r[rid][1] if rid in self.r else None) != h:
                raise ErrorApi(409, "Eso ha cambiado después, así que ya no lo puedo deshacer sin estropear otra cosa.")
        for c in reversed(cambios):
            if c["antes"] is None:
                if c["id"] in self.r:
                    self.quitar(c["id"])
            else:
                self.poner(c["tipo"], c["antes"], c["id"])

    # ── fichas con campos ──────────────────────────────────────────

    def empresa(self):
        e = self.lista("empresa")
        return e[0] if e else {**DEFECTO["empresa"]}

    def guardar_ficha(self, tipo, datos, rid=None):
        antes = self.leer(rid, tipo) if rid else None
        if tipo == "empresa" and not rid and self.lista("empresa"):
            antes = self.lista("empresa")[0]
            rid = antes["id"]
        c = {**(antes or DEFECTO.get(tipo, {}))}
        for campo, (nombre, clase, largo) in CAMPOS[tipo].items():
            if campo in datos:
                c[campo] = valor_de(clase, datos[campo], nombre, largo, campo)
        clave = "concepto" if tipo == "gasto" else "nombre"
        if clave in CAMPOS[tipo] and not c.get(clave):
            raise ErrorApi(400, f"Falta el {clave}.", clave)
        if tipo in ("cliente", "proveedor", "producto", "empleado"):
            igual = next((x for x in self.lista(tipo) if plano(x["nombre"]) == plano(c["nombre"]) and x["id"] != rid), None)
            if igual:
                raise ErrorApi(409, f"Ya tienes «{igual['nombre']}» dado de alta.", "nombre")
        if tipo == "gasto":
            total, iva = fiscal.dinero(c.get("total"), CERO), fiscal.numero(c.get("iva"), Decimal(0))
            if total <= 0:
                raise ErrorApi(400, "Falta el importe del gasto.", "total")
            base = fiscal.dinero(total / (1 + iva / 100))
            c.update(total=fiscal.txt(total), iva=corto(iva), base=fiscal.txt(base), cuota=fiscal.txt(total - base),
                     categoria=c.get("categoria") or "otros", fecha=c.get("fecha") or hoy().isoformat())
        if tipo == "fichaje" and not (c.get("fecha") and c.get("entrada")):
            raise ErrorApi(400, "Un fichaje necesita el día y la hora de entrada.", "entrada")
        if tipo == "ausencia" and not (c.get("desde") and c.get("hasta") and c["desde"] <= c["hasta"]):
            raise ErrorApi(400, "La ausencia tiene que acabar el mismo día o después de empezar.", "hasta")
        return self.poner(tipo, c, rid)

    def borrar(self, rid):
        """Borra lo que no deja la contabilidad coja; lo demás explica por qué no."""
        tipo = self.r.get(rid, (None,))[0]
        r = self.leer(rid)
        if tipo in ("empresa", "movimiento"):
            raise ErrorApi(409, "Eso no se puede borrar.")
        if tipo == "documento" and r["estado"] != "borrador" and r["clase"] in ("factura", "rectificativa"):
            raise ErrorApi(409, f"La factura {r['codigo']} ya está emitida: no se borra, se rectifica.")
        if tipo == "documento" and r["estado"] in ("servido", "facturado"):
            raise ErrorApi(409, f"{r['codigo']} ya está {r['estado']}: no se puede borrar.")
        if tipo == "compra" and r["estado"] == "recibida":
            raise ErrorApi(409, f"La compra {r['codigo']} ya se recibió y está en el almacén: no se puede borrar.")
        usos = {"cliente": ("documento", "cliente_id", "documentos"), "proveedor": ("compra", "proveedor_id", "compras")}.get(tipo)
        if usos and any(d.get(usos[1]) == rid for d in self.lista(usos[0])):
            raise ErrorApi(409, f"«{r['nombre']}» tiene {usos[2]} a su nombre: no lo borro para no dejarlos sin dueño.")
        if tipo == "producto":
            if any(ln.get("producto_id") == rid for d in self.lista("documento") + self.lista("compra") for ln in d["lineas"]):
                raise ErrorApi(409, f"«{r['nombre']}» sale en ventas o compras: no se puede borrar.")
        hijos = {"producto": ("movimiento", "producto_id"), "empleado": (("fichaje", "ausencia"), "empleado_id")}.get(tipo)
        if hijos:
            for i in [i for i, (t, c) in self.r.items() if t in hijos[0] and c.get(hijos[1]) == rid]:
                self.quitar(i)
        self.quitar(rid)
        return r

    # ── almacén ────────────────────────────────────────────────────

    def existencias(self):
        s = defaultdict(Decimal)
        for m in self.lista("movimiento"):
            s[m["producto_id"]] += Decimal(m["cantidad"])
        return s

    def mover(self, pid, cantidad, motivo, doc=None, fecha=None):
        p = self.leer(pid, "producto")
        if p["servicio"] or not cantidad:
            return None
        return self.poner("movimiento", {"producto_id": pid, "cantidad": corto(cantidad), "motivo": motivo, "doc_id": doc,
                                         "fecha": fecha or hoy().isoformat()})

    def _mover_lineas(self, d, signo, motivo):
        for ln in d["lineas"]:
            if ln.get("producto_id") and self.existe(ln["producto_id"], "producto"):
                self.mover(ln["producto_id"], signo * Decimal(ln["cantidad"]), motivo, d["id"], d["fecha"])

    def faltan(self, d):
        """Productos de los que no hay bastante para este documento: [(nombre, hay, pide)]."""
        s, pide = self.existencias(), defaultdict(Decimal)
        for ln in d["lineas"]:
            if ln.get("producto_id") and self.existe(ln["producto_id"], "producto"):
                pide[ln["producto_id"]] += Decimal(ln["cantidad"])
        return [(p["nombre"], s[i], n) for i, n in pide.items() if not (p := self.leer(i))["servicio"] and s[i] < n]

    def bajos(self):
        s = self.existencias()
        return [{**p, "stock": s[p["id"]]} for p in self.lista("producto")
                if not p["servicio"] and (s[p["id"]] < 0 or (Decimal(p["minimo"]) and s[p["id"]] <= Decimal(p["minimo"])))]

    # ── documentos de venta y compras ──────────────────────────────

    def _lineas(self, lineas):
        limpias = []
        for ln in (lineas or [])[:100]:
            concepto = re.sub(r"\s+", " ", str(ln.get("concepto") or "")).strip()[:300]
            cantidad = fiscal.numero(ln.get("cantidad"), Decimal(1))
            precio = fiscal.numero(ln.get("precio"), Decimal(0))
            desc = fiscal.numero(ln.get("descuento"), Decimal(0))
            iva = fiscal.numero(ln.get("iva"), Decimal(21))
            if not concepto:
                raise ErrorApi(400, "Hay una línea sin concepto.", "lineas")
            if not 0 < cantidad < 10 ** 7 or abs(precio) >= 10 ** 8 or not 0 <= desc <= 100:
                raise ErrorApi(400, f"Revisa la cantidad, el precio o el descuento de «{concepto}».", "lineas")
            if iva not in [Decimal(x) for x in fiscal.TIPOS_IVA]:
                raise ErrorApi(400, "El IVA puede ser 21, 10, 4 o 0.", "lineas")
            pid = ln.get("producto_id")
            limpias.append({"producto_id": pid if isinstance(pid, int) and self.existe(pid, "producto") else None, "concepto": concepto,
                            "cantidad": corto(cantidad), "precio": corto(precio) if precio != fiscal.dinero(precio) else fiscal.txt(precio),
                            "iva": corto(iva), "descuento": corto(desc)})
        return limpias

    @staticmethod
    def _con_totales(d):
        t = fiscal.totales_a_texto(fiscal.calcular(d["lineas"]))
        d["lineas"] = t["lineas"]
        d["totales"] = {k: t[k] for k in ("base", "cuota", "total", "desglose")}
        return d

    def nuevo_documento(self, clase, cliente_id, lineas, origen=None, extra=None):
        return self.poner("documento", self._con_totales({
            "clase": clase, "estado": "borrador", "codigo": "", "fecha": hoy().isoformat(), "vencimiento": None,
            "cliente_id": cliente_id, "lineas": self._lineas(lineas), "notas": "", "cobrado_en": None, "origen_id": origen,
            **(extra or {})}))

    def cambiar_documento(self, rid, datos):
        d = self.leer(rid, "documento")
        if d["estado"] != "borrador":
            raise ErrorApi(409, "Este documento ya no es un borrador: no se puede cambiar.")
        if d["clase"] == "rectificativa":
            raise ErrorApi(409, "La rectificativa anula la factura entera: no se edita.")
        if "cliente_id" in datos:
            cid = datos["cliente_id"]
            d["cliente_id"] = self.leer(cid, "cliente")["id"] if cid else None
        if "lineas" in datos:
            d["lineas"] = self._lineas(datos["lineas"])
        if "notas" in datos:
            d["notas"] = valor_de("texto", datos["notas"], "Notas", 500, "notas")
        for c in ("fecha", "vencimiento"):
            if c in datos:
                d[c] = valor_de("fecha", datos[c], c.capitalize(), 0, c) or (hoy().isoformat() if c == "fecha" else None)
        return self.poner("documento", self._con_totales(d), rid)

    def _codigo(self, clase, anio):
        letra = LETRA[clase]
        usados = [int(m[1]) for t, c in self.r.values() if t in ("documento", "compra")
                  and (m := re.fullmatch(rf"{letra}{anio}-(\d+)", c.get("codigo") or ""))]
        return f"{letra}{anio}-{max(usados, default=0) + 1:03d}"

    def confirmar(self, rid):
        """El borrador pasa a ser de verdad: toma número y, si es factura, queda cerrado y mueve el almacén."""
        d = self.leer(rid, "documento")
        if d["estado"] != "borrador":
            raise ErrorApi(409, f"{d['codigo']} ya está hecho.")
        if not d["lineas"]:
            raise ErrorApi(400, "Le falta al menos una línea.", "lineas")
        if not d.get("cliente_id") or not self.existe(d["cliente_id"], "cliente"):
            raise ErrorApi(400, "Falta el cliente.", "cliente")
        if d["clase"] != "rectificativa" and Decimal(d["totales"]["total"]) <= 0:
            raise ErrorApi(400, "El total es cero: ponle precio a las líneas.", "lineas")
        cli = self.leer(d["cliente_id"])
        emp = self.empresa()
        fecha = date.fromisoformat(d["fecha"])
        if d["clase"] in ("factura", "rectificativa"):
            if not emp.get("nombre") or not emp.get("nif") or not emp.get("direccion"):
                raise ErrorApi(409, "Antes de emitir facturas necesito los datos de tu empresa: nombre, NIF y dirección.", "empresa")
            # sin NIF del cliente solo vale la factura simplificada, hasta 400 €
            completa = cli.get("nif") and cli.get("direccion")
            if not completa and abs(Decimal(d["totales"]["total"])) > fiscal.LIMITE_SIMPLIFICADA:
                raise ErrorApi(409, f"Para una factura de más de 400 € necesito el NIF y la dirección de {cli['nombre']}.", "cliente")
            if fecha > hoy():
                raise ErrorApi(400, "Una factura no puede llevar fecha futura.", "fecha")
            letra = LETRA[d["clase"]]
            ultima = max((x["fecha"] for x in self.lista("documento") if x["codigo"].startswith(f"{letra}{fecha.year}-")), default="")
            if d["fecha"] < ultima:
                raise ErrorApi(400, f"Ya hay una factura del {fecha_corta(ultima)}: esta no puede llevar una fecha anterior.", "fecha")
            d["tipo"] = "R1" if d["clase"] == "rectificativa" else "F1" if completa else "F2"
            d["emisor"] = {k: emp.get(k, "") for k in CAMPOS["empresa"] if k not in ("iva", "vence_dias")}
        d["codigo"] = self._codigo(d["clase"], fecha.year)
        d["cliente"] = {k: cli.get(k, "") for k in CONTACTO}
        d["estado"] = {"factura": "emitida", "rectificativa": "emitida", "presupuesto": "pendiente", "pedido": "pendiente"}[d["clase"]]
        if not d["vencimiento"] and d["clase"] in ("factura", "presupuesto"):
            d["vencimiento"] = (fecha + timedelta(days=int(emp.get("vence_dias") or 30))).isoformat()
        d = self.poner("documento", d, rid)
        origen = self.leer(d["origen_id"], "documento") if d.get("origen_id") and self.existe(d["origen_id"], "documento") else None
        if d["clase"] == "factura":
            if not (origen and origen["clase"] == "pedido" and origen["estado"] == "servido"):
                self._mover_lineas(d, -1, f"Venta {d['codigo']}")
            if origen and origen["clase"] in ("pedido", "presupuesto"):
                self.poner("documento", {**origen, "estado": "facturado"}, origen["id"])
        elif d["clase"] == "rectificativa" and origen:
            for ln in origen["lineas"]:
                if ln.get("producto_id") and self.existe(ln["producto_id"], "producto"):
                    self.mover(ln["producto_id"], Decimal(ln["cantidad"]), f"Devolución {d['codigo']}", d["id"])
            self.poner("documento", {**origen, "rectificada": d["codigo"]}, origen["id"])
        elif d["clase"] == "pedido" and origen and origen["clase"] == "presupuesto":
            self.poner("documento", {**origen, "estado": "aceptado"}, origen["id"])
        return d

    def convertir(self, rid, clase):
        d = self.leer(rid, "documento")
        if d["clase"] not in ("presupuesto", "pedido") or clase == d["clase"] or (d["clase"] == "pedido" and clase != "factura"):
            raise ErrorApi(409, "Ese documento no se puede convertir en eso.")
        if d["estado"] in ("facturado", "rechazado"):
            raise ErrorApi(409, f"{d['codigo']} ya está {d['estado']}.")
        ya = next((x for x in self.lista("documento") if x.get("origen_id") == rid and x["clase"] == clase), None)
        return ya or self.nuevo_documento(clase, d["cliente_id"], d["lineas"], rid)

    def rectificar(self, rid):
        d = self.leer(rid, "documento")
        if d["clase"] != "factura" or d["estado"] != "emitida":
            raise ErrorApi(409, "Solo se rectifican facturas emitidas.")
        if d.get("rectificada"):
            raise ErrorApi(409, f"{d['codigo']} ya se rectificó con {d['rectificada']}.")
        ya = next((x for x in self.lista("documento") if x.get("origen_id") == rid and x["clase"] == "rectificativa"), None)
        negativas = [{**ln, "precio": corto(-Decimal(ln["precio"]))} for ln in d["lineas"]]
        return ya or self.nuevo_documento("rectificativa", d["cliente_id"], negativas, rid,
                                          {"rectifica": {"codigo": d["codigo"], "fecha": fecha_corta(d["fecha"]), "motivo": "Anulación"}})

    def cobrar(self, rid, cuando=None):
        d = self.leer(rid, "documento")
        if d["clase"] != "factura" or d["estado"] != "emitida":
            raise ErrorApi(409, "Solo se cobran las facturas emitidas.")
        if d.get("rectificada"):
            raise ErrorApi(409, f"{d['codigo']} está anulada: no hay nada que cobrar.")
        if d["cobrado_en"]:
            raise ErrorApi(409, f"{d['codigo']} ya estaba cobrada desde el {fecha_corta(d['cobrado_en'])}.")
        return self.poner("documento", {**d, "cobrado_en": cuando or hoy().isoformat()}, rid)

    def servir(self, rid):
        d = self.leer(rid, "documento")
        if d["clase"] != "pedido" or d["estado"] != "pendiente":
            raise ErrorApi(409, "Solo se sirven los pedidos pendientes.")
        self._mover_lineas({**d, "fecha": hoy().isoformat()}, -1, f"Pedido {d['codigo']}")
        return self.poner("documento", {**d, "estado": "servido"}, rid)

    def rechazar(self, rid):
        d = self.leer(rid, "documento")
        if d["clase"] != "presupuesto" or d["estado"] != "pendiente":
            raise ErrorApi(409, "Solo se rechazan los presupuestos pendientes.")
        return self.poner("documento", {**d, "estado": "rechazado"}, rid)

    def estado_doc(self, d):
        """(clave, texto) para la etiqueta del documento."""
        if d["estado"] == "emitida" and d["clase"] == "factura":
            if d.get("rectificada"):
                return "gris", "Anulada"
            if d["cobrado_en"]:
                return "bien", "Cobrada"
            if d["vencimiento"] and d["vencimiento"] < hoy().isoformat():
                return "mal", "Vencida"
            return "ojo", "Por cobrar"
        return {"borrador": ("gris", "Borrador"), "emitida": ("gris", "Rectificativa"), "pendiente": ("ojo", "Pendiente"),
                "aceptado": ("bien", "Aceptado"), "rechazado": ("gris", "Rechazado"), "servido": ("bien", "Servido"),
                "facturado": ("bien", "Facturado"), "recibida": ("bien", "Recibida")}.get(d["estado"], ("gris", d["estado"]))

    def nueva_compra(self, proveedor_id, lineas):
        fecha = hoy()
        return self.poner("compra", self._con_totales({
            "codigo": self._codigo("compra", fecha.year), "estado": "pendiente", "fecha": fecha.isoformat(), "recibida_en": None,
            "proveedor_id": proveedor_id, "lineas": self._lineas(lineas)}))

    def recibir(self, rid):
        c = self.leer(rid, "compra")
        if c["estado"] != "pendiente":
            raise ErrorApi(409, f"La compra {c['codigo']} ya estaba recibida.")
        for ln in c["lineas"]:
            if ln.get("producto_id") and self.existe(ln["producto_id"], "producto"):
                self.mover(ln["producto_id"], Decimal(ln["cantidad"]), f"Compra {c['codigo']}", rid)
                p = self.leer(ln["producto_id"])
                if Decimal(ln["precio"]) > 0 and fiscal.dinero(ln["precio"]) != Decimal(p["coste"]):
                    self.poner("producto", {**p, "coste": fiscal.txt(fiscal.numero(ln["precio"]))}, p["id"])
        return self.poner("compra", {**c, "estado": "recibida", "recibida_en": hoy().isoformat()}, rid)

    # ── equipo ─────────────────────────────────────────────────────

    def fichar(self, eid, que, fecha, hora):
        e = self.leer(eid, "empleado")
        suyos = [f for f in self.lista("fichaje") if f["empleado_id"] == eid]
        abierto = next((f for f in reversed(suyos) if not f.get("salida")), None)
        if que == "entrada":
            if abierto:
                raise ErrorApi(409, f"{e['nombre']} ya tiene abierta la entrada del {fecha_corta(abierto['fecha'])} a las {abierto['entrada']}. Falta su salida.")
            return self.poner("fichaje", {"empleado_id": eid, "fecha": fecha, "entrada": hora, "salida": None})
        if not abierto:
            raise ErrorApi(409, f"{e['nombre']} no tiene ninguna entrada abierta: ficha primero la entrada.")
        return self.poner("fichaje", {**abierto, "salida": hora}, abierto["id"])

    def turno(self, eid, fecha, entrada, salida):
        return self.poner("fichaje", {"empleado_id": eid, "fecha": fecha, "entrada": entrada, "salida": salida})

    def ausentar(self, eid, clase, desde, hasta):
        for a in self.lista("ausencia"):
            if a["empleado_id"] == eid and a["desde"] <= hasta and desde <= a["hasta"]:
                raise ErrorApi(409, f"Ya tiene {CLASES_AUSENCIA[a['clase']].lower()} del {fecha_corta(a['desde'])} al {fecha_corta(a['hasta'])}.")
        return self.poner("ausencia", {"empleado_id": eid, "clase": clase, "desde": desde, "hasta": hasta})

    def vacaciones_de(self, eid, anio):
        """(días gastados este año, días que le tocan)"""
        usados = sum(dias_laborables(max(a["desde"], f"{anio}-01-01"), min(a["hasta"], f"{anio}-12-31"))
                     for a in self.lista("ausencia") if a["empleado_id"] == eid and a["clase"] == "vacaciones"
                     and a["desde"] <= f"{anio}-12-31" and a["hasta"] >= f"{anio}-01-01")
        return usados, int(self.leer(eid)["vacaciones"])

    # ── cuentas ────────────────────────────────────────────────────

    def facturas(self, desde="", hasta="9"):
        """Facturas emitidas y sus rectificativas (que restan)."""
        return [d for d in self.lista("documento") if d["clase"] in ("factura", "rectificativa") and d["estado"] == "emitida"
                and desde <= d["fecha"] <= hasta]

    def por_cobrar(self):
        return [d for d in self.lista("documento") if d["clase"] == "factura" and d["estado"] == "emitida"
                and not d["cobrado_en"] and not d.get("rectificada")]

    def numeros(self, desde, hasta):
        def suma(lista, *ruta):
            total = CERO
            for x in lista:
                for k in ruta:
                    x = x[k]
                total += Decimal(x)
            return total
        f = self.facturas(desde, hasta)
        c = [x for x in self.lista("compra") if x["estado"] == "recibida" and desde <= x["recibida_en"] <= hasta]
        g = [x for x in self.lista("gasto") if desde <= x["fecha"] <= hasta]
        ventas, compras, gastos = suma(f, "totales", "base"), suma(c, "totales", "base"), suma(g, "base")
        rep = suma(f, "totales", "cuota")
        sop = suma(c, "totales", "cuota") + suma(g, "cuota")
        return {"ventas": ventas, "compras": compras, "gastos": gastos, "resultado": ventas - compras - gastos,
                "facturas": sum(d["clase"] == "factura" for d in f), "iva_repercutido": rep, "iva_soportado": sop}

    def vendido(self, desde, hasta, por):
        """[(id, nombre, unidades, importe)] de más a menos, por «producto» o por «cliente»."""
        n = defaultdict(lambda: [Decimal(0), CERO])
        for d in self.facturas(desde, hasta):
            signo = -1 if d["clase"] == "rectificativa" else 1
            if por == "cliente":
                k = (d["cliente_id"], d["cliente"]["nombre"])
                n[k][0] += signo
                n[k][1] += Decimal(d["totales"]["base"])
                continue
            for ln in d["lineas"]:
                pid = ln.get("producto_id")
                k = (pid, self.leer(pid)["nombre"] if pid and self.existe(pid, "producto") else ln["concepto"])
                n[k][0] += signo * Decimal(ln["cantidad"])
                n[k][1] += Decimal(ln["importe"])
        return sorted(((i, nom, u, t) for (i, nom), (u, t) in n.items()), key=lambda x: -x[3])


def fecha_corta(f):
    return f"{f[8:10]}/{f[5:7]}/{f[:4]}" if f else ""
