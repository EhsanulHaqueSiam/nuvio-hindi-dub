#!/usr/bin/env python3
"""Builds a static Stremio/Nuvio catalog addon: anime with an official Hindi dub, newest Hindi release first.

Source: Anime Mirchi's Crunchyroll Hindi-dub lineup table (one row per season/cour, with the Hindi release date).
Each row is reduced to its show, matched on TMDB (TMDB_API_KEY env), and emitted with its IMDb id (tmdb: id as
fallback), so Nuvio pulls the real metadata and streams from the user's other addons.

Also a fixed "Hindi Kids Classics" row (KIDS): shows dubbed in Hindi for Indian TV, each checked 2026-10-31 to have
Hindi-audio releases on TorBox.

Also a second addon, OUT_DIR/dubs (and OUT_DIR/dubs-all, the same without the adult filter): one row per kind of foreign title with a Hindi dub (DUBS: Chinese dramas, Chinese anime, Korean, Turkish, South
Indian, Hollywood...). JustWatch lists the audio languages of every title on Indian streaming services; a title counts
when any offer there has Hindi audio. Rows follow JustWatch's popularity order for India, so they change by themselves.

Usage: TMDB_API_KEY=... build.py OUT_DIR
"""
import concurrent.futures as cf
import datetime
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

SOURCE = "https://animemirchi.com/complete-crunchyroll-hindi-dubbed-anime-list/"
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/130 Safari/537.36"}
PAGE = 100
KEY = os.environ["TMDB_API_KEY"]
# TMDB tv ids, row order: Doraemon, Shinchan, Ninja Hattori, Pokemon, Oggy, Ben 10, Beyblade, Kiteretsu
KIDS = [65733, 30623, 80885, 60572, 2777, 4686, 54728, 80609]


JUSTWATCH = "https://apis.justwatch.com/graphql"
JW_QUERY = """query P($first: Int!, $after: String, $filter: TitleFilter) {
  popularTitles(country: IN, first: $first, after: $after, filter: $filter, sortBy: POPULAR) {
    pageInfo { endCursor hasNextPage }
    edges { node {
      content(country: IN, language: "en") { title genres { shortName } externalIds { imdbId tmdbId } }
      offers(country: IN, platform: WEB) { monetizationType audioLanguages }
    } } } }"""
# What to ask JustWatch for: (production countries, SHOW/MOVIE, pages of 100)
POOLS = [(("CN", "TW", "HK"), "SHOW", 9), (("CN", "TW", "HK"), "MOVIE", 8), (("KR",), "SHOW", 8), (("KR",), "MOVIE", 6),
         (("JP",), "SHOW", 18), (("JP",), "MOVIE", 12), (("TR", "TH", "ES", "MX", "BR", "CO"), "SHOW", 6),
         (("FR", "ES", "TH", "TR", "ID", "IT", "DE", "RU", "MX"), "MOVIE", 9), (("IN",), "MOVIE", 14), (("US", "GB"), "MOVIE", 8), (("US", "GB"), "SHOW", 7)]
