// sempresa: el acceso, la lista de conversaciones, el chat y los ajustes.

import { $, h, api, flujo, md, aviso, confirmar, grupoDia, icono, ICONOS, errorEnFormulario, limpiarFormulario } from "./util.js";
import { tarjeta, conectar, refrescar } from "./tarjetas.js";

const estado = {
  yo: null,
  conversaciones: [],
  actual: null,          // {id, titulo}
  enviando: false,
  foco: {},              // lo último que se ha abierto en una tabla: «cóbrala» se refiere a eso
};
const escritorio = matchMedia("(min-width: 901px)");

// ── tema ──────────────────────────────────────────────────────────────

function ponerTema(t) {
  if (t === "claro" || t === "oscuro") document.documentElement.dataset.tema = t;
  else delete document.documentElement.dataset.tema;
  localStorage.setItem("sempresa-tema", t);
}
ponerTema(localStorage.getItem("sempresa-tema") || "sistema");

// ── arranque ──────────────────────────────────────────────────────────

async function arrancar() {
  let r;
  try {
    r = await api("GET", "/api/yo");
    $("#arranque")?.remove();
  } catch (err) {
    document.body.replaceChildren(h("main.vacio", null, h("p", null, err.message),
      h("button.boton.boton-principal", { type: "button", onclick: () => location.reload() }, "Volver a intentarlo")));
    return;
  }
  if (r.usuario) return entrarEnApp(r.usuario);
  mostrarAcceso(r.registro);
}

document.addEventListener("sempresa:sesion-perdida", () => {
  if (!estado.yo) return;
  estado.yo = null;
  $("#app").hidden = true;
  mostrarAcceso(true);
  aviso("Tu sesión ha caducado. Vuelve a entrar.");
});

// ── acceso ────────────────────────────────────────────────────────────

function mostrarAcceso(registro) {
  $("#acceso").hidden = false;
  $("#cambio-registro").hidden = !registro;
  mostrarForm("entrar");
  document.title = "sempresa · Tu empresa, en un chat";
}

function mostrarForm(cual) {
  for (const f of ["entrar", "registro", "recuperar"]) $(`#form-${f}`).hidden = f !== cual;
  const form = $(`#form-${cual}`);
  limpiarFormulario(form);
  if (cual === "recuperar") form.elements.correo.value = $("#form-entrar").elements.correo.value;
  form.querySelector("input")?.focus();
}
$("#ir-registro").addEventListener("click", () => mostrarForm("registro"));
$("#ir-recuperar").addEventListener("click", () => mostrarForm("recuperar"));
document.querySelectorAll("[data-ir-entrar]").forEach((b) => b.addEventListener("click", () => mostrarForm("entrar")));

function enviarFormulario(form, ruta, campos, despues) {
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    limpiarFormulario(form);
    const boton = form.querySelector("[type=submit]");
    const datos = Object.fromEntries(campos.map((c) => [c, form.elements[c].value]));
    boton.disabled = true;
    try {
      despues(await api("POST", ruta, datos));
    } catch (err) {
      errorEnFormulario(form, err);
    } finally {
      boton.disabled = false;
    }
  });
}
enviarFormulario($("#form-entrar"), "/api/entrar", ["correo", "contrasena"], () => arrancar());
enviarFormulario($("#form-recuperar"), "/api/recuperar", ["correo", "rescate", "nueva"], () => {
  aviso("Contraseña cambiada. Ya estás dentro.");
  arrancar();
});
enviarFormulario($("#form-registro"), "/api/registro", ["nombre", "correo", "contrasena"], async (r) => {
  await enseñarClaveRescate(r.rescate);
  arrancar();
});

