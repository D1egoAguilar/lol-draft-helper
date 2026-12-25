"""Cosas compartidas: configuración, base de datos y datos de campeones (Data Dragon)."""
import json
import os
import sqlite3
import urllib.request

BASE = os.path.dirname(os.path.abspath(__file__))
# DRAFT_DB permite usar otra base (por ejemplo, la de demo.py)
DB_PATH = os.path.abspath(os.environ.get("DRAFT_DB") or os.path.join(BASE, "datos.sqlite"))
CHAMPS_CACHE = os.path.join(BASE, "campeones.json")

ROLES = ["TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY"]
ROLE_ES = {"TOP": "Top", "JUNGLE": "Jungla", "MIDDLE": "Mid", "BOTTOM": "ADC", "UTILITY": "Support"}
# assignedPosition del cliente -> teamPosition de match-v5
LCU_ROLE = {"top": "TOP", "jungle": "JUNGLE", "middle": "MIDDLE", "bottom": "BOTTOM", "utility": "UTILITY"}


def load_config():
    path = os.path.join(BASE, "config.json")
    if not os.path.exists(path):  # config.json es personal y no se versiona
        path = os.path.join(BASE, "config.example.json")
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def load_api_key(cfg):
    path = os.path.join(BASE, cfg["api_key_file"])
    if not os.path.exists(path):
        raise SystemExit(
            f"No encontré tu API key. Crea el archivo '{cfg['api_key_file']}' junto a este programa "
            "y pega dentro tu key de https://developer.riotgames.com (empieza con RGAPI-)."
        )
    key = open(path, encoding="utf-8").read().strip()
    if not key.startswith("RGAPI-"):
        raise SystemExit(f"El archivo '{cfg['api_key_file']}' no parece tener una key válida (debe empezar con RGAPI-).")
    return key


def db():
    con = sqlite3.connect(DB_PATH, timeout=30)
    con.execute("PRAGMA journal_mode=WAL")
    con.executescript(
        """
        CREATE TABLE IF NOT EXISTS matches (
            match_id TEXT PRIMARY KEY,
            patch TEXT,
            game_start INTEGER,
            duration INTEGER,
            source TEXT
        );
        CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT);
        CREATE TABLE IF NOT EXISTS participants (
            match_id TEXT,
            team INTEGER,
            position TEXT,
            champ INTEGER,
            win INTEGER,
            puuid TEXT,
            PRIMARY KEY (match_id, puuid)
        );
        CREATE INDEX IF NOT EXISTS ix_part_champ ON participants(champ, position);
        CREATE INDEX IF NOT EXISTS ix_part_match ON participants(match_id);
        CREATE TABLE IF NOT EXISTS players (
            puuid TEXT PRIMARY KEY,
            tier TEXT,
            last_crawled INTEGER DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS my_accounts (
            puuid TEXT PRIMARY KEY,
            riot_id TEXT
        );
        """
    )
    return con


def patch_of(game_version):
    parts = (game_version or "").split(".")
    return ".".join(parts[:2]) if len(parts) >= 2 else game_version


def champions(refresh=False):
    """Devuelve {id_numérico: {"key": "Velkoz", "name": "Vel'Koz"}} usando Data Dragon (con caché local)."""
    if os.path.exists(CHAMPS_CACHE) and not refresh:
        with open(CHAMPS_CACHE, encoding="utf-8") as f:
            data = json.load(f)
        return {int(k): v for k, v in data["champs"].items()}
    with urllib.request.urlopen("https://ddragon.leagueoflegends.com/api/versions.json", timeout=20) as r:
        version = json.load(r)[0]
    url = f"https://ddragon.leagueoflegends.com/cdn/{version}/data/es_MX/champion.json"
    with urllib.request.urlopen(url, timeout=30) as r:
        raw = json.load(r)["data"]
    champs = {int(c["key"]): {"key": c["id"], "name": c["name"], "tags": c.get("tags", [])} for c in raw.values()}
    with open(CHAMPS_CACHE, "w", encoding="utf-8") as f:
        json.dump({"version": version, "champs": champs}, f, ensure_ascii=False)
    return champs


def ddragon_version():
    try:
        with open(CHAMPS_CACHE, encoding="utf-8") as f:
            return json.load(f)["version"]
    except Exception:
        return None


def champ_id_by_key(champs):
    """'Velkoz' o "Vel'Koz" -> id. Acepta el id interno o el nombre visible, sin importar mayúsculas."""
    out = {}
    for cid, c in champs.items():
        out[c["key"].lower()] = cid
        out[c["name"].lower()] = cid
    return out
