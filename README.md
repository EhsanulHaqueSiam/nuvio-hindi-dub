# Hindi Dubbed Anime (Nuvio / Stremio catalog)

Two catalog rows, newest Hindi release first: **Hindi Dubbed Anime** (series) and **Hindi Dubbed Anime Movies**,
plus a fixed **Hindi Kids Classics** row (Doraemon, Shinchan, Ninja Hattori, Pokemon, Oggy, Ben 10, Beyblade, Kiteretsu;
`KIDS` in `build.py`). Built daily from Anime Mirchi's Crunchyroll Hindi-dub lineup, matched on TMDB, emitted with IMDb ids so your
metadata and stream addons handle the rest.

A second addon, **Hindi Dubbed** (`dubs/manifest.json`; `dubs-all/manifest.json` is the same without the adult filter), has one row per kind of foreign title with a Hindi dub (`DUBS` in `build.py`): Chinese dramas, Chinese anime, Chinese
movies, Korean dramas and movies, popular anime, anime movies, Japanese dramas and movies, Turkish and world shows, world movies, South Indian movies, Hollywood movies
and shows. A title counts when JustWatch lists Hindi audio for it on any Indian streaming service. Rebuilt daily; a build that
comes back too small fails, so the last good one stays up.

Install: `https://ehsanulhaquesiam.github.io/nuvio-hindi-dub/manifest.json` and
`https://ehsanulhaquesiam.github.io/nuvio-hindi-dub/dubs/manifest.json`

Local build: `TMDB_API_KEY=... python3 build.py site`

Also publishes two Nuvio plugin repositories (D3adlyRocket's scrapers by absolute URL):
`https://ehsanulhaquesiam.github.io/nuvio-hindi-dub/plugins/hindi-fast/manifest.json` (Castle) and
`https://ehsanulhaquesiam.github.io/nuvio-hindi-dub/plugins/hindi-anime-ott/manifest.json` (AnimeDekho, NetMirror).