function enseñarClaveRescate(clave) {
  const d = $("#modal-rescate");
  $("#clave-rescate").textContent = clave;
  $("#rescate-guardada").checked = false;
  $("#rescate-listo").disabled = true;
  d.showModal();
  return new Promise((ok) => d.addEventListener("close", ok, { once: true }));
}
$("#modal-rescate").addEventListener("cancel", (e) => { if ($("#rescate-listo").disabled) e.preventDefault(); });
$("#rescate-guardada").addEventListener("change", (e) => { $("#rescate-listo").disabled = !e.target.checked; });
$("#rescate-listo").addEventListener("click", () => $("#modal-rescate").close());
$("#copiar-rescate").addEventListener("click", async () => {
  try { await navigator.clipboard.writeText($("#clave-rescate").textContent); aviso("Clave copiada."); }
  catch { aviso("No se ha podido copiar: selecciónala y cópiala a mano."); }
});
$("#descargar-rescate").addEventListener("click", () => {
  const texto = `sempresa · clave de recuperación\n\nCuenta: ${estado.yo?.correo || $("#form-registro").elements.correo.value}\nClave: ${$("#clave-rescate").textContent}\n\nCon ella puedes poner una contraseña nueva si olvidas la tuya. Guárdala fuera del ordenador si puedes.\n`;
  const a = h("a", { href: URL.createObjectURL(new Blob([texto], { type: "text/plain" })), download: "sempresa-clave-de-recuperacion.txt" });
  a.click();
  URL.revokeObjectURL(a.href);
});

// ── la app ────────────────────────────────────────────────────────────

async function entrarEnApp(yo) {
  estado.yo = yo;
  $("#acceso").hidden = true;
  $("#app").hidden = false;
  pintarCuenta();
  $("#app").classList.toggle("plegada", localStorage.getItem("sempresa-lateral") === "plegada");
  await cargarConversaciones().catch((e) => aviso(e.message));
  pintarLista();
  const id = Number(new URLSearchParams(location.hash.slice(1)).get("c"));
  if (id && estado.conversaciones.some((c) => c.id === id)) abrirConversacion(id);
  else nuevaConversacion();
  api("POST", "/api/precalentar").catch(() => {});
}

function iniciales(nombre) {
  return nombre.split(/\s+/).filter(Boolean).slice(0, 2).map((p) => p[0].toUpperCase()).join("") || "·";
}
function pintarCuenta() {
  $("#avatar").textContent = iniciales(estado.yo.nombre);
  $("#nombre-cuenta").textContent = estado.yo.nombre;
}

// ── barra lateral ─────────────────────────────────────────────────────

function abrirLateral() {
  if (escritorio.matches) {
    $("#app").classList.remove("plegada");
    localStorage.removeItem("sempresa-lateral");
  } else {
    $("#app").classList.add("lateral-abierta");
    $("#velo").hidden = false;
    $("#lateral").querySelector("button")?.focus();
  }
}
function cerrarLateral() {
  if (escritorio.matches) {
    $("#app").classList.add("plegada");
    localStorage.setItem("sempresa-lateral", "plegada");
  } else {
    $("#app").classList.remove("lateral-abierta");
    $("#velo").hidden = true;
  }
}
const cerrarCajon = () => { if (!escritorio.matches) cerrarLateral(); };
$("#abrir-lateral").addEventListener("click", abrirLateral);
$("#cerrar-lateral").addEventListener("click", cerrarLateral);
$("#velo").addEventListener("click", cerrarLateral);
escritorio.addEventListener("change", () => { $("#app").classList.remove("lateral-abierta"); $("#velo").hidden = true; });

async function cargarConversaciones() {
  estado.conversaciones = await api("GET", "/api/conversaciones");
}

function pintarLista() {
  const caja = $("#lista-conv");
  if (!estado.conversaciones.length) {
    caja.replaceChildren(h("p.lateral-vacia", null, "Tus conversaciones aparecerán aquí."));
    return;
  }
  const partes = [];
  let grupo = null;
  let lista = null;
  for (const c of estado.conversaciones) {
    const g = grupoDia(c.cambiado_en);
    if (g !== grupo) {
      grupo = g;
      lista = h("ul.lista-conv");
      partes.push(h("p.dia", null, g), lista);
    }
    lista.append(h(`li.conv${estado.actual?.id === c.id ? ".actual" : ""}`, { dataset: { id: c.id } },
      h("button.abrir", { type: "button", "aria-current": estado.actual?.id === c.id ? "page" : null,
        onclick: () => { cerrarCajon(); abrirConversacion(c.id); } },
        h("span", null, c.titulo)),
      h("button.boton-icono.mas", { type: "button", "aria-label": `Opciones de «${c.titulo}»`, "aria-haspopup": "menu",
        onclick: (e) => menuConversacion(e.currentTarget, c) }, icono(ICONOS.mas))));
  }
  caja.replaceChildren(...partes);
}

