"""Cuentas cifradas: registro, acceso, recuperación y baja. Lo demás hereda de aquí."""

import re
import threading
import time
import unicodedata
from collections import defaultdict, deque
from contextlib import contextmanager
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from . import cifrado, seguridad
from .cifrado import ClaveIncorrecta

ZONA = ZoneInfo("Europe/Madrid")
DURACION_SESION = timedelta(days=30)
CORREO = re.compile(r"^[^@\s]{1,64}@[^@\s.]+(\.[^@\s.]+)+$")


def ahora():
    return datetime.now(ZONA).strftime("%Y-%m-%d %H:%M:%S")


def normalizar_correo(texto):
    return unicodedata.normalize("NFC", str(texto or "")).strip().lower()


class ErrorApi(Exception):
    def __init__(self, estado, mensaje, campo=None):
        super().__init__(mensaje)
        self.estado, self.mensaje, self.campo = estado, mensaje, campo



class Limitador:
    def __init__(self, maximo, segundos):
        self.maximo, self.segundos = maximo, segundos
        self._golpes = defaultdict(deque)
        self._cerrojo = threading.Lock()

    def permitir(self, clave, anotar=True):
        limite = time.monotonic() - self.segundos
        with self._cerrojo:
            cola = self._golpes[clave]
            while cola and cola[0] < limite:
                cola.popleft()
            if len(cola) >= self.maximo:
                return False
            if anotar:
                cola.append(time.monotonic())
            return True

    def anotar(self, clave):
        with self._cerrojo:
            self._golpes[clave].append(time.monotonic())


class Turno:
    """El 7b atiende una cosa cada vez (lo comparten varias apps del servidor). Quien espera recibe
    su puesto en la cola."""

    def __init__(self):
        self._cond = threading.Condition()
        self._cola = []
        self._ocupado = False

    def libre(self, maximo):
        """Espera a que no haya nadie generando (o a que pasen `maximo` segundos), sin coger el turno."""
        with self._cond:
            return self._cond.wait_for(lambda: not self._ocupado, maximo)

    @contextmanager
    def esperar(self, al_evento=None):
        with self._cond:
            billete = object()
            self._cola.append(billete)
            try:
                puesto = None
                while self._ocupado or self._cola[0] is not billete:
                    nuevo = self._cola.index(billete) + (1 if self._ocupado else 0)
                    if nuevo != puesto and al_evento:
                        puesto = nuevo
                        al_evento({"tipo": "cola", "puesto": nuevo})
                    self._cond.wait(3)
            finally:
                self._cola.remove(billete)
                self._cond.notify_all()
            self._ocupado = True
        try:
            yield
        finally:
            with self._cond:
                self._ocupado = False
                self._cond.notify_all()


def entero(valor, nombre="El número"):
    try:
        return int(valor)
    except (TypeError, ValueError):
        raise ErrorApi(400, f"{nombre} no es válido.") from None


