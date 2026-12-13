"""Scraper de Soriana (soriana.com, Salesforce Commerce Cloud).

La página pública de cada categoría (frutas / verduras) trae los productos
renderizados en HTML, 48 por página, paginada con `start=N&sz=48`. Por cada
"tile" leemos el nombre (enlace `product-tile--link`) y el precio de venta
(bloque `class="sales ..."`, que ya refleja la oferta si la hay).

Precio = el de la tienda en línea por defecto (catálogo nacional de
soriana.com, sin elegir sucursal).

Si el sitio cambia: abrir soriana.com/frutas-y-verduras/frutas/, ver código
fuente y buscar `product-tile--link` y `class="sales`.
"""
import html
import re
import time

import requests

BASE = "https://www.soriana.com/frutas-y-verduras/{cat}/"
CATEGORIAS = ("frutas", "verduras")
PAGE_SIZE = 48
MAX_PAGINAS = 15
PAUSA = 1.0
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")

NOMBRE_BLOQUEADO = ("ensalada", "coctel", "salsa", "topping", "guacamole",
                    "desinfect", "jugo", "picad", "rebanad", "deshidrat")

_RX_TILE = re.compile(r'(?=<div class="pdp-link plp-name)')
_RX_NOMBRE = re.compile(r'product-tile--link[^"]*"\s+href="[^"]*">([^<]+)</a>')
_RX_VENTA = re.compile(r'class="sales[^"]*".*?\$\s*([\d,]+\.\d{2})', re.S)


def _unidad(nombre):
    n = nombre.lower()
    # "Bolsa 1.36 kg" / "Malla 2 kg" es un paquete con precio por bolsa, no por kg.
    if re.search(r"\d\s*(kg|g|gr|grs|lb)\b", n):
        return "pza"
    if re.search(r"\bkg\b|\bkilo", n):
        return "kg"
    if re.search(r"\bmanojo\b|\brollo\b", n):
        return "manojo"
    return "pza"


def _parse(texto):
    out = []
    for tile in _RX_TILE.split(texto)[1:]:
        mn = _RX_NOMBRE.search(tile)
        # Recorta el tile al bloque de precio para no tomar el precio del siguiente.
        corte = tile.find('class="carousel-badges')
        bloque = tile[:corte] if corte > 0 else tile[:6000]
        mp = _RX_VENTA.search(bloque)
        if not mn or not mp:
            continue
        nombre = html.unescape(mn.group(1)).strip()
        out.append((nombre, float(mp.group(1).replace(",", ""))))
    return out


def fetch_products(store_name="Soriana"):
    session = requests.Session()
    session.headers.update({"User-Agent": UA, "Accept-Language": "es-MX,es;q=0.9"})
    products, vistos = [], set()

    for cat in CATEGORIAS:
        for pagina in range(MAX_PAGINAS):
            params = {"pmin": "0.01", "start": pagina * PAGE_SIZE, "sz": PAGE_SIZE}
            try:
                resp = session.get(BASE.format(cat=cat), params=params, timeout=40)
            except requests.RequestException:
                break
            if resp.status_code != 200:
                break
            filas = _parse(resp.text)
            # Página que solo repite lo ya visto = se acabó la categoría.
            if filas and all(n in vistos for n, _ in filas):
                break
            for nombre, precio in filas:
                if nombre in vistos or precio <= 0:
                    continue
                vistos.add(nombre)
                if any(w in nombre.lower() for w in NOMBRE_BLOQUEADO):
                    continue
                products.append({
                    "tienda": store_name,
                    "nombre": nombre,
                    "precio": round(precio, 2),
                    "unidad": _unidad(nombre),
                })
            if len(filas) < PAGE_SIZE:
                break
            time.sleep(PAUSA)

    return products
