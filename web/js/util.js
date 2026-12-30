// Utilidades sin dependencias: crear nodos, hablar con la API y pequeños avisos.

export const $ = (sel, raiz = document) => raiz.querySelector(sel);

/** h("button.boton.boton-suave#id", {type: "button", onclick}, "texto", nodo…) */
export function h(etiqueta, attrs, ...hijos) {
  // etiqueta, y luego #id y .clases en cualquier orden
  const etiq = etiqueta.match(/^[a-z0-9]*/i)[0];
  const el = document.createElement(etiq || "div");
  const clases = [];
  for (const [, tipo, nombre] of etiqueta.slice(etiq.length).matchAll(/([#.])([\w-]+)/g)) {
    if (tipo === "#") el.id = nombre; else clases.push(nombre);
  }
  if (clases.length) el.className = clases.join(" ");
  if (attrs && (typeof attrs !== "object" || attrs instanceof Node || Array.isArray(attrs))) {
    hijos.unshift(attrs);
    attrs = null;
  }
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "dataset") Object.assign(el.dataset, v);
    else if (k === "style") for (const [p, val] of Object.entries(v)) el.style.setProperty(p, val);
    else if (k in el && typeof v !== "string") el[k] = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const hijo of hijos.flat()) {
    if (hijo === null || hijo === undefined || hijo === false) continue;
    el.append(hijo instanceof Node ? hijo : document.createTextNode(String(hijo)));
  }
  return el;
}

export function icono(trazo) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  svg.classList.add("icono");
  svg.innerHTML = trazo;
  return svg;
}
export const ICONOS = {
  lapiz: '<path d="M4 20h4L19 9l-4-4L4 16z"/><path d="M13.5 6.5l4 4"/>',
  papelera: '<path d="M5 7h14M10 11v6M14 11v6M7 7l1 12h8l1-12M9 7V4h6v3"/>',
  mas: '<circle cx="5" cy="12" r="1.3"/><circle cx="12" cy="12" r="1.3"/><circle cx="19" cy="12" r="1.3"/>',
  salir: '<path d="M15 4h3a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2h-3M10 16l-4-4 4-4M6 12h10"/>',
  ajustes: '<circle cx="12" cy="12" r="3"/><path d="M12 3v2M12 19v2M3 12h2M19 12h2M5.6 5.6l1.4 1.4M17 17l1.4 1.4M5.6 18.4 7 17M17 7l1.4-1.4"/>',
  luna: '<path d="M20 14.5A8 8 0 1 1 9.5 4a6.5 6.5 0 0 0 10.5 10.5z"/>',
  candado: '<rect x="5" y="11" width="14" height="9" rx="3"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>',
  temporal: '<path d="M4 12a8 8 0 0 1 8-8m4 1.1A8 8 0 0 1 20 12m-1.1 4A8 8 0 0 1 12 20m-4-1.1A8 8 0 0 1 4 12" stroke-dasharray="3 2.6"/>',
  documento: '<path d="M7 3h7l5 5v11a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2z"/><path d="M14 3v5h5M9 13h6M9 17h4"/>',
  imagen: '<rect x="3.5" y="4.5" width="17" height="15" rx="2.5"/><circle cx="9" cy="10" r="1.8"/><path d="m20 16-5-5-8.5 8.5"/>',
  tabla: '<rect x="3.5" y="4.5" width="17" height="15" rx="2.5"/><path d="M3.5 10h17M3.5 15h17M10 4.5v15"/>',
  codigo: '<path d="m9 8-4 4 4 4M15 8l4 4-4 4"/>',
  cargando: '<path d="M12 4a8 8 0 1 0 8 8"/>',
  cerrar: '<path d="M6 6l12 12M18 6 6 18"/>',
  copiar: '<rect x="8.5" y="8.5" width="11" height="11" rx="2.5"/><path d="M15.5 8.5V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v7.5a2 2 0 0 0 2 2h2.5"/>',
  hecho: '<path d="m5 12.5 4.5 4.5L19 7.5"/>',
  descargar: '<path d="M12 4v11M7.5 11 12 15.5 16.5 11M5 19.500h14"/>',
  deshacer: '<path d="M9 7 4.5 11.5 9 16M5 11.500h9a5 5 0 0 1 0 10h-3" transform="translate(0 -2)"/>',
  empresa: '<path d="M5 10v9h14v-9M4 5h16l1 4a3 3 0 0 1-6 0 3 3 0 0 1-6 0 3 3 0 0 1-6 0z"/>',
  flecha: '<path d="m9 6 6 6-6 6"/>',
  suma: '<path d="M12 5v14M5 12h14"/>',
  correo: '<rect x="3.5" y="5.5" width="17" height="13" rx="2.5"/><path d="m4 7.5 8 6 8-6"/>',
};

