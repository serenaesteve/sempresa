#!/usr/bin/env python3
"""sempresa: un sistema de gestión empresarial que se maneja hablando con él, como un chat.

    python3 servidor.py                          # http://127.0.0.1:8121, datos en ./datos
    python3 servidor.py --datos /ruta/datos --publico

Necesita Python 3.10+, el paquete «cryptography», SBD (copiado en ./sbd) y Ollama con qwen2.5:3b.
"""

import argparse
import json
import mimetypes
import os
import re
import signal
import sys
import threading
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote, urlsplit

RAIZ = Path(__file__).resolve().parent
WEB = RAIZ / "web"
sys.path.insert(0, str(RAIZ))

from api import ia  # noqa: E402
from api.bd import BaseDatos  # noqa: E402
from api.sempresa import Sempresa  # noqa: E402
from api.cuentas import ErrorApi  # noqa: E402
from sbd import SBDError  # noqa: E402

COOKIE = "sempresa_sesion"
MAX_JSON = 128 * 1024
ITERACIONES = int(os.environ.get("SEMPRESA_ITERACIONES", "0")) or None
ESTATICOS = ("index.html", "css", "js", "fuentes", "favicon.svg", "og.png", "404.html", "privacidad.html")

mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("font/woff2", ".woff2")
mimetypes.add_type("image/svg+xml", ".svg")