function menuConversacion(boton, c) {
  abrirMenu(boton, [
    { texto: "Cambiar el nombre", icono: ICONOS.lapiz, hacer: () => renombrar(c) },
    { texto: "Borrar", icono: ICONOS.papelera, peligro: true, hacer: async () => {
      const ok = await confirmar({ titulo: "¿Borrar esta conversación?",
        texto: `Se borra «${c.titulo}» con sus mensajes. Las facturas, los clientes y lo demás que hiciste en ella siguen en tu empresa.`, boton: "Borrar" });
      if (!ok) return;
      try {
        await api("DELETE", `/api/conversaciones/${c.id}`);
        estado.conversaciones = estado.conversaciones.filter((x) => x.id !== c.id);
        if (estado.actual?.id === c.id) nuevaConversacion();
        pintarLista();
      } catch (err) { aviso(err.message); }
    } },
  ]);
}

function renombrar(c) {
  const li = $(`#lista-conv .conv[data-id="${c.id}"]`);
  const entrada = h("input.entrada", { value: c.titulo, maxlength: 120, "aria-label": "Nombre de la conversación" });
  let hecho = false;
  const guardar = async () => {
    if (hecho) return;
    hecho = true;
    if (entrada.value.trim() && entrada.value.trim() !== c.titulo) {
      try {
        const r = await api("PUT", `/api/conversaciones/${c.id}`, { titulo: entrada.value });
        c.titulo = r.titulo;
        if (estado.actual?.id === c.id) ponerTitulo(r.titulo);
      } catch (err) { aviso(err.message); }
    }
    pintarLista();
  };
  const form = h("form", { onsubmit: (e) => { e.preventDefault(); guardar(); } }, entrada);
  entrada.addEventListener("keydown", (e) => { if (e.key === "Escape") { e.preventDefault(); hecho = true; pintarLista(); } });
  entrada.addEventListener("blur", guardar);
  li?.replaceChildren(form);
  entrada.focus();
  entrada.select();
}

function marcarActual() {
  document.querySelectorAll("#lista-conv .conv").forEach((li) => {
    const si = Number(li.dataset.id) === estado.actual?.id;
    li.classList.toggle("actual", si);
    const abrir = li.querySelector(".abrir");
    if (si) abrir?.setAttribute("aria-current", "page"); else abrir?.removeAttribute("aria-current");
  });
}

$("#nueva-conversacion").addEventListener("click", () => { cerrarCajon(); nuevaConversacion(); });
$("#nueva-barra").addEventListener("click", nuevaConversacion);
$("#ir-inicio").addEventListener("click", (e) => { e.preventDefault(); cerrarCajon(); nuevaConversacion(); });

// ── el hilo ───────────────────────────────────────────────────────────

const hilo = () => $("#hilo");
function bajar() { $("#contenido").scrollTop = $("#contenido").scrollHeight; }
function ponerTitulo(t) {
  $("#titulo-conv").textContent = t || "sempresa";
  document.title = t ? `${t} · sempresa` : "sempresa";
}
function ponerVacia(si) { $("#principal").classList.toggle("vacia", si); }

const EJEMPLOS = ["¿Cómo va el mes?", "Factura para…", "¿Quién me debe dinero?", "¿Qué hay que reponer?", "Ventas mes a mes"];
const PLANTILLAS = [
  ["Factura", "Factura a "], ["Presupuesto", "Presupuesto para "], ["Gasto", "He pagado 45 € de "], ["Producto nuevo", "Nuevo producto "],
  ["Cliente nuevo", "Nuevo cliente "], ["Entrada de almacén", "Han llegado 20 "], ["Compra a proveedor", "Compra 10 "], ["Fichaje", " entra a las 9"],
  "-", ["Todo lo que puedo pedir", "Ayuda", true],
];

async function nuevaConversacion() {
  estado.actual = null;
  estado.foco = {};
  history.replaceState(null, "", location.pathname);
  ponerTitulo("");
  ponerVacia(true);
  marcarActual();
  const nombre = estado.yo.nombre.split(" ")[0];
  const sub = h("p");
  const ideas = $("#ideas");
  ideas.replaceChildren();
  hilo().replaceChildren(h("section.bienvenida", { "aria-labelledby": "saludo" }, h("h2#saludo", null, `¿Qué hacemos, ${nombre}?`), sub));
  $("#texto").focus();
  let i;
  try { i = await api("GET", "/api/inicio"); } catch { return; }
  if (estado.actual) return;
  if (i.vacia) {
    sub.textContent = "Empieza con lo tuyo, o prueba con una empresa inventada que ya tiene medio año de ventas.";
    ideas.replaceChildren(
      h("button.boton.boton-principal", { type: "button", onclick: cargarEjemplo }, "Probar con una empresa de ejemplo"),
      h("button.boton.boton-secundario", { type: "button", onclick: () => decir("Datos de mi empresa") }, "Rellenar los datos de la mía"));
    return;
  }
  if (i.empresa) sub.textContent = i.empresa;
  ideas.replaceChildren(...i.avisos.map((a) => h("button.pastilla.aviso-idea", { type: "button", onclick: () => decir(a.decir) }, a.t)),
    ...EJEMPLOS.slice(0, 5).filter((t) => !i.avisos.some((a) => a.decir === t)).map((t) => h("button.pastilla", { type: "button", onclick: () => (t.endsWith("…") ? escribir(t.slice(0, -1) + " ") : decir(t)) }, t)));
}

