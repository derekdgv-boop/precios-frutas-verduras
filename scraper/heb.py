"""Scraper de HEB.

Historia: HEB dejó la API clásica de VTEX y pasó a un frontend Next.js con
API propia '/api/categories/...'. Desde ~2026-08 esa API responde 403
(Incapsula) a cualquier cliente que no sea el navegador, así que HEB quedó
congelado en la UI.

La página pública de la categoría (la misma que ve cualquier visitante)
sigue sirviéndose normal y trae los productos ya embebidos en el payload de
React Server Components (`self.__next_f.push([1, "..."])`): 30 productos por
página, paginada con `?page=N`. Leemos esa página, juntamos los fragmentos
del payload y extraemos el arreglo JSON `"products":[...]`.

Si el sitio vuelve a cambiar: abrir heb.com.mx/frutas-y-verduras, ver código
fuente y buscar `"basePrice"` para ubicar la nueva forma de los datos.
"""
import json
import re
import time

import requests

from vtex_store import _es_natural

PAGE_URL = "https://www.heb.com.mx/frutas-y-verduras"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
MAX_PAGES = 60          # tope de seguridad; hoy son ~30
INTENTOS_POR_PAGINA = 3
PAUSA_ENTRE_PAGINAS = 1.2

_RX_CHUNK = re.compile(r'self\.__next_f\.push\(\[1,"(.*?)"\]\)</script>', re.S)
_RX_TOTAL = re.compile(r'"totalPages":(\d+)')


def _payload(html):
    """Une los fragmentos RSC de la página en un solo string decodificado."""
    partes = []
    for frag in _RX_CHUNK.findall(html):
        try:
            partes.append(json.loads('"' + frag + '"'))
        except ValueError:
            continue
    return "".join(partes)


def _arreglos_products(texto):
    """Regresa cada arreglo JSON que aparece como `"products":[...]`."""
    encontrados = []
    i = 0
    while True:
        i = texto.find('"products":[', i)
        if i < 0:
            break
        j = i + len('"products":')
        depth = 0
        k = j
        for k in range(j, len(texto)):
            c = texto[k]
            if c == "[":
                depth += 1
            elif c == "]":
                depth -= 1
                if depth == 0:
                    break
        try:
            encontrados.append(json.loads(texto[j:k + 1]))
        except ValueError:
            pass
        i = k
    return encontrados


def _pedir_pagina(session, page):
    for intento in range(INTENTOS_POR_PAGINA):
        try:
            resp = session.get(PAGE_URL, params={"page": page}, timeout=40)
            if resp.status_code == 200:
                texto = _payload(resp.text)
                arreglos = [a for a in _arreglos_products(texto) if a and isinstance(a[0], dict)
                            and "price" in a[0]]
                if arreglos:
                    m = _RX_TOTAL.search(texto)
                    total = int(m.group(1)) if m else None
                    return max(arreglos, key=len), total
        except requests.RequestException:
            pass
        time.sleep(2 * (intento + 1))
    return None, None


def fetch_products(store_name="HEB"):
    products = []
    vistos = set()
    session = requests.Session()
    session.headers.update({"User-Agent": UA, "Accept-Language": "es-MX,es;q=0.9"})

    page, total_pages = 1, None
    while page <= (total_pages or MAX_PAGES) and page <= MAX_PAGES:
        items, total = _pedir_pagina(session, page)
        if items is None:
            break  # página sin respuesta tras reintentos: nos quedamos con lo juntado
        if total:
            total_pages = total

        for item in items:
            breadcrumb = [item.get("breadCrumb") or ""]
            nombre = (item.get("name") or "").strip()
            if not nombre or not _es_natural(breadcrumb, nombre):
                continue
            precio = (item.get("price") or {}).get("basePrice")
            if not precio:
                continue
            clave = (nombre, precio)
            if clave in vistos:
                continue
            vistos.add(clave)
            products.append({
                "tienda": store_name,
                "nombre": nombre,
                "precio": round(float(precio), 2),
                "unidad": item.get("measurementUnit", ""),
            })

        page += 1
        time.sleep(PAUSA_ENTRE_PAGINAS)

    return products
