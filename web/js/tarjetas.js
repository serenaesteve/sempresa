// Las tarjetas de la conversación: documentos, fichas, tablas, cifras, gráficos…
// Las de documentos y fichas están vivas: se editan aquí y se refrescan cuando algo cambia.

import { $, h, api, aviso, confirmar, icono, ICONOS } from "./util.js";

const EUR = new Intl.NumberFormat("es-ES", { style: "currency", currency: "EUR", useGrouping: "always" });
const NUM = new Intl.NumberFormat("es-ES", { maximumFractionDigits: 2, useGrouping: "always" });
export const eur = (v) => EUR.format(Number(v) || 0);
const num = (v) => NUM.format(Number(v) || 0);
const fecha = (f) => (f ? `${f.slice(8, 10)}/${f.slice(5, 7)}/${f.slice(0, 4)}` : "");
/** «12.50» → «12,50» para escribir; y al revés, entendiendo «1.250,50». */
const aCaja = (v) => String(v ?? "").replace(".", ",");
function deCaja(t) {
  t = t.replace(/[€%\s]/g, "");
  if (t.includes(",")) return t.replace(/\./g, "").replace(",", ".");
  return /^-?\d{1,3}(\.\d{3})+$/.test(t) ? t.replace(/\./g, "") : t;
}

let decir = () => {};
let enfocar = () => {};
/** El chat presta dos cosas: decir una frase como si la escribiera la persona, y anotar qué documento está abierto. */
export function conectar(funciones) { ({ decir, enfocar } = funciones); }

const pintores = { documento, compra: documento, ficha, tabla, cifras, grafico, elegir, carta, borrada };
export function tarjeta(v, contexto = {}) {
  const el = (pintores[v.tipo] || borrada)(v, contexto);
  if (["documento", "compra", "ficha"].includes(v.tipo)) {
    el.dataset.viva = `${v.tipo}:${v.clase}:${v.id ?? ""}`;
    el._vista = v;
  }
  return el;
}
function cambiar(el, v) {
  const nueva = tarjeta(v);
  nueva.style.animation = "none";
  el.replaceWith(nueva);
  return nueva;
}

/** Vuelve a pedir todas las tarjetas vivas del hilo y repinta las que hayan cambiado. */
export async function refrescar(menos) {
  const els = [...document.querySelectorAll("[data-viva]")].filter((e) => e !== menos && !e.contains(document.activeElement));
  if (!els.length) return;
  try {
    const r = await api("POST", "/api/vistas", { tarjetas: els.slice(-80).map((e) => ({ tipo: e._vista.tipo, clase: e._vista.clase, id: e._vista.id })) });
    els.slice(-80).forEach((e, i) => { if (JSON.stringify(e._vista) !== JSON.stringify(r.tarjetas[i])) cambiar(e, r.tarjetas[i]); });
  } catch { /* se verá al recargar */ }
}

// ── piezas ────────────────────────────────────────────────────────────

const etiqueta = ([tono, texto]) => h(`span.etiqueta.${tono}`, null, texto);

function botonera(v, el, antes) {
  return v.acciones.map((a) => h(`button.boton.${a.principal ? "boton-principal" : "boton-secundario"}`, { type: "button", onclick: async (e) => {
    if (a.decir) return decir(a.decir);
    const boton = e.currentTarget;
    if (a.a === "borrar" && !(await confirmar({ titulo: a.t === "Descartar" ? "¿Descartar el borrador?" : "¿Borrarlo?", texto: "No se puede recuperar.", boton: a.t }))) return;
    if (a.a === "confirmar" && ["factura", "rectificativa"].includes(v.clase)
      && !(await confirmar({ titulo: `¿Emitir la ${v.clase}?`, texto: "Toma número y ya no se puede cambiar ni borrar. Si hay un error, habrá que rectificarla.", boton: "Emitir", suave: true }))) return;
    boton.disabled = true;
    try {
      if (antes) await antes();
      const r = await api("POST", "/api/accion", { accion: a.a, id: v.id });
      aviso(r.texto);
      const nueva = cambiar(el(), r.tarjeta);
      // una factura emitida ya no se deshace: se rectifica
      if (a.a === "confirmar" && ["factura", "rectificativa"].includes(v.clase)) nueva.closest(".msg")?.querySelector(".deshacer")?.remove();
      refrescar();
    } catch (err) {
      boton.disabled = false;
      if (err.campo === "empresa") { aviso(err.message, { texto: "Rellenarlos", hacer: () => decir("Datos de mi empresa") }); return; }
      if (err.campo === "cliente" && v.quien) { aviso(err.message, { texto: "Abrir su ficha", hacer: () => decir(`Ficha de ${v.quien.nombre}`) }); return; }
      aviso(err.message);
    }
  } }, a.t));
}

