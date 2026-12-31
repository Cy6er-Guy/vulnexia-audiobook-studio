#!/usr/bin/env bash
# Optional host cron: no API key, opted-in deletion, no direct path guessing.
set -euo pipefail
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
cd -- "$(dirname -- "$(realpath -- "$0")")/.."
mode=${1:---dry-run}
[[ "$mode" == --apply || "$mode" == --dry-run ]] || { echo 'Usage: --dry-run | --apply'; exit 2; }
exec 9>.cleanup-published.lock
flock -n 9 || exit 0
docker compose exec -T worker python - "$mode" <<'PY'
import datetime as dt
import json
import os
import sys
import urllib.parse
import urllib.request
from app import autopilot as a, db
from app.postiz import Postiz
from app.publication import date, youtube_id, reclaim
from app.providers.workspace import NoRedirect

apply = sys.argv[1] == '--apply'
UTC = dt.timezone.utc
now = dt.datetime.now(UTC)
print('=== Nettoyage YouTube oEmbed ===', now.isoformat(), sys.argv[1], flush=True)
if os.getenv('PUBLISHED_VIDEO_CLEANUP', '1') != '1':
    raise SystemExit('Nettoyage désactivé dans la configuration.')
with db.connection() as c:
    a.tables(c)
    rows = [json.loads(x[0]) for x in c.execute('SELECT body FROM auto_runs')]
rows.sort(key=lambda r: r.get('cron_cleanup_checked') or 0)
checked = removed = freed = legacy = 0
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
for r in rows:
    if (r.get('state') != 'scheduled' or not r.get('post_id') or not r.get('project')
            or r.get('local_media_removed') or not r.get('publication_date')):
        continue
    s = r.get('delivery_settings') or r['settings']
    if s.get('publication') != 'automatic' or s.get('visibility') not in ('public', 'unlisted'):
        continue
    instance = s.get('postiz_instance', 'primary')
    if os.getenv('YOUTUBE_DATA_API_KEY') or (instance == 'secondary' and os.getenv('YOUTUBE_SECONDARY_DATA_API_KEY')):
        continue
    try:
        when = date(r['publication_date'])
        if now - when < dt.timedelta(hours=24):
            continue
        if not r.get('media_manifest'):
            legacy += 1
            continue
        if checked >= 20:
            break
        checked += 1
        if apply:
            a.update(r['id'], cron_cleanup_checked=now.timestamp())
        query = urllib.parse.urlencode({'startDate': (when-dt.timedelta(days=1)).isoformat(),
                                        'endDate': (when+dt.timedelta(days=1)).isoformat()})
        matches = [p for p in Postiz(instance).request('/posts?'+query)['posts'] if p.get('id') == r['post_id']]
        if len(matches) != 1:
            raise ValueError('Publication introuvable')
        p = matches[0]; channel = p.get('integration') or {}
        if (p.get('state') != 'PUBLISHED' or p.get('error') or channel.get('id') != s.get('channel')
                or channel.get('providerIdentifier') != 'youtube'
                or now-date(p['publishDate']) < dt.timedelta(hours=24)):
            raise ValueError('Publication non confirmée ou trop récente')
        ident = youtube_id(p.get('releaseURL'))
        if not ident:
            raise ValueError('URL YouTube invalide')
        url = 'https://www.youtube.com/watch?v='+ident
        params = urllib.parse.urlencode({'url': url, 'format': 'json'})
        with opener.open('https://www.youtube.com/oembed?'+params, timeout=20) as response:
            meta = json.loads(response.read(100000))
        title = r.get('seo', {}).get('title')
        if (not title or meta.get('title') != title or meta.get('provider_name') != 'YouTube' or meta.get('type') != 'video'):
            raise ValueError('Métadonnées YouTube non conformes')
        current = dt.datetime.now(UTC)
        signature = {'video_id': ident, 'post_id': r['post_id'], 'published_at': p['publishDate'], 'title': title}
        old = r.get('cron_cleanup_probe') or {}
        first = old.get('first_seen', current.timestamp()) if old.get('signature') == signature else current.timestamp()
        size = sum(f['size'] for f in r['media_manifest'].values())
        print('Candidate :', title, url, round(size/1048576, 2), 'Mio', flush=True)
        if not apply:
            continue
        a.update(r['id'], cron_cleanup_probe={'signature': signature, 'first_seen': first})
        if current.timestamp()-first < 900:
            print('Première confirmation enregistrée', flush=True); continue
        proof = {'video_id': ident, 'url': url, 'privacy': 'public_or_unlisted', 'method': 'postiz_oembed',
                 'published_at': p['publishDate'], 'checked_at': current.timestamp(), 'first_seen': first}
        a.update(r['id'], publication_proof=proof)
        if reclaim(r, proof, current):
            with db.connection() as c:
                saved = json.loads(c.execute('SELECT body FROM auto_runs WHERE id=?', (r['id'],)).fetchone()[0])
            freed += saved.get('cleanup_bytes', 0); removed += 1
            print('MP4 locaux supprimés', flush=True)
        else:
            print('Projet protégé', flush=True)
    except Exception as exc:
        print('Conservée :', r['id'], type(exc).__name__, flush=True)
        if apply:
            a.update(r['id'], cron_cleanup_probe=None)
print('Publications contrôlées :', checked)
print('Anciens projets protégés sans manifeste :', legacy)
print('Projets nettoyés :', removed)
print('Espace libéré :', round(freed/1073741824, 3), 'Gio')
PY
