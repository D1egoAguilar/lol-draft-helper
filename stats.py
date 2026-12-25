"""Estadísticas y recomendaciones a partir de la base de partidas.

Idea: el winrate estimado de un campeón = su winrate base en el rol
  + efecto del matchup de línea
  + efecto contra el resto del equipo rival (pesa menos)
  + efecto de sinergia con tus aliados (pesa menos)
  + tu rendimiento personal con ese campeón (tope de ±4 %).
Cada efecto se "encoge" hacia 0 cuando hay pocas partidas, para que 8 juegos con 75 % no parezcan un counter seguro.
"""
import itertools
import time
from collections import defaultdict

from common import ROLES, db

K_BASE = 200   # partidas "de mentira" al 50 % que se suman al winrate base
K_LANE = 60    # suavizado del matchup de línea
K_TEAM = 300   # suavizado contra/con otros campeones (más ruidoso)
K_ME = 30      # suavizado de tu winrate personal
ME_CAP = 0.04  # tu historial mueve la estimación como máximo ±4 %
MIN_ROLE_SHARE = 0.08  # un campeón cuenta en un rol si al menos 8 % de sus partidas son ahí


def shrink(wins, games, prior, k):
    return (wins + k * prior) / (games + k)


class Stats:
    def __init__(self, patches_to_use=2):
        self.patches_to_use = patches_to_use
        self.loaded_at = 0
        self.match_count = -1
        self.load()

    def maybe_reload(self, every=300):
        if time.time() - self.loaded_at > every:
            con = db()
            n = con.execute("SELECT COUNT(*) FROM matches WHERE source='ladder'").fetchone()[0]
            con.close()
            if n != self.match_count:
                self.load()
            else:
                self.loaded_at = time.time()

    def load(self):
        con = db()
        patches = [
            r[0]
            for r in con.execute(
                "SELECT patch, MAX(game_start) g FROM matches WHERE source='ladder' AND patch IS NOT NULL "
                "GROUP BY patch ORDER BY g DESC LIMIT ?",
                (self.patches_to_use,),
            )
        ]
        self.patches = patches
        self.role = defaultdict(lambda: [0, 0])        # (champ, pos) -> [games, wins]
        self.champ_games = defaultdict(int)            # champ -> games
        self.lane = defaultdict(lambda: [0, 0])        # (champ, pos, enemy) -> [games, wins]
        self.vs = defaultdict(lambda: [0, 0])          # (champ, pos, enemy, enemy_pos) -> [games, wins]
        self.with_ = defaultdict(lambda: [0, 0])       # (champ, pos, ally) -> [games, wins]
        self.total_matches = 0
        if patches:
            q = (
                "SELECT p.match_id, p.team, p.position, p.champ, p.win FROM participants p "
                "JOIN matches m ON m.match_id = p.match_id "
                f"WHERE m.source='ladder' AND m.patch IN ({','.join('?' * len(patches))}) ORDER BY p.match_id"
            )
            current, rows = None, []
            for row in con.execute(q, patches):
                if row[0] != current:
                    self._add_match(rows)
                    current, rows = row[0], []
                rows.append(row[1:])
            self._add_match(rows)
        self.mine = defaultdict(lambda: [0, 0])        # (champ, pos) -> [games, wins] de tus cuentas
        for champ, pos, g, w in con.execute(
            "SELECT p.champ, p.position, COUNT(*), SUM(p.win) FROM participants p "
            "JOIN my_accounts a ON a.puuid = p.puuid GROUP BY p.champ, p.position"
        ):
            self.mine[(champ, pos)] = [g, w or 0]
        self.match_count = con.execute("SELECT COUNT(*) FROM matches WHERE source='ladder'").fetchone()[0]
        con.close()
        self.loaded_at = time.time()

    def _add_match(self, rows):
        if len(rows) != 10 or any(not r[1] for r in rows):
            return
        self.total_matches += 1
        for team, pos, champ, win in rows:
            self.role[(champ, pos)][0] += 1
            self.role[(champ, pos)][1] += win
            self.champ_games[champ] += 1
            for team2, pos2, champ2, _ in rows:
                if champ2 == champ:
                    continue
                if team2 != team:
                    if pos2 == pos:
                        s = self.lane[(champ, pos, champ2)]
                        s[0] += 1
                        s[1] += win
                    s = self.vs[(champ, pos, champ2, pos2)]
                    s[0] += 1
                    s[1] += win
                else:
                    s = self.with_[(champ, pos, champ2)]
                    s[0] += 1
                    s[1] += win

    # ---------- utilidades ----------
    def base_wr(self, champ, pos):
        g, w = self.role.get((champ, pos), (0, 0))
        return shrink(w, g, 0.5, K_BASE), g

    def role_share(self, champ, pos):
        total = self.champ_games.get(champ, 0)
        return self.role.get((champ, pos), (0, 0))[0] / total if total else 0.0

    def guess_roles(self, champs, taken=None):
        """Asigna rol a cada campeón rival (lista de ids) maximizando la probabilidad. Devuelve {champ: pos}."""
        champs = [c for c in champs if c]
        taken = taken or {}
        free_roles = [r for r in ROLES if r not in taken.values()]
        free_champs = [c for c in champs if c not in taken]
        best, best_score = {}, -1.0
        for perm in itertools.permutations(free_roles, len(free_champs)):
            score = 1.0
            for c, r in zip(free_champs, perm):
                score *= self.role_share(c, r) + 0.01
            if score > best_score:
                best, best_score = dict(zip(free_champs, perm)), score
        best.update(taken)
        return best

    def pick_rate(self, champ, pos):
        if not self.total_matches:
            return 0.0
        return self.role.get((champ, pos), (0, 0))[0] / self.total_matches

    # ---------- recomendación ----------
    def evaluate(self, champ, pos, allies, enemies, names):
        """allies: {champ: pos}, enemies: {champ: pos}. Devuelve dict con winrate estimado y razones."""
        base, base_games = self.base_wr(champ, pos)
        pred = base
        reasons = [{"txt": f"Winrate base en {pos_es(pos)}", "val": base, "games": base_games, "kind": "base"}]
        duo = pos in ("BOTTOM", "UTILITY")
        lane_games = 0

        for e, epos in enemies.items():
            if epos == pos:
                g, w = self.lane.get((champ, pos, e), (0, 0))
                # lo esperado sin saber nada del matchup: tu base contra lo fuerte que es el rival
                e_base, _ = self.base_wr(e, epos)
                prior = base - (e_base - 0.5)
                wr = shrink(w, g, prior, K_LANE)
                delta, weight, kind = wr - base, 1.0, "lane"
                lane_games = g
                label = f"vs {names(e)} (línea)"
                shown = wr
            else:
                g, w = self.vs.get((champ, pos, e, epos), (0, 0))
                wr = shrink(w, g, base, K_TEAM)
                weight = 1.0 if (duo and epos in ("BOTTOM", "UTILITY")) else 0.5
                delta, kind = wr - base, "vs"
                label = f"vs {names(e)} ({pos_es(epos)})"
                shown = delta
            pred += weight * delta
            if g or kind == "lane":
                reasons.append({"txt": label, "val": shown, "games": g, "kind": kind, "delta": weight * delta})

        for a, apos in allies.items():
            g, w = self.with_.get((champ, pos, a), (0, 0))
            wr = shrink(w, g, base, K_TEAM)
            weight = 1.0 if (duo and apos in ("BOTTOM", "UTILITY")) else 0.5
            delta = wr - base
            pred += weight * delta
            if g:
                reasons.append({"txt": f"con {names(a)}", "val": delta, "games": g, "kind": "with", "delta": weight * delta})

        mg, mw = self.mine.get((champ, pos), (0, 0))
        if mg:
            my_wr = shrink(mw, mg, base, K_ME)
            delta = max(-ME_CAP, min(ME_CAP, my_wr - base))
            pred += delta
            reasons.append({"txt": "Tú con este campeón", "val": mw / mg, "games": mg, "kind": "me", "delta": delta})

        conf = "alta" if lane_games >= 150 else "media" if lane_games >= 40 else "baja"
        if not any(epos == pos for epos in enemies.values()):
            conf = "sin rival"
        return {"champ": champ, "pred": pred, "reasons": reasons, "lane_games": lane_games, "confidence": conf}

    def recommend(self, pos, pool_ids, allies, enemies, unavailable, names, outside=3):
        out = [self.evaluate(c, pos, allies, enemies, names) for c in pool_ids if c not in unavailable]
        out.sort(key=lambda r: r["pred"], reverse=True)
        extra = []
        if outside and self.total_matches:
            candidates = [
                c for (c, p), (g, _) in self.role.items()
                if p == pos and c not in pool_ids and c not in unavailable and self.pick_rate(c, pos) >= 0.01
            ]
            extra = sorted(
                (self.evaluate(c, pos, allies, enemies, names) for c in candidates),
                key=lambda r: r["pred"], reverse=True,
            )[:outside]
        return out, extra


def pos_es(p):
    from common import ROLE_ES
    return ROLE_ES.get(p, p)