// ── documentos ────────────────────────────────────────────────────────

const TITULO = { factura: "Factura", rectificativa: "Factura rectificativa", presupuesto: "Presupuesto", pedido: "Pedido", compra: "Compra" };

function documento(v) {
  const el = h(`section.tarjeta.doc${v.editable ? ".editable" : ""}`, { "aria-label": `${TITULO[v.clase]} ${v.codigo || "en borrador"}` });
  const cabeza = h("header.doc-cabeza", null,
    h("div", null, h("h3", null, v.codigo ? `${TITULO[v.clase]} ${v.codigo}` : TITULO[v.clase]),
      h("p.doc-sub", null, [fecha(v.fecha), v.vencimiento ? `${v.clase === "presupuesto" ? "válido hasta" : "vence"} ${fecha(v.vencimiento)}` : "", v.nota].filter(Boolean).join(" · "))),
    etiqueta(v.estado));
  el.append(cabeza);

  if (!v.editable) {
    el.append(h("p.doc-quien", null, h("span", null, v.clase === "compra" ? "Proveedor" : "Cliente"), v.quien?.nombre || "Sin indicar"),
      h("div.tabla-caja.doc-lineas", { tabindex: "0", role: "region", "aria-label": "Líneas" }, h("table.tabla", null,
        h("thead", null, h("tr", null, h("th", null, "Concepto"), h("th.n", null, "Cant."), h("th.n", null, "Precio"), h("th.n", null, "IVA"), h("th.n", null, "Importe"))),
        h("tbody", null, ...v.lineas.map((l) => h("tr", null, h("td", null, l.concepto, Number(l.descuento) ? h("small", null, ` −${num(l.descuento)} %`) : null),
          h("td.n", null, num(l.cantidad)), h("td.n", null, eur(l.precio)), h("td.n", null, `${num(l.iva)} %`), h("td.n", null, eur(l.importe))))))),
      totales(v.totales));
    if (v.notas) el.append(h("p.doc-notas", null, v.notas));
    el.append(h("footer.pie", null, ...botonera(v, () => el), v.pdf ? enlacePdf(v) : null));
    return el;
  }

  // ── borrador: se edita en la propia tarjeta y se guarda solo ──
  let pendiente = Promise.resolve();
  const lista = `productos-${v.id}-${Math.random().toString(36).slice(2, 7)}`;
  const cuerpo = h("div.lineas");
  const pieTotales = h("div");
  const aviso_ = h("p.doc-aviso", { role: "status", hidden: true });
  const cliente = h("select.entrada", { "aria-label": "Cliente", onchange: () => guardar({ cliente_id: Number(cliente.value) || null }) },
    h("option", { value: "" }, "Elige un cliente"), ...v.clientes.map((c) => h("option", { value: c.id, selected: c.id === v.quien?.id }, c.nombre)));
  const cuando = h("input.entrada", { type: "date", value: v.fecha, "aria-label": "Fecha", onchange: () => guardar({ fecha: cuando.value }) });
  const notas = h("input.entrada", { value: v.notas, maxlength: "500", placeholder: "Notas para el documento (opcional)", "aria-label": "Notas", onchange: () => guardar({ notas: notas.value }) });

  function fila(l) {
    const importe = h("output.importe", null, eur(l.importe));
    const caja = (campo, nombre, ancho) => h(`input.entrada.${campo}`, { value: aCaja(l[campo]), inputmode: "decimal", "aria-label": nombre, title: nombre, maxlength: ancho });
    const c = { cantidad: caja("cantidad", "Cantidad", 9), precio: caja("precio", "Precio sin IVA", 12), descuento: caja("descuento", "Descuento (%)", 5) };
    const concepto = h("input.entrada.concepto", { value: l.concepto, list: lista, maxlength: "300", placeholder: "Concepto", "aria-label": "Concepto" });
    const iva = h("select.entrada.iva", { "aria-label": "IVA" }, ...["21", "10", "4", "0"].map((x) => h("option", { value: x, selected: x === String(l.iva) }, `${x} %`)));
    const f = h("div.linea", null, concepto, c.cantidad, c.precio, c.descuento, iva, importe,
      h("button.boton-icono", { type: "button", "aria-label": "Quitar la línea", title: "Quitar la línea", onclick: () => { f.remove(); guardarLineas(); } }, icono(ICONOS.cerrar)));
    f._importe = importe;
    f._pid = l.producto_id;
    f._leer = () => ({ producto_id: f._pid, concepto: concepto.value, cantidad: deCaja(c.cantidad.value) || "1", precio: deCaja(c.precio.value) || "0",
      descuento: deCaja(c.descuento.value) || "0", iva: iva.value });
    concepto.addEventListener("change", () => {
      const p = v.productos.find((x) => x.nombre === concepto.value);
      f._pid = p?.id ?? null;
      if (p) { c.precio.value = aCaja(p.precio); iva.value = p.iva; }
    });
    f.addEventListener("change", guardarLineas);
    return f;
  }
  const filas = () => [...cuerpo.children];
  function guardarLineas() {
    const buenas = filas().filter((f) => f._leer().concepto.trim());
    return guardar({ lineas: buenas.map((f) => f._leer()) }, buenas);
  }
  function guardar(datos, buenas) {
    pendiente = pendiente.catch(() => {}).then(async () => {
      try {
        const n = await api("PUT", "/api/tarjeta", { tipo: "documento", id: v.id, datos });
        (buenas || []).forEach((f, i) => { if (n.lineas[i]) f._importe.textContent = eur(n.lineas[i].importe); });
        Object.assign(v, n);
        pintarPie();
        aviso_.classList.remove("error");
      } catch (err) {
        aviso_.textContent = err.message;
        aviso_.classList.add("error");
        aviso_.hidden = false;
        throw err;
      }
    });
    pendiente.catch(() => {});
    return pendiente;
  }
  function pintarPie() {
    pieTotales.replaceChildren(totales(v.totales));
    aviso_.textContent = (v.faltan || []).join(" ");
    aviso_.hidden = !v.faltan?.length;
  }
  v.lineas.forEach((l) => cuerpo.append(fila(l)));
  const nueva = () => ({ producto_id: null, concepto: "", cantidad: "1", precio: "", descuento: "0", iva: "21", importe: "0" });
  if (!v.lineas.length) cuerpo.append(fila(nueva()));
  pintarPie();
  el.append(h("div.doc-datos", null, h("label.campo", null, h("span", null, "Cliente"), cliente), h("label.campo", null, h("span", null, "Fecha"), cuando)),
    h("div.linea.linea-cabeza", { "aria-hidden": "true" }, ...["Concepto", "Cant.", "Precio", "Dto. %", "IVA", "Importe", ""].map((t) => h("span", null, t))),
    cuerpo, h("datalist", { id: lista }, ...v.productos.map((p) => h("option", { value: p.nombre }, eur(p.precio)))),
    h("button.anadir", { type: "button", onclick: () => { const f = fila(nueva()); cuerpo.append(f); f.querySelector("input").focus(); } }, icono(ICONOS.suma), "Añadir línea"),
    notas, pieTotales, aviso_, h("footer.pie", null, ...botonera(v, () => el, () => pendiente), enlacePdf(v, () => pendiente)));
  return el;
}