CHINESE, SOUTH, ANIMATION = {"zh", "cn"}, {"ta", "te", "ml", "kn"}, 16
# (catalog id, row name, kind, home country whose popularity order the row follows, test on original language + is-animation,
#  fewest titles a healthy build has)
DUBS = [
    ("hindi-dub-chinese", "Chinese Dramas in Hindi", "series", "CN", lambda l, a: l in CHINESE and not a, 40),
    ("hindi-dub-chinese-anime", "Chinese Anime in Hindi", "series", "CN", lambda l, a: l in CHINESE and a, 5),
    ("hindi-dub-chinese-movies", "Chinese Movies in Hindi", "movie", "CN", lambda l, a: l in CHINESE, 20),
    ("hindi-dub-korean", "Korean Dramas in Hindi", "series", "KR", lambda l, a: l == "ko" and not a, 40),
    ("hindi-dub-korean-movies", "Korean Movies in Hindi", "movie", "KR", lambda l, a: l == "ko", 20),
    ("hindi-dub-anime-popular", "Popular Anime in Hindi", "series", "JP", lambda l, a: l == "ja" and a, 40),
    ("hindi-dub-anime-films", "Anime Movies in Hindi", "movie", "JP", lambda l, a: l == "ja" and a, 5),
    ("hindi-dub-japanese", "Japanese Dramas in Hindi", "series", "JP", lambda l, a: l == "ja" and not a, 3),
    ("hindi-dub-japanese-movies", "Japanese Movies in Hindi", "movie", "JP", lambda l, a: l == "ja" and not a, 5),
    ("hindi-dub-world", "Turkish and World Shows in Hindi", "series", "TR", lambda l, a: l in {"tr", "th", "es", "pt"} and not a, 10),
    ("hindi-dub-world-movies", "World Movies in Hindi", "movie", "FR",
     lambda l, a: l not in CHINESE | SOUTH | {"ko", "ja", "en", "hi", "bn", "mr", "pa", "gu", "ur", "bho"}, 10),
    ("hindi-dub-south", "South Movies in Hindi", "movie", "IN", lambda l, a: l in SOUTH, 40),
    ("hindi-dub-hollywood", "Hollywood Movies in Hindi", "movie", "US", lambda l, a: l == "en", 40),
    ("hindi-dub-hollywood-shows", "Hollywood Shows in Hindi", "series", "US", lambda l, a: l == "en", 40),
]


def fetch(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60).read().decode("utf-8", "ignore")


def tmdb(path, **q):
    return json.loads(fetch(f"https://api.themoviedb.org/3{path}?{urllib.parse.urlencode({**q, 'api_key': KEY})}"))


def rows():
    """(title, hindi release date) for every lineup table row."""
    body = re.sub(r"<script.*?</script>|<style.*?</style>", "", fetch(SOURCE), flags=re.S)
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", body, re.S):
        cells = [html.unescape(re.sub("<[^>]+>", "", c)).strip() for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, re.S)]
        if len(cells) == 4 and cells[0].isdigit():
            try:
                yield cells[1], datetime.datetime.strptime(cells[2].replace("Sept ", "Sep "), "%b %d, %Y").date()
            except ValueError:
                continue


def base_title(t):
    """'Demon Slayer: Kimetsu no Yaiba – Mugen Train Arc (Season 2 – Cour 1)' -> 'Demon Slayer: Kimetsu no Yaiba'."""
    t = re.split(r"\s+[–—]\s+|\s+\(", t)[0]
    t = re.sub(r"\s+(Season|Part|Cour)\s*\d+.*$|\s+\d+(st|nd|rd|th)\s+Season.*$", "", t, flags=re.I)
    return t.strip(" -:")


def match(title):
    """Best TMDB anime match: Japanese animation TV first, then movie."""
    for kind in ("tv", "movie"):
        res = tmdb(f"/search/{kind}", query=title).get("results", [])
        res = [r for r in res if 16 in r.get("genre_ids", []) and r.get("original_language") in ("ja", "zh", "ko")] or []
        if res:
            r = res[0]
            ext = tmdb(f"/{kind}/{r['id']}/external_ids")
            return {
                "id": ext.get("imdb_id") or f"tmdb:{r['id']}",
                "type": "series" if kind == "tv" else "movie",
                "name": r.get("name") or r.get("title"),
                "poster": f"https://image.tmdb.org/t/p/w342{r['poster_path']}" if r.get("poster_path") else None,
                "background": f"https://image.tmdb.org/t/p/w1280{r['backdrop_path']}" if r.get("backdrop_path") else None,
                "description": r.get("overview", ""),
            }
    return None


def kid(tid):
    """Meta for one KIDS show, IMDb id when TMDB has one."""
    r = tmdb(f"/tv/{tid}", append_to_response="external_ids")
    return {
        "id": r["external_ids"].get("imdb_id") or f"tmdb:{tid}",
        "type": "series",
        "name": r["name"],
        "poster": f"https://image.tmdb.org/t/p/w342{r['poster_path']}" if r.get("poster_path") else None,
        "background": f"https://image.tmdb.org/t/p/w1280{r['backdrop_path']}" if r.get("backdrop_path") else None,
        "description": r.get("overview", ""),
        "releaseInfo": "Hindi dub",
        "genres": ["Kids", "Hindi Dub"],
    }


