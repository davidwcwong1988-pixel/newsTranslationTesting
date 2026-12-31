# Racing names in English, Chinese and Japanese

Horses, jockeys, trainers and races of Hong Kong and Japan, collected from public websites on 30 December 2026. The files use the app's [term list columns](../README.md#term-lists).

**To use the names in the app**, upload `racing-names.csv` on the Term lists page. It holds every name below except the ones in `racing-names-ordinary-words.csv`.

| File | Rows | With Chinese | With Japanese |
|---|---|---|---|
| `racing-names.csv` (all types, for upload) | 29,369 | 8,126 | 26,685 |
| `racing-names-ordinary-words.csv` | 415 | 415 | 343 |
| `japan-horses-active.csv` | 11,920 | 1,304 | 11,920 |
| `horses-retired-and-overseas.csv` | 13,898 | 4,077 | 13,807 |
| `hong-kong-horses-active.csv` | 1,416 | 1,416 | 20 |
| `hong-kong-horses-recent.csv` | 345 | 345 | 8 |
| `japan-jockeys.csv` | 194 | 144 | 194 |
| `japan-trainers.csv` | 237 | 200 | 237 |
| `hong-kong-jockeys.csv` | 47 | 47 | 24 |
| `hong-kong-trainers.csv` | 39 | 39 | 13 |
| `japan-races.csv` | 956 | 151 | 930 |
| `hong-kong-races.csv` | 872 | 872 | 1 |

`racing-names-ordinary-words.csv` holds names such as However, Japan and August. Don't upload it whole, because the app would read those words as names in ordinary sentences. If an article is about one of these horses, copy its row into a list of its own.

## Sources

The columns `Chinese source`, `Japanese source` and `English source` say where each name comes from.

- **[Hong Kong Jockey Club](https://racing.hkjc.com/):** its horse list, 2025/26 results, and results of overseas races since 2013.
- **[JRA](https://www.jra.go.jp/):** the English and Japanese result pages of its 2026 races, matched by JRA's horse ID.
- **[Wikidata](https://www.wikidata.org/):** edited by volunteers, so check these names before you rely on them.
- **Reference translation:** the Chinese names of two races, Hanshin Cup and Ocean Stakes.

An empty Chinese cell means that no published Hong Kong name was found. None were made up. This project isn't connected with these organisations.

## Limits

- "Active" in Japan means that the horse ran in a JRA race in 2026. Horses that ran only on local (NAR) tracks are not covered, apart from some in Wikidata.
- Hong Kong races cover meetings from late July 2025 to 29 December 2026.
- Hong Kong jockeys and trainers are those with a top-four finish in that period, so visitors are included.
- Two horses can share an English name. Both rows are kept.
