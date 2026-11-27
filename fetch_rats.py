#!/usr/bin/env python3
"""Fetch rat/rodent 311 complaints from US municipal open-data portals.

Writes a normalised JSON dataset (and CSV) to ./data/. Every record keeps the
city's own classification next to a standard one, plus lat/lon when the city
published them.

Usage:
  python3 fetch_rats.py                 # all cities, default lookback
  python3 fetch_rats.py --days 365      # shorter window
  python3 fetch_rats.py --city nyc      # one city
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

OUT = Path(__file__).resolve().parent / 'data'
UA = {'user-agent': 'ratmap/1.0 (+https://github.com)'}

# Each city: dataset endpoint, date field, native classification field, and the
# value filter that keeps rodent complaints. Coordinates are read per city.
CITIES: dict[str, dict] = {
    'nyc': {
        'verified_live': True,
        'name': 'New York City, NY',
        'endpoint': 'https://data.cityofnewyork.us/resource/erm2-nwe9.json',
        'where': "complaint_type like '%Rodent%'",
        'date_field': 'created_date',
        'type_field': 'complaint_type',
        'native_detail': 'descriptor',
        'lat': 'latitude',
        'lon': 'longitude',
        'date_format': 'iso',
        'flag': 'Rodent',
    },
    'chicago': {  # unverified — excluded by default
        'name': 'Chicago, IL',
        'endpoint': 'https://data.cityofchicago.org/resource/uqhs-j723.json',
        'where': None,
        'date_field': 'creation_date',
        'type_field': 'type_of_service_request',
        'native_detail': 'type_of_service_request',
        'lat': 'latitude',
        'lon': 'longitude',
        'date_format': 'iso',
    },
    'sf': {  # unverified — excluded by default
        'name': 'San Francisco, CA',
        'endpoint': 'https://data.sf.gov/resource/vw6y-z8j6.json',
        'where': ("(service_details like '%Rat%' OR service_details like '%Rodent%' "
                  "OR service_name like '%Rodent%' OR service_details like '%rodent%')"),
        'date_field': 'requested_datetime',
        'type_field': 'service_name',
        'native_detail': 'service_details',
        'lat': 'lat',
        'lon': 'long',
        'date_format': 'iso',
    },
    'boston': {  # unverified — excluded by default
        'name': 'Boston, MA',
        'endpoint': 'https://data.boston.gov/api/3/action/datastore_search_sql',
        'sql': None,  # filled per query
        'date_field': 'open_dt',
        'type_field': 'type',
        'native_detail': 'case_title',
        'lat': 'latitude',
        'lon': 'longitude',
        'date_format': 'iso',
        'ckan': 'b7a2b1a3dd3e4c2c9a1c1a4b6b1e6c1a_0',
    },
    'austin': {  # unverified — excluded by default
        'name': 'Austin, TX',
        'endpoint': 'https://data.austintexas.gov/resource/xwdj-i9he.json',
        'where': ("(sr_type_desc like '%Rodent%' OR sr_type_desc like '%Rat%')"),
        'date_field': 'sr_created_date',
        'type_field': 'sr_type_desc',
        'native_detail': 'sr_type_desc',
        'lat': 'sr_location_lat',
        'lon': 'sr_location_long',
        'date_format': 'iso',
    },
    'dc': {  # unverified — excluded by default
        'name': 'Washington, DC',
        'endpoint': 'https://maps2.dcgis.dc.gov/dcgis/rest/services/DCGIS_DATA/'
                    'ServiceRequests_WebMercator/MapServer/1/query',
        'arcgis': True,
        'where': "SERVICECODE = 'S031'",
        'date_field': 'ADDDATE',
        'type_field': 'SERVICECODEDESCRIPTION',
        'native_detail': 'SERVICECODEDESCRIPTION',
        'date_format': 'ms',
    },
}


def _get(url: str, timeout: int = 180):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode('utf-8', 'replace'))


def _iso(value) -> str | None:
    """Normalise the many date shapes these portals return."""
    if value in (None, ''):
        return None
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(value / 1000, tz=timezone.utc).isoformat()
        except Exception:
            return None
    s = str(value).strip()
    for fmt in ('%Y-%m-%dT%H:%M:%S.%f', '%Y-%m-%dT%H:%M:%S', '%Y-%m-%d %H:%M:%S',
                '%Y-%m-%d', '%m/%d/%Y %I:%M:%S %p', '%m/%d/%Y'):
        try:
            return datetime.strptime(s[:len(fmt) + 2 if '%f' in fmt else len(s[:19])], fmt).isoformat()
        except Exception:
            continue
    try:
        return datetime.fromisoformat(s.replace('Z', '+00:00')).isoformat()
    except Exception:
        return None


def _std_type(native: str) -> str:
    low = (native or '').lower()
    if 'bait' in low:
        return 'rodent_baiting'
    if 'sighting' in low or 'rat sighting' in low:
        return 'rat_sighting'
    if 'inspection' in low:
        return 'rodent_inspection'
    return 'rodent_complaint'


def fetch_socrata(city: str, cfg: dict, since: str, limit: int) -> list[dict]:
    rows: list[dict] = []
    offset = 0
    page = 1000
    where = cfg['where'] or '1=1'
    if cfg.get('date_field'):
        where = f"{where} AND {cfg['date_field']} >= '{since}'"
    while len(rows) < limit:
        params = {'$where': where, '$limit': page, '$offset': offset,
                  '$order': f"{cfg['date_field']} DESC"}
        url = f"{cfg['endpoint']}?{urllib.parse.urlencode(params)}"
        try:
            batch = _get(url)
        except Exception as e:
            print(f'  {city}: stop at offset {offset} ({str(e)[:80]})', file=sys.stderr)
            break
        if not isinstance(batch, list) or not batch:
            break
        for r in batch:
            lat = r.get(cfg['lat']) if cfg.get('lat') else None
            lon = r.get(cfg['lon']) if cfg.get('lon') else None
            loc = r.get('location') or {}
            if (lat is None or lon is None) and isinstance(loc, dict):
                lat = loc.get('latitude') or lat
                lon = loc.get('longitude') or lon
            if lat is None or lon is None:
                continue
            try:
                lat_f, lon_f = float(lat), float(lon)
            except Exception:
                continue
            native = str(r.get(cfg['type_field']) or '')
            detail = str(r.get(cfg.get('native_detail') or cfg['type_field']) or '')
            rows.append({
                'city': city,
                'city_name': cfg['name'],
                'complaint_date': _iso(r.get(cfg['date_field'])),
                'lat': lat_f,
                'lon': lon_f,
                'standard_type': _std_type(native + ' ' + detail),
                'native_type': native,
                'native_detail': detail,
                'status': r.get('status') or r.get('status_description') or '',
                'source_dataset': cfg['endpoint'],
            })
        offset += page
        if len(batch) < page:
            break
        time.sleep(0.15)
    return rows


def fetch_arcgis(city: str, cfg: dict, since: str, limit: int) -> list[dict]:
    rows: list[dict] = []
    offset = 0
    page = 1000
    while len(rows) < limit:
        params = {
            'where': cfg['where'],
            'outFields': '*',
            'returnGeometry': 'true',
            'outSR': '4326',
            'f': 'json',
            'resultOffset': offset,
            'resultRecordCount': page,
        }
        url = f"{cfg['endpoint']}?{urllib.parse.urlencode(params)}"
        try:
            d = _get(url)
        except Exception as e:
            print(f'  {city}: stop ({str(e)[:80]})', file=sys.stderr)
            break
        feats = d.get('features') or []
        if not feats:
            break
        for f in feats:
            a = f.get('attributes') or {}
            g = f.get('geometry') or {}
            lat, lon = g.get('y'), g.get('x')
            if lat is None or lon is None:
                continue
            native = str(a.get(cfg['type_field']) or '')
            rows.append({
                'city': city,
                'city_name': cfg['name'],
                'complaint_date': _iso(a.get(cfg['date_field'])),
                'lat': float(lat),
                'lon': float(lon),
                'standard_type': _std_type(native),
                'native_type': native,
                'native_detail': str(a.get(cfg.get('native_detail') or '') or ''),
                'status': str(a.get('SERVICESTATUS') or ''),
                'source_dataset': cfg['endpoint'],
            })
        offset += page
        if len(feats) < page:
            break
        time.sleep(0.2)
    return rows


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--days', type=int, default=730)
    ap.add_argument('--city', action='append', default=None)
    ap.add_argument('--limit', type=int, default=40000)
    a = ap.parse_args()

    since = (datetime.now(timezone.utc) - timedelta(days=a.days)).strftime('%Y-%m-%dT00:00:00')
    wanted = a.city or [c for c in CITIES if CITIES[c].get('verified_live')]

    OUT.mkdir(parents=True, exist_ok=True)
    all_rows: list[dict] = []
    stats: dict[str, dict] = {}

    for city in wanted:
        cfg = CITIES.get(city)
        if not cfg:
            print(f'skip unknown city {city}', file=sys.stderr)
            continue
        print(f'fetching {city}...', flush=True)
        rows = fetch_arcgis(city, cfg, since, a.limit) if cfg.get('arcgis') \
            else fetch_socrata(city, cfg, since, a.limit)
        all_rows.extend(rows)
        dates = [r['complaint_date'] for r in rows if r['complaint_date']]
        stats[city] = {
            'name': cfg['name'],
            'records': len(rows),
            'earliest': min(dates) if dates else None,
            'latest': max(dates) if dates else None,
            'dataset': cfg['endpoint'],
        }
        print(f'  {city}: {len(rows)} geocoded rodent complaints', flush=True)

    all_rows.sort(key=lambda r: r['complaint_date'] or '')

    (OUT / 'rats.json').write_text(json.dumps({
        'generated_at': datetime.now(timezone.utc).isoformat(),
        'lookback_days': a.days,
        'cities': stats,
        'count': len(all_rows),
        'records': all_rows,
    }, separators=(',', ':')))

    with (OUT / 'rats.csv').open('w', newline='') as fh:
        w = csv.DictWriter(fh, fieldnames=list(all_rows[0].keys()) if all_rows else ['city'])
        w.writeheader()
        w.writerows(all_rows)

    (OUT / 'cities.json').write_text(json.dumps(stats, indent=1))
    print(f'\ntotal {len(all_rows)} records across {len(stats)} cities')
    for c, s in stats.items():
        print(f"  {s['name']}: {s['records']} records, {s['earliest'] or '?'} .. {s['latest'] or '?'}")


if __name__ == '__main__':
    main()