class Cuentas:
    def __init__(self, bd, iteraciones=None):
        self.bd = bd
        self.iteraciones = iteraciones
        self.registro = True
        self.limite_acceso = Limitador(10, 600)
        self.limite_registro = Limitador(5, 3600)
        self.limite_rescate = Limitador(5, 3600)

    @staticmethod
    def _lugar(correo, uso):
        return f"usuario:{correo}:{uso}"

    def usuario_de(self, token):
        """La persona de la sesión, con su clave de datos abierta en `_clave` (nunca sale de aquí)."""
        if not token:
            return None
        with self.bd.conexion() as con:
            fila = con.una(
                """buscar sesiones como s unir usuarios como u en u.id = s.usuario_id
                   donde s.token_hash = ? y s.expira_en > ?
                   mostrar u.id como id, u.correo como correo, u.nombre como nombre,
                           s.clave como clave""",
                [seguridad.huella_token(token), ahora()])
        if not fila:
            return None
        try:
            clave = cifrado.abrir_con_token(fila.pop("clave"), token, fila["id"])
        except ClaveIncorrecta:
            return None
        fila["_clave"] = clave
        return fila

    @staticmethod
    def publico(yo):
        return {k: v for k, v in yo.items() if not k.startswith("_")} if yo else None

    def _abrir_sesion(self, con, uid, clave):
        token = seguridad.nuevo_token()
        limite = (datetime.now(ZONA) + DURACION_SESION).strftime("%Y-%m-%d %H:%M:%S")
        con.ejecutar("borrar de sesiones donde expira_en < ?", [ahora()])
        con.ejecutar("insertar en sesiones { token_hash: ?, usuario_id: ?, clave: ?, expira_en: ? }",
                     [seguridad.huella_token(token), uid, cifrado.envolver_con_token(clave, token, uid), limite])
        con.ejecutar("actualizar usuarios poner ultimo_acceso = ? donde id = ?", [ahora(), uid])
        return token

    @staticmethod
    def _comprobar_contrasena_nueva(contrasena, campo="contrasena"):
        if len(contrasena) < 8:
            raise ErrorApi(400, "La contraseña necesita 8 caracteres como mínimo.", campo)
        if len(contrasena) > 200:
            raise ErrorApi(400, "La contraseña es demasiado larga.", campo)

    def registrar(self, datos):
        """Devuelve (token, clave de recuperación). La clave de recuperación solo se ve esta vez."""
        if not self.registro:
            raise ErrorApi(403, "Ahora mismo no se pueden crear cuentas nuevas.")
        correo = normalizar_correo(datos.get("correo"))
        nombre = re.sub(r"\s+", " ", str(datos.get("nombre") or "")).strip()
        contrasena = str(datos.get("contrasena") or "")
        if not nombre:
            raise ErrorApi(400, "Dime cómo te llamas.", "nombre")
        if len(nombre) > 80:
            raise ErrorApi(400, "El nombre es demasiado largo (80 caracteres como mucho).", "nombre")
        if len(correo) > 120 or not CORREO.match(correo):
            raise ErrorApi(400, "Ese correo no parece válido: falta la @ o el dominio.", "correo")
        self._comprobar_contrasena_nueva(contrasena)
        clave = cifrado.nueva_clave()
        rescate = cifrado.nueva_clave_rescate()
        resumen = seguridad.cifrar_contrasena(contrasena, self.iteraciones)
        envuelta = cifrado.envolver_con_secreto(clave, contrasena, self._lugar(correo, "contrasena"), self.iteraciones)
        envuelta_rescate = cifrado.envolver_con_secreto(clave, rescate, self._lugar(correo, "rescate"), self.iteraciones)
        with self.bd.conexion("registro") as con:
            with con.transaccion():
                if con.una("buscar usuarios donde correo = ? mostrar id", [correo]):
                    raise ErrorApi(409, "Ya hay una cuenta con ese correo. Entra con tu contraseña.", "correo")
                uid = con.ejecutar(
                    """insertar en usuarios { correo: ?, nombre: ?, hash_contrasena: ?, clave_contrasena: ?,
                       clave_rescate: ?, creado_en: ? } devolver id""",
                    [correo, nombre, resumen, envuelta, envuelta_rescate, ahora()]).scalar()
                return self._abrir_sesion(con, uid, clave), rescate

    def entrar(self, datos):
        correo = normalizar_correo(datos.get("correo"))
        contrasena = str(datos.get("contrasena") or "")
        with self.bd.conexion("acceso") as con:
            fila = con.una("buscar usuarios donde correo = ? mostrar id, hash_contrasena, clave_contrasena", [correo])
            ok = seguridad.comprobar_contrasena(contrasena, fila["hash_contrasena"] if fila else seguridad.hash_senuelo())
            if not fila or not ok:
                raise ErrorApi(401, "El correo o la contraseña no coinciden.")
            try:
                clave = cifrado.abrir_con_secreto(fila["clave_contrasena"], contrasena, self._lugar(correo, "contrasena"))
            except ClaveIncorrecta:
                raise ErrorApi(500, "No se ha podido abrir tu cuenta. No se ha cambiado nada.") from None
            with con.transaccion():
                return self._abrir_sesion(con, fila["id"], clave)

    def recuperar(self, datos):
        """Contraseña olvidada: con la clave de recuperación se pone una nueva y se cierran las demás sesiones."""
        correo = normalizar_correo(datos.get("correo"))
        rescate = cifrado.normalizar_rescate(datos.get("rescate"))
        nueva = str(datos.get("nueva") or "")
        self._comprobar_contrasena_nueva(nueva, "nueva")
        with self.bd.conexion("recuperar") as con:
            fila = con.una("buscar usuarios donde correo = ? mostrar id, clave_rescate", [correo])
            try:
                if not fila:
                    raise ClaveIncorrecta()
                clave = cifrado.abrir_con_secreto(fila["clave_rescate"], rescate, self._lugar(correo, "rescate"))
            except ClaveIncorrecta:
                raise ErrorApi(401, "El correo o la clave de recuperación no coinciden.", "rescate") from None
            with con.transaccion():
                con.ejecutar("actualizar usuarios poner hash_contrasena = ?, clave_contrasena = ? donde id = ?",
                             [seguridad.cifrar_contrasena(nueva, self.iteraciones),
                              cifrado.envolver_con_secreto(clave, nueva, self._lugar(correo, "contrasena"), self.iteraciones),
                              fila["id"]])
                con.ejecutar("borrar de sesiones donde usuario_id = ?", [fila["id"]])
                return self._abrir_sesion(con, fila["id"], clave)

    def salir(self, token):
        if token:
            with self.bd.conexion() as con:
                con.ejecutar("borrar de sesiones donde token_hash = ?", [seguridad.huella_token(token)])

    def _comprobar(self, con, yo, contrasena, campo="contrasena", mensaje="La contraseña no es correcta."):
        resumen = con.valor("buscar usuarios donde id = ? mostrar hash_contrasena", [yo["id"]])
        if not seguridad.comprobar_contrasena(str(contrasena or ""), resumen):
            raise ErrorApi(401, mensaje, campo)

    def cambiar_cuenta(self, yo, datos, token=None):
        resultado = {"ok": True}
        with self.bd.conexion("cuenta") as con:
            if "nombre" in datos:
                nombre = re.sub(r"\s+", " ", str(datos.get("nombre") or "")).strip()
                if not nombre or len(nombre) > 80:
                    raise ErrorApi(400, "El nombre lleva de 1 a 80 caracteres.", "nombre")
                con.ejecutar("actualizar usuarios poner nombre = ? donde id = ?", [nombre, yo["id"]])
            if datos.get("nueva"):
                self._comprobar(con, yo, datos.get("actual"), "actual", "La contraseña actual no es correcta.")
                nueva = str(datos["nueva"])
                self._comprobar_contrasena_nueva(nueva, "nueva")
                with con.transaccion():
                    con.ejecutar("actualizar usuarios poner hash_contrasena = ?, clave_contrasena = ? donde id = ?",
                                 [seguridad.cifrar_contrasena(nueva, self.iteraciones),
                                  cifrado.envolver_con_secreto(yo["_clave"], nueva, self._lugar(yo["correo"], "contrasena"),
                                                               self.iteraciones), yo["id"]])
                    # las demás sesiones se cierran: quien tuviera la contraseña vieja ya no sigue dentro
                    con.ejecutar("borrar de sesiones donde usuario_id = ? y token_hash != ?",
                                 [yo["id"], seguridad.huella_token(token or "")])
            if datos.get("rescate_nueva"):
                self._comprobar(con, yo, datos.get("actual"), "actual", "La contraseña actual no es correcta.")
                rescate = cifrado.nueva_clave_rescate()
                con.ejecutar("actualizar usuarios poner clave_rescate = ? donde id = ?",
                             [cifrado.envolver_con_secreto(yo["_clave"], rescate, self._lugar(yo["correo"], "rescate"),
                                                           self.iteraciones), yo["id"]])
                resultado["rescate"] = rescate
        return resultado

    def borrar_cuenta(self, yo, datos):
        with self.bd.conexion("baja") as con:
            self._comprobar(con, yo, datos.get("contrasena"), mensaje="La contraseña no es correcta: no se ha borrado nada.")
            with con.transaccion():
                con.ejecutar("borrar de usuarios donde id = ?", [yo["id"]])
        return {"borrada": True}
