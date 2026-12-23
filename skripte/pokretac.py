#!/usr/bin/env python3
"""Pokretač poslova unutar GitHub-a, jer GitHub zakazana pokretanja (cron) kasne ili ih preskače.

  python skripte/pokretac.py pokreni   posao "Pokretač" (sat.yml): zakaže sljedeći krug i pokrene ono što je na redu
  python skripte/pokretac.py cuvar     iz satnog posla i proračuna: ako lanac Pokretača ne radi, pokrene ga

Lanac: sat.yml čeka na okruženju "svaki-sat" (Settings > Environments, Wait timer 55 min). Čekanje ne zauzima server.
Kočnica: ako čekanje nije podešeno, posao bi krenuo odmah i pokretao se bez prestanka. Zato krug koji je čekao manje
od 40 minuta ne zakazuje sljedeći i završava greškom.
Cron rasporedi ostaju kao rezerva. Treba GH_TOKEN sa dozvolom actions: write.
"""
import datetime, json, os, subprocess, sys
from zoneinfo import ZoneInfo

REPO = os.environ['GITHUB_REPOSITORY']
RUN = os.environ.get('GITHUB_RUN_ID', '')
GRANA = os.environ.get('GITHUB_REF_NAME') or 'main'
OKR = 'svaki-sat'
NOW = datetime.datetime.now(datetime.timezone.utc)
MIN_CEKANJE = 40


def api(path):
    r = subprocess.run(['gh', 'api', f'repos/{REPO}/{path}'], capture_output=True, text=True, timeout=60)
    if r.returncode:
        raise RuntimeError((r.stderr or r.stdout).strip()[:300])
    return json.loads(r.stdout)


def start(wf):
    r = subprocess.run(['gh', 'workflow', 'run', wf, '-R', REPO, '--ref', GRANA], capture_output=True, text=True, timeout=60)
    print(f'{wf}: ' + ('pokrenut' if r.returncode == 0 else 'NIJE pokrenut: ' + r.stderr.strip()[:300]))
    return r.returncode == 0


def age(run):
    return (NOW - datetime.datetime.fromisoformat(run['created_at'].replace('Z', '+00:00'))).total_seconds() / 60


def runs(wf):
    return [r for r in api(f'actions/workflows/{wf}/runs?per_page=20')['workflow_runs'] if str(r['id']) != RUN]


def active(wf):
    return any(r['status'] != 'completed' for r in runs(wf))


def cekanje():
    """Wait timer of the environment in minutes; 0 when it is not set up."""
    try:
        rules = api(f'environments/{OKR}').get('protection_rules') or []
    except RuntimeError:
        return 0
    return max([r.get('wait_timer') or 0 for r in rules if r.get('type') == 'wait_timer'] or [0])


def pokreni():
    me = api(f'actions/runs/{RUN}')
    if age(me) < MIN_CEKANJE:
        sys.exit(f'Ovaj krug je čekao {age(me):.0f} min, manje od {MIN_CEKANJE}. Sljedeći se ne zakazuje. '
                 f'Provjeri Settings > Environments > {OKR} > Wait timer (treba 55).')
    ok = True
    if active('sat.yml'):
        print('sat.yml: sljedeći krug već čeka')
    else:
        ok = start('sat.yml')  # first, so the chain survives an error below

    if any(r['status'] != 'completed' or age(r) < 30 for r in runs('uzivo.yml')):
        print('uzivo.yml: radi ili je nedavno pokrenut')
    else:
        ok &= start('uzivo.yml')

    # one group: a job waiting in it would be replaced by a newer one, so nothing is started while any of them is active
    if any(active(w) for w in ('prognoza.yml', 'dopuna.yml', 'izvjestaj.yml')):
        print('prognoza/dopuna/izvještaj: jedan od njih već radi')
        return ok
    loc = NOW.astimezone(ZoneInfo('Europe/Podgorica'))
    if loc.weekday() == 0 and loc.hour >= 7 and not os.path.exists(f'docs/izvjestaji/izvjestaj-{loc.date()}.pdf') \
            and not any(age(r) < 12 * 60 for r in runs('izvjestaj.yml')):
        return start('izvjestaj.yml') and ok
    last = min([age(r) for r in runs('prognoza.yml')] or [1e9])
    if last >= 165:
        ok &= start('prognoza.yml')
    else:
        print(f'prognoza.yml: zadnji prije {last:.0f} min, na redu je na 3 sata')
    return ok


def cuvar():
    w = cekanje()
    if w < MIN_CEKANJE:
        print(f'Pokretač nije podešen: okruženje {OKR} nema Wait timer od bar {MIN_CEKANJE} min (sada {w}). Radi samo cron.')
    elif active('sat.yml'):
        print('Pokretač radi')
    else:
        start('sat.yml')


if sys.argv[1:] == ['pokreni']:
    sys.exit(0 if pokreni() else 1)
elif sys.argv[1:] == ['cuvar']:
    try:
        cuvar()
    except Exception as e:  # the guard must not stop measurements or the forecast
        print('čuvar:', e)
else:
    sys.exit(__doc__)
