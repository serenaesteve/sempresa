"""La aplicación (sin HTTP): conversaciones, tarjetas vivas y lo que pasa al enviar un mensaje."""

import re
import threading
from datetime import timedelta
from decimal import Decimal

from . import cifrado, ejemplo, entender, fechas, fiscal, ia, pdf, xlsx
from .cifrado import ClaveIncorrecta
from .cuentas import Cuentas, ErrorApi, Limitador, Turno, ahora, entero
from .encargos import Encargos, R, horas, num
from .gestion import CAMPOS, CLASES_AUSENCIA, Libro, fecha_corta, hoy, minutos

MAX_MENSAJE = 3000
VENTANA = 6                   # mensajes anteriores que ve el modelo al charlar
HISTORIAL_CHARS = 500
eur = fiscal.euros
CLAVES_FOCO = ("documento", "cliente", "producto", "proveedor", "empleado")


class Sempresa(Cuentas):
    def __init__(self, bd, iteraciones=None):
        super().__init__(bd, iteraciones)
        self.turno = Turno()
        self.limite_mensajes = Limitador(120, 3600)
        self.limite_calentar = Limitador(1, 240)

    # ================= tarjetas: lo que se ve de cada registro, siempre al día =================

    def vista(self, l, t):
        """La tarjeta guardada → la tarjeta con sus datos de ahora mismo."""
        if t["tipo"] in ("documento", "compra"):
            if not l.existe(t["id"], t["tipo"]):
                return {"tipo": "borrada", "id": t["id"]}
            return self._vista_documento(l, t["tipo"], l.leer(t["id"]))
        if t["tipo"] == "ficha":
            if t["clase"] == "empresa":
                return self._vista_ficha(l, "empresa", l.empresa())
            if not l.existe(t["id"], t["clase"]):
                return {"tipo": "borrada", "id": t["id"]}
            return self._vista_ficha(l, t["clase"], l.leer(t["id"]))
        return t

    @staticmethod
    def _vista_documento(l, tipo, d):
        compra = tipo == "compra"
        quien = d.get("proveedor_id") if compra else d.get("cliente_id")
        r = l.leer(quien) if quien and l.existe(quien) else None
        borrador = d["estado"] == "borrador"
        clase = "compra" if compra else d["clase"]
        acciones = []
        if borrador:
            acciones = [{"t": {"factura": "Emitir factura", "presupuesto": "Guardar presupuesto", "pedido": "Guardar pedido", "rectificativa": "Emitir rectificativa"}[clase], "a": "confirmar", "principal": True},
                        {"t": "Descartar", "a": "borrar"}]
        elif compra and d["estado"] == "pendiente":
            acciones = [{"t": "Marcar como recibida", "a": "recibir", "principal": True}, {"t": "Borrar", "a": "borrar"}]
        elif clase == "factura" and not d.get("rectificada"):
            acciones = ([] if d["cobrado_en"] else [{"t": "Marcar como cobrada", "a": "cobrar", "principal": True}]) + [{"t": "Rectificar", "decir": f"Rectifica {d['codigo']}"}]
        elif clase == "presupuesto" and d["estado"] in ("pendiente", "aceptado"):
            acciones = [{"t": "Pasar a factura", "decir": f"Convierte {d['codigo']} en factura", "principal": True}]
            if d["estado"] == "pendiente":
                acciones += [{"t": "Pasar a pedido", "decir": f"Convierte {d['codigo']} en pedido"}, {"t": "Rechazado", "a": "rechazar"}]
        elif clase == "pedido" and d["estado"] in ("pendiente", "servido"):
            acciones = [{"t": "Pasar a factura", "decir": f"Convierte {d['codigo']} en factura", "principal": d["estado"] == "servido"}]
            if d["estado"] == "pendiente":
                acciones.insert(0, {"t": "Marcar como servido", "a": "servir", "principal": True})
        v = {"tipo": tipo, "id": d["id"], "clase": clase, "codigo": d["codigo"], "estado": list(l.estado_doc(d)), "editable": borrador and clase != "rectificativa",
             "quien": {"id": r["id"], "nombre": (d.get("cliente") or r)["nombre"]} if r else None, "fecha": d["fecha"], "vencimiento": d.get("vencimiento"),
             "lineas": d["lineas"], "totales": d["totales"], "notas": d.get("notas", ""), "acciones": acciones, "pdf": not compra,
             "nota": f"Anulada con {d['rectificada']}" if d.get("rectificada") else f"Anula {d['rectifica']['codigo']}" if d.get("rectifica")
             else f"Cobrada el {fecha_corta(d['cobrado_en'])}" if d.get("cobrado_en") else ""}
        if v["editable"]:
            v["clientes"] = [{"id": c["id"], "nombre": c["nombre"]} for c in sorted(l.lista("cliente"), key=lambda c: c["nombre"].lower())]
            v["productos"] = [{k: p[k] for k in ("id", "nombre", "precio", "iva")} for p in l.lista("producto")]
        if borrador and clase in ("factura", "pedido"):
            v["faltan"] = [f"De {n} quedan {num(h)} y aquí van {num(p)}." for n, h, p in l.faltan(d)]
        return v

    @staticmethod
    def _vista_ficha(l, clase, r):
        campos = [{"campo": c, "t": n, "clase": k, "v": r.get(c)} for c, (n, k, _) in CAMPOS[clase].items()]
        datos, acciones, titulo = [], [], r.get("nombre") or r.get("concepto") or ""
        if clase == "empresa":
            titulo = titulo or "Tu empresa"
        elif clase == "cliente":
            f = [d for d in l.facturas() if d["cliente_id"] == r["id"]]
            datos = [("Facturado sin IVA", eur(sum((Decimal(d["totales"]["base"]) for d in f), Decimal(0)))),
                     ("Por cobrar", eur(sum((Decimal(d["totales"]["total"]) for d in l.por_cobrar() if d["cliente_id"] == r["id"]), Decimal(0)))),
                     ("Última factura", fecha_corta(max((d["fecha"] for d in f), default="")) or "Ninguna")]
            acciones = [{"t": "Nueva factura", "decir": f"Factura para {r['nombre']}"}, {"t": "Ver sus facturas", "decir": f"Facturas de {r['nombre']}"}]
        elif clase == "proveedor":
            datos = [("Compras", str(sum(c["proveedor_id"] == r["id"] for c in l.lista("compra"))))]
        elif clase == "producto":
            precio, coste = Decimal(r["precio"]), Decimal(r["coste"])
            datos = [] if r["servicio"] else [("Quedan", num(l.existencias()[r["id"]]))]
            datos += [("Precio con IVA", eur(precio * (1 + Decimal(r["iva"]) / 100)))]
            if coste and precio:
                datos.append(("Margen", f"{num(round((precio - coste) / precio * 100))} %"))
        elif clase == "empleado":
            u, t = l.vacaciones_de(r["id"], hoy().year)
            lunes = (hoy() - timedelta(days=hoy().weekday())).isoformat()
            datos = [("Esta semana", horas(sum(minutos(f) for f in l.lista("fichaje") if f["empleado_id"] == r["id"] and f["fecha"] >= lunes))), ("Vacaciones", f"{u} de {t} días")]
            acciones = [{"t": "Sus horas del mes", "decir": f"Horas de {r['nombre']} este mes"}]
        elif clase in ("fichaje", "ausencia"):
            titulo = l.leer(r["empleado_id"])["nombre"]
            datos = [("Trabajado", horas(minutos(r)))] if clase == "fichaje" and r["salida"] else []
            datos = [("Motivo", CLASES_AUSENCIA[r["clase"]])] if clase == "ausencia" else datos
        elif clase == "gasto":
            datos = [("Base", eur(r["base"])), ("IVA", eur(r["cuota"]))]
        return {"tipo": "ficha", "clase": clase, "id": r.get("id"), "titulo": titulo, "campos": campos, "datos": [{"t": a, "v": b} for a, b in datos],
                "acciones": acciones, "borrable": clase != "empresa"}

    def vistas(self, yo, datos):
        """Refresca varias tarjetas a la vez (después de un cambio, todas las del hilo)."""
        pedidas = [t for t in (datos.get("tarjetas") or [])[:80] if isinstance(t, dict) and t.get("tipo") in ("documento", "compra", "ficha")]
        with self.bd.conexion() as con:
            l = Libro(con, yo)
            return {"tarjetas": [self.vista(l, {"tipo": t["tipo"], "id": t.get("id"), "clase": t.get("clase") if t.get("clase") in CAMPOS else "cliente"}) for t in pedidas]}

    # ================= lo que se hace desde una tarjeta =================

    def guardar(self, yo, datos):
        """Guarda una ficha o un borrador editados en su tarjeta."""
        with self.bd.conexion("tarjeta") as con, con.transaccion():
            l = Libro(con, yo)
            campos = datos.get("datos") if isinstance(datos.get("datos"), dict) else {}
            if datos.get("tipo") == "documento":
                d = l.cambiar_documento(entero(datos.get("id")), campos)
                return self.vista(l, {"tipo": "documento", "id": d["id"]})
            clase = datos.get("clase")
            if clase not in CAMPOS:
                raise ErrorApi(400, "Eso no se puede guardar.")
            if clase != "empresa":
                entero(datos.get("id"))
            r = l.guardar_ficha(clase, campos, datos.get("id") if clase != "empresa" else None)
            return self.vista(l, {"tipo": "ficha", "clase": clase, "id": r["id"]})

    def accion(self, yo, datos):
        que, rid = datos.get("accion"), entero(datos.get("id"))
        with self.bd.conexion("tarjeta") as con, con.transaccion():
            l = Libro(con, yo)
            tipo = l.r.get(rid, (None,))[0]
            if que == "borrar":
                r = l.borrar(rid)
                return {"texto": f"Borrado: {r.get('nombre') or r.get('codigo') or r.get('concepto') or 'el borrador'}.", "tarjeta": {"tipo": "borrada", "id": rid}}
            if que not in ("confirmar", "cobrar", "servir", "recibir", "rechazar"):
                raise ErrorApi(400, "Esa acción no existe.")
            r = Encargos(l).cumplir({"hacer": que, "id": rid})
            return {"texto": r.texto, "tarjeta": self.vista(l, {"tipo": tipo, "id": rid})}

    def pdf(self, yo, rid):
        with self.bd.conexion() as con:
            l = Libro(con, yo)
            d = l.leer(rid, "documento")
            cliente = d.get("cliente") or (l.leer(d["cliente_id"]) if d.get("cliente_id") and l.existe(d["cliente_id"]) else {})
            f = {**d, "cliente": cliente, "documento": d["clase"], "totales": {**d["totales"], "lineas": d["lineas"]}, "forma_pago": ""}
            emisor = d.get("emisor") or l.empresa()
            if d["clase"] == "factura" and emisor.get("iban"):
                f["forma_pago"] = "Transferencia"
            if d["estado"] == "borrador":
                f["codigo"] = "Borrador"
            return pdf.factura(f, emisor), f"{d['codigo'] or 'borrador'}.pdf"

    def excel(self, yo, mid, n):
        with self.bd.conexion() as con:
            m = con.una("""buscar mensajes como m unir conversaciones como c en c.id = m.conversacion_id donde m.id = ? y c.usuario_id = ? mostrar m.extra como extra""", [mid, yo["id"]])
            extra = cifrado.descifrar_json(yo["_clave"], m["extra"], f"extra:{yo['id']}") if m and m["extra"] else {}
        tablas = [t for t in extra.get("tarjetas", []) if t["tipo"] == "tabla"]
        if n >= len(tablas):
            raise ErrorApi(404, "Esa tabla ya no está.")
        t = tablas[n]
        formato = {"barra": "dinero", "estado": "texto"}
        filas = [[c[1] if isinstance(c, list) else c for c in f["c"]] for f in t["filas"]]
        if t["total"]:
            filas.append(t["total"])
        return xlsx.libro([{"nombre": t["titulo"], "columnas": [(c["t"], 34 if i == 0 else 18, formato.get(c["f"], c["f"])) for i, c in enumerate(t["columnas"])],
                            "filas": filas}], t["titulo"]), re.sub(r"[^\w-]+", "-", fechas.plano(t["titulo"])).strip("-") + ".xlsx"

    # ================= datos de la cuenta =================

    def cargar_ejemplo(self, yo):
        with self.bd.conexion("ejemplo") as con, con.transaccion():
            l = Libro(con, yo)
            if l.r:
                raise ErrorApi(409, "La empresa de ejemplo solo se puede cargar en una cuenta vacía.")
            ejemplo.cargar(l)
        return {"ok": True}

    def vaciar(self, yo, datos):
        with self.bd.conexion("vaciar") as con:
            self._comprobar(con, yo, datos.get("contrasena"), mensaje="La contraseña no es correcta: no se ha borrado nada.")
            with con.transaccion():
                con.ejecutar("borrar de registros donde usuario_id = ?", [yo["id"]])
                con.ejecutar("borrar de conversaciones donde usuario_id = ?", [yo["id"]])
        return {"ok": True}

    def inicio(self, yo):
        """Lo que necesita la pantalla de bienvenida."""
        with self.bd.conexion() as con:
            l = Libro(con, yo)
            h = hoy().isoformat()
            venc = [d for d in l.por_cobrar() if d["vencimiento"] and d["vencimiento"] < h]
            avisos = []
            if venc:
                total = eur(sum((Decimal(d["totales"]["total"]) for d in venc), Decimal(0)))
                avisos.append({"t": f"{len(venc)} factura{'s' if len(venc) > 1 else ''} vencida{'s' if len(venc) > 1 else ''}, {total}", "decir": "Facturas vencidas"})
            if bajos := len(l.bajos()):
                avisos.append({"t": f"{bajos} producto{'s' if bajos > 1 else ''} por reponer", "decir": "¿Qué hay que reponer?"})
            pend = [d for d in l.lista("documento") if d["clase"] == "pedido" and d["estado"] == "pendiente"]
            if pend:
                avisos.append({"t": f"{len(pend)} pedido{'s' if len(pend) > 1 else ''} por servir", "decir": "Pedidos pendientes"})
            return {"vacia": not l.r, "empresa": l.empresa().get("nombre", ""), "avisos": avisos}

    def exportar(self, yo):
        with self.bd.conexion() as con:
            l = Libro(con, yo)
            convs = con.consultar("buscar conversaciones donde usuario_id = ? ordenar id mostrar id, titulo, creado_en", [yo["id"]])
            return {"nombre": yo["nombre"], "correo": yo["correo"], "empresa": {t: l.lista(t) for t in [*CAMPOS, "movimiento", "documento", "compra"]},
                    "conversaciones": [{"titulo": self._abrir(yo, c["titulo"], "titulo"), "creado_en": c["creado_en"],
                                        "mensajes": [{"rol": m["rol"], "texto": m["texto"]} for m in self._mensajes(con, yo, c["id"])]} for c in convs]}

    # ================= conversaciones =================

    def _abrir(self, yo, texto, lugar, si_no=""):
        try:
            return cifrado.descifrar_texto(yo["_clave"], texto, f"{lugar}:{yo['id']}")
        except ClaveIncorrecta:
            return si_no

    def conversaciones(self, yo):
        with self.bd.conexion() as con:
            filas = con.consultar("""buscar conversaciones donde usuario_id = ? ordenar cambiado_en desc, id desc limite 200
                                     mostrar id, titulo, cambiado_en""", [yo["id"]])
        return [{**f, "titulo": self._abrir(yo, f["titulo"], "titulo", "Conversación")} for f in filas]

    def _mia(self, con, yo, cid):
        if not con.una("buscar conversaciones donde id = ? y usuario_id = ? mostrar id", [cid, yo["id"]]):
            raise ErrorApi(404, "Esa conversación ya no existe.")

    def _mensajes(self, con, yo, cid):
        filas = con.consultar("buscar mensajes donde conversacion_id = ? ordenar id mostrar id, rol, texto, extra", [cid])
        for f in filas:
            f["texto"] = self._abrir(yo, f["texto"], "mensaje")
            f["extra"] = cifrado.descifrar_json(yo["_clave"], f["extra"], f"extra:{yo['id']}") if f["extra"] else {}
        return filas

    def conversacion(self, yo, cid):
        with self.bd.conexion() as con:
            self._mia(con, yo, cid)
            l, salida = Libro(con, yo), []
            for m in self._mensajes(con, yo, cid):
                x = m["extra"]
                salida.append({"id": m["id"], "rol": m["rol"], "texto": m["texto"], "tarjetas": [self.vista(l, t) for t in x.get("tarjetas", [])],
                               "deshacer": bool(x.get("cambios")), "deshecho": bool(x.get("deshecho"))})
            return {"id": cid, "mensajes": salida}

    def renombrar(self, yo, cid, datos):
        titulo = re.sub(r"\s+", " ", str(datos.get("titulo") or "")).strip()[:120]
        if not titulo:
            raise ErrorApi(400, "Escribe un nombre.")
        with self.bd.conexion() as con:
            self._mia(con, yo, cid)
            con.ejecutar("actualizar conversaciones poner titulo = ? donde id = ?", [cifrado.cifrar_texto(yo["_clave"], titulo, f"titulo:{yo['id']}"), cid])
        return {"titulo": titulo}

    def borrar_conversacion(self, yo, cid):
        with self.bd.conexion() as con:
            self._mia(con, yo, cid)
            con.ejecutar("borrar de conversaciones donde id = ?", [cid])
        return {"ok": True}

    def _decir(self, con, yo, cid, rol, texto, extra=None):
        con.ejecutar("actualizar conversaciones poner cambiado_en = ? donde id = ?", [ahora(), cid])
        return con.ejecutar("insertar en mensajes { conversacion_id: ?, rol: ?, texto: ?, extra: ?, creado_en: ? } devolver id",
                            [cid, rol, cifrado.cifrar_texto(yo["_clave"], texto, f"mensaje:{yo['id']}"),
                             cifrado.cifrar_json(yo["_clave"], extra, f"extra:{yo['id']}") if extra else None, ahora()]).scalar()

    def _deshacer(self, con, yo, l, mid):
        m = con.una("""buscar mensajes como m unir conversaciones como c en c.id = m.conversacion_id donde m.id = ? y c.usuario_id = ?
                       mostrar m.id como id, m.extra como extra""", [mid, yo["id"]])
        extra = cifrado.descifrar_json(yo["_clave"], m["extra"], f"extra:{yo['id']}") if m and m["extra"] else {}
        if not extra.get("cambios"):
            raise ErrorApi(409, "No hay nada que deshacer ahí.")
        l.deshacer(extra["cambios"])
        l.cambios.clear()
        extra.update(cambios=[], deshecho=True)
        con.ejecutar("actualizar mensajes poner extra = ? donde id = ?", [cifrado.cifrar_json(yo["_clave"], extra, f"extra:{yo['id']}"), mid])

    def deshacer(self, yo, mid):
        with self.bd.conexion("deshacer") as con, con.transaccion():
            self._deshacer(con, yo, Libro(con, yo), mid)
        return {"ok": True}

    # ================= un mensaje =================

    def enviar(self, yo, datos, al_evento):
        texto = str(datos.get("texto") or "").strip()
        if not texto:
            raise ErrorApi(400, "Escribe algo primero.")
        if len(texto) > MAX_MENSAJE:
            raise ErrorApi(400, f"Es un mensaje muy largo: {MAX_MENSAJE} caracteres como mucho.")
        cid = datos.get("conversacion")
        with self.bd.conexion("chat") as con, con.transaccion():
            if cid is None:
                titulo = re.sub(r"\s+", " ", texto)
                titulo = titulo if len(titulo) <= 52 else titulo[:50].rsplit(" ", 1)[0] + "…"
                cid = con.ejecutar("insertar en conversaciones { usuario_id: ?, titulo: ?, creado_en: ?, cambiado_en: ? } devolver id",
                                   [yo["id"], cifrado.cifrar_texto(yo["_clave"], titulo, f"titulo:{yo['id']}"), ahora(), ahora()]).scalar()
            else:
                cid = entero(cid, "La conversación")
                self._mia(con, yo, cid)
            antes = self._mensajes(con, yo, cid)
            self._decir(con, yo, cid, "usuario", texto)
        al_evento({"tipo": "conversacion", "id": cid})

        foco = {}
        for m in antes:
            foco.update({k: v for k, v in (m["extra"].get("foco") or {}).items() if v})
        abierto = datos.get("foco") if isinstance(datos.get("foco"), dict) else {}
        foco.update({k: v for k, v in abierto.items() if k in CLAVES_FOCO and isinstance(v, int)})

        respuesta = self._con_gramatica(yo, cid, texto, foco, antes)
        if respuesta is None:
            respuesta = self._con_modelo(yo, cid, texto, foco, antes, al_evento)
        if respuesta:
            al_evento({"tipo": "hecho", **respuesta})
        return {"conversacion": cid}

    def _con_gramatica(self, yo, cid, texto, foco, antes):
        """Encargos claros, en una sola transacción: o se hace todo o no se hace nada."""
        with self.bd.conexion("chat") as con, con.transaccion():
            l = Libro(con, yo)
            partes = [p for p in re.split(r"\s*(?:\n|;)\s*", texto) if p.strip()]
            ordenes = []
            for p in partes[:12]:
                o = entender.entender(p, l, foco)
                if o is None:
                    if len(partes) == 1:
                        return None
                    o = {"hacer": "decir", "texto": f"No he entendido «{p[:80]}»."}
                if o["hacer"] == "charla":
                    return None
                ordenes.append((o, p))
            if len(ordenes) == 1 and ordenes[0][0]["hacer"] == "deshacer":
                ultimo = next((m for m in reversed(antes) if m["extra"].get("cambios")), None)
                r = R("No hay nada que deshacer en esta conversación.")
                if ultimo:
                    try:
                        self._deshacer(con, yo, l, ultimo["id"])
                        r = R("Deshecho: todo queda como estaba antes de ese mensaje.")
                    except ErrorApi as e:
                        r = R(e.mensaje)
                return {**self._responder(con, yo, cid, l, r), "refrescar": True}
            total = R()
            for o, p in ordenes:
                r = self._cumplir(l, o, p)
                total.texto = f"{total.texto}\n\n{r.texto}".strip()
                total.tarjetas += r.tarjetas
                total.foco.update({k: v for k, v in r.foco.items() if v})
                total.sugerencias = r.sugerencias
            return self._responder(con, yo, cid, l, total)

    @staticmethod
    def _cumplir(l, orden, texto):
        """Cumple una orden; si algo lo impide, lo cuenta en la conversación y no deja nada a medias."""
        hechos = len(l.cambios)
        try:
            return Encargos(l, texto).cumplir(orden)
        except ErrorApi as e:
            nuevos, l.cambios = l.cambios[hechos:], l.cambios[:hechos]
            if nuevos:
                quedan = l.cambios
                l.cambios = []
                l.deshacer(nuevos)
                l.cambios = quedan
            tarjetas = []
            if e.campo == "empresa":
                tarjetas = [{"tipo": "ficha", "clase": "empresa", "id": l.empresa().get("id")}]
            elif e.campo == "cliente" and orden.get("id") and l.existe(orden["id"], "documento") and l.leer(orden["id"]).get("cliente_id"):
                tarjetas = [{"tipo": "ficha", "clase": "cliente", "id": l.leer(orden["id"])["cliente_id"]}]
            return R(e.mensaje, tarjetas)

    def _responder(self, con, yo, cid, l, r):
        """Guarda la respuesta y devuelve lo que se enseña."""
        if not con.una("buscar conversaciones donde id = ? mostrar id", [cid]):
            raise ErrorApi(404, "Esa conversación ya no existe.")
        mid = self._decir(con, yo, cid, "asistente", r.texto, {"tarjetas": r.tarjetas, "foco": r.foco, "cambios": l.cambios})
        return {"mensaje": mid, "texto": r.texto, "tarjetas": [self.vista(l, t) for t in r.tarjetas], "sugerencias": r.sugerencias,
                "deshacer": bool(l.cambios), "refrescar": bool(l.cambios)}

    def _con_modelo(self, yo, cid, texto, foco, antes, al_evento):
        with self.bd.conexion() as con:
            l = Libro(con, yo)
            liso = fechas.plano(texto)
            negocio = bool(ia.NEGOCIO.search(liso))
            pide_texto = (entender.entender(texto, l, foco) or {}).get("hacer") == "charla"
            situacion = self._situacion(l, texto) if negocio or pide_texto else ""
        with self.turno.esperar(al_evento):
            orden = None
            if negocio and not pide_texto:
                al_evento({"tipo": "pensando", "texto": "Interpretando el encargo"})
                orden = ia.interpretar(texto, l)
            if not orden:
                mensajes = [{"role": "user" if m["rol"] == "usuario" else "assistant", "content": m["texto"][:HISTORIAL_CHARS]} for m in antes[-VENTANA:]]
                mensajes.append({"role": "user", "content": f"({situacion} Hablas con {yo['nombre']}.)\n{texto}"})
                dicho = ia.charlar(mensajes, al_evento) or "Me he quedado en blanco. ¿Me lo dices de otra forma?"
        with self.bd.conexion("chat") as con, con.transaccion():
            l = Libro(con, yo)          # puede haber cambiado algo mientras pensaba el modelo
            if orden:
                return self._responder(con, yo, cid, l, self._cumplir(l, orden, texto))
            return self._responder(con, yo, cid, l, R(dicho))

    @staticmethod
    def _situacion(l, texto):
        """Las cifras que el modelo puede usar al charlar. Las calcula el código."""
        h = hoy()
        mes = l.numeros(h.replace(day=1).isoformat(), h.isoformat())
        anio = l.numeros(f"{h.year}-01-01", h.isoformat())
        debe = l.por_cobrar()
        partes = [f"Hoy es {fechas.DIAS[h.weekday()]} {fiscal.fecha_larga(h)}.", f"Empresa: {l.empresa().get('nombre') or 'sin datos todavía'}."]
        if anio["ventas"] or anio["gastos"]:
            top = l.vendido(f"{h.year}-01-01", h.isoformat(), "producto")[:3]
            cli = l.vendido(f"{h.year}-01-01", h.isoformat(), "cliente")[:3]
            partes += [f"Este mes: ventas {eur(mes['ventas'])}, compras {eur(mes['compras'])}, gastos {eur(mes['gastos'])}, resultado {eur(mes['resultado'])}.",
                       f"Este año: ventas {eur(anio['ventas'])}, compras {eur(anio['compras'])}, gastos {eur(anio['gastos'])}, resultado {eur(anio['resultado'])}.",
                       f"Por cobrar: {eur(sum((Decimal(d['totales']['total']) for d in debe), Decimal(0)))} en {len(debe)} facturas.",
                       "Lo más vendido del año: " + ", ".join(f"{n} ({eur(t)})" for _, n, _, t in top) + ".",
                       "Mejores clientes: " + ", ".join(f"{n} ({eur(t)})" for _, n, _, t in cli) + "."]
        if equipo := l.lista("empleado"):
            partes.append("Equipo: " + ", ".join(f"{e['nombre']} ({e['puesto'] or 'sin puesto'})" for e in equipo[:12]) + ".")
        for c in entender.tras_preposicion(texto, l.lista("cliente"))[0][:1]:
            suyas = [d for d in debe if d["cliente_id"] == c["id"]]
            partes.append(f"{c['nombre']} debe: " + (", ".join(f"{d['codigo']} de {eur(d['totales']['total'])}, vence el {fecha_corta(d['vencimiento'])}" for d in suyas[:5]) or "nada") + ".")
        if bajos := l.bajos():
            partes.append("Por reponer: " + ", ".join(f"{p['nombre']} (quedan {num(p['stock'])})" for p in bajos[:6]) + ".")
        return " ".join(partes)

    def precalentar(self):
        """Al abrir la página, el modelo va leyendo sus instrucciones (como mucho una vez cada 4 minutos)."""
        if self.limite_calentar.permitir("todos"):
            def calentar():
                try:
                    with self.turno.esperar():
                        ia.precalentar()
                except ia.ErrorModelo:
                    pass
            threading.Thread(target=calentar, daemon=True).start()
        return {"ok": True}