async function cargarEjemplo(e) {
  e.currentTarget.disabled = true;
  try {
    await api("POST", "/api/ejemplo");
    aviso("Lista. Es un tostadero de café inventado; puedes vaciarla en Ajustes.");
    nuevaConversacion();
  } catch (err) { aviso(err.message); }
}

// El hilo no es región viva (repetiría cada trozo del flujo): se anuncia la respuesta entera al acabar.
function anunciar(texto) {
  const zona = $("#anuncio");
  zona.textContent = "";
  requestAnimationFrame(() => { zona.textContent = texto; });
}

const burbujaMia = (texto) => h("article.msg.msg-yo", { "aria-label": "Tú" }, h("p.burbuja", null, texto));

/** Una respuesta: texto, tarjetas y lo que se puede hacer con ella. */
function burbujaSuya(m) {
  const texto = h("div.texto");
  if (m.texto) texto.append(md(m.texto));
  let n = 0;
  const caja = h("div.tarjetas", null, ...(m.tarjetas || []).map((t) => tarjeta(t, { mensaje: m.id, orden: t.tipo === "tabla" ? n++ : 0 })));
  const el = h(`article.msg.msg-suyo${m.deshecho ? ".deshecho" : ""}`, { "aria-label": "sempresa" }, texto, caja);
  if (m.sugerencias?.length) el.append(h("div.sugerencias", null, ...m.sugerencias.map((t) => h("button.pastilla", { type: "button", onclick: () => decir(t) }, t))));
  if (m.id) acciones(el, m);
  return el;
}

function acciones(el, m) {
  const copiar = h("button.boton-icono", { type: "button", "aria-label": "Copiar la respuesta", title: "Copiar", onclick: async () => {
    try {
      await navigator.clipboard.writeText(m.texto);
      copiar.replaceChildren(icono(ICONOS.hecho));
      setTimeout(() => copiar.replaceChildren(icono(ICONOS.copiar)), 1500);
    } catch { aviso("No se ha podido copiar."); }
  } }, icono(ICONOS.copiar));
  const barra = h("div.acciones-msg", null, copiar);
  if (m.deshacer) {
    const b = h("button.boton-icono.deshacer", { type: "button", onclick: async () => {
      b.disabled = true;
      try {
        await api("POST", `/api/mensajes/${m.id}/deshacer`);
        el.classList.add("deshecho");
        b.replaceWith(h("span.nota-deshecho", null, "Deshecho"));
        refrescar();
      } catch (err) { b.disabled = false; aviso(err.message); }
    } }, icono(ICONOS.deshacer), "Deshacer");
    barra.append(b);
  } else if (m.deshecho) barra.append(h("span.nota-deshecho", null, "Deshecho"));
  el.append(barra);
}

// ── escribir y enviar ─────────────────────────────────────────────────

const entrada = $("#texto");
function ajustar() {
  entrada.style.height = "auto";
  entrada.style.height = `${Math.min(entrada.scrollHeight, 220)}px`;
  $("#enviar").disabled = estado.enviando || !entrada.value.trim();
}
function escribir(texto) {
  entrada.value = texto;
  ajustar();
  entrada.focus();
  const hueco = texto.startsWith(" ") ? 0 : texto.length;
  entrada.setSelectionRange(hueco, hueco);
}
entrada.addEventListener("input", ajustar);
entrada.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); $("#redactor").requestSubmit(); }
});
$("#redactor").addEventListener("click", (e) => { if (e.target === e.currentTarget) entrada.focus(); });
$("#redactor").addEventListener("submit", (e) => {
  e.preventDefault();
  const texto = entrada.value.trim();
  if (!texto || estado.enviando) return;
  entrada.value = "";
  decir(texto);
});
$("#plantillas").addEventListener("click", (e) => abrirMenu(e.currentTarget, PLANTILLAS.map((p) => (p === "-" ? p
  : { texto: p[0], icono: p[2] ? ICONOS.documento : ICONOS.flecha, hacer: () => (p[2] ? decir(p[1]) : escribir(p[1])) }))));