def dubbed(pool):
    """(tmdb id, imdb id, English title, is-animation) of every title in the pool that streams in India with Hindi audio, most popular first."""
    countries, kind, pages = pool
    found, after = [], None
    for _ in range(pages):
        body = {"query": JW_QUERY, "variables": {"first": 100, "after": after, "filter": {"productionCountries": countries, "objectTypes": [kind]}}}
        req = urllib.request.Request(JUSTWATCH, data=json.dumps(body).encode(), headers={**UA, "Content-Type": "application/json"})
        page = None
        for wait in (30, 60, 120, 240, 0):
            time.sleep(0.7)
            try:
                page = json.loads(urllib.request.urlopen(req, timeout=60).read())["data"]["popularTitles"]
                break
            except urllib.error.HTTPError as e:
                if e.code != 429:
                    raise
                print(f"JustWatch rate limit, waiting {wait}s", flush=True)
                time.sleep(wait)
        if page is None:                                        # keep what this pool has; DUBS' minimums catch a bad build
            break
        for node in (e["node"] for e in page["edges"]):
            ids = node["content"]["externalIds"]
            if ids["tmdbId"] and any("hi" in (o["audioLanguages"] or []) and o["monetizationType"] != "CINEMA" for o in node["offers"]):
                found.append((ids["tmdbId"], ids["imdbId"], node["content"]["title"], any(g["shortName"] == "ani" for g in node["content"]["genres"])))
        after = page["pageInfo"]["endCursor"]
        if not page["pageInfo"]["hasNextPage"]:
            break
    print(f"{countries[0]} {kind}: {len(found)} with Hindi audio", flush=True)
    return countries[0], kind, found


def dub_meta(kind, tid, imdb, title, animation):
    """Meta for one dubbed title plus what DUBS sorts it by; None when TMDB lost it or it has no poster."""
    tv = kind == "SHOW"
    try:
        r = tmdb(f"/{'tv' if tv else 'movie'}/{tid}", append_to_response="keywords,external_ids")
    except urllib.error.HTTPError:
        return None
    keywords = {k["name"].lower() for group in r["keywords"].values() if isinstance(group, list) for k in group}
    clean = not (r.get("adult") or keywords & {"softcore", "hardcore", "pornographic film", "pink film", "sexploitation"})
    if not r.get("poster_path"):
        return None
    name = r.get("name") or r.get("title")
    year = (r.get("first_air_date") or r.get("release_date") or "")[:4]
    meta = {
        "id": r["external_ids"].get("imdb_id") or imdb or f"tmdb:{tid}",      # JustWatch sometimes pairs the wrong IMDb id
        "type": "series" if tv else "movie",
        "name": name if re.search(r"[A-Za-z]", name) else title,          # TMDB falls back to the original script
        "poster": f"https://image.tmdb.org/t/p/w342{r['poster_path']}",
        "background": f"https://image.tmdb.org/t/p/w1280{r['backdrop_path']}" if r.get("backdrop_path") else None,
        "description": r.get("overview"), "releaseInfo": year, "genres": [g["name"] for g in r["genres"]] + ["Hindi Dub"],
    }
    return r["original_language"], animation or any(g["id"] == ANIMATION for g in r["genres"]), {k: v for k, v in meta.items() if v}, clean


def write_pages(out, kind, cid, metas):
    (out / "catalog" / kind / cid).mkdir(parents=True, exist_ok=True)
    for start in range(0, max(len(metas), 1), PAGE):
        name = f"{cid}.json" if start == 0 else f"{cid}/skip={start}.json"
        (out / "catalog" / kind / name).write_text(json.dumps({"metas": metas[start:start + PAGE]}, ensure_ascii=False))
    print(f"{cid}: {len(metas)} titles")


