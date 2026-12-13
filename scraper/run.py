"""Orquestador: junta precios de Chedraui, HEB, Comer, Soriana y la Central
de Abasto de Aguascalientes (SNIIM, mayoreo), arma la canasta comparativa y
guarda resultados en data/."""
import csv
import json
import os
import re
import sys
import unicodedata
from datetime import datetime, timezone, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import vtex_store
import heb
import comer
import soriana
import sniim
import captura

ROOT = Path(__file__).parent.parent
DATA_DIR = ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
PRODUCTS_FILE = Path(__file__).parent / "products.json"

TZ_MX = timezone(timedelta(hours=-6))

# history.csv se reescribe entero cada corrida; sin poda crece para siempre.
# Conservamos las N fechas más recientes (suficiente para la gráfica de tendencia).
HISTORY_DAYS = 180

# Un "cambio de precio" solo se reporta contra un dato reciente. Si una tienda
# estuvo caída semanas, comparar contra su precio de hace meses llena la lista
# de "cambios de hoy" con ruido; esos casos se omiten.
CAMBIO_MAX_DIAS = 10

# Metadatos por tienda para la UI. "tipo": "super" compite por el más barato;
# "mayoreo" (Central de Abasto) es referencia de costo y no entra al ranking.
TIENDAS_INFO = {
    "Chedraui": {"nombre": "Chedraui", "tipo": "super"},
    "HEB": {"nombre": "HEB", "tipo": "super"},
    "Comer": {"nombre": "La Comer", "tipo": "super"},
    "Soriana": {"nombre": "Soriana", "tipo": "super"},
    "Central": {"nombre": "Central de Abasto", "tipo": "mayoreo",
                "nota": "Precio frecuente de mayoreo por kg, SNIIM (Secretaría de Economía)"},
    "Walmart": {"nombre": "Walmart", "tipo": "super", "manual": True},
    "Sams": {"nombre": "Sam's Club", "tipo": "super", "manual": True},
}
# Tiendas de captura manual (scraper/captura.py): su sitio bloquea la lectura
# automática. Sin capturas vigentes simplemente no tienen precios (no "stale").
MANUALES = ("Walmart", "Sams")


def strip_accents(text):
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(c for c in nfkd if not unicodedata.combining(c))


def normalize(text):
    return strip_accents(text or "").lower()


def _es_mejor_match(candidato, actual):
    """Prefiere precio por kg (unidad comparable estándar de fruta/verdura);
    solo compara precio numérico dentro del mismo "nivel" de unidad, para no
    confundir un paquete de 250g más barato en pesos con un kg más caro."""
    cand_kg = normalize(candidato.get("unidad", "")) == "kg"
    act_kg = normalize(actual.get("unidad", "")) == "kg"
    if cand_kg != act_kg:
        return cand_kg  # el que sea "kg" gana, sin importar precio
    return candidato["precio"] < actual["precio"]


def match_basket(products, catalogo):
    """Para cada producto canónico, regresa el artículo que haga match
    priorizando precio por kg (determinista y comparable); si ninguna
    coincidencia es por kg, gana la más barata entre las que hay."""
    compiled = {k: re.compile(v["patron"]) for k, v in catalogo.items()}
    found = {}
    for prod in products:
        # Capturas manuales ya traen su producto canónico: no se adivina.
        if prod.get("canon"):
            if prod["canon"] in catalogo:
                found[prod["canon"]] = prod
            continue
        norm_name = normalize(prod["nombre"])
        for canon, rx in compiled.items():
            if not rx.search(norm_name):
                continue
            if canon not in found or _es_mejor_match(prod, found[canon]):
                found[canon] = prod
    return found


