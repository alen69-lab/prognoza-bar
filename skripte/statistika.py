#!/usr/bin/env python3
"""Statistika: jednom dnevno (prvo pokretanje poslije ponoći po lokalnom vremenu) pokreće learn.py
nad cijelom arhivom i upisuje docs/data/model/latest.json; ponedjeljkom i sedmični izvještaj.
Sa argumentom "uvijek" računa bez obzira na to da li je danas već računato.
"""
import datetime, glob, json, os, subprocess, sys
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.environ.get('PROGNOZA_OUT', 'izlaz')
DATA = os.environ.get('PROGNOZA_DATA', 'docs/data')
today = datetime.datetime.now(ZoneInfo('Europe/Podgorica')).date()
mp = os.path.join(DATA, 'model', 'latest.json')
if os.path.exists(mp) and 'uvijek' not in sys.argv:
    m = json.load(open(mp, encoding='utf-8'))
    upd = (m.get('verdict') or {}).get('date')
    if upd == today.isoformat():
        print('statistika je danas već izračunata')
        sys.exit(0)

env = dict(os.environ, PROGNOZA_OUT=OUT)
r = subprocess.run([sys.executable, os.path.join(HERE, 'learn.py'), os.path.join(DATA, 'pairs'), os.path.join(DATA, 'runs'), 'new',
                    os.path.join(DATA, 'rpairs')], capture_output=True, text=True, env=env)
sys.stderr.write(r.stderr[-3000:])
if r.returncode:
    sys.exit('learn.py nije uspio')
writes = json.loads(r.stdout.strip().splitlines()[0])
os.makedirs(os.path.join(DATA, 'model'), exist_ok=True)
os.makedirs(os.path.join(DATA, 'reports'), exist_ok=True)
for w in writes:
    src = json.load(open(w['file_path'], encoding='utf-8'))
    dst = os.path.join(DATA, w['collection'], w['doc_id'] + '.json')
    json.dump(src, open(dst, 'w', encoding='utf-8'), separators=(',', ':'), ensure_ascii=False)
reps = []
for f in glob.glob(os.path.join(DATA, 'reports', '*.json')):
    try:
        reps.append(json.load(open(f, encoding='utf-8')))
    except Exception:
        pass
reps.sort(key=lambda x: x.get('date', ''), reverse=True)
os.makedirs(os.path.join(DATA, 'index'), exist_ok=True)
json.dump(reps[:4], open(os.path.join(DATA, 'index', 'reports.json'), 'w', encoding='utf-8'), separators=(',', ':'), ensure_ascii=False)
print('statistika izračunata:', ', '.join(f"{w['collection']}/{w['doc_id']}" for w in writes))