export class ErrorApi extends Error {
  constructor(estado, mensaje, campo) { super(mensaje); this.estado = estado; this.campo = campo; }
}

export async function api(metodo, ruta, datos) {
  const opciones = { method: metodo, headers: { "X-Sempresa": "1" }, credentials: "same-origin" };
  if (datos !== undefined) {
    opciones.headers["Content-Type"] = "application/json";
    opciones.body = JSON.stringify(datos);
  }
  let r;
  try {
    r = await fetch(ruta, opciones);
  } catch {
    throw new ErrorApi(0, "No hay conexión con el servidor. Comprueba tu red y vuelve a intentarlo.");
  }
  const cuerpo = await r.json().catch(() => ({}));
  if (!r.ok) {
    // un 401 sin campo es que la sesión ha caducado (con campo es una contraseña mal puesta)
    if (r.status === 401 && !cuerpo.campo && ruta !== "/api/entrar")
      document.dispatchEvent(new CustomEvent("sempresa:sesion-perdida"));
    throw new ErrorApi(r.status, cuerpo.error || "Algo ha fallado. Vuelve a intentarlo.", cuerpo.campo);
  }
  return cuerpo;
}

/** Sube un archivo tal cual (el nombre va en la cabecera X-Nombre). */
export async function subir(archivo) {
  let r;
  try {
    r = await fetch("/api/adjuntos", {
      method: "POST", credentials: "same-origin", body: archivo,
      headers: { "X-Sempresa": "1", "X-Nombre": encodeURIComponent(archivo.name), "Content-Type": "application/octet-stream" },
    });
  } catch {
    throw new ErrorApi(0, "No se ha podido subir: comprueba tu conexión.");
  }
  const cuerpo = await r.json().catch(() => ({}));
  if (!r.ok) {
    if (r.status === 401) document.dispatchEvent(new CustomEvent("sempresa:sesion-perdida"));
    throw new ErrorApi(r.status, cuerpo.error || (r.status === 413 ? "El archivo pasa de 10 MB." : "No se ha podido subir."));
  }
  return cuerpo;
}

