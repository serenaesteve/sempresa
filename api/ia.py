"""El modelo (Ollama, en este mismo servidor) hace dos cosas: traducir a una orden lo que la gramática
no ha entendido, y charlar. Nunca calcula, ni numera, ni guarda: eso es del código.
"""

import json
import os
import re
import sys
import urllib.error
import urllib.request
from decimal import Decimal

from . import fiscal
from .entender import casar, categoria, palabras, valor
from .fechas import plano

OLLAMA = os.environ.get("SEMPRESA_OLLAMA", "http://127.0.0.1:11434")
MODELO = os.environ.get("SEMPRESA_MODELO", "qwen2.5:3b")
# Las mismas opciones que las demás aplicaciones que comparten el modelo: si cambian, Ollama lo recarga.
OPCIONES = {"num_ctx": 6144, "num_thread": int(os.environ.get("SEMPRESA_HILOS", "8"))}
VIVO = "15m"

ACCIONES = ["charla", "factura", "presupuesto", "pedido", "compra", "gasto", "cliente_nuevo", "proveedor_nuevo", "producto_nuevo",
            "empleado_nuevo", "cobro", "entrada_almacen", "salida_almacen", "ver_facturas", "ver_sin_cobrar", "ver_productos",
            "ver_poco_stock", "ver_gastos", "ver_compras", "ver_clientes", "ver_equipo", "ver_horas", "resumen", "iva",
            "mas_vendidos", "mejores_clientes", "grafico", "ficha"]
ESQUEMA = {
    "type": "object",
    "properties": {
        "accion": {"type": "string", "enum": ACCIONES},
        "nombre": {"type": "string"},
        "lineas": {"type": "array", "maxItems": 12, "items": {
            "type": "object",
            "properties": {"concepto": {"type": "string"}, "cantidad": {"type": "number"}, "precio": {"type": "number"}},
            "required": ["concepto", "cantidad", "precio"]}},
        "importe": {"type": "number"},
    },
    "required": ["accion", "nombre", "lineas", "importe"],
}

SISTEMA = """Traduces a JSON lo que pide el dueño de una pequeña empresa a su programa de gestión.
- accion: factura, presupuesto o pedido (hacer uno NUEVO para un cliente); compra (comprar NOSOTROS a un proveedor); gasto (algo ya pagado: luz, gasolina, material); cliente_nuevo, proveedor_nuevo, producto_nuevo, empleado_nuevo; cobro (un cliente nos ha pagado); entrada_almacen o salida_almacen (entran o salen existencias); ver_* (consultar listas); resumen (cómo va la empresa, cuánto ha vendido o ganado); iva; mas_vendidos; mejores_clientes; grafico; ficha (datos de alguien o algo concreto); charla (cualquier otra cosa: saludos, consejos, preguntas generales, textos).
- nombre: el cliente, proveedor, empleado o producto del que habla, tal cual lo dice. Vacío si no hay.
- lineas: lo que se vende, se compra o se mueve: concepto, cantidad (1 si no lo dice) y precio por unidad (0 si no lo dice). Vacío si no hay.
- importe: dinero de un gasto o un cobro; si no, 0.
No inventes nada que no esté en la frase.

«a la chica de la floristería le he hecho dos ramos, cóbrale 30 por cada uno» → {"accion":"factura","nombre":"floristería","lineas":[{"concepto":"ramos","cantidad":2,"precio":30}],"importe":0}
«se me fueron 45 euros en gasolina» → {"accion":"gasto","nombre":"gasolina","lineas":[],"importe":45}
«los de Hotel Mar ya han soltado el dinero» → {"accion":"cobro","nombre":"Hotel Mar","lineas":[],"importe":0}
«¿vamos ganando o perdiendo?» → {"accion":"resumen","nombre":"","lineas":[],"importe":0}
«¿cómo consigo más clientes?» → {"accion":"charla","nombre":"","lineas":[],"importe":0}"""

CHARLA = """Eres sempresa, el asistente que lleva la gestión de una pequeña empresa desde un chat. Hablas español de España, de tú, claro y directo, sin emojis. Respondes en 1 a 4 frases salvo que te pidan un texto o una lista. Puedes dar consejos de negocio y redactar textos.
Reglas:
- Las únicas cifras de la empresa que puedes dar son las que van entre paréntesis en el mensaje. Si te preguntan otra, di que te la pidan con otras palabras (por ejemplo «ventas de noviembre» o «ficha de un cliente»).
- Tú no haces ni guardas nada en esta respuesta: no digas que has creado, enviado o apuntado algo.
- Si no sabes quién hace algo o qué ha pasado, dilo: no lo supongas.
- En temas legales o fiscales, avisa de que lo confirme con su gestoría.
- No repitas lo que va entre paréntesis ni digas que lo has recibido."""

