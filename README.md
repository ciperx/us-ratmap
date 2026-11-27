# US Rat Map

A single interactive map of rodent complaints filed through US municipal 311
systems. The data is public but fragmented across a dozen city portals, each with
its own schema, date format and classification vocabulary. This project
consolidates it into one normalised dataset you can filter by city, date and
complaint type, then export to CSV.

**Live:** https://ratmap.pages.dev
**Data:** `data/rats.json` (normalised), `data/rats.csv` (flat), `data/cities.json` (coverage)

## Cities covered

| City | Dataset | Coordinates | Status |
|---|---|---|---|
| New York City, NY | NYC Open Data `erm2-nwe9` (311 Service Requests) | yes | **live, primary** |
| Chicago, IL | Chicago Data Portal `uqhs-j723` / `97t6-zrhs` | yes | stale — last record Dec 2018 |
| San Francisco, CA | DataSF `vw6y-z8j6` | yes | no rodent category in the feed |
| Austin, TX | Austin Open Data `xwdj-i9he` | yes | no rodent category in the feed |
| Washington, DC | DCGIS ServiceRequests MapServer | n/a | endpoint retired |

Run `python3 fetch_rats.py` and read `data/cities.json` for the exact record count,
earliest and latest complaint date per city — those figures move every day.

NYC `erm2-nwe9` is the only US municipal feed this project found that publishes
rodent complaints **with coordinates and current dates**, so it is the only city
enabled by default. The other adapters stay in the file behind a `verified_live`
flag: flip it once the city starts publishing again and the fetcher picks it up.
Adding a city is a single dict entry — endpoint, date field, type field, lat/lon
keys.

## Standardisation

Each record carries both vocabularies:

- `native_type` / `native_detail` — exactly what the city called it
  (`Rodent Baiting/Rat Complaint`, `Rat Sighting`, `SGA`, …)
- `standard_type` — one of `rat_sighting`, `rodent_baiting`,
  `rodent_inspection`, `rodent_complaint`

The mapping is deliberately conservative: anything with *bait* becomes
`rodent_baiting`, anything with *sighting* becomes `rat_sighting`, everything else
falls back to `rodent_complaint`. The original string is never discarded, so you
can re-derive your own taxonomy from `data/rats.csv` without re-fetching.

Every record also keeps `source_dataset`, so any row can be traced to the exact
portal endpoint that produced it.

## Refresh

`fetch_rats.py` is a plain stdlib script — no dependencies, no API key.

```bash
python3 fetch_rats.py                    # all cities, 2-year lookback
python3 fetch_rats.py --days 90          # shorter window
python3 fetch_rats.py --city nyc --city chicago
```

It pages through each Socrata/ArcGIS endpoint at 1000 rows per request, respecting
the portal's `$limit`/`$offset` paging, normalises the date into ISO 8601, drops
records without coordinates (they cannot be mapped) and writes `data/rats.json`
plus `data/rats.csv`. Re-running it is the refresh process: the script is
idempotent, so a cron job or GitHub Action on the same command keeps the dataset
current.

## Limitations

- **Complaint volume is not rat population.** Reporting behaviour, 311 access and
  city size dominate the counts. A dense cluster of dots means people called, not
  necessarily that rats live there.
- Records with missing coordinates are excluded from the map but still counted in
  `data/cities.json` totals where the portal returned them.
- Coverage per city depends on what that portal publishes publicly. Chicago's main
  311 dataset has no coordinates, so this project uses the dedicated *Rodent
  Baiting* dataset instead, which does.
- Historical depth varies: some cities go back a decade, others only a few years.
  The per-city `earliest` date in `data/cities.json` is authoritative.
- The map draws one marker per (city, complaint type) cluster at the first record's
  coordinates so a 40,000-row dataset stays responsive in a browser. The CSV export
  always contains every individual record.

## Stack

Static site: one HTML file, Leaflet for the map, no build step, no server. Data is
fetched offline by the Python script and committed as JSON, so the page loads from
a CDN with no backend.

## License

MIT