export function tamano(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1).replace(".", ",")} MB`;
}

/** POST que responde línea a línea (NDJSON): llama a alEvento con cada objeto. */
export async function flujo(ruta, datos, alEvento) {
  const r = await fetch(ruta, {
    method: "POST", credentials: "same-origin",
    headers: { "X-Sempresa": "1", "Content-Type": "application/json" }, body: JSON.stringify(datos),
  });
  if (!r.ok) {
    const cuerpo = await r.json().catch(() => ({}));
    throw new ErrorApi(r.status, cuerpo.error || "Algo ha fallado. Vuelve a intentarlo.");
  }
  const lector = r.body.getReader();
  const deco = new TextDecoder();
  let resto = "";
  for (;;) {
    const { value, done } = await lector.read();
    if (done) break;
    resto += deco.decode(value, { stream: true });
    let i;
    while ((i = resto.indexOf("\n")) >= 0) {
      const linea = resto.slice(0, i).trim();
      resto = resto.slice(i + 1);
      if (linea) alEvento(JSON.parse(linea));
    }
  }
  if (resto.trim()) alEvento(JSON.parse(resto));
}

/** Markdown mínimo y seguro: párrafos, saltos, listas con «-» y **negrita**. */
export function md(texto) {
  const frag = document.createDocumentFragment();
  const bloques = texto.replace(/\r/g, "").split(/\n{2,}/);
  for (const bloque of bloques) {
    const lineas = bloque.split("\n");
    if (lineas.every((l) => /^\s*[-*•]\s+/.test(l) || !l.trim())) {
      const ul = h("ul");
      for (const l of lineas) if (l.trim()) ul.append(h("li", null, ...enLinea(l.replace(/^\s*[-*•]\s+/, ""))));
      frag.append(ul);
      continue;
    }
    const p = h("p");
    lineas.forEach((l, n) => {
      if (/^\s*[-*•]\s+/.test(l)) {
        p.append("• ", ...enLinea(l.replace(/^\s*[-*•]\s+/, "")));
      } else p.append(...enLinea(l));
      if (n < lineas.length - 1) p.append(h("br"));
    });
    frag.append(p);
  }
  return frag;
}
function enLinea(texto) {
  return texto.split(/(\*\*[^*]+\*\*)/g).filter(Boolean)
    .map((t) => (t.startsWith("**") && t.endsWith("**") && t.length > 4 ? h("strong", null, t.slice(2, -2)) : t));
}

const MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sept", "oct", "nov", "dic"];
export function cuando(fechaTexto) {
  if (!fechaTexto) return "";
  const f = new Date(fechaTexto.replace(" ", "T"));
  const hoy = new Date();
  const dias = Math.round((new Date(hoy.toDateString()) - new Date(f.toDateString())) / 864e5);
  const hora = f.toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit" });
  if (dias === 0) return `hoy, ${hora}`;
  if (dias === 1) return `ayer, ${hora}`;
  return `${f.getDate()} ${MESES[f.getMonth()]}${f.getFullYear() !== hoy.getFullYear() ? " " + f.getFullYear() : ""}`;
}
export function grupoDia(fechaTexto) {
  const f = new Date(fechaTexto.replace(" ", "T"));
  const dias = Math.round((new Date(new Date().toDateString()) - new Date(f.toDateString())) / 864e5);
  if (dias === 0) return "Hoy";
  if (dias === 1) return "Ayer";
  if (dias < 7) return "Esta semana";
  if (dias < 31) return "Este mes";
  return "Antes";
}

let avisoActual = null;
export function aviso(texto, accion) {
  avisoActual?.remove();
  const el = h("div.aviso-flotante", { role: "status" }, h("span", null, texto),
    accion ? h("button", { type: "button", onclick: () => { el.remove(); accion.hacer(); } }, accion.texto) : null);
  document.body.append(el);
  avisoActual = el;
  setTimeout(() => el.remove(), accion ? 7000 : 4000);
}

export function confirmar({ titulo, texto, boton, suave }) {
  const d = $("#modal-confirmar");
  $("#confirmar-titulo").textContent = titulo;
  $("#confirmar-texto").textContent = texto;
  $("#confirmar-si").textContent = boton;
  $("#confirmar-si").classList.toggle("suave", !!suave);
  d.returnValue = "";
  d.showModal();
  return new Promise((ok) => d.addEventListener("close", () => ok(d.returnValue === "si"), { once: true }));
}

export const sinMovimiento = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

/** Muestra los errores de la API en un formulario: en su campo si lo dice, si no en el aviso. */
export function errorEnFormulario(form, err) {
  const caja = form.querySelector(".aviso-form");
  form.querySelectorAll("[aria-invalid]").forEach((e) => e.removeAttribute("aria-invalid"));
  const campo = err.campo && form.elements[err.campo];
  if (campo) { campo.setAttribute("aria-invalid", "true"); campo.focus(); }
  if (caja) { caja.textContent = err.message; caja.hidden = false; }
  else aviso(err.message);
}
export function limpiarFormulario(form) {
  const caja = form.querySelector(".aviso-form");
  if (caja) caja.hidden = true;
  form.querySelectorAll("[aria-invalid]").forEach((e) => e.removeAttribute("aria-invalid"));
}