function enlacePdf(v, antes) {
  return h("a.boton.boton-suave", { href: `/api/documentos/${v.id}/pdf`, download: `${v.codigo || "borrador"}.pdf`, onclick: antes ? async (e) => {
    e.preventDefault();
    const { href, download } = e.currentTarget;
    await antes().catch(() => {});
    h("a", { href, download }).click();
  } : null }, icono(ICONOS.descargar), "PDF");
}

function totales(t) {
  return h("dl.totales", null,
    h("div", null, h("dt", null, "Base"), h("dd", null, eur(t.base))),
    ...t.desglose.filter((d) => Number(d.base) !== 0).map((d) => h("div", null, h("dt", null, `IVA ${num(d.tipo)} %`), h("dd", null, eur(d.cuota)))),
    h("div.total", null, h("dt", null, "Total"), h("dd", null, eur(t.total))));
}

// ── fichas ────────────────────────────────────────────────────────────

const QUE_ES = { cliente: "Cliente", proveedor: "Proveedor", producto: "Producto", empleado: "Equipo", gasto: "Gasto", fichaje: "Fichaje", ausencia: "Ausencia", empresa: "Tu empresa" };
const CATEGORIAS = { suministros: "Luz, agua y gas", telefono: "Teléfono e internet", software: "Software y suscripciones", material: "Material de oficina", equipos: "Equipos e inversión",
  alquiler: "Alquiler", transporte: "Transporte y combustible", viajes: "Viajes y alojamiento", comidas: "Comidas y dietas", formacion: "Formación", profesionales: "Gestoría y profesionales",
  publicidad: "Publicidad", seguros: "Seguros", bancos: "Bancos y comisiones", otros: "Otros gastos" };