async function decir(texto) {
  if (estado.enviando) return;
  estado.enviando = true;
  ajustar();
  if (!estado.actual) { hilo().replaceChildren(); ponerVacia(false); }
  hilo().querySelectorAll(".sugerencias").forEach((s) => s.remove());
  const cid = estado.actual?.id ?? null;
  const espera = h("p.estado", null, "Un momento");
  const provisional = h("article.msg.msg-suyo", { "aria-label": "sempresa" }, espera);
  hilo().append(burbujaMia(texto), provisional);
  bajar();
  let crudo = "", hecho = null, mio = true;
  const vivo = h("div.texto.cursor-texto");
  const sigue = () => mio && provisional.isConnected;
  try {
    await flujo("/api/chat", { texto, conversacion: cid, foco: estado.foco }, (ev) => {
      if (ev.tipo === "conversacion" && !cid) {
        if (!sigue()) return;
        estado.actual = { id: ev.id, titulo: texto.slice(0, 52) };
        history.replaceState(null, "", `#c=${ev.id}`);
      }
      if (!sigue()) return;
      const abajo = $("#contenido").scrollHeight - $("#contenido").scrollTop - $("#contenido").clientHeight < 120;
      if (ev.tipo === "cola") espera.textContent = ev.puesto > 1 ? `Hay ${ev.puesto} consultas por delante` : "Hay una consulta por delante";
      if (ev.tipo === "pensando") espera.textContent = ev.texto;
      if (ev.tipo === "texto") {
        crudo += ev.texto;
        if (!vivo.isConnected) provisional.replaceChildren(vivo);
        vivo.replaceChildren(md(crudo));
      }
      if (ev.tipo === "hecho") hecho = ev;
      if (ev.tipo === "error") throw new Error(ev.error);
      if (abajo) bajar();
    });
    if (!hecho) throw new Error("La respuesta se ha cortado. Vuelve a intentarlo.");
    if (sigue()) {
      const el = burbujaSuya({ ...hecho, id: hecho.mensaje });
      el.style.animation = "none";
      provisional.replaceWith(el);
      estado.foco = {};
      if (hecho.refrescar) refrescar();
      anunciar(hecho.texto);
      requestAnimationFrame(() => {
        // que se vea el principio de la respuesta, no el final de una tabla larga
        const c = $("#contenido"), arriba = el.previousElementSibling.offsetTop - 16;
        c.scrollTop = Math.min(c.scrollHeight, el.offsetHeight > c.clientHeight * .7 ? arriba : c.scrollHeight);
      });
    }
  } catch (err) {
    if (sigue()) {
      provisional.replaceChildren(h("p.error", { role: "alert" }, err.message),
        h("div.sugerencias", null, h("button.pastilla", { type: "button", onclick: () => { provisional.previousElementSibling?.remove(); provisional.remove(); decir(texto); } }, "Reintentar")));
    } else aviso(err.message);
  } finally {
    mio = false;
    estado.enviando = false;
    ajustar();
    await cargarConversaciones().catch(() => {});
    pintarLista();
    if (estado.actual) {
      const c = estado.conversaciones.find((x) => x.id === estado.actual.id);
      if (c) { estado.actual = c; ponerTitulo(c.titulo); }
    }
    if (escritorio.matches) entrada.focus();
  }
}
conectar({ decir, enfocar: (tipo, id) => { estado.foco[tipo] = id; } });

async function abrirConversacion(id) {
  let c;
  try { c = await api("GET", `/api/conversaciones/${id}`); } catch (err) { return aviso(err.message); }
  estado.actual = estado.conversaciones.find((x) => x.id === id) || { id, titulo: "" };
  estado.foco = {};
  history.replaceState(null, "", `#c=${id}`);
  ponerTitulo(estado.actual.titulo);
  ponerVacia(false);
  const nodos = c.mensajes.map((m) => (m.rol === "usuario" ? burbujaMia(m.texto) : burbujaSuya(m)));
  nodos.forEach((n) => (n.style.animation = "none"));
  hilo().replaceChildren(...nodos);
  marcarActual();
  bajar();
  if (escritorio.matches) entrada.focus();
}

