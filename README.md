# sempresa

Un sistema de gestión empresarial que se maneja escribiendo, como en ChatGPT. No hay menús de módulos: pides una factura, un listado o el resumen del mes, y la factura, la tabla o el gráfico aparecen en la conversación y se editan ahí mismo.

## Qué lleva

- **Clientes y ventas**: presupuestos, facturas, cobros, facturas vencidas y recordatorios de pago.
- **Productos y almacén**: catálogo, existencias, mínimos y avisos de lo que hay que reponer.
- **Compras y gastos**: proveedores, pedidos, recepción de mercancía y gastos por categoría.
- **Equipo**: fichas, horas trabajadas, vacaciones y ausencias.

Y para mirar el conjunto: resumen del mes, ventas y gastos en un gráfico, y el IVA estimado del trimestre. Las facturas se descargan en PDF y las tablas en Excel.

## Cosas que puedes escribir

```
factura a Café La Marina 3 kilos de café Colombia y 2 horas de formación a 45 €
ayer pagué 45 € de gasolina
¿quién me debe dinero?
han llegado 20 molinillos
Marta trabajó de 9 a 14 ayer
¿cómo va el mes?
```

## Cómo funciona

1. Las órdenes claras las entiende el código (`api/entender.py`), en milésimas y sin esperar al modelo.
2. Las que se dicen de otra forma las interpreta un modelo local, que solo contesta qué hay que hacer y con qué datos. Si da un nombre o una cifra que no estaba en la frase, se descarta.
3. Las sumas, el IVA, la numeración, las existencias y las fechas las calcula siempre el código (`api/gestion.py`).
4. Los documentos salen en borrador. Una factura solo cuenta cuando pulsas «Emitir», y desde entonces no se borra: se rectifica.
5. Lo demás que se hace por mensaje se puede deshacer.

La base de datos es SBD, embebida. Los datos de cada cuenta se guardan cifrados (AES-256-GCM) con una clave propia.

## Ponerlo en marcha

Necesita Python 3.10 o posterior, el paquete `cryptography` y [Ollama](https://ollama.com) con `qwen2.5:3b`.

```
ollama pull qwen2.5:3b
python3 servidor.py
```

Se abre en http://127.0.0.1:8121. Para verlo con datos, crea una cuenta y carga la empresa de ejemplo, que es inventada y se vacía desde Ajustes.

## Límites

- No está conectado a VeriFactu ni a la Agencia Tributaria.
- El IVA del trimestre es una estimación con lo que hay apuntado, no una declaración.
- No envía correos: prepara el texto y lo mandas tú.

## Pruebas

```
python3 -m unittest pruebas.test_sempresa
python3 pruebas/navegador.py capturas escritorio     # o movil; necesita Playwright
```

Usan un Ollama simulado, así que no hace falta el modelo.
