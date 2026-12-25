"""Descarga partidas ranked de Diamante+ en tu región y tus propias partidas.

Uso:
    py recolectar.py              (corre hasta que lo cierres con Ctrl+C; se puede retomar)
    py recolectar.py --minutos 60 (corre una hora y se detiene)
Se puede detener y volver a correr cuando quieras: no repite partidas ya guardadas.
"""
import argparse
import random
import time

from common import champions, db, load_api_key, load_config, patch_of
from riot import RiotAPI

DIVISIONS = ["I", "II", "III", "IV"]


def save_match(con, m, source):
    info = m.get("info") or {}
    match_id = m["metadata"]["matchId"]
    if info.get("gameDuration", 0) < 300:  # remakes
        con.execute("INSERT OR IGNORE INTO matches VALUES (?,?,?,?,?)", (match_id, None, 0, 0, "skip"))
        return False
    con.execute(
        "INSERT OR REPLACE INTO matches VALUES (?,?,?,?,?)",
        (match_id, patch_of(info.get("gameVersion")), info.get("gameStartTimestamp", 0), info.get("gameDuration", 0), source),
    )
    for p in info.get("participants", []):
        con.execute(
            "INSERT OR REPLACE INTO participants VALUES (?,?,?,?,?,?)",
            (match_id, p["teamId"], p.get("teamPosition") or "", p["championId"], 1 if p["win"] else 0, p["puuid"]),
        )
    return True


def known(con, match_id):
    return con.execute("SELECT 1 FROM matches WHERE match_id=?", (match_id,)).fetchone() is not None


def meta_get(con, k, default=None):
    row = con.execute("SELECT v FROM meta WHERE k=?", (k,)).fetchone()
    return row[0] if row else default


def meta_set(con, k, v):
    con.execute("INSERT OR REPLACE INTO meta VALUES (?,?)", (k, str(v)))
    con.commit()


def refresh_ladder(api, con, cfg):
    print("Actualizando la lista de jugadores de Diamante+ ...")
    total = 0
    for tier in cfg["tiers"]:
        if tier in ("CHALLENGER", "GRANDMASTER", "MASTER"):
            entries = api.apex_league(tier)
            for e in entries:
                if e.get("puuid"):
                    con.execute("INSERT OR IGNORE INTO players(puuid, tier) VALUES (?,?)", (e["puuid"], tier))
                    total += 1
            print(f"  {tier}: {len(entries)} jugadores")
        else:
            for div in DIVISIONS:
                page, count = 1, 0
                while True:
                    entries = api.league_entries(tier, div, page)
                    if not entries:
                        break
                    for e in entries:
                        if e.get("puuid"):
                            con.execute("INSERT OR IGNORE INTO players(puuid, tier) VALUES (?,?)", (e["puuid"], f"{tier} {div}"))
                            count += 1
                    page += 1
                print(f"  {tier} {div}: {count} jugadores")
                total += count
        con.commit()
    meta_set(con, "ladder_refreshed", int(time.time()))
    print(f"Listo: {total} jugadores en la lista.")


def collect_mine(api, con, cfg):
    since = int(time.time()) - 365 * 86400
    for acc in cfg["accounts"]:
        a = api.account_by_riot_id(acc["game_name"], acc["tag_line"])
        if not a:
            print(f"No encontré la cuenta {acc['game_name']}#{acc['tag_line']}")
            continue
        con.execute("INSERT OR REPLACE INTO my_accounts VALUES (?,?)", (a["puuid"], f"{acc['game_name']}#{acc['tag_line']}"))
        con.commit()
        new = 0
        print(f"Descargando tus partidas de {acc['game_name']}#{acc['tag_line']} (la primera vez tarda unos minutos)...")
        for queue in (420, 440):
            start = 0
            while True:
                ids = api._get(
                    api.routing,
                    f"/lol/match/v5/matches/by-puuid/{a['puuid']}/ids",
                    {"queue": queue, "startTime": since, "start": start, "count": 100},
                ) or []
                for mid in ids:
                    if not known(con, mid):
                        m = api.match(mid)
                        if m and save_match(con, m, "mine"):
                            new += 1
                            con.commit()
                            print(f"\r  {acc['game_name']}: {new} partidas tuyas descargadas...", end="", flush=True)
                con.commit()
                if len(ids) < 100:
                    break
                start += 100
        print(f"\rTus partidas de {acc['game_name']}#{acc['tag_line']}: {new} nuevas          ")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutos", type=float, default=0, help="detenerse después de N minutos (0 = sin límite)")
    ap.add_argument("--sin-mis-partidas", action="store_true", help="no actualizar tus propias partidas")
    args = ap.parse_args()

    cfg = load_config()
    api = RiotAPI(load_api_key(cfg), cfg["platform"], cfg["routing"])
    con = db()
    con.execute("CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT)")
    champions()  # descarga nombres de campeones si hace falta

    if not args.sin_mis_partidas:
        collect_mine(api, con, cfg)

    if time.time() - int(meta_get(con, "ladder_refreshed", 0)) > 86400:
        refresh_ladder(api, con, cfg)

    deadline = time.time() + args.minutos * 60 if args.minutos else None
    since = int(time.time()) - cfg["days_back"] * 86400
    saved, t0 = 0, time.time()
    print("Descargando partidas de Diamante+ (Ctrl+C para detener)...")
    try:
        while True:
            # primero los jugadores que hace más tiempo no revisamos
            players = con.execute(
                "SELECT puuid FROM players WHERE last_crawled < ? ORDER BY last_crawled LIMIT 200",
                (int(time.time()) - 86400,),
            ).fetchall()
            if not players:
                print("Ya revisé a todos los jugadores en las últimas 24 h. Vuelve a correrlo mañana.")
                break
            random.shuffle(players)
            for (puuid,) in players:
                ids = api.match_ids(puuid, cfg["queue"], since, cfg["matches_per_player"])
                for mid in ids:
                    if known(con, mid):
                        continue
                    m = api.match(mid)
                    if m and save_match(con, m, "ladder"):
                        saved += 1
                con.execute("UPDATE players SET last_crawled=? WHERE puuid=?", (int(time.time()), puuid))
                con.commit()
                total = con.execute("SELECT COUNT(*) FROM matches WHERE source='ladder'").fetchone()[0]
                rate = saved / max(1, (time.time() - t0) / 3600)
                print(f"\r  partidas nuevas: {saved}  |  total en la base: {total}  |  ~{rate:.0f}/hora   ", end="", flush=True)
                if deadline and time.time() > deadline:
                    raise KeyboardInterrupt
    except KeyboardInterrupt:
        pass
    print(f"\nDetenido. Se guardaron {saved} partidas nuevas.")


if __name__ == "__main__":
    main()
