"""Cliente mínimo de la API de Riot con control de límites (20/s y 100/2min de una key personal)."""
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque


class RateLimiter:
    def __init__(self, limits=((20, 1.0), (100, 120.0))):
        self.limits = limits
        self.history = deque()

    def wait(self):
        while True:
            now = time.time()
            longest = max(w for _, w in self.limits)
            while self.history and now - self.history[0] > longest:
                self.history.popleft()
            sleep_for = 0
            for count, window in self.limits:
                recent = [t for t in self.history if now - t < window]
                if len(recent) >= count:
                    sleep_for = max(sleep_for, window - (now - recent[0]) + 0.05)
            if sleep_for <= 0:
                self.history.append(now)
                return
            time.sleep(sleep_for)


class RiotAPI:
    def __init__(self, key, platform, routing):
        self.key = key
        self.platform = platform
        self.routing = routing
        self.limiter = RateLimiter()

    def _get(self, host, path, params=None):
        url = f"https://{host}.api.riotgames.com{path}"
        if params:
            url += "?" + urllib.parse.urlencode(params)
        for attempt in range(6):
            self.limiter.wait()
            req = urllib.request.Request(url, headers={"X-Riot-Token": self.key, "User-Agent": "draft-helper"})
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    return json.load(r)
            except urllib.error.HTTPError as e:
                if e.code == 429:
                    wait = int(e.headers.get("Retry-After", "10"))
                    print(f"  Límite de Riot alcanzado, esperando {wait}s...")
                    time.sleep(wait + 1)
                    continue
                if e.code in (500, 502, 503, 504):
                    time.sleep(2 * (attempt + 1))
                    continue
                if e.code == 404:
                    return None
                if e.code in (401, 403):
                    # una key recién regenerada puede tardar en activarse en todos los servidores de Riot
                    if attempt < 3:
                        time.sleep(10)
                        continue
                    raise SystemExit(
                        "Riot rechazó la API key (401/403). Las keys de desarrollo caducan cada 24 h: "
                        "genera una nueva en https://developer.riotgames.com y pégala en riot_api_key.txt."
                    )
                raise
            except (urllib.error.URLError, TimeoutError):
                time.sleep(3 * (attempt + 1))
        return None

    # --- endpoints ---
    def account_by_riot_id(self, name, tag):
        return self._get(self.routing, f"/riot/account/v1/accounts/by-riot-id/{urllib.parse.quote(name)}/{urllib.parse.quote(tag)}")

    def apex_league(self, tier, queue="RANKED_SOLO_5x5"):
        path = {"CHALLENGER": "challengerleagues", "GRANDMASTER": "grandmasterleagues", "MASTER": "masterleagues"}[tier]
        data = self._get(self.platform, f"/lol/league/v4/{path}/by-queue/{queue}")
        return (data or {}).get("entries", [])

    def league_entries(self, tier, division, page, queue="RANKED_SOLO_5x5"):
        return self._get(self.platform, f"/lol/league/v4/entries/{queue}/{tier}/{division}", {"page": page}) or []

    def match_ids(self, puuid, queue, start_time, count=20):
        return self._get(
            self.routing,
            f"/lol/match/v5/matches/by-puuid/{puuid}/ids",
            {"queue": queue, "startTime": start_time, "count": count, "type": "ranked"},
        ) or []

    def match(self, match_id):
        return self._get(self.routing, f"/lol/match/v5/matches/{match_id}")
