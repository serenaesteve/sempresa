"""Una empresa inventada (un tostadero de café) con medio año de vida, para probar sin escribir nada.
Los NIF llevan un código de provincia que no existe: no pueden ser de nadie."""

import random
from datetime import date, timedelta
from decimal import Decimal

from .gestion import hoy


def cif(letra, n):
    d = f"{n:07d}"
    pares = sum(int(d[i]) for i in (1, 3, 5))
    impares = sum(sum(divmod(int(d[i]) * 2, 10)) for i in (0, 2, 4, 6))
    return f"{letra}{d}{(10 - (pares + impares) % 10) % 10}"


PRODUCTOS = [("Café Etiopía 1 kg", "21.50", "11.20", "10", 12, False), ("Café Colombia 1 kg", "18.90", "9.60", "10", 15, False),
             ("Café Brasil 1 kg", "16.40", "8.10", "10", 15, False), ("Descafeinado 1 kg", "19.80", "10.40", "10", 6, False),
             ("Molinillo manual", "42.00", "23.00", "21", 4, False), ("Cafetera de émbolo", "29.50", "14.80", "21", 5, False),
             ("Filtros de papel, 100 uds", "6.20", "2.40", "21", 20, False), ("Taller de barista", "180.00", "0.00", "21", 0, True),
             ("Puesta a punto de cafetera", "65.00", "0.00", "21", 0, True)]
CLIENTES = [("Café La Marina", "Valencia", 5), ("Hotel Miralta", "Valencia", 4), ("Panadería Oliva", "Sagunto", 3), ("Restaurante El Faro", "Cullera", 3),
            ("Coworking Nave 9", "Valencia", 2), ("Librería Entrelíneas", "Paterna", 1), ("Lucía Ferrer", "Valencia", 1)]
PROVEEDORES = [("Verde Importaciones", (0, 1, 2, 3)), ("Suministros Barista", (4, 5, 6))]
EQUIPO = [("Marta Ruiz", "Tostado", "40"), ("Pablo Nadal", "Reparto", "30"), ("Irene Soler", "Tienda", "25")]
GASTOS = [("Luz del obrador", "suministros", 210, 21, 6), ("Alquiler del local", "alquiler", 786.50, 21, 1), ("Internet y teléfono", "telefono", 54.45, 21, 12), ("Gasolina", "transporte", 68, 21, 18), ("Gestoría", "profesionales", 90.75, 21, 25)]


