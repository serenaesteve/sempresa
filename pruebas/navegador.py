"""Recorrido en el navegador con el Ollama de mentira: python pruebas/navegador.py <carpeta de capturas> escritorio|movil"""

import subprocess
import sys
import tempfile
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

RAIZ = Path(__file__).resolve().parent.parent
CAPTURAS, MODO = Path(sys.argv[1]), sys.argv[2]
CAPTURAS.mkdir(parents=True, exist_ok=True)
P = 9930 if MODO == "escritorio" else 9940
entorno = {"PATH": "/usr/bin:/bin", "SEMPRESA_OLLAMA": f"http://127.0.0.1:{P + 1}", "SEMPRESA_ITERACIONES": "1000", "SEMPRESA_SILENCIO": "1"}
datos = tempfile.TemporaryDirectory()
procesos = [subprocess.Popen(["/usr/bin/python3", str(RAIZ / "pruebas/ollama_falso.py"), str(P + 1)]),
            subprocess.Popen(["/usr/bin/python3", str(RAIZ / "servidor.py"), "--puerto", str(P), "--datos", datos.name, "--sin-copias"], env=entorno)]
time.sleep(1.2)
errores = []

try:
    with sync_playwright() as pw:
        nav = pw.chromium.launch()
        ctx = nav.new_context(viewport={"width": 1280, "height": 860} if MODO == "escritorio" else {"width": 390, "height": 844},
                              color_scheme="light" if MODO == "escritorio" else "dark", has_touch=MODO == "movil", accept_downloads=True)
        p = ctx.new_page()
        p.set_default_timeout(8000)
        p.on("pageerror", lambda e: errores.append(str(e)))
        p.on("console", lambda m: errores.append(m.text) if m.type == "error" and "status of 40" not in m.text else None)

        def foto(nombre):
            p.wait_for_timeout(350)
            p.screenshot(path=str(CAPTURAS / f"{MODO}-{nombre}.png"))
            assert p.evaluate("document.documentElement.scrollWidth <= innerWidth"), f"se sale por la derecha en {nombre}"

        def decir(t):
            n = p.locator(".msg-suyo .acciones-msg").count()
            p.fill("#texto", t)
            p.press("#texto", "Enter")
            p.wait_for_function("n => document.querySelectorAll('.msg-suyo .acciones-msg').length > n", arg=n)

        ultima = ".msg-suyo:last-child"
        p.goto(f"http://127.0.0.1:{P}/")
        p.wait_for_selector("#form-entrar h1")
        foto("01-entrar")
        p.click("#ir-registro")
        p.fill("#form-registro [name=nombre]", "Lola Vidal")
        p.fill("#form-registro [name=correo]", "lola@ejemplo.com")
        p.fill("#form-registro [name=contrasena]", "secreta123")
        p.click("#form-registro [type=submit]")
        p.check("#rescate-guardada")
        p.click("#rescate-listo")
        p.wait_for_selector("#ideas button")
        foto("02-vacia")
        p.click("#ideas .boton-principal")
        p.wait_for_selector("#ideas .pastilla")
        foto("03-inicio")
        decir("Factura a Café La Marina 3 kilos de café Colombia y 2 horas de formación a 45 €")
        foto("04-factura")
        p.fill(f"{ultima} .linea .cantidad >> nth=1", "5")
        p.locator(f"{ultima} .linea .cantidad").nth(1).press("Tab")
        p.wait_for_function("() => document.querySelector('.msg-suyo:last-child .total dd').textContent.includes('334,62')")
        p.click(f"{ultima} .pie .boton-principal")
        p.click("#confirmar-si")
        p.wait_for_selector(f"{ultima} .etiqueta.ojo")
        foto("05-emitida")
        with p.expect_download() as d:
            p.click(f"{ultima} .pie a")
        d.value.save_as(CAPTURAS / f"{MODO}-factura.pdf")
        decir("¿Cómo va el mes?")
        decir("ventas mes a mes")
        p.wait_for_selector(".lienzo path.ventas")
        p.locator(".mes").nth(3).hover()
        foto("06-cuentas")
        decir("¿Quién me debe dinero?")
        p.click(f"{ultima} .abrir-fila >> nth=0")
        p.wait_for_selector(f"{ultima} .abierta .doc")
        foto("07-tabla")
        decir("cóbrala")
        assert p.locator(f"{ultima} .etiqueta.bien").count() == 1
        p.wait_for_function("() => document.querySelectorAll('.abierta .etiqueta.bien').length === 1")      # la tarjeta de arriba también se entera
        p.click(f"{ultima} .deshacer")
        p.wait_for_selector(f"{ultima} .nota-deshecho")
        decir("productos")
        decir("ficha de Hotel Miralta")
        foto("08-ficha")
        p.click(f"{ultima} [title=Editar]")
        p.fill(f"{ultima} [name=nif]", "B123")
        p.click(f"{ultima} [type=submit]")
        p.wait_for_selector(f"{ultima} [name=nif][aria-invalid]")
        foto("09-editar")
        decir("lo más vendido")
        decir("equipo")
        foto("10-equipo")
        decir("factura a Lucía 2 cafés")
        foto("11-elegir")
        p.click(f"{ultima} .pastilla >> nth=0")
        p.wait_for_selector(f"{ultima} .doc.editable")
        decir("¿Qué me aconsejas para vender a hoteles?")
        decir("recordatorio de pago para Coworking Nave 9")
        foto("12-charla")
        p.reload()
        p.wait_for_selector(".msg-suyo .doc")
        foto("13-recargada")
        if MODO == "movil":
            p.click("#abrir-lateral")
            p.wait_for_timeout(400)
        foto("14-lista")
        p.click("#abrir-menu")
        p.click(".menu button:has-text('Ajustes')")
        foto("15-ajustes")
        p.click("#hoja-cuenta [data-cerrar]")
        p.set_viewport_size({"width": 360, "height": 740} if MODO == "movil" else {"width": 1024, "height": 768})
        foto("16-otro-ancho")
        nav.close()
    print(MODO, "ERRORES:", errores or "ninguno")
finally:
    for x in procesos:
        x.terminate()
        x.wait()
    datos.cleanup()
