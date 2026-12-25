"""Pruebas sin red ni API key. Uso: python -m unittest discover tests"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import common  # noqa: E402
import demo  # noqa: E402
import recolectar  # noqa: E402
import stats  # noqa: E402


def partida(match_id="M1", duracion=1800):
    return {
        "metadata": {"matchId": match_id},
        "info": {
            "gameDuration": duracion, "gameVersion": "99.1.123.4", "gameStartTimestamp": 1,
            "participants": [
                {"teamId": 100 if i < 5 else 200, "teamPosition": common.ROLES[i % 5], "championId": i + 1,
                 "win": i < 5, "puuid": f"p{i}"} for i in range(10)
            ],
        },
    }


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        ruta = os.path.join(self.tmp.name, "prueba.sqlite")
        common.DB_PATH = demo.DB_PATH = ruta

    def tearDown(self):
        self.tmp.cleanup()


class Recoleccion(Base):
    def test_guarda_y_no_duplica(self):
        con = common.db()
        recolectar.save_match(con, partida(), "ladder")
        recolectar.save_match(con, partida(), "ladder")
        self.assertEqual(con.execute("SELECT COUNT(*) FROM matches").fetchone()[0], 1)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM participants").fetchone()[0], 10)
        self.assertTrue(recolectar.known(con, "M1"))
        con.close()

    def test_ignora_remakes(self):
        con = common.db()
        self.assertFalse(recolectar.save_match(con, partida(duracion=120), "ladder"))
        self.assertEqual(con.execute("SELECT COUNT(*) FROM participants").fetchone()[0], 0)
        con.close()


class Estadistica(Base):
    def test_shrink(self):
        self.assertEqual(stats.shrink(0, 0, 0.5, 60), 0.5)       # sin datos: se queda en el promedio
        self.assertLess(stats.shrink(6, 8, 0.5, 60), 0.55)       # 75 % en 8 partidas pesa poco
        self.assertGreater(stats.shrink(750, 1000, 0.5, 60), 0.7)  # con muchas partidas, sí cuenta

    def test_recomienda_ordenado_y_respeta_bans(self):
        demo.crear(partidas=300)
        s = stats.Stats(2)
        self.assertEqual(s.total_matches, 300)
        ids = common.champ_id_by_key(common.champions())
        pool = [ids["ornn"], ids["darius"], ids["fiora"]]
        recs, _ = s.recommend("TOP", pool, {}, {ids["garen"]: "TOP"}, {ids["darius"]}, str)
        self.assertNotIn(ids["darius"], [r["champ"] for r in recs])
        preds = [r["pred"] for r in recs]
        self.assertEqual(preds, sorted(preds, reverse=True))


if __name__ == "__main__":
    unittest.main()
