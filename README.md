# LoL Draft Helper

A local app that collects ranked League of Legends matches from the Riot API, stores them in SQLite and estimates which champion from your own pool fits a draft best.

The interface is in Spanish. No external Python packages are needed.

![Manual mode with invented demo data](docs/demo.png)

## Try it without an API key

```bash
python demo.py
```

This creates `demo.sqlite` with 4,000 **invented** matches and opens the app at `http://127.0.0.1:8765`. Use the **Manual** tab to build a draft. The numbers do not reflect the real game balance.

Requires Python 3.10 or later. Champion icons are downloaded from Riot's Data Dragon.

## How the data flows

1. **Extract:** `recolectar.py` gets the Diamond+ player list and their recent ranked matches from the Riot API. `riot.py` controls the rate limits (20 requests per second, 100 every 2 minutes) and retries failed requests.
2. **Load:** matches go into SQLite. Each match ID is a primary key and known matches are skipped, so the collection can stop and resume without duplicates. Very short games (remakes) are discarded.
3. **Transform:** `stats.py` reads the two most recent patches with SQL and calculates win rates by role, lane matchup, enemies and allies.
4. **Serve:** `app.py` exposes a small local API, and `index.html` shows the ranked picks with the reasons behind each estimate.

| Table | One row per | Main columns |
|---|---|---|
| `matches` | match | `match_id`, `patch`, `game_start`, `duration`, `source` |
| `participants` | player in a match | `match_id`, `team`, `position`, `champ`, `win` |
| `players` | player to check | `tier`, `last_crawled` |
| `my_accounts` | your own accounts | `riot_id` |

## How it avoids misleading results

A champion with 6 wins in 8 games looks like a 75% win rate, but that is too little data. The app pulls small samples toward the expected average:

```
adjusted = (wins + k * expected) / (games + k)
```

With `k = 60` and an expected rate of 50%, those 8 games become 52.9%. Every result also shows how many matches support it.

The estimate is a simple weighted score, not a trained model, and it has not been validated against future matches.

## Use it with real data

1. Copy `config.example.json` to `config.json` and set your region, account and champion pool.
2. Get a key from the [Riot Developer Portal](https://developer.riotgames.com) and save it in `riot_api_key.txt`.
3. Run `python recolectar.py`. Stop it with Ctrl+C and run it again to continue.
4. Run `python app.py`.

With the League client open on Windows, the **En vivo** tab reads the current champion select. It does not show player names.

`config.json`, the API key and the databases are excluded from Git.

## Tests

```bash
python -m unittest discover tests
```

## About this project

I defined the problem, the data to collect and how I wanted to use it. The code was written with AI tools.

This project is not endorsed by Riot Games and does not reflect the views of Riot Games or anyone officially involved in producing or managing its properties. League of Legends and Riot Games are trademarks of Riot Games, Inc.
