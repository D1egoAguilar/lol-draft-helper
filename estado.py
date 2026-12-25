"""Muestra cuántas partidas hay en la base y qué tan completos están los datos de tu pool."""
import os
import sqlite3
import time

from common import DB_PATH, ROLE_ES, champ_id_by_key, champions, load_config

if not os.path.exists(DB_PATH):
    raise SystemExit("Todavía no hay base de datos. Abre recolectar.bat primero.")

con = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, timeout=10)
q = lambda sql, *a: con.execute(sql, a).fetchone()[0]

mine = q("SELECT COUNT(*) FROM matches WHERE source='mine'")
ladder = q("SELECT COUNT(*) FROM matches WHERE source='ladder'")
players = q("SELECT COUNT(*) FROM players")
crawled = q("SELECT COUNT(*) FROM players WHERE last_crawled>0")
last = q("SELECT MAX(game_start) FROM matches WHERE source='ladder'")
newest = q("SELECT MAX(last_crawled) FROM players")

print(f"Tus partidas guardadas:      {mine:,}")
print(f"Partidas Diamante+:          {ladder:,}")
print(f"Jugadores en la lista:       {players:,}  (revisados: {crawled:,})")
if newest:
    mins = (time.time() - newest) / 60
    estado = "SÍ está avanzando" if mins < 5 else f"sin avance hace {mins:.0f} min (¿está cerrado?)"
    print(f"Último jugador revisado:     hace {mins:.1f} min -> {estado}")

if ladder:
    print("\nPartidas por parche:")
    for patch, n in con.execute(
        "SELECT patch, COUNT(*) FROM matches WHERE source='ladder' AND patch IS NOT NULL GROUP BY patch ORDER BY MAX(game_start) DESC LIMIT 3"
    ):
        print(f"  {patch}: {n:,}")

    cfg = load_config()
    by_key = champ_id_by_key(champions())
    print("\nPartidas de tu pool en Diamante+ (más de 1,000 = bien; más de 3,000 = muy bien):")
    for role, names in cfg["pool"].items():
        for n in names:
            cid = by_key.get(n.lower())
            g = q(
                "SELECT COUNT(*) FROM participants p JOIN matches m ON m.match_id=p.match_id "
                "WHERE m.source='ladder' AND p.champ=? AND p.position=?", cid, role)
            print(f"  {ROLE_ES[role]:8} {n:10} {g:6,}")
