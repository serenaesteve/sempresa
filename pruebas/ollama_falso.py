"""Un Ollama de mentira para probar sin gastar el servidor."""

import json
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

GUION = [("soltado el dinero", {"accion": "cobro", "nombre": "nave 9", "lineas": [], "importe": 0}),
         ("se me fueron 38", {"accion": "gasto", "nombre": "parking", "lineas": [], "importe": 38}),
         # el modelo se inventa el nombre y el precio: el código tiene que quitarlos
         ("montamos el escaparate", {"accion": "factura", "nombre": "Iberdrola", "lineas": [{"concepto": "escaparate", "cantidad": 7, "precio": 999}], "importe": 0})]
CHARLA = "Ofrece una **cata gratuita** en el hotel.\n\n- Lleva dos cafés distintos\n- Deja una tarifa por escrito"


class Falso(BaseHTTPRequestHandler):
    pausa = 0.0

    def log_message(self, *a):
        pass

    def do_POST(self):
        pet = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        ultimo = pet["messages"][-1]["content"].lower()
        crudo = CHARLA if "presume" not in ultimo else "Ya he creado la factura."
        if pet.get("format"):
            crudo = json.dumps(next((o for t, o in GUION if t in ultimo), {"accion": "charla", "nombre": "", "lineas": [], "importe": 0}))
        self.send_response(200)
        self.end_headers()
        try:
            for i in range(0, len(crudo), 6):
                self.wfile.write(json.dumps({"message": {"content": crudo[i:i + 6]}}).encode() + b"\n")
                self.wfile.flush()
                time.sleep(self.pausa)
            self.wfile.write(json.dumps({"message": {"content": ""}, "done": True}).encode() + b"\n")
        except OSError:
            pass


def arrancar(puerto=0, pausa=0.0):
    return ThreadingHTTPServer(("127.0.0.1", puerto), type("F", (Falso,), {"pausa": pausa}))


if __name__ == "__main__":
    arrancar(int(sys.argv[1]), 0.02).serve_forever()
