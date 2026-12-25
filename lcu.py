"""Lee el champ select en vivo desde el cliente de LoL (API local del cliente, solo en tu PC).

No muestra ni intenta revelar nombres de jugadores: solo campeones, bans y roles.
"""
import base64
import json
import os
import ssl
import subprocess
import urllib.error
import urllib.request

from common import LCU_ROLE

_CTX = ssl.create_default_context()
_CTX.check_hostname = False
_CTX.verify_mode = ssl.CERT_NONE  # el cliente usa un certificado propio solo en 127.0.0.1


def _from_lockfile(install_dir):
    path = os.path.join(install_dir, "lockfile")
    if not os.path.exists(path):
        return None
    try:
        name, pid, port, password, proto = open(path, encoding="utf-8").read().strip().split(":")
        return int(port), password
    except Exception:
        return None


def _from_process():
    """Plan B: leer puerto y token de la línea de comandos de LeagueClientUx.exe."""
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "(Get-CimInstance Win32_Process -Filter \"Name='LeagueClientUx.exe'\").CommandLine"],
            capture_output=True, text=True, timeout=10, creationflags=0x08000000,
        ).stdout
    except Exception:
        return None
    port = token = None
    for part in out.replace('"', " ").split():
        if part.startswith("--app-port="):
            port = int(part.split("=", 1)[1])
        elif part.startswith("--remoting-auth-token="):
            token = part.split("=", 1)[1]
    return (port, token) if port and token else None


class LCU:
    def __init__(self, install_dir):
        self.install_dir = install_dir
        self.creds = None

    def _connect(self):
        self.creds = _from_lockfile(self.install_dir) or _from_process()
        return self.creds is not None

    def get(self, path):
        if not self.creds and not self._connect():
            return None
        port, password = self.creds
        auth = base64.b64encode(f"riot:{password}".encode()).decode()
        req = urllib.request.Request(f"https://127.0.0.1:{port}{path}", headers={"Authorization": f"Basic {auth}"})
        try:
            with urllib.request.urlopen(req, context=_CTX, timeout=3) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return {}
            return None
        except Exception:
            self.creds = None  # el cliente se cerró o cambió de puerto
            return None

    def champ_select(self):
        """Devuelve None si el cliente no está abierto, {} si no hay champ select, o el draft simplificado."""
        s = self.get("/lol-champ-select/v1/session")
        if s is None:
            return None
        if not s or "myTeam" not in s:
            return {}
        me = s.get("localPlayerCellId")

        def champ_of(p):
            return p.get("championId") or p.get("championPickIntent") or 0

        allies, my = [], None
        for p in s.get("myTeam", []):
            entry = {"champ": champ_of(p), "pos": LCU_ROLE.get(p.get("assignedPosition", ""), ""),
                     "locked": bool(p.get("championId")), "hover": not p.get("championId") and bool(p.get("championPickIntent"))}
            if p.get("cellId") == me:
                my = entry
            else:
                allies.append(entry)
        enemies = [p.get("championId", 0) for p in s.get("theirTeam", []) if p.get("championId")]
        bans = s.get("bans", {})
        banned = set(bans.get("myTeamBans", []) + bans.get("theirTeamBans", []))
        # en draft con bans ocultos, los bans vienen en las acciones
        for group in s.get("actions", []):
            for a in group:
                if a.get("type") == "ban" and a.get("completed") and a.get("championId"):
                    banned.add(a["championId"])
        banned.discard(0)
        return {"me": my, "allies": allies, "enemies": enemies, "banned": sorted(banned),
                "phase": (s.get("timer") or {}).get("phase", "")}
