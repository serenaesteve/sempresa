"""python3 -m unittest pruebas.test_sempresa"""

import http.client
import io
import json
import os
import tempfile
import threading
import unittest
import zipfile
from datetime import date, datetime
from decimal import Decimal

os.environ["SEMPRESA_ITERACIONES"] = "1000"
os.environ["SEMPRESA_SILENCIO"] = "1"
from pruebas import ollama_falso  # noqa: E402

FALSO = ollama_falso.arrancar()
threading.Thread(target=FALSO.serve_forever, daemon=True).start()
os.environ["SEMPRESA_OLLAMA"] = f"http://127.0.0.1:{FALSO.server_port}"

import servidor  # noqa: E402
from api import fechas, periodos  # noqa: E402
from api.cuentas import ErrorApi  # noqa: E402
from api.entender import lineas  # noqa: E402
from api.gestion import Libro  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.srv, self.app, self.bd = servidor.crear_servidor(self.dir.name, puerto=0)
        self.yo = self.cuenta("lola@ejemplo.com")
        self.cid = None

    def tearDown(self):
        self.srv.server_close()
        self.bd.cerrar()
        self.dir.cleanup()

    def cuenta(self, correo):
        token, _ = self.app.registrar({"nombre": "Lola", "correo": correo, "contrasena": "secreta123"})
        return self.app.usuario_de(token)

    def di(self, texto, yo=None, nueva=False, **mas):
        ev = []
        r = self.app.enviar(yo or self.yo, {"texto": texto, "conversacion": None if nueva else self.cid, **mas}, ev.append)
        self.cid = r["conversacion"]
        return next(e for e in ev if e["tipo"] == "hecho")

    def libro(self, f, yo=None):
        with self.bd.conexion() as con, con.transaccion():
            return f(Libro(con, yo or self.yo))

    def tienda(self):
        for x in ("Nuevo producto Taza azul a 10 €, coste 4, stock 20, mínimo 5", "Nuevo producto Taza roja a 12 €, stock 3",
                  "Nuevo producto Plato a 8 €, stock 10", "Nuevo cliente Café Central", "Nuevo cliente Lucía Ferrer"):
            self.di(x)
        self.app.guardar(self.yo, {"tipo": "ficha", "clase": "empresa", "datos": {"nombre": "Prueba, S.L.", "nif": "B00000018", "direccion": "Calle 1"}})

    def stock(self, nombre):
        return self.libro(lambda l: l.existencias()[next(p["id"] for p in l.lista("producto") if p["nombre"] == nombre)])


class Lenguaje(unittest.TestCase):
    def test_lineas(self):
        def r(t):
            return [(x["concepto"], format(x["cantidad"].normalize(), "f"), None if x["precio"] is None else float(x["precio"])) for x in lineas(t)]
        self.assertEqual(r("3 tazas a 12 € y 2 horas de diseño a 30 €/h"), [("tazas", "3", 12.0), ("horas de diseño", "2", 30.0)])
        self.assertEqual(r("10 filtros por 50 €, dos platos"), [("filtros", "10", 5.0), ("platos", "2", None)])
        self.assertEqual(r("diseño de logo por 1.250,50 €"), [("diseño de logo", "1", 1250.5)])
        self.assertEqual(r("un taller de 80 €"), [("taller", "1", 80.0)])
        self.assertEqual(r("3 cafés a 1,20 € cada uno"), [("cafés", "3", 1.2)])
        self.assertEqual(r("2 cenas a 12,10 € iva incluido"), [("cenas", "2", 10.0)])

    def test_periodos(self):
        h = date(2026, 12, 30)
        casos = {"ventas de noviembre": ("2026-11-01", "2026-11-30"), "el mes pasado": ("2026-11-01", "2026-11-30"), "este ano": ("2026-01-01", "2026-12-31"),
                 "primer trimestre": ("2026-01-01", "2026-03-31"), "ultimos 3 meses": ("2026-10-01", "2026-12-30"), "ayer": ("2026-12-29", "2026-12-29"),
                 "el 14 de octubre": ("2026-10-14", "2026-10-14"), "enero de 2025": ("2025-01-01", "2025-01-31"), "la semana pasada": ("2026-12-21", "2026-12-27")}
        for t, r in casos.items():
            self.assertEqual(periodos.periodo(t, h)[:2], r, t)
        self.assertIsNone(periodos.periodo("factura f2026-012", h))
        self.assertEqual(periodos.periodo("ventas de diciembre", date(2027, 1, 5))[0], "2026-12-01")
        self.assertEqual(periodos.dia_pasado("el lunes", h), "2026-12-28")

    def test_rangos(self):
        a = datetime(2026, 12, 30, 10)
        self.assertEqual(periodos.rango(fechas.plano("vacaciones de Marta del 3 al 14 de agosto"), a), ("2027-08-03", "2027-08-14"))
        self.assertEqual(periodos.rango(fechas.plano("del 28 de diciembre al 4 de enero"), a), ("2026-12-28", "2027-01-04"))
        self.assertEqual(periodos.rango("manana", a), ("2026-12-31", "2026-12-31"))