def main():
    today = datetime.now(TZ_MX).date().isoformat()
    print(f"Scrapeando precios para {today}...")

    catalogo = json.loads(PRODUCTS_FILE.read_text(encoding="utf-8"))

    # SCRAPER_SKIP: tiendas a NO scrapear en esta corrida (coma-separadas).
    # Se usa en GitHub Actions con "Comer" porque su Cloudflare bloquea las IPs
    # de datacenter; Comer se refresca aparte desde una PC residencial. Una
    # tienda saltada conserva su último dato bueno vía el carry-forward de abajo.
    skip = {s.strip() for s in os.environ.get("SCRAPER_SKIP", "").split(",") if s.strip()}

    # (nombre, función que regresa la lista de productos)
    fuentes_fetch = {
        "Chedraui": lambda: vtex_store.fetch_products(
            "https://www.chedraui.com.mx", "supermercado/frutas-y-verduras", "Chedraui"),
        "HEB": lambda: heb.fetch_products("HEB"),
        "Comer": lambda: comer.fetch_products("Comer"),
        "Soriana": lambda: soriana.fetch_products("Soriana"),
        "Central": lambda: sniim.fetch_products("Central"),
    }

    stores = {}
    for nombre, fetch in fuentes_fetch.items():
        if nombre in skip:
            print(f"- {nombre}... (omitido por SCRAPER_SKIP)")
            stores[nombre] = []
            continue
        print(f"- {nombre}...")
        # Una tienda que truena (sitio cambió, red caída) no debe tumbar la
        # corrida completa: cuenta como 0 productos y entra al carry-forward.
        try:
            stores[nombre] = fetch()
        except Exception as e:  # noqa: BLE001
            print(f"  ! {nombre} falló: {type(e).__name__}: {e}")
            stores[nombre] = []
        print(f"  {len(stores[nombre])} productos")

    capturas = captura.fetch_all(catalogo, hoy=datetime.now(TZ_MX).date())
    for nombre in MANUALES:
        stores[nombre] = capturas.get(nombre, [])
        print(f"- {nombre} (captura manual)... {len(stores[nombre])} productos vigentes")

    # Snapshot previo: si una tienda hoy scrapeó 0 (bloqueo anti-bot / caída),
    # NO publicamos un catálogo vacío — conservamos su último dato bueno y lo
    # marcamos como "stale" para que la UI avise. Así un fallo parcial no borra
    # los precios visibles de esa tienda.
    latest_file = DATA_DIR / "latest.json"
    old_latest = {}
    if latest_file.exists():
        try:
            old_latest = json.loads(latest_file.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            old_latest = {}

    stale = {}  # tienda -> fecha del último dato bueno conservado (falló hoy)
    conservadas = set()  # omitidas a propósito (SCRAPER_SKIP): se copian tal cual
    for store_name, products in stores.items():
        if products or store_name in MANUALES:
            continue
        if not old_latest.get("catalogos", {}).get(store_name):
            continue
        if store_name in skip:
            conservadas.add(store_name)
            continue
        prev = old_latest.get("fuentes", {}).get(store_name, {})
        stale[store_name] = prev.get("fecha") or old_latest.get("fecha", today)
        print(f"  ! {store_name} sin datos hoy — conservo {stale[store_name]}")

    # Tiendas cuyo dato de hoy se reescribe en esta corrida. Las demás
    # (omitidas o caídas) conservan sus filas de historial y cambios de hoy si
    # otra corrida del mismo día ya las había escrito (p. ej. Comer desde la PC).
    refrescadas = {s for s, p in stores.items() if p} | set(MANUALES)

    # Guarda el catálogo crudo del día (auditoría / futuras canastas).
    # No escribimos raw de una tienda vacía: sería un [] engañoso.
    day_dir = RAW_DIR / today
    day_dir.mkdir(parents=True, exist_ok=True)
    for store_name, products in stores.items():
        if not products:
            continue
        (day_dir / f"{store_name.lower()}.json").write_text(
            json.dumps(products, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    # Arma la canasta comparativa
    basket = {}
    for store_name, products in stores.items():
        basket[store_name] = match_basket(products, catalogo)

    # Lee el historial previo (antes de sobreescribirlo) para poder comparar
    # el precio de hoy contra el último precio conocido de cada producto/tienda.
    history_file = DATA_DIR / "history.csv"
    fieldnames = ["fecha", "producto", "tienda", "precio", "nombre_original", "unidad"]
    filas_previas = []
    if history_file.exists():
        with open(history_file, newline="", encoding="utf-8") as f:
            filas_previas = [r for r in csv.DictReader(f)
                             if not (r["fecha"] == today and r["tienda"] in refrescadas)]

    ultimo_previo = {}
    for r in filas_previas:
        if r["fecha"] == today:
            continue  # filas de hoy de tiendas no refrescadas: no son "previas"
        key = (r["producto"], r["tienda"])
        if key not in ultimo_previo or r["fecha"] > ultimo_previo[key]["fecha"]:
            ultimo_previo[key] = r

    filas_hoy = []
    cambios = []
    for canon in catalogo:
        for store_name in stores:
            match = basket[store_name].get(canon)
            if not match:
                continue
            filas_hoy.append({
                "fecha": today, "producto": canon, "tienda": store_name,
                "precio": match["precio"], "nombre_original": match["nombre"],
                "unidad": match.get("unidad", ""),
            })

            prev = ultimo_previo.get((canon, store_name))
            if not prev:
                continue
            try:
                antiguedad = (datetime.fromisoformat(today) - datetime.fromisoformat(prev["fecha"])).days
            except ValueError:
                antiguedad = 0
            if antiguedad > CAMBIO_MAX_DIAS:
                continue
            precio_prev = float(prev["precio"])
            precio_hoy = match["precio"]
            if abs(precio_hoy - precio_prev) < 0.01:
                continue
            cambios.append({
                "producto": canon,
                "nombre_producto": catalogo[canon]["nombre"],
                "tienda": store_name,
                "precio_anterior": round(precio_prev, 2),
                "precio_nuevo": precio_hoy,
                "diferencia": round(precio_hoy - precio_prev, 2),
                "porcentaje": round((precio_hoy - precio_prev) / precio_prev * 100, 1),
                "fecha_anterior": prev["fecha"],
            })

    if old_latest.get("fecha") == today:
        cambios += [c for c in old_latest.get("cambios", []) if c.get("tienda") not in refrescadas]
    cambios.sort(key=lambda c: abs(c["porcentaje"]), reverse=True)

    # data/latest.json: snapshot de hoy, pivotado por producto (canasta) +
    # catálogo completo por tienda (todo fruta/verdura natural, sin procesados)
    # + cambios de precio respecto al último dato conocido.
    latest = {"fecha": today, "productos": {}, "catalogos": {}, "cambios": cambios,
              "fuentes": {}, "tiendas": {t: TIENDAS_INFO.get(t, {"nombre": t, "tipo": "super"})
                                         for t in stores}}
    for canon, info in catalogo.items():
        latest["productos"][canon] = {"nombre_producto": info["nombre"]}
        for store_name in stores:
            match = basket[store_name].get(canon)
            if match:
                latest["productos"][canon][store_name] = {
                    "precio": match["precio"],
                    "nombre": match["nombre"],
                    "unidad": match.get("unidad", ""),
                    **({"fecha": match["fecha"]} if match.get("fecha") else {}),
                }

    for store_name, products in stores.items():
        ordenados = sorted(products, key=lambda p: normalize(p["nombre"]))
        latest["catalogos"][store_name] = [
            {"nombre": p["nombre"], "precio": p["precio"], "unidad": p.get("unidad", ""),
             **({"presentacion": p["presentacion"]} if p.get("presentacion") else {}),
             **({"fecha": p["fecha"]} if store_name in MANUALES and p.get("fecha") else {})}
            for p in ordenados
        ]

    # Restaura el último dato bueno de las tiendas que hoy fallaron u omitimos.
    for store_name in list(stale) + sorted(conservadas):
        latest["catalogos"][store_name] = old_latest["catalogos"][store_name]
        for canon in catalogo:
            prev_entry = old_latest.get("productos", {}).get(canon, {}).get(store_name)
            if prev_entry:
                latest["productos"][canon][store_name] = prev_entry

    # fuentes: estado por tienda para que la UI muestre frescura / avisos.
    for store_name in stores:
        if store_name in conservadas:
            latest["fuentes"][store_name] = old_latest.get("fuentes", {}).get(store_name) or {
                "ok": True, "stale": False, "fecha": old_latest.get("fecha", today),
                "n": len(latest["catalogos"][store_name])}
        elif store_name in stale:
            latest["fuentes"][store_name] = {
                "ok": False, "stale": True, "fecha": stale[store_name],
                "n": len(latest["catalogos"][store_name]),
            }
        else:
            # Fuentes con fecha propia del dato (SNIIM publica solo días
            # hábiles): se reporta la fecha del dato, no la de la corrida.
            fechas = [p["fecha"] for p in stores[store_name] if p.get("fecha")]
            fecha_dato = max(fechas) if fechas else (None if store_name in MANUALES else today)
            latest["fuentes"][store_name] = {
                "ok": True, "stale": False, "fecha": fecha_dato,
                "n": len(stores[store_name]),
            }

    latest_file.write_text(
        json.dumps(latest, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    # data/history.csv: una fila por producto/tienda/día, para graficar tendencia.
    # Si ya corrió hoy (re-ejecución manual), reemplaza las filas de hoy en vez
    # de duplicarlas. Poda a las HISTORY_DAYS fechas más recientes para que el
    # archivo (y el repo) no crezca sin límite.
    todas = filas_previas + filas_hoy
    fechas_recientes = set(sorted({r["fecha"] for r in todas})[-HISTORY_DAYS:])
    todas = [r for r in todas if r["fecha"] in fechas_recientes]
    with open(history_file, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(todas)

    stale_msg = f" | stale: {', '.join(stale)}" if stale else ""
    print(f"Listo. {len(cambios)} cambios de precio detectados.{stale_msg}")


if __name__ == "__main__":
    main()