// ── menús ─────────────────────────────────────────────────────────────

let menuAbierto = null;
function cerrarMenu() {
  menuAbierto?.ancla.setAttribute("aria-expanded", "false");
  menuAbierto?.menu.remove();
  menuAbierto = null;
}
function abrirMenu(ancla, opciones, cabeza) {
  cerrarMenu();
  const menu = h("div.menu", { role: "menu" }, cabeza || null, ...opciones.map((o) => o === "-" ? h("hr") :
    h(`button${o.peligro ? ".peligro" : ""}`, { type: "button", role: "menuitem", onclick: () => { cerrarMenu(); o.hacer(); } },
      icono(o.icono), o.texto)));
  (ancla.closest("dialog") || document.body).append(menu);
  const r = ancla.getBoundingClientRect();
  // debajo si cabe; si no (el botón de la cuenta, abajo del todo), encima
  const abajo = r.bottom + 6 + menu.offsetHeight <= innerHeight - 8;
  menu.style.top = `${abajo ? r.bottom + 6 : Math.max(8, r.top - 6 - menu.offsetHeight)}px`;
  menu.style.left = `${Math.max(8, Math.min(abajo ? r.right - menu.offsetWidth : r.left, innerWidth - menu.offsetWidth - 8))}px`;
  ancla.setAttribute("aria-expanded", "true");
  menuAbierto = { menu, ancla };
  menu.querySelector("button")?.focus();
  menu.addEventListener("keydown", (e) => {
    const botones = [...menu.querySelectorAll("button")];
    const i = botones.indexOf(document.activeElement);
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); cerrarMenu(); ancla.focus(); }
    if (e.key === "ArrowDown") { e.preventDefault(); botones[(i + 1) % botones.length].focus(); }
    if (e.key === "ArrowUp") { e.preventDefault(); botones[(i - 1 + botones.length) % botones.length].focus(); }
  });
}
document.addEventListener("pointerdown", (e) => { if (menuAbierto && !menuAbierto.menu.contains(e.target)) cerrarMenu(); });

document.querySelectorAll("dialog.ventana-grande").forEach((d) => {
  d.addEventListener("click", (e) => { if (e.target === d || e.target.closest("[data-cerrar]")) d.close(); });
});
$("#abrir-menu").addEventListener("click", (e) => {
  const oscuro = document.documentElement.dataset.tema === "oscuro"
    || (!document.documentElement.dataset.tema && matchMedia("(prefers-color-scheme: dark)").matches);
  abrirMenu(e.currentTarget, [
    { texto: "Mi empresa", icono: ICONOS.empresa, hacer: () => { cerrarCajon(); decir("Datos de mi empresa"); } },
    { texto: "Ajustes", icono: ICONOS.ajustes, hacer: () => { cerrarCajon(); abrirCuenta(); } },
    { texto: oscuro ? "Tema claro" : "Tema oscuro", icono: ICONOS.luna, hacer: () => ponerTema(oscuro ? "claro" : "oscuro") },
    "-",
    { texto: "Salir", icono: ICONOS.salir, hacer: salir },
  ], h("p.quien", null, h("b", null, estado.yo.nombre), estado.yo.correo));
});

async function salir() {
  await api("POST", "/api/salir").catch(() => {});
  history.replaceState(null, "", location.pathname);
  location.reload();
}

// ── ajustes ───────────────────────────────────────────────────────────

function seccion(titulo, texto, ...cosas) {
  return h("section.seccion-ajustes", null, h("h3", null, titulo), texto ? h("p", null, texto) : null, ...cosas);
}
function formCuenta(campos, boton, alEnviar, peligro = false) {
  const form = h("form", { novalidate: true },
    ...campos.map(([nombre, etiqueta, tipo, auto]) => h("label.campo", null, h("span", null, etiqueta),
      h("input.entrada", { name: nombre, type: tipo || "text", autocomplete: auto || "off", required: true }))),
    h("p.aviso-form", { role: "alert", hidden: true }),
    h(`button.boton.${peligro ? "boton-peligro" : "boton-secundario"}`, { type: "submit" }, boton));
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    limpiarFormulario(form);
    const datos = Object.fromEntries(new FormData(form));
    const b = form.querySelector("[type=submit]");
    b.disabled = true;
    try { await alEnviar(datos, form); } catch (err) { errorEnFormulario(form, err); } finally { b.disabled = false; }
  });
  return form;
}