def build_dubs(out):
    pools = [dubbed(p) for p in POOLS]                          # one request at a time: JustWatch rate-limits GitHub's IPs
    rank = {}                                                   # (kind, tmdb id) -> {country: place in its popularity list}
    wanted = {}
    for country, kind, found in pools:
        for place, (tid, *rest) in enumerate(found):
            rank.setdefault((kind, tid), {}).setdefault(country, place)
            wanted[kind, tid] = (kind, tid, *rest)
    with cf.ThreadPoolExecutor(16) as ex:
        titles = [(rank[key], t) for key, t in zip(wanted, ex.map(lambda w: dub_meta(*w), wanted.values())) if t]
    for folder, wants in (("dubs", lambda clean: clean), ("dubs-all", lambda clean: True)):     # family copy, unfiltered copy
        for cid, _, kind, home, test, fewest in DUBS:
            mine = sorted((t for t in titles if t[1][2]["type"] == kind and test(*t[1][:2]) and wants(t[1][3])), key=lambda t: t[0].get(home, 10**6))
            metas = list({t[1][2]["id"]: t[1][2] for t in mine}.values())
            assert len(metas) >= fewest, f"{cid} has only {len(metas)} titles; keeping the last published build"
            write_pages(out / folder, kind, cid, metas)
        (out / folder / "manifest.json").write_text(json.dumps({
            "id": "community.hindidub.all", "version": f"1.0.{datetime.date.today():%Y%m%d}",
            "name": "Hindi Dubbed", "description": "Chinese, Korean, Turkish, South Indian, Hollywood and anime titles that stream with Hindi audio in India.",
            "resources": ["catalog"], "types": ["series", "movie"], "idPrefixes": ["tt", "tmdb:"],
            "catalogs": [{"type": kind, "id": cid, "name": name, "extra": [{"name": "skip"}]} for cid, name, kind, *_ in DUBS],
            "behaviorHints": {"configurable": False},
        }, ensure_ascii=False, indent=1))
    print("only in the unfiltered copy:", [t[1][2]["name"] for t in titles if not t[1][3]])


def main(out):
    latest = {}
    for title, day in rows():
        b = base_title(title)
        if b and (b not in latest or day > latest[b]):
            latest[b] = day
    with cf.ThreadPoolExecutor(8) as ex:
        found = dict(zip(latest, ex.map(match, latest)))
    shows = {}
    for b, m in found.items():
        if m and (m["id"] not in shows or latest[b] > shows[m["id"]]["_day"]):
            shows[m["id"]] = {**m, "_day": latest[b]}
    out = Path(out)
    catalogs = [("series", "hindi-dub-anime", "Hindi Dubbed Anime"), ("movie", "hindi-dub-anime-movies", "Hindi Dubbed Anime Movies")]
    for kind, cid, _ in catalogs:
        items = sorted((s for s in shows.values() if s["type"] == kind), key=lambda s: s["_day"], reverse=True)
        metas = [{k: v for k, v in s.items() if k != "_day" and v} | {"releaseInfo": f"Hindi {s['_day']:%b %Y}", "genres": ["Anime", "Hindi Dub"]} for s in items]
        write_pages(out, kind, cid, metas)
    build_dubs(out)
    with cf.ThreadPoolExecutor(8) as ex:
        kids = [{k: v for k, v in m.items() if v} for m in ex.map(kid, KIDS)]
    d = out / "catalog" / "series"
    d.mkdir(parents=True, exist_ok=True)
    (d / "hindi-kids-classics.json").write_text(json.dumps({"metas": kids}, ensure_ascii=False))
    print(f"hindi-kids-classics: {len(kids)} titles")
    unmatched = sorted(b for b, m in found.items() if not m)
    print(f"unmatched {len(unmatched)}: {unmatched[:20]}")
    manifest = {
        "id": "community.hindidub.anime", "version": f"1.0.{datetime.date.today():%Y%m%d}",
        "name": "Hindi Dubbed Anime", "description": "Anime with an official Crunchyroll Hindi dub, newest first, plus Hindi-dubbed kids classics.",
        "resources": ["catalog"], "types": ["series", "movie"], "idPrefixes": ["tt", "tmdb:"],
        "catalogs": [{"type": t, "id": c, "name": n, "extra": [{"name": "skip"}]} for t, c, n in catalogs]
        + [{"type": "series", "id": "hindi-kids-classics", "name": "Hindi Kids Classics"}],
        "behaviorHints": {"configurable": False},
    }
    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main(sys.argv[1])