class Conversacion(Base):
    def test_factura_de_principio_a_fin(self):
        self.tienda()
        r = self.di("Factura a Café Central 3 tazas azules y 2 horas de montaje a 30 €")
        d = r["tarjetas"][0]
        self.assertEqual((d["clase"], d["quien"]["nombre"], d["totales"]["total"]), ("factura", "Café Central", "108.90"))
        self.assertEqual([x["concepto"] for x in d["lineas"]], ["Taza azul", "Horas de montaje"])
        self.assertEqual(self.stock("Taza azul"), 20)               # el borrador no mueve el almacén
        self.di("añade 1 plato")
        r = self.di("emítela")
        self.assertRegex(r["texto"], r"F20\d\d-001")
        self.assertFalse(r["deshacer"])
        self.assertEqual((self.stock("Taza azul"), self.stock("Plato")), (17, 9))
        r = self.di("cóbrala")
        self.assertEqual(r["tarjetas"][0]["estado"][1], "Cobrada")
        self.assertIn("anula con otra", self.di("rectifícala")["texto"])
        self.di("emítela")
        self.assertEqual(self.stock("Taza azul"), 20)
        self.assertEqual(self.libro(lambda l: l.numeros("2000-01-01", "2100-01-01")["ventas"]), Decimal("0.00"))

    def test_ambiguo_pregunta_y_no_guarda(self):
        self.tienda()
        r = self.di("Factura a Lucía 2 tazas")
        self.assertEqual([o["texto"] for o in r["tarjetas"][0]["opciones"]], ["Taza azul", "Taza roja"])
        self.assertEqual(self.libro(lambda l: l.lista("documento")), [])
        r = self.di(r["tarjetas"][0]["opciones"][1]["decir"])
        self.assertEqual(r["tarjetas"][0]["lineas"][0]["concepto"], "Taza roja")

    def test_deshacer(self):
        self.tienda()
        self.di("han llegado 10 platos")
        self.assertEqual(self.stock("Plato"), 20)
        self.assertIn("Deshecho", self.di("deshaz")["texto"])
        self.assertEqual(self.stock("Plato"), 10)
        r = self.di("cambia el precio del plato a 9")
        self.di("cambia el precio del plato a 11")
        with self.assertRaises(ErrorApi):                            # ya ha cambiado después
            self.app.deshacer(self.yo, r["mensaje"])
        r = self.di("Factura a Hotel Nuevo 1 plato")                 # deshacer se lleva la factura y el cliente nuevo
        self.app.deshacer(self.yo, r["mensaje"])
        self.assertNotIn("Hotel Nuevo", self.libro(lambda l: [c["nombre"] for c in l.lista("cliente")]))

    def test_presupuesto_pedido_factura(self):
        self.tienda()
        self.di("Presupuesto para Lucía: 4 platos con 25% de descuento")
        self.di("guárdalo")
        r = self.di("pásalo a pedido")
        self.assertEqual(r["tarjetas"][0]["clase"], "pedido")
        self.di("guárdalo")
        self.app.accion(self.yo, {"accion": "servir", "id": self.libro(lambda l: next(d["id"] for d in l.lista("documento") if d["clase"] == "pedido"))})
        self.assertEqual(self.stock("Plato"), 6)
        r = self.di("pásalo a factura")
        self.assertEqual(r["tarjetas"][0]["totales"]["base"], "24.00")
        self.di("emítela")
        self.assertEqual(self.stock("Plato"), 6)                     # ya salió con el pedido

    def test_compra_y_coste(self):
        self.tienda()
        r = self.di("compra 50 tazas azules a Cerámicas Sol a 4,50 €")
        self.app.accion(self.yo, {"accion": "recibir", "id": r["tarjetas"][0]["id"]})
        self.assertEqual(self.stock("Taza azul"), 70)
        self.assertEqual(self.libro(lambda l: next(p["coste"] for p in l.lista("producto") if p["nombre"] == "Taza azul")), "4.50")

    def test_equipo(self):
        self.di("Nueva empleada Marta Ruiz, tostado, 40 horas")
        self.di("Marta entra a las 9")
        with_error = self.di("Marta entra a las 10")
        self.assertIn("ya tiene abierta", with_error["texto"])
        self.assertIn("8 h 30 min", self.di("Marta sale a las 17:30")["texto"])
        self.assertIn("Vacaciones de Marta Ruiz", self.di("vacaciones de Marta del 3 al 14 de agosto")["texto"])
        self.assertIn("Ya tiene vacaciones", self.di("vacaciones de Marta del 10 al 12 de agosto")["texto"])

    def test_gasto_e_iva(self):
        r = self.di("he pagado 121 € de luz")
        self.assertEqual(r["tarjetas"][0]["datos"][0]["v"], "100,00 €")
        self.assertEqual(self.libro(lambda l: l.numeros("2000-01-01", "2100-01-01")["iva_soportado"]), Decimal("21.00"))

    def test_concepto_del_gasto(self):
        for frase, concepto in (("ayer pagué 45 € de gasolina", "Gasolina"), ("gasté 12,50 € en folios", "Folios"), ("hemos pagado 300 € de alquiler", "Alquiler")):
            self.assertIn(f"Gasto apuntado: {concepto},", self.di(frase)["texto"])

    def test_sin_datos_no_se_emite(self):
        self.di("Factura a Bar Pepe 1 silla a 50 €")
        r = self.di("emítela")
        self.assertIn("datos de tu empresa", r["texto"])
        self.assertEqual(r["tarjetas"][0]["clase"], "empresa")
        self.app.guardar(self.yo, {"tipo": "ficha", "clase": "empresa", "datos": {"nombre": "P", "nif": "B00000018", "direccion": "C"}})
        self.di("Factura a Bar Pepe 10 sillas a 50 €")
        self.assertIn("NIF y la dirección de Bar Pepe", self.di("emítela")["texto"])

    def test_varias_ordenes(self):
        r = self.di("Nuevo cliente Ana Gil\nNuevo producto Vela a 5 €, stock 8\nhe pagado 20 € de gasolina")
        self.assertEqual(len(r["tarjetas"]), 3)

    def test_foco_de_lo_abierto(self):
        self.tienda()
        self.di("Factura a Lucía 1 plato")
        self.di("emítela")
        una = self.libro(lambda l: l.lista("documento")[0]["id"])
        self.di("Factura a Café Central 2 platos")
        self.di("emítela")
        self.assertIn("de Lucía Ferrer", self.di("cóbrala", foco={"documento": una})["texto"])

    def test_modelo(self):
        self.di("Nuevo cliente Coworking Nave 9")
        self.assertIn("no tiene facturas pendientes", self.di("la gente de la nave 9 ya ha soltado el dinero")["texto"])
        self.assertIn("Transporte", self.di("se me fueron 38 euros en el parking")["texto"])
        r = self.di("el jueves le montamos el escaparate a la vecina, prepara la cuenta")     # nombre, cantidad y precio inventados, fuera
        d = r["tarjetas"][0]
        self.assertEqual((d["quien"], d["lineas"][0]["cantidad"], d["lineas"][0]["precio"]), (None, "1", "0.00"))
        self.assertIn("cata", self.di("¿Qué me aconsejas para vender a hoteles?")["texto"])
        self.assertIn("no he guardado nada", self.di("venga, presume un poco")["texto"])