const AUSENCIAS = { vacaciones: "Vacaciones", baja: "Baja médica", permiso: "Permiso" };

function legible(c) {
  if (c.v === null || c.v === undefined || c.v === "") return "";
  return { dinero: () => eur(c.v), numero: () => num(c.v), iva: () => `${num(c.v)} %`, fecha: () => fecha(c.v), logico: () => (c.v ? "Sí" : ""), categoria: () => CATEGORIAS[c.v],
    ausencia: () => AUSENCIAS[c.v], entero: () => String(c.v) }[c.clase]?.() ?? String(c.v);
}

function ficha(v) {
  const el = h("section.tarjeta.ficha", { "aria-label": `${QUE_ES[v.clase]}: ${v.titulo}` });
  const llenos = v.campos.map((c) => [c.t.replace(/ \((€|%)\)$/, ""), legible(c)]).filter(([, t]) => t && t !== v.titulo);
  const falta = v.clase === "empresa" && !v.campos.find((c) => c.campo === "nif").v;
  if (falta) return editar(v, el);
  el.append(h("header.doc-cabeza", null, h("div", null, h("h3", null, v.titulo), h("p.doc-sub", null, QUE_ES[v.clase])),
    h("div.cabeza-botones", null,
      h("button.boton-icono", { type: "button", "aria-label": `Editar ${v.titulo}`, title: "Editar", onclick: () => { el.replaceChildren(); editar(v, el).querySelector("input,select")?.focus(); } }, icono(ICONOS.lapiz)),
      v.borrable ? h("button.boton-icono", { type: "button", "aria-label": `Borrar ${v.titulo}`, title: "Borrar", onclick: async () => {
        if (!(await confirmar({ titulo: `¿Borrar «${v.titulo}»?`, texto: "Se borra de la empresa. No se puede recuperar.", boton: "Borrar" }))) return;
        try {
          const r = await api("POST", "/api/accion", { accion: "borrar", id: v.id });
          aviso(r.texto);
          cambiar(el, r.tarjeta);
        } catch (err) { aviso(err.message); }
      } }, icono(ICONOS.papelera)) : null)));
  if (v.datos.length) el.append(h("dl.datos-clave", null, ...v.datos.map((d) => h("div", null, h("dt", null, d.t), h("dd", null, d.v)))));
  if (llenos.length) el.append(h("dl.campos", null, ...llenos.map(([t, x]) => h("div", null, h("dt", null, t), h("dd", null, x)))));
  if (v.acciones.length) el.append(h("footer.pie", null, ...botonera(v, () => el)));
  return el;
}

