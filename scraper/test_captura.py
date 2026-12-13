"""Tests de las capturas manuales (Walmart / Sam's). Sin red.

    python scraper/test_captura.py
"""
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import captura
from run import match_basket

CATALOGO = {
    "aguacate": {"nombre": "Aguacate Hass", "patron": "^(?=.*\\b(aguacate)s?\\b)"},
    "limon": {"nombre": "Limón", "patron": "^(?=.*\\b(limon)s?\\b)"},
}
ENC = "fecha,tienda,producto,precio,unidad,presentacion,nota\n"


class TestCaptura(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _archivo(self, nombre, filas):
        (self.dir / nombre).write_text(ENC + filas, encoding="utf-8")

    def _leer(self, hoy=date(2026, 12, 13)):
        return captura.fetch_all(CATALOGO, hoy=hoy, directorio=self.dir)

    def test_gana_la_mas_reciente(self):
        self._archivo("2026-12-10-0900.csv", "2026-12-10,Walmart,aguacate,49.90,kg,,\n")
        self._archivo("2026-12-12-0900.csv", "2026-12-12,Walmart,aguacate,44.50,kg,,\n")
        r = self._leer()
        self.assertEqual(len(r["Walmart"]), 1)
        self.assertEqual(r["Walmart"][0]["precio"], 44.5)
        self.assertEqual(r["Walmart"][0]["fecha"], "2026-12-12")

    def test_misma_fecha_gana_archivo_nuevo(self):
        self._archivo("2026-12-12-0900.csv", "2026-12-12,Sams,limon,30,kg,,\n")
        self._archivo("2026-12-12-1800.csv", "2026-12-12,Sams,limon,28,kg,,\n")
        self.assertEqual(self._leer()["Sams"][0]["precio"], 28.0)

    def test_descarta_basura_y_viejas(self):
        self._archivo("x.csv",
                      "2026-12-12,Walmart,no_existe,10,kg,,\n"
                      "2026-12-12,Costco,limon,10,kg,,\n"
                      "2026-12-12,Walmart,limon,abc,kg,,\n"
                      "2026-12-12,Walmart,limon,0,kg,,\n"
                      "2026-09-01,Walmart,aguacate,40,kg,,\n")
        r = self._leer()
        self.assertEqual(r, {"Walmart": [], "Sams": []})

    def test_nombre_tienda_flexible_y_presentacion(self):
        self._archivo("a.csv", "2026-12-12,Sam's,aguacate,52,kg,Bolsa 2 kg,\n")
        p = self._leer()["Sams"][0]
        self.assertEqual(p["nombre"], "Aguacate Hass · Bolsa 2 kg")
        self.assertEqual(p["canon"], "aguacate")

    def test_match_basket_respeta_canon(self):
        prods = [{"canon": "limon", "nombre": "Cualquier cosa", "precio": 20, "unidad": "kg"}]
        self.assertEqual(match_basket(prods, CATALOGO)["limon"]["precio"], 20)
        self.assertNotIn("aguacate", match_basket(prods, CATALOGO))

    def test_sin_carpeta(self):
        r = captura.fetch_all(CATALOGO, hoy=date(2026, 12, 13), directorio=self.dir / "no")
        self.assertEqual(r, {"Walmart": [], "Sams": []})


if __name__ == "__main__":
    unittest.main()