class Reglas(Base):
    def test_numeracion_y_fechas(self):
        self.tienda()
        a = self.di("Factura a Lucía 1 plato")["tarjetas"][0]["id"]
        b = self.di("Factura a Lucía 2 platos")["tarjetas"][0]["id"]
        self.assertTrue(self.app.accion(self.yo, {"accion": "confirmar", "id": b})["tarjeta"]["codigo"].endswith("-001"))
        self.app.guardar(self.yo, {"tipo": "documento", "id": a, "datos": {"fecha": "2020-01-01"}})
        self.assertTrue(self.app.accion(self.yo, {"accion": "confirmar", "id": a})["tarjeta"]["codigo"], "F2020-001")
        for datos in ({"lineas": []}, {"notas": "x"}):
            with self.assertRaises(ErrorApi):
                self.app.guardar(self.yo, {"tipo": "documento", "id": b, "datos": datos})
        with self.assertRaises(ErrorApi):
            self.app.accion(self.yo, {"accion": "borrar", "id": b})

    def test_cuentas_separadas_y_cifradas(self):
        self.tienda()
        otra = self.cuenta("otra@ejemplo.com")
        d = self.di("Factura a Lucía 1 plato")
        mid, did = d["mensaje"], d["tarjetas"][0]["id"]
        self.assertEqual(self.app.vistas(otra, {"tarjetas": [{"tipo": "documento", "id": did}]})["tarjetas"][0]["tipo"], "borrada")
        for f in (lambda: self.app.pdf(otra, did), lambda: self.app.accion(otra, {"accion": "borrar", "id": did}), lambda: self.app.deshacer(otra, mid),
                  lambda: self.app.conversacion(otra, self.cid), lambda: self.app.guardar(otra, {"tipo": "documento", "id": did, "datos": {}}), lambda: self.app.excel(otra, mid, 0)):
            self.assertRaises(ErrorApi, f)
        crudo = b"".join(f.read_bytes() for f in self.bd.directorio.glob("sempresa.*") if f.is_file())
        self.assertNotIn("Lucía".encode(), crudo)
        self.assertNotIn(b"Taza", crudo)

    def test_pdf_excel_y_ejemplo(self):
        self.app.cargar_ejemplo(self.yo)
        self.assertRaises(ErrorApi, self.app.cargar_ejemplo, self.yo)
        self.libro(lambda l: [self.assertGreaterEqual(x, 0) for x in l.existencias().values()])
        r = self.di("facturas de este año")
        t = r["tarjetas"][0]
        pdf, nombre = self.app.pdf(self.yo, t["filas"][0]["ir"][1])
        self.assertTrue(pdf.startswith(b"%PDF") and nombre.startswith("F20"))
        datos, _ = self.app.excel(self.yo, r["mensaje"], 0)
        self.assertIn("xl/worksheets/sheet1.xml", zipfile.ZipFile(io.BytesIO(datos)).namelist())
        n = self.libro(lambda l: l.numeros("2000-01-01", "2100-01-01"))
        self.assertGreater(n["resultado"], 0)
        self.app.vaciar(self.yo, {"contrasena": "secreta123"})
        self.assertTrue(self.app.inicio(self.yo)["vacia"])

    def test_http(self):
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        def pedir(metodo, ruta, cuerpo=None, **cab):
            c = http.client.HTTPConnection("127.0.0.1", self.srv.server_port, timeout=10)
            c.request(metodo, ruta, json.dumps(cuerpo) if cuerpo is not None else None, cab)
            r = c.getresponse()
            salida = r.status, r.read(), r.getheader("Set-Cookie")
            c.close()
            return salida
        self.assertEqual(pedir("GET", "/")[0], 200)
        self.assertEqual(pedir("GET", "/../api/ia.py")[0], 404)
        self.assertEqual(pedir("POST", "/api/entrar", {})[0], 403)
        self.assertEqual(pedir("GET", "/api/inicio")[0], 401)
        e, _, cookie = pedir("POST", "/api/entrar", {"correo": "lola@ejemplo.com", "contrasena": "secreta123"}, **{"X-Sempresa": "1"})
        self.assertEqual(e, 200)
        e, cuerpo, _ = pedir("POST", "/api/chat", {"texto": "¿cómo va el mes?"}, **{"X-Sempresa": "1", "Cookie": cookie.split(";")[0]})
        self.assertEqual([json.loads(x)["tipo"] for x in cuerpo.decode().splitlines()], ["conversacion", "hecho", "fin"])
        self.srv.shutdown()


if __name__ == "__main__":
    unittest.main()
