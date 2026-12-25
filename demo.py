"""Crea una base con partidas INVENTADAS y abre la app con ella. No necesita API key.

Uso:
    python demo.py               (4,000 partidas y abre la app)
    python demo.py --partidas 500 --solo-crear
"""
import argparse
import os
import random
import time

BASE = os.path.dirname(os.path.abspath(__file__))
os.environ["DRAFT_DB"] = os.path.join(BASE, "demo.sqlite")  # antes de importar common: nunca toca datos.sqlite

from common import DB_PATH, ROLES, champ_id_by_key, champions, db  # noqa: E402

POR_ROL = {
    "TOP": ["Ornn", "Darius", "Gnar", "Fiora", "Garen", "Camille", "Malphite", "Jax"],
    "JUNGLE": ["LeeSin", "Vi", "Amumu", "Khazix", "JarvanIV", "Sejuani", "Viego", "Elise"],
    "MIDDLE": ["Ahri", "Yasuo", "Hwei", "Syndra", "Orianna", "Zed", "Viktor", "Fizz"],
    "BOTTOM": ["Jinx", "Ezreal", "Caitlyn", "Kaisa", "Ashe", "Jhin", "Lucian", "Xayah"],
    "UTILITY": ["Thresh", "Braum", "Velkoz", "Lulu", "Nautilus", "Leona", "Karma", "Rakan"],
}


def crear(partidas=4000, semilla=7):
    for sufijo in ("", "-wal", "-shm"):
        if os.path.exists(DB_PATH + sufijo):
            os.remove(DB_PATH + sufijo)
    rng = random.Random(semilla)
    ids = champ_id_by_key(champions())
    pool = {r: [ids[n.lower()] for n in nombres] for r, nombres in POR_ROL.items()}
    # fuerza y matchups inventados: no reflejan el balance real del juego
    fuerza = {c: rng.uniform(-0.03, 0.03) for cs in pool.values() for c in cs}
    linea = {}
    for cs in pool.values():
        for i, a in enumerate(cs):
            for b in cs[i + 1:]:
                v = rng.uniform(-0.08, 0.08)
                linea[(a, b)], linea[(b, a)] = v, -v

    con = db()
    ahora = int(time.time() * 1000)
    con.execute("INSERT INTO my_accounts VALUES (?,?)", ("demo-yo", "DemoPlayer#DEMO"))
    for n in range(partidas):
        mid = f"DEMO_{n}"
        azul = {r: rng.choice(pool[r]) for r in ROLES}
        rojo = {r: rng.choice([c for c in pool[r] if c != azul[r]]) for r in ROLES}
        p = 0.5 + sum(fuerza[azul[r]] - fuerza[rojo[r]] + linea[(azul[r], rojo[r])] for r in ROLES)
        gana_azul = rng.random() < min(0.95, max(0.05, p))
        parche = "99.2" if n >= partidas // 2 else "99.1"
        con.execute("INSERT INTO matches VALUES (?,?,?,?,?)",
                    (mid, parche, ahora - (partidas - n) * 60000, rng.randint(1200, 2400), "ladder"))
        yo = rng.choice(ROLES) if n % 40 == 0 else None
        for team, picks, gana in ((100, azul, gana_azul), (200, rojo, not gana_azul)):
            for r in ROLES:
                puuid = "demo-yo" if team == 100 and r == yo else f"demo-{n}-{team}-{r}"
                con.execute("INSERT INTO participants VALUES (?,?,?,?,?,?)", (mid, team, r, picks[r], int(gana), puuid))
    con.commit()
    con.close()
    return partidas


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--partidas", type=int, default=4000)
    ap.add_argument("--solo-crear", action="store_true")
    args = ap.parse_args()
    print(f"Base de demostración lista: {crear(args.partidas):,} partidas inventadas en {DB_PATH}")
    if not args.solo_crear:
        import app
        app.main()
