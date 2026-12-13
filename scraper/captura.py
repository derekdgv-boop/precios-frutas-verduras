"""Precios capturados a mano: Walmart y Sam's Club.

Walmart, Bodega Aurrera y Sam's bloquean cualquier lectura automática de su
sitio ("Verifica tu identidad") y no tienen API pública de precios. En vez de
saltarnos esa protección, sus precios los captura una persona desde la
pestaña "Capturar" del sitio: al enviar, GitHub crea un archivo nuevo en
data/capturas/ (uno por envío, nunca se sobreescriben) y el workflow
"Actualizar precios" lo procesa.

Formato de cada CSV (encabezado obligatorio):
    fecha,tienda,producto,precio,unidad,presentacion,nota
  - fecha: AAAA-MM-DD del día en que se vio el precio en tienda.
  - tienda: Walmart | Sams
  - producto: id canónico de scraper/products.json (p. ej. "aguacate").
  - precio: precio por la unidad indicada (ya convertido a $/kg si se capturó
    un paquete con su peso).
  - unidad: kg | pza | manojo
  - presentacion, nota: texto libre opcional (p. ej. "Bolsa 2 kg").

Para cada (tienda, producto) gana la captura más reciente de los últimos
VIGENCIA_DIAS días; si dos capturas tienen la misma fecha gana el archivo
más nuevo (orden alfabético del nombre, que empieza con fecha y hora).
"""
import csv
from datetime import date, timedelta
from pathlib import Path

CAPTURAS_DIR = Path(__file__).parent.parent / "data" / "capturas"
TIENDAS = {"walmart": "Walmart", "sams": "Sams", "sam's": "Sams", "sams club": "Sams"}
UNIDADES = {"kg", "pza", "manojo"}
VIGENCIA_DIAS = 45


def _leer_archivos(directorio):
    filas = []
    for archivo in sorted(directorio.glob("*.csv")):
        try:
            with open(archivo, newline="", encoding="utf-8-sig") as f:
                for fila in csv.DictReader(f):
                    filas.append(fila)
        except (OSError, csv.Error, UnicodeDecodeError) as e:
            print(f"  ! captura ilegible {archivo.name}: {e}")
    return filas


def fetch_all(catalogo, hoy=None, directorio=CAPTURAS_DIR):
    """Regresa {"Walmart": [...], "Sams": [...]} con la captura vigente de
    cada producto, en el mismo formato que los scrapers más `canon` y `fecha`."""
    hoy = hoy or date.today()
    limite = hoy - timedelta(days=VIGENCIA_DIAS)
    vigente = {}  # (tienda, canon) -> fila; filas llegan en orden de archivo
    for fila in _leer_archivos(directorio) if directorio.exists() else []:
        tienda = TIENDAS.get((fila.get("tienda") or "").strip().lower())
        canon = (fila.get("producto") or "").strip()
        if not tienda or canon not in catalogo:
            continue
        try:
            fecha = date.fromisoformat((fila.get("fecha") or "").strip())
            precio = float((fila.get("precio") or "").replace("$", "").replace(",", ""))
        except ValueError:
            continue
        if precio <= 0 or fecha < limite or fecha > hoy + timedelta(days=1):
            continue
        unidad = (fila.get("unidad") or "kg").strip().lower()
        if unidad not in UNIDADES:
            unidad = "pza"
        clave = (tienda, canon)
        previa = vigente.get(clave)
        if previa and previa["fecha"] > fecha.isoformat():
            continue
        presentacion = (fila.get("presentacion") or "").strip()
        vigente[clave] = {
            "tienda": tienda,
            "canon": canon,
            "nombre": catalogo[canon]["nombre"] + (f" · {presentacion}" if presentacion else ""),
            "precio": round(precio, 2),
            "unidad": unidad,
            "fecha": fecha.isoformat(),
            **({"presentacion": presentacion} if presentacion else {}),
        }

    salida = {"Walmart": [], "Sams": []}
    for (tienda, _), prod in sorted(vigente.items()):
        salida[tienda].append(prod)
    return salida