NEGOCIO = re.compile(r"\d|\b(factur|presupuest|pedido|client|product|stock|almacen|vend|vent|cobr|pag|gast|gan|perd|compr|proveed|emplead|trabajador|equipo|horas|vacacion|"
                     r"iva|dinero|negocio|empresa|caja|debe|deben|precio|servici|encarg|llegado|cuenta|euros?|apunt|crea|haz|hazme|prepara|ensen|muestr|ver\b)")
DICE_HECHO = re.compile(r"\b(he|ya he|hemos|acabo de) (cread|emitid|guardad|apuntad|registrad|enviad|añadid|anotad|actualizad|borrad|generad|hech)", re.I)


class ErrorModelo(Exception):
    pass


def _post(cuerpo, espera):
    pet = urllib.request.Request(OLLAMA + "/api/chat", json.dumps(cuerpo).encode(), {"Content-Type": "application/json"})
    return urllib.request.urlopen(pet, timeout=espera)


def _trozos(mensajes, esquema=None, temperatura=0.4, maximo=700):
    cuerpo = {"model": MODELO, "messages": mensajes, "stream": True, "keep_alive": VIVO, **({"format": esquema} if esquema else {}),
              "options": {**OPCIONES, "temperature": temperatura, "num_predict": maximo}}
    try:
        with _post(cuerpo, 600) as r:
            for linea in r:
                d = json.loads(linea)
                if d.get("error"):
                    raise ErrorModelo(d["error"])
                yield d.get("message", {}).get("content", "")
                if d.get("done"):
                    if not os.environ.get("SEMPRESA_SILENCIO"):
                        print(f"ollama: lee {d.get('prompt_eval_count', 0)} en {d.get('prompt_eval_duration', 0) / 1e9:.1f} s, "
                              f"escribe {d.get('eval_count', 0)} en {d.get('eval_duration', 0) / 1e9:.1f} s", file=sys.stderr, flush=True)
                    return
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise ErrorModelo(f"Ollama no responde ({e})") from None


def precalentar():
    for _ in _trozos([{"role": "system", "content": SISTEMA}, {"role": "user", "content": "Frase: hola"}], temperatura=0, maximo=1):
        pass


def charlar(mensajes, al_evento):
    dicho = ""
    for trozo in _trozos([{"role": "system", "content": CHARLA}, *mensajes]):
        trozo = trozo if dicho else trozo.lstrip()
        if trozo:
            dicho += trozo
            al_evento({"tipo": "texto", "texto": trozo})
    if DICE_HECHO.search(dicho):        # el modelo a veces presume de lo que no ha hecho
        nota = "\n\nOjo: con este mensaje no he guardado nada. Si quieres que lo haga, pídemelo como un encargo, por ejemplo «factura a Marta 2 horas de montaje a 30 €»."
        dicho += nota
        al_evento({"tipo": "texto", "texto": nota})
    return dicho.strip()


def interpretar(texto, libro):
    """La frase → una orden como las de `entender` (o None si es charla). Lo que no salga del texto se descarta."""
    nombres = "; ".join(f"{titulo}: " + ", ".join(x["nombre"] for x in libro.lista(tipo)[-25:]) for tipo, titulo in
                        (("cliente", "Clientes"), ("producto", "Productos"), ("proveedor", "Proveedores"), ("empleado", "Equipo")) if libro.lista(tipo))
    crudo = "".join(_trozos([{"role": "system", "content": SISTEMA}, {"role": "user", "content": f"({nombres})\nFrase: {texto}"}], ESQUEMA, 0, 500))
    try:
        d = json.loads(crudo)
    except ValueError:
        return None
    return orden_de(d, texto, libro)