class Manejador(BaseHTTPRequestHandler):
    server_version = "sempresa/1"
    app: Sempresa = None
    publico = False
    protocol_version = "HTTP/1.1"

    def log_message(self, formato, *args):
        if os.environ.get("SEMPRESA_SILENCIO"):
            return
        sys.stderr.write(f"{self.log_date_time_string()} {formato % args}\n")

    def ip(self):
        if self.publico:
            reenviada = self.headers.get("X-Forwarded-For", "")
            if reenviada:
                return reenviada.split(",")[-1].strip()
        return self.client_address[0]

    def galleta(self, nombre):
        cookie = SimpleCookie()
        try:
            cookie.load(self.headers.get("Cookie", ""))
        except Exception:  # noqa: BLE001
            return None
        return cookie[nombre].value if nombre in cookie else None

    def cabeceras_seguridad(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self'; "
                         "font-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")

    def responder(self, estado, datos, tipo, cookies=(), cache="no-store", extra=None):
        self.send_response(estado)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(datos)))
        self.send_header("Cache-Control", cache)
        self.cabeceras_seguridad()
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        for c in cookies:
            self.send_header("Set-Cookie", c)
        self.end_headers()
        if self.command != "HEAD":
            try:
                self.wfile.write(datos)
            except (BrokenPipeError, ConnectionResetError):
                self.close_connection = True

    def json(self, estado, cuerpo, cookies=()):
        self.responder(estado, json.dumps(cuerpo, ensure_ascii=False, default=str).encode("utf-8"),
                       "application/json; charset=utf-8", cookies)

    def flujo(self, trabajo):
        """Respuesta en directo: una línea JSON por evento."""
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        self.send_header("Cache-Control", "no-store, no-transform")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("Connection", "close")
        self.cabeceras_seguridad()
        self.end_headers()
        self.close_connection = True
        desconectado = [False]

        def enviar(evento):
            # si quien escribe cierra la página, se sigue (para guardar lo aprendido) pero sin escribir
            if desconectado[0]:
                return
            try:
                self.wfile.write((json.dumps(evento, ensure_ascii=False, default=str) + "\n").encode("utf-8"))
                self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                desconectado[0] = True
        try:
            enviar({**(trabajo(enviar) or {}), "tipo": "fin"})
        except ErrorApi as err:
            enviar({"tipo": "error", "error": err.mensaje})
        except ia.ErrorModelo as err:
            self.log_message("modelo: %s", err)
            enviar({"tipo": "error", "error": "El modelo no responde ahora mismo. Los encargos claros, como «factura a…» o «¿cómo va el mes?», siguen funcionando."})
        except Exception as err:  # noqa: BLE001
            self.log_message("chat: %r", err)
            enviar({"tipo": "error", "error": "Algo ha fallado al responder. Vuelve a intentarlo."})

    def cookie_sesion(self, token):
        segura = "; Secure" if self.publico else ""
        if token is None:
            return f"{COOKIE}=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax{segura}"
        return f"{COOKIE}={token}; Path=/; Max-Age={30 * 86400}; HttpOnly; SameSite=Lax{segura}"

    def cuerpo(self):
        try:
            largo = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            largo = 0
        if largo > MAX_JSON:
            self.close_connection = True
            raise ErrorApi(413, "La petición es demasiado grande.")
        if largo <= 0:
            return {}
        try:
            datos = json.loads(self.rfile.read(largo).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise ErrorApi(400, "La petición no trae un JSON válido.") from None
        if not isinstance(datos, dict):
            raise ErrorApi(400, "La petición no trae un JSON válido.")
        return datos

    # ── rutas ─────────────────────────────────────────────────────────

    def do_GET(self):
        partes = urlsplit(self.path)
        if partes.path.startswith("/api/"):
            return self.api("GET")
        return self.estatico(partes.path)

    do_HEAD = do_GET

    def do_POST(self):
        return self.api("POST")

    def do_PUT(self):
        return self.api("PUT")

    def do_DELETE(self):
        return self.api("DELETE")

    def api(self, metodo):
        ruta = urlsplit(self.path).path
        try:
            datos = self.cuerpo() if metodo != "GET" else {}
            self._api(metodo, ruta, datos)
        except ErrorApi as err:
            self.json(err.estado, {"error": err.mensaje, **({"campo": err.campo} if err.campo else {})})
        except SBDError as err:
            self.log_message("SBD: %s", err)
            self.json(500, {"error": "La base de datos no ha podido hacer el cambio. No se ha guardado nada."})

    def _api(self, metodo, ruta, datos):
        app = self.app
        # Lo que cambia algo lleva una cabecera propia: un formulario de otra web no puede ponerla.
        if metodo != "GET" and self.headers.get("X-Sempresa") != "1":
            raise ErrorApi(403, "Petición rechazada.")

        if ruta == "/api/estado" and metodo == "GET":
            return self.json(200, {"ok": True, "registro": app.registro})

        # ---- cuentas ----
        if ruta == "/api/registro" and metodo == "POST":
            if not app.limite_registro.permitir(self.ip(), anotar=False):
                raise ErrorApi(429, "Se han creado varias cuentas desde aquí. Prueba dentro de un rato.")
            token, rescate = app.registrar(datos)
            app.limite_registro.anotar(self.ip())
            return self.json(200, {"ok": True, "rescate": rescate}, [self.cookie_sesion(token)])
        if ruta == "/api/entrar" and metodo == "POST":
            if not app.limite_acceso.permitir(self.ip()):
                raise ErrorApi(429, "Demasiados intentos. Espera unos minutos.")
            return self.json(200, {"ok": True}, [self.cookie_sesion(app.entrar(datos))])
        if ruta == "/api/recuperar" and metodo == "POST":
            if not app.limite_rescate.permitir(self.ip()):
                raise ErrorApi(429, "Demasiados intentos. Espera un rato.")
            return self.json(200, {"ok": True}, [self.cookie_sesion(app.recuperar(datos))])
        if ruta == "/api/salir" and metodo == "POST":
            app.salir(self.galleta(COOKIE))
            return self.json(200, {"ok": True}, [self.cookie_sesion(None)])

        token = self.galleta(COOKIE)
        yo = app.usuario_de(token)
        if ruta == "/api/yo" and metodo == "GET":
            return self.json(200, {"usuario": app.publico(yo), "registro": app.registro})
        if not yo:
            raise ErrorApi(401, "Tienes que entrar en tu cuenta.")
        if ruta == "/api/yo" and metodo == "PUT":
            return self.json(200, app.cambiar_cuenta(yo, datos, token))
        if ruta == "/api/yo" and metodo == "DELETE":
            return self.json(200, app.borrar_cuenta(yo, datos), [self.cookie_sesion(None)])
        if ruta == "/api/exportar" and metodo == "GET":
            cuerpo = json.dumps(app.exportar(yo), ensure_ascii=False, indent=2, default=str).encode("utf-8")
            return self.responder(200, cuerpo, "application/json; charset=utf-8",
                                  extra={"Content-Disposition": 'attachment; filename="sempresa-mis-datos.json"'})

        # ---- la empresa ----
        if ruta == "/api/inicio" and metodo == "GET":
            return self.json(200, app.inicio(yo))
        if ruta == "/api/vistas" and metodo == "POST":
            return self.json(200, app.vistas(yo, datos))
        if ruta == "/api/tarjeta" and metodo == "PUT":
            return self.json(200, app.guardar(yo, datos))
        if ruta == "/api/accion" and metodo == "POST":
            return self.json(200, app.accion(yo, datos))
        if ruta == "/api/ejemplo" and metodo == "POST":
            return self.json(200, app.cargar_ejemplo(yo))
        if ruta == "/api/vaciar" and metodo == "POST":
            return self.json(200, app.vaciar(yo, datos))
        m = re.fullmatch(r"/api/documentos/(\d{1,12})/pdf", ruta)
        if m and metodo == "GET":
            return self.fichero(*app.pdf(yo, int(m[1])), "application/pdf")
        m = re.fullmatch(r"/api/mensajes/(\d{1,12})/excel/(\d{1,2})", ruta)
        if m and metodo == "GET":
            return self.fichero(*app.excel(yo, int(m[1]), int(m[2])), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        m = re.fullmatch(r"/api/mensajes/(\d{1,12})/deshacer", ruta)
        if m and metodo == "POST":
            return self.json(200, app.deshacer(yo, int(m[1])))

        # ---- conversaciones ----
        if ruta == "/api/conversaciones" and metodo == "GET":
            return self.json(200, app.conversaciones(yo))
        m = re.fullmatch(r"/api/conversaciones/(\d{1,12})", ruta)
        if m and metodo == "GET":
            return self.json(200, app.conversacion(yo, int(m[1])))
        if m and metodo == "PUT":
            return self.json(200, app.renombrar(yo, int(m[1]), datos))
        if m and metodo == "DELETE":
            return self.json(200, app.borrar_conversacion(yo, int(m[1])))
        if ruta == "/api/precalentar" and metodo == "POST":
            return self.json(200, app.precalentar())
        if ruta == "/api/chat" and metodo == "POST":
            if not app.limite_mensajes.permitir(f"u{yo['id']}"):
                raise ErrorApi(429, "Has mandado muchos mensajes seguidos. Prueba dentro de un rato.")
            return self.flujo(lambda al_evento: app.enviar(yo, datos, al_evento))

        raise ErrorApi(404, "Esa dirección de la API no existe.")

    def fichero(self, datos, nombre, tipo):
        self.responder(200, datos, tipo, extra={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(nombre)}"})

    def estatico(self, ruta):
        if ruta in ("/", ""):
            ruta = "/index.html"
        partes = [p for p in ruta.split("/") if p]
        destino = None
        if partes and not any(p in ("..", ".") or "\\" in p for p in partes):
            destino = (WEB / Path(*partes)).resolve()
        try:
            valido = destino is not None and WEB in destino.parents and destino.is_file() and destino.relative_to(WEB).parts[0] in ESTATICOS
        except (OSError, ValueError):      # nombres imposibles de los robots que rastrean
            valido = False
        if not valido:
            pagina = WEB / "404.html"
            return self.responder(404, pagina.read_bytes() if pagina.exists() else b"No encontrado", "text/html; charset=utf-8")
        tipo = mimetypes.guess_type(destino.name)[0] or "application/octet-stream"
        if tipo.startswith("text/") or tipo == "image/svg+xml":
            tipo += "; charset=utf-8"
        cache = "public, max-age=604800" if partes[0] in ("fuentes",) else "no-cache"
        self.responder(200, destino.read_bytes(), tipo, cache=cache)


def crear_servidor(dir_datos, host="127.0.0.1", puerto=8121, publico=False):
    Path(dir_datos).mkdir(parents=True, exist_ok=True)
    bd = BaseDatos(dir_datos)
    bd.preparar()
    app = Sempresa(bd, iteraciones=ITERACIONES)
    manejador = type("ManejadorSempresa", (Manejador,), {"app": app, "publico": publico})
    servidor = ThreadingHTTPServer((host, puerto), manejador)
    servidor.daemon_threads = True
    return servidor, app, bd


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--puerto", type=int, default=8121)
    parser.add_argument("--datos", default=str(RAIZ / "datos"), help="carpeta de datos (la base SBD y sus copias)")
    parser.add_argument("--publico", action="store_true", help="detrás de un proxy con HTTPS: cookies Secure y X-Forwarded-For")
    parser.add_argument("--sin-registro", action="store_true", help="no deja crear cuentas nuevas desde la web")
    parser.add_argument("--sin-copias", action="store_true", help="no hace la copia diaria de la base")
    args = parser.parse_args()

    servidor, app, bd = crear_servidor(args.datos, args.host, args.puerto, args.publico)
    app.registro = not args.sin_registro
    parar = threading.Event()

    def copias():
        while not parar.is_set():
            try:
                bd.copia_diaria(14)
            except Exception as err:  # noqa: BLE001
                print(f"No se pudo hacer la copia diaria: {err}", file=sys.stderr, flush=True)
            parar.wait(6 * 3600)

    if not args.sin_copias:
        threading.Thread(target=copias, daemon=True).start()

    def al_parar(*_):
        parar.set()
        threading.Thread(target=servidor.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, al_parar)
    signal.signal(signal.SIGINT, al_parar)
    print(f"sempresa en http://{args.host}:{args.puerto} · {bd.descripcion}", flush=True)
    try:
        servidor.serve_forever()
    finally:
        bd.cerrar()


if __name__ == "__main__":
    main()