function editar(v, el) {
  const caja = (c) => {
    if (c.clase === "logico") return h("label.casilla", null, h("input", { type: "checkbox", name: c.campo, checked: !!c.v }), h("span", null, c.t));
    const opciones = { iva: ["21", "10", "4", "0"].map((x) => [x, `${x} %`]), categoria: Object.entries(CATEGORIAS), ausencia: Object.entries(AUSENCIAS) }[c.clase];
    const entrada = opciones
      ? h("select.entrada", { name: c.campo }, ...opciones.map(([k, t]) => h("option", { value: k, selected: String(c.v) === k }, t)))
      : h("input.entrada", { name: c.campo, value: ["dinero", "numero"].includes(c.clase) ? aCaja(c.v) : c.v ?? "", autocomplete: "off",
        type: { fecha: "date", hora: "time", correo: "email" }[c.clase] || "text", inputmode: ["dinero", "numero", "entero"].includes(c.clase) ? "decimal" : null });
    return h("label.campo", null, h("span", null, c.t), entrada);
  };
  const error = h("p.aviso-form", { role: "alert", hidden: true });
  const form = h("form.ficha-form", { novalidate: true, onsubmit: async (e) => {
    e.preventDefault();
    const datos = {};
    for (const c of v.campos) {
      const x = form.elements[c.campo];
      datos[c.campo] = c.clase === "logico" ? x.checked : ["dinero", "numero", "entero"].includes(c.clase) ? deCaja(x.value) : x.value;
      x.removeAttribute("aria-invalid");
    }
    const b = form.querySelector("[type=submit]");
    b.disabled = true;
    try {
      const n = await api("PUT", "/api/tarjeta", { tipo: "ficha", clase: v.clase, id: v.id, datos });
      aviso("Guardado.");
      cambiar(el, n);
      refrescar();
    } catch (err) {
      b.disabled = false;
      error.textContent = err.message;
      error.hidden = false;
      if (err.campo && form.elements[err.campo]) { form.elements[err.campo].setAttribute("aria-invalid", "true"); form.elements[err.campo].focus(); }
    }
  } }, h("div.rejilla", null, ...v.campos.map(caja)), error,
  h("footer.pie", null, h("button.boton.boton-principal", { type: "submit" }, "Guardar"),
    v.id ? h("button.boton.boton-secundario", { type: "button", onclick: () => cambiar(el, v) }, "Cancelar") : null));
  el.append(h("header.doc-cabeza", null, h("div", null, h("h3", null, v.titulo || QUE_ES[v.clase]), h("p.doc-sub", null, v.clase === "empresa" ? "Salen en tus facturas" : QUE_ES[v.clase]))), form);
  return el;
}

// ── tablas ────────────────────────────────────────────────────────────

const VISIBLES = 10;
const DE_NUMERO = ["dinero", "numero", "barra"];

