"""Servidor local de la app. Ábrelo con iniciar_app.bat o: py app.py
Luego entra a http://127.0.0.1:8765 (se abre solo)."""
import json
import os
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from common import BASE, ROLE_ES, ROLES, champ_id_by_key, champions, ddragon_version, load_config
from lcu import LCU
from stats import Stats

cfg = load_config()
CHAMPS = champions()
BY_KEY = champ_id_by_key(CHAMPS)
STATS = Stats(cfg.get("patches_to_use", 2))
CLIENT = LCU(cfg["league_install_dir"])
LOCK = threading.Lock()


def name(cid):
    return CHAMPS.get(cid, {}).get("name", f"#{cid}")


def pool_ids(role):
    ids = []
    for n in cfg["pool"].get(role, []):
        cid = BY_KEY.get(n.lower())
        if cid:
            ids.append(cid)
        else:
            print(f"Aviso: no reconozco el campeón '{n}' en tu pool de {role}")
    return ids


def serialize(r):
    return {
        "champ": r["champ"], "name": name(r["champ"]), "key": CHAMPS.get(r["champ"], {}).get("key", ""),
        "pred": round(r["pred"] * 100, 1), "confidence": r["confidence"], "lane_games": r["lane_games"],
        "reasons": [
            {"txt": x["txt"], "kind": x["kind"], "games": x["games"],
             "val": round(x["val"] * 100, 1), "delta": round(x.get("delta", 0) * 100, 1)}
            for x in r["reasons"]
        ],
    }


def build(role, allies, enemy_ids, banned, enemy_roles_override=None):
    """allies: lista de {champ, pos}; enemy_ids: lista de ids; banned: lista de ids."""
    with LOCK:
        STATS.maybe_reload()
        ally_map = {a["champ"]: a["pos"] for a in allies if a.get("champ") and a.get("pos")}
        unknown_allies = [a["champ"] for a in allies if a.get("champ") and not a.get("pos")]
        if unknown_allies:
            ally_map.update(STATS.guess_roles(unknown_allies, {}))
        enemies = STATS.guess_roles(enemy_ids, {int(k): v for k, v in (enemy_roles_override or {}).items()})
        unavailable = set(banned) | set(ally_map) | set(enemies)
        recs, extra = STATS.recommend(role, pool_ids(role), ally_map, enemies, unavailable, name)
        return {
            "role": role, "role_es": ROLE_ES.get(role, role),
            "allies": [{"champ": c, "name": name(c), "pos": p} for c, p in ally_map.items()],
            "enemies": [{"champ": c, "name": name(c), "pos": p, "pos_es": ROLE_ES.get(p, p)} for c, p in enemies.items()],
            "banned": [{"champ": c, "name": name(c)} for c in banned],
            "recs": [serialize(r) for r in recs],
            "extra": [serialize(r) for r in extra],
        }


def info():
    return {
        "matches": STATS.total_matches, "patches": STATS.patches, "version": ddragon_version(),
        "pool": {r: [{"champ": c, "name": name(c), "key": CHAMPS[c]["key"]} for c in pool_ids(r)] for r in ROLES},
        "my_games": sum(g for g, _ in STATS.mine.values()),
        "roles": [{"id": r, "es": ROLE_ES[r]} for r in ROLES],
    }


def live(role_override=None):
    cs = CLIENT.champ_select()
    if cs is None:
        return {"status": "sin_cliente"}
    if not cs:
        return {"status": "sin_draft"}
    me = cs["me"] or {}
    role = role_override or me.get("pos") or next((r for r in ROLES if cfg["pool"].get(r)), "TOP")
    allies = [a for a in cs["allies"] if a["champ"]]
    out = build(role, allies, cs["enemies"], cs["banned"])
    out.update({"status": "draft", "my_champ": me.get("champ", 0), "my_locked": me.get("locked", False),
                "assigned": me.get("pos", ""), "phase": cs.get("phase", "")})
    return out


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype + ("; charset=utf-8" if "json" in ctype or "html" in ctype else ""))
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path, _, query = self.path.partition("?")
        params = dict(p.split("=", 1) for p in query.split("&") if "=" in p)
        try:
            if path in ("/", "/index.html"):
                with open(os.path.join(BASE, "index.html"), "rb") as f:
                    return self._send(200, f.read(), "text/html")
            if path == "/api/info":
                return self._send(200, info())
            if path == "/api/champions":
                return self._send(200, sorted(
                    ({"champ": c, "name": v["name"], "key": v["key"]} for c, v in CHAMPS.items()), key=lambda x: x["name"]))
            if path == "/api/live":
                return self._send(200, live(params.get("role") or None))
            self._send(404, {"error": "no existe"})
        except Exception as e:  # que un error no tumbe la app
            self._send(500, {"error": str(e)})

    def do_POST(self):
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            if self.path == "/api/manual":
                out = build(body.get("role", "TOP"), body.get("allies", []), body.get("enemies", []),
                            body.get("banned", []), body.get("enemy_roles"))
                out["status"] = "manual"
                return self._send(200, out)
            self._send(404, {"error": "no existe"})
        except Exception as e:
            self._send(500, {"error": str(e)})


def main():
    port = cfg.get("port", 8765)
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = f"http://127.0.0.1:{port}"
    print(f"App lista en {url}  ({STATS.total_matches} partidas cargadas de los parches {', '.join(STATS.patches) or '—'})")
    print("Deja esta ventana abierta mientras juegas. Ciérrala para apagar la app.")
    if not os.environ.get("NO_BROWSER"):
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    srv.serve_forever()


if __name__ == "__main__":
    main()