def orden_de(d, texto, libro):
    t = plano(texto)
    dichas = set(palabras(texto))
    cifras = {valor(x) for x in re.findall(r"\d+(?:[.,]\d+)*", t)} | {valor(p) for p in t.split() if valor(p) is not None}

    def dicho(nombre):       # algo del nombre tiene que estar en la frase
        return bool(set(palabras(nombre)) & dichas)

    def cifra(n):
        d_ = fiscal.numero(n, Decimal(0))
        return d_ if d_ in cifras else None
    accion = d.get("accion")
    nombre = re.sub(r"\s+", " ", str(d.get("nombre") or "")).strip(" .,«»\"")[:120]
    nombre = nombre if nombre and dicho(nombre) else ""
    importe = cifra(d.get("importe"))
    lineas = []
    for ln in d.get("lineas") or []:
        c = re.sub(r"\s+", " ", str(ln.get("concepto") or "")).strip(" .,")[:200]
        if c and dicho(c):
            precio = cifra(ln.get("precio"))
            lineas.append({"concepto": c, "cantidad": cifra(ln.get("cantidad")) or Decimal(1), "precio": precio if precio else None,
                           "descuento": Decimal(0), "iva": None})

    def ids(tipo):
        return [x["id"] for x in casar(libro.lista(tipo), nombre)] if nombre else []
    if accion in ("factura", "presupuesto", "pedido") and (nombre or lineas):
        return {"hacer": "documento", "clase": accion, "cliente": ids("cliente") or None, "nombre": nombre, "lineas": lineas}
    if accion == "compra" and lineas:
        return {"hacer": "compra", "proveedor": ids("proveedor") or None, "nombre": nombre, "lineas": lineas}
    if accion == "gasto" and importe:
        c = nombre or "Gasto"
        return {"hacer": "gasto", "concepto": c[0].upper() + c[1:], "importe": str(importe), "iva": None, "cuando": t, "categoria": categoria(t)}
    if accion == "cobro" and ids("cliente"):
        return {"hacer": "cobrar", "cliente": ids("cliente")[0], "importe": str(importe) if importe else None}
    if accion in ("cliente_nuevo", "proveedor_nuevo", "empleado_nuevo") and nombre:
        return {"hacer": "alta", "tipo": accion.split("_")[0], "datos": {"nombre": nombre[0].upper() + nombre[1:]}}
    if accion == "producto_nuevo" and (nombre or lineas):
        n = nombre or lineas[0]["concepto"]
        precio = importe or (lineas[0]["precio"] if lineas else None)
        return {"hacer": "alta", "tipo": "producto", "datos": {"nombre": n[0].upper() + n[1:], **({"precio": str(precio)} if precio else {})}}
    if accion in ("entrada_almacen", "salida_almacen"):
        que = lineas[0]["concepto"] if lineas else nombre
        halla = casar(libro.lista("producto"), que) if que else []
        if halla and lineas and cifra(lineas[0]["cantidad"]):
            return {"hacer": "mover", "como": "entra" if accion[0] == "e" else "sale", "productos": [p["id"] for p in halla],
                    "cantidad": str(lineas[0]["cantidad"]), "dicho": que, "motivo": ""}
        return None
    if accion == "ficha" and nombre:
        for tipo in ("cliente", "producto", "proveedor", "empleado"):
            if ids(tipo):
                return {"hacer": "ficha", "tipo": tipo, "id": ids(tipo)[0]}
        return None
    from .gestion import hoy
    from .periodos import periodo
    per = periodo(t, hoy())
    cli = ids("cliente")
    return {"ver_facturas": {"hacer": "ver_documentos", "clase": "factura", "estado": None, "cliente": cli[0] if cli else None, "periodo": per},
            "ver_sin_cobrar": {"hacer": "ver_documentos", "clase": "factura", "estado": "cobrar", "cliente": cli[0] if cli else None, "periodo": per},
            "ver_productos": {"hacer": "ver_productos", "bajo": False, "ids": None}, "ver_poco_stock": {"hacer": "ver_productos", "bajo": True, "ids": None},
            "ver_gastos": {"hacer": "ver_gastos", "periodo": per, "categoria": None}, "ver_compras": {"hacer": "ver_compras", "pendientes": False, "periodo": per},
            "ver_clientes": {"hacer": "ver_fichas", "tipo": "cliente"}, "ver_equipo": {"hacer": "ver_fichas", "tipo": "empleado"},
            "ver_horas": {"hacer": "ver_horas", "empleado": (ids("empleado") or [None])[0], "periodo": per},
            "resumen": {"hacer": "resumen", "periodo": per}, "iva": {"hacer": "iva", "periodo": per}, "grafico": {"hacer": "grafico", "periodo": None},
            "mas_vendidos": {"hacer": "ranking", "por": "producto", "periodo": per},
            "mejores_clientes": {"hacer": "ranking", "por": "cliente", "periodo": per}}.get(accion)