function abrirCuenta() {
  const yo = estado.yo;
  const tema = localStorage.getItem("sempresa-tema") || "sistema";
  $("#cuenta-cuerpo").replaceChildren(
    seccion("Tema", null, h("div.temas", null, ...[["sistema", "Como el sistema"], ["claro", "Claro"], ["oscuro", "Oscuro"]].map(([v, t]) =>
      h("button.boton.boton-secundario", { type: "button", "aria-pressed": String(v === tema), onclick: (e) => {
        ponerTema(v);
        e.currentTarget.parentElement.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", String(b === e.currentTarget)));
      } }, t)))),
    seccion("Tu nombre", null, formCuenta([["nombre", "Cómo quieres que te llame", "text", "given-name"]], "Guardar nombre", async (d) => {
      await api("PUT", "/api/yo", { nombre: d.nombre });
      yo.nombre = d.nombre.trim();
      pintarCuenta();
      aviso("Nombre cambiado.");
    })),
    seccion("Contraseña", "Al cambiarla se cierran tus otras sesiones. Los datos siguen igual.",
      formCuenta([["actual", "Contraseña actual", "password", "current-password"], ["nueva", "Contraseña nueva", "password", "new-password"]],
        "Cambiar contraseña", async (d, form) => {
          await api("PUT", "/api/yo", { actual: d.actual, nueva: d.nueva });
          form.reset();
          aviso("Contraseña cambiada.");
        })),
    seccion("Clave de recuperación", "¿La has perdido? Genera otra: la anterior dejará de valer.",
      formCuenta([["actual", "Contraseña actual", "password", "current-password"]], "Generar clave nueva", async (d, form) => {
        const r = await api("PUT", "/api/yo", { actual: d.actual, rescate_nueva: true });
        form.reset();
        await enseñarClaveRescate(r.rescate);
      })),
    seccion("Tus datos", "Toda la empresa y las conversaciones, en un archivo JSON.",
      h("a.boton.boton-secundario", { href: "/api/exportar", download: true, style: { "justify-self": "start" } }, "Descargar mis datos"),
      h("p", null, "Cómo se guardan y quién puede verlos: ", h("a", { href: "/privacidad.html" }, "privacidad"), ".")),
    h("section.seccion-ajustes.peligro", null, h("h3", null, "Vaciar la empresa"),
      h("p", null, "Borra clientes, facturas, productos, gastos, equipo y conversaciones, y deja la cuenta como recién creada. No se puede deshacer."),
      formCuenta([["contrasena", "Escribe tu contraseña para confirmarlo", "password", "current-password"]], "Vaciar la empresa", async (d) => {
        if (!(await confirmar({ titulo: "¿Vaciar la empresa?", texto: "Se borran todos sus datos y las conversaciones. Tu cuenta sigue.", boton: "Vaciar" }))) return;
        await api("POST", "/api/vaciar", { contrasena: d.contrasena });
        history.replaceState(null, "", location.pathname);
        location.reload();
      }, true)),
    h("section.seccion-ajustes.peligro", null, h("h3", null, "Borrar la cuenta"),
      h("p", null, "Se borran la empresa, las conversaciones y la cuenta. No se puede deshacer."),
      formCuenta([["contrasena", "Escribe tu contraseña para confirmarlo", "password", "current-password"]], "Borrar mi cuenta", async (d) => {
        const ok = await confirmar({ titulo: "¿Borrar tu cuenta?", texto: "Se borrará todo lo tuyo de sempresa ahora mismo.", boton: "Borrar todo" });
        if (!ok) return;
        await api("DELETE", "/api/yo", { contrasena: d.contrasena });
        history.replaceState(null, "", location.pathname);
        location.reload();
      }, true)),
  );
  $("#cuenta-cuerpo").querySelector("[name=nombre]").value = yo.nombre;
  $("#hoja-cuenta").showModal();
}

addEventListener("keydown", (e) => {
  if (e.key === "Escape" && menuAbierto) cerrarMenu();
  if (e.key === "Escape" && $("#app").classList.contains("lateral-abierta")) cerrarLateral();
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k" && estado.yo) { e.preventDefault(); nuevaConversacion(); }
});

arrancar();
