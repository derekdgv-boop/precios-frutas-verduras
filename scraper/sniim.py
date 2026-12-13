"""Precios de MAYOREO de la Central de Abasto de Aguascalientes (SNIIM).

Fuente: SNIIM, Secretaría de Economía — "Precios de mercado, frutas y
hortalizas", destino 10 = "Aguascalientes: Centro Comercial Agropecuario de
Aguascalientes". Es información pública del gobierno, actualizada los días
hábiles (no hay datos sábado/domingo ni festivos), así que buscamos hacia
atrás el último día con datos.

Pedimos el precio por kilogramo calculado (PreciosPorId=2) y tomamos el
"Precio Frecuente" (el que más se repitió en la encuesta del día).
Presentaciones por pieza/rollo (coco, elote, lechuga, caña) quedan por pieza.

Los nombres del SNIIM usan otro vocabulario que el súper ("Tomate
Saladette" = jitomate, "Calabacita" = calabaza...). RENOMBRES los traduce
para que el emparejamiento de products.json los reconozca.
"""
import html
import re
import unicodedata
from datetime import datetime, timedelta, timezone

import requests

URL = ("http://www.economia-sniim.gob.mx/NUEVO/Consultas/MercadosNacionales/"
       "PreciosDeMercado/Agricolas/ResultadosConsultaFechaFrutasYHortalizas.aspx")
DESTINO_ID = 10
DESTINO = "Aguascalientes: Centro Comercial Agropecuario de Aguascalientes"
DIAS_ATRAS = 8
TZ_MX = timezone(timedelta(hours=-6))
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")

# (regex sobre el nombre en minúsculas sin acentos, reemplazo)
RENOMBRES = [
    (r"^tomate (bola|saladette)", r"Jitomate \1"),
    (r"^calabacita", "Calabaza"),
    (r"^cebolla bola", "Cebolla Blanca Bola"),
    (r"^col mediana", "Col Blanca mediana"),
    (r"^papa alpha", "Papa Blanca Alpha"),
    (r"^lechuga romanita", "Lechuga Romana"),
    (r"^melon cantaloupe", "Melón Chino Cantaloupe"),
    (r"^manzana red delicious", "Manzana Roja Red Delicious"),
    (r"^chile pimiento morron", "Pimiento Verde Morrón"),
]


def _sin_acentos(s):
    nfkd = unicodedata.normalize("NFKD", s)
    return "".join(c for c in nfkd if not unicodedata.combining(c))


def _renombrar(nombre):
    # Quitar acentos a caracteres precompuestos no cambia la longitud, así que
    # los índices del match sobre `base` valen también sobre `nombre`.
    base = _sin_acentos(nombre).lower()
    for rx, rep in RENOMBRES:
        m = re.match(rx, base)
        if m:
            nuevo = m.expand(rep)
            return nuevo[:1].upper() + nuevo[1:] + nombre[m.end():]
    return nombre


def _unidad(presentacion):
    p = _sin_acentos(presentacion).lower()
    if "manojo" in p:
        return "manojo"
    if "pieza" in p or "pzas" in p or "rollo" in p:
        return "pza"
    return "kg"


def _limpia(celda):
    return html.unescape(re.sub(r"<[^>]+>", "", celda)).strip()


def _consulta(fecha):
    f = fecha.strftime("%d/%m/%Y")
    params = dict(fechaInicio=f, fechaFinal=f, ProductoId=-1, OrigenId=-1, Origen="Todos",
                  DestinoId=DESTINO_ID, Destino=DESTINO, PreciosPorId=2,
                  RegistrosPorPagina=1000)
    resp = requests.get(URL, params=params, headers={"User-Agent": UA}, timeout=60)
    resp.raise_for_status()
    resp.encoding = "utf-8"
    filas = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", resp.text, re.S):
        celdas = [_limpia(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)]
        # Producto | Calidad | Presentación | Origen | Mín | Máx | Frecuente | Obs
        if len(celdas) >= 7 and re.match(r"^\d", celdas[6] or ""):
            filas.append(celdas)
    return filas


def fetch_products(store_name="Central"):
    hoy = datetime.now(TZ_MX).date()
    for atras in range(DIAS_ATRAS):
        fecha = hoy - timedelta(days=atras)
        try:
            filas = _consulta(fecha)
        except requests.RequestException:
            continue
        if not filas:
            continue
        products = []
        for prod, calidad, present, origen, pmin, pmax, pfrec, *_ in filas:
            try:
                precio = float(pfrec.replace(",", ""))
            except ValueError:
                continue
            if precio <= 0:
                continue
            nombre = _renombrar(prod)
            products.append({
                "tienda": store_name,
                "nombre": f"{nombre} · {origen}",
                "precio": round(precio, 2),
                "unidad": _unidad(present),
                "presentacion": present,
                "min": float(pmin.replace(",", "") or 0),
                "max": float(pmax.replace(",", "") or 0),
                "fecha": fecha.isoformat(),
            })
        return products
    return []