function tabla(v, { mensaje, orden = 0 } = {}) {
  const el = h("section.tarjeta.lista", { "aria-label": v.titulo });
  const topes = v.columnas.map((c, i) => (c.f === "barra" ? Math.max(...v.filas.map((f) => Math.abs(Number(f.c[i])) || 0), 1) : 0));
  const celda = (x, i) => {
    const f = v.columnas[i].f;
    if (f === "estado") return h("td", null, etiqueta(x));
    if (f === "barra") return h("td.n.con-barra", null, h("span.barrita", { style: { "--p": `${Math.max(Math.abs(Number(x)) / topes[i] * 100, 1)}%` }, "aria-hidden": "true" }), h("span", null, eur(x)));
    const t = x === "" || x === null ? "" : f === "dinero" ? eur(x) : f === "numero" ? num(x) : f === "fecha" ? fecha(x) : x;
    return h(`td${DE_NUMERO.includes(f) ? ".n" : f === "fecha" ? ".fecha" : ""}`, null, t);
  };
  const hueco = h("div.abierta");
  let abierta = null;
  async function abrir(f, tr) {
    if (abierta === tr) { hueco.replaceChildren(); tr.classList.remove("activa"); abierta = null; return; }
    try {
      const [tipo, id] = f.ir;
      const vivo = tipo === "documento" || tipo === "compra";
      const r = await api("POST", "/api/vistas", { tarjetas: [vivo ? { tipo, id } : { tipo: "ficha", clase: tipo, id }] });
      abierta?.classList.remove("activa");
      abierta = tr;
      tr.classList.add("activa");
      hueco.replaceChildren(tarjeta(r.tarjetas[0]));
      hueco.scrollIntoView({ block: "nearest", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
      enfocar(tipo, id);
    } catch (err) { aviso(err.message); }
  }
  const filas = v.filas.map((f, n) => {
    const tds = f.c.map(celda);
    const tr = h("tr", { hidden: n >= VISIBLES }, ...tds);
    if (f.ir) {
      tr.classList.add("pulsable");
      const b = h("button.abrir-fila", { type: "button" }, ...tds[0].childNodes);
      tds[0].replaceChildren(b);
      tr.addEventListener("click", () => abrir(f, tr));
    }
    return tr;
  });
  const mas = v.filas.length > VISIBLES ? h("button.enlace", { type: "button", onclick: () => { filas.forEach((f) => (f.hidden = false)); mas.remove(); } }, `Ver las ${v.filas.length} filas`) : null;
  el.append(h("header.lista-cabeza", null, h("h3", null, v.titulo),
    mensaje ? h("a.boton.boton-suave", { href: `/api/mensajes/${mensaje}/excel/${orden}`, download: "" }, icono(ICONOS.descargar), "Excel") : null),
  h("div.tabla-caja", { tabindex: "0", role: "region", "aria-label": v.titulo }, h("table.tabla", null,
    h("thead", null, h("tr", null, ...v.columnas.map((c) => h(`th${DE_NUMERO.includes(c.f) ? ".n" : ""}`, { scope: "col" }, c.t)))),
    h("tbody", null, ...filas),
    v.total ? h("tfoot", null, h("tr", null, ...v.total.map((x, i) => (DE_NUMERO.includes(v.columnas[i].f) ? h("td.n", null, x === "" ? "" : eur(x)) : h("td", null, x))))) : null)),
  ...(mas ? [h("p.mas-filas", null, mas)] : []));
  return h("div.lista-grupo", null, el, hueco);
}

// ── cifras y gráfico ──────────────────────────────────────────────────

function cifras(v) {
  return h("section.tarjeta.cifras", { "aria-label": v.titulo }, h("h3", null, v.titulo),
    h("dl", null, ...v.cifras.map((c) => h(`div${c.fuerte ? ".fuerte" : ""}`, null, h("dt", null, c.t), h("dd", null, eur(c.v))))),
    v.pie ? h("p.doc-sub", null, v.pie) : null);
}

const SVG = "http://www.w3.org/2000/svg";
const s = (t, a, txt) => { const e = document.createElementNS(SVG, t); for (const k in a) e.setAttribute(k, a[k]); if (txt !== undefined) e.textContent = txt; return e; };

function grafico(v) {
  const lienzo = h("div.lienzo");
  const globo = h("div.globo", { hidden: true });
  const caja = h("div.grafico-caja", null, lienzo, globo);
  const max = Math.max(...v.meses.flatMap((m) => [Number(m.ventas), Number(m.salidas)]), 1);
  const bruto = max / 4, pot = 10 ** Math.floor(Math.log10(bruto));
  const paso = [1, 2, 2.5, 5, 10].map((k) => k * pot).find((k) => k >= bruto);
  const tope = Math.ceil(max / paso) * paso;
  let ancho = 0;
  function pintar(w) {
    if (!w || w === ancho) return;
    ancho = w;
    const alto = 230, izq = 48, abajo = 26, arriba = 10, util = alto - abajo - arriba;
    const y = (n) => arriba + util * (1 - n / tope);
    const svg = s("svg", { width: w, height: alto, role: "img", "aria-label": `${v.titulo}. Los datos están en la tabla de debajo.` });
    for (let t = 0; t <= tope + 1e-6; t += paso) {
      svg.append(s("line", { x1: izq, x2: w, y1: y(t), y2: y(t), class: "rejilla-linea" }), s("text", { x: izq - 8, y: y(t) + 4, class: "eje", "text-anchor": "end" }, num(t)));
    }
    const banda = (w - izq) / v.meses.length, barra = Math.min(22, banda * .32);
    v.meses.forEach((m, i) => {
      const cx = izq + banda * (i + .5);
      const g = s("g", { class: "mes", tabindex: "0", "aria-label": `${m.mes} de ${m.anio}: ventas ${eur(m.ventas)}, salidas ${eur(m.salidas)}` });
      g.append(s("rect", { x: cx - banda / 2, y: arriba, width: banda, height: util, class: "zona" }));
      [["ventas", cx - barra - 1], ["salidas", cx + 1]].forEach(([k, x]) => {
        const n = Math.max(Number(m[k]), 0), a = util * n / tope, r = Math.min(4, a);
        if (a > 0) g.append(s("path", { class: k, d: `M${x} ${y(0)}V${y(n) + r}q0 ${-r} ${r} ${-r}h${barra - 2 * r}q${r} 0 ${r} ${r}V${y(0)}z` }));
      });
      g.append(s("text", { x: cx, y: alto - 8, class: "eje", "text-anchor": "middle" }, banda < 52 ? m.mes.slice(0, 3) : m.mes));
      const ver = () => {
        globo.replaceChildren(h("b", null, `${m.mes} ${m.anio}`), h("span.ventas", null, `Ventas ${eur(m.ventas)}`), h("span.salidas", null, `Salidas ${eur(m.salidas)}`));
        globo.hidden = false;
        globo.style.left = `${Math.max(0, Math.min(cx - globo.offsetWidth / 2, w - globo.offsetWidth))}px`;
        globo.style.top = `${Math.max(0, y(Math.max(Number(m.ventas), Number(m.salidas))) - globo.offsetHeight - 8)}px`;
      };
      g.addEventListener("pointerenter", ver);
      g.addEventListener("focus", ver);
      g.addEventListener("pointerleave", () => (globo.hidden = true));
      g.addEventListener("blur", () => (globo.hidden = true));
      svg.append(g);
    });
    lienzo.replaceChildren(svg);
  }
  new ResizeObserver(([e]) => pintar(Math.floor(e.contentRect.width))).observe(lienzo);
  return h("section.tarjeta.grafico", { "aria-label": v.titulo }, h("header.lista-cabeza", null, h("h3", null, v.titulo),
    h("p.leyenda", null, h("span.ventas", null, "Ventas"), h("span.salidas", null, "Compras y gastos"))), caja,
  h("details", null, h("summary", null, "Ver los datos"), h("table.tabla", null, h("thead", null, h("tr", null, h("th", null, "Mes"), h("th.n", null, "Ventas"), h("th.n", null, "Compras y gastos"))),
    h("tbody", null, ...v.meses.map((m) => h("tr", null, h("td", null, `${m.mes} ${m.anio}`), h("td.n", null, eur(m.ventas)), h("td.n", null, eur(m.salidas))))))));
}

// ── lo demás ──────────────────────────────────────────────────────────

function elegir(v) {
  return h("div.elegir", { role: "group", "aria-label": "Opciones" }, ...v.opciones.map((o) => h("button.pastilla", { type: "button", onclick: () => decir(o.decir) }, o.texto)));
}

function carta(v) {
  const texto = h("textarea.carta-texto", { rows: "12", "aria-label": "Texto del correo" });
  texto.value = v.texto;
  return h("section.tarjeta.carta", { "aria-label": "Correo" }, h("p.doc-quien", null, h("span", null, "Para"), v.para || "Sin correo en su ficha"),
    h("p.doc-quien", null, h("span", null, "Asunto"), v.asunto), texto,
    h("footer.pie", null, h("button.boton.boton-principal", { type: "button", onclick: async () => {
      try { await navigator.clipboard.writeText(texto.value); aviso("Copiado."); } catch { texto.select(); aviso("Está seleccionado: cópialo con Ctrl C."); }
    } }, icono(ICONOS.copiar), "Copiar"),
    h("button.boton.boton-secundario", { type: "button", onclick: () => { location.href = `mailto:${encodeURIComponent(v.para)}?subject=${encodeURIComponent(v.asunto)}&body=${encodeURIComponent(texto.value)}`; } }, icono(ICONOS.correo), "Abrir en el correo")));
}

function borrada() { return h("p.borrada", null, "Esto ya no existe: se borró o se deshizo."); }