def cargar(libro):
    az = random.Random(11)
    h = hoy()
    poner = libro.poner
    libro.guardar_ficha("empresa", {"nombre": "Tueste Alameda, S.L.", "nif": cif("B", 1), "direccion": "Calle del Molino, 14", "cp": "46001", "ciudad": "Valencia",
                                    "correo": "hola@tuestealameda.example", "telefono": "600 000 000", "iva": "21", "vence_dias": 30})
    ps = [libro.guardar_ficha("producto", dict(zip(("nombre", "precio", "coste", "iva", "minimo", "servicio"), p))) for p in PRODUCTOS]
    cs = []
    for i, (n, ciudad, peso) in enumerate(CLIENTES):
        d = {"nombre": n, "ciudad": ciudad, "correo": f"pedidos{i + 1}@cliente.example", "telefono": f"600 000 0{10 + i}"}
        if n != "Lucía Ferrer":
            d.update(nif=cif("B", 21 + i * 13), direccion=f"Calle Mayor, {3 + i * 4}", cp="46000")
        cs += [libro.guardar_ficha("cliente", d)] * peso
    prov = [(libro.guardar_ficha("proveedor", {"nombre": n, "nif": cif("A", 5 + i), "telefono": f"600 000 1{i}0"}), cuales) for i, (n, cuales) in enumerate(PROVEEDORES)]
    inicio = h.replace(day=1)
    for _ in range(6):
        inicio = (inicio - timedelta(days=1)).replace(day=1)
    for p in ps:
        libro.mover(p["id"], Decimal(int(p["minimo"]) * 3), "Existencias iniciales", fecha=inicio.isoformat())
    gente = [libro.guardar_ficha("empleado", {"nombre": n, "puesto": q, "jornada": j}) for n, q, j in EQUIPO]
    d, mes = inicio, 0
    while d <= h:
        if d.day == 3:                    # una compra al mes a cada proveedor: repone hasta dos veces y media el mínimo
            s = libro.existencias()
            for pv, cuales in prov:
                ls = [{"producto_id": ps[i]["id"], "concepto": ps[i]["nombre"], "cantidad": n, "precio": ps[i]["coste"], "iva": ps[i]["iva"]}
                      for i in cuales if (n := int(ps[i]["minimo"]) * 5 // 2 - int(s[ps[i]["id"]])) > 0]
                if ls:
                    c = poner("compra", libro._con_totales({"codigo": libro._codigo("compra", d.year), "estado": "recibida", "fecha": d.isoformat(), "recibida_en": d.isoformat(),
                                                            "proveedor_id": pv["id"], "lineas": libro._lineas(ls)}))
                    for ln in c["lineas"]:
                        libro.mover(ln["producto_id"], Decimal(ln["cantidad"]), f"Compra {c['codigo']}", c["id"], d.isoformat())
            mes += 1
        for concepto, cat, total, iva, dia in GASTOS:
            if d.day == dia:
                libro.guardar_ficha("gasto", {"concepto": concepto, "categoria": cat, "iva": iva, "fecha": d.isoformat(),
                                              "total": total if cat in ("alquiler", "telefono", "profesionales") else round(total * az.uniform(.8, 1.25), 2)})
        if d.weekday() < 5 and az.random() < .55 + mes * .04:
            s, ls = libro.existencias(), []
            for p in az.sample(ps, az.randint(1, 3)):
                n = 1 if p["servicio"] or Decimal(p["precio"]) > 25 else az.randint(3, 12)
                if p["servicio"] or s[p["id"]] >= n:
                    ls.append({"producto_id": p["id"], "concepto": p["nombre"], "cantidad": n, "precio": p["precio"], "iva": p["iva"]})
            if ls:
                f = libro.nuevo_documento("factura", az.choice(cs)["id"], ls, extra={"fecha": d.isoformat()})
                f = libro.confirmar(f["id"]) if f["totales"]["total"] else f
                vence = date.fromisoformat(f["vencimiento"])
                pago = d + timedelta(days=az.randint(4, 34))
                if pago <= h and not (vence < h and (h - d).days < 75 and az.random() < .22):
                    poner("documento", {**f, "cobrado_en": pago.isoformat()}, f["id"])
        if (h - d).days <= 45 and d.weekday() < 5 and d < h:
            for e, (a, b) in zip(gente, (("08:00", "16:00"), ("07:30", "13:30"), ("10:00", "15:00"))):
                poner("fichaje", {"empleado_id": e["id"], "fecha": d.isoformat(), "entrada": a, "salida": b})
        d += timedelta(days=1)
    p1 = libro.nuevo_documento("presupuesto", cs[5]["id"], [{"producto_id": ps[7]["id"], "concepto": "Taller de barista", "cantidad": 2, "precio": "180", "iva": "21"},
                                                              {"producto_id": ps[4]["id"], "concepto": "Molinillo manual", "cantidad": 3, "precio": "42", "iva": "21", "descuento": "10"}])
    libro.confirmar(p1["id"])
    p2 = libro.nuevo_documento("pedido", cs[0]["id"], [{"producto_id": ps[1]["id"], "concepto": ps[1]["nombre"], "cantidad": 6, "precio": ps[1]["precio"], "iva": "10"}])
    libro.confirmar(p2["id"])
    desde = h + timedelta(days=12)
    libro.ausentar(gente[1]["id"], "vacaciones", desde.isoformat(), (desde + timedelta(days=6)).isoformat())
    libro.cambios.clear()
