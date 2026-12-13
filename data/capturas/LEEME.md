# Capturas manuales: Walmart y Sam's Club

Walmart y Sam's bloquean la lectura automática de su sitio, así que sus precios
se capturan desde la pestaña **Capturar** del sitio. Cada envío crea aquí un
archivo `AAAA-MM-DD-HHMM-tienda.csv`; el workflow "Actualizar precios" lo
procesa en cuanto se sube.

Formato (ver `scraper/captura.py`):

```
fecha,tienda,producto,precio,unidad,presentacion,nota
2026-12-13,Walmart,aguacate,44.90,kg,,
2026-12-13,Sams,limon,26.50,kg,Paquete 2 kg a $53,
```

- `producto` es el id de `scraper/products.json`.
- Vale la captura más reciente de cada producto, hasta 45 días.
- No borres archivos viejos: son el historial.
