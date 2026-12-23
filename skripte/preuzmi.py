#!/usr/bin/env python3
"""Preuzimanje u pregledniku bez ekrana, otvorenom na www.meteo.co.me.

  python preuzmi.py          puni proračun: skripte/refresh.js (ZHMS + Open-Meteo) -> izlaz/sirovo.json,
                             članovi ansambla za 8 dana -> izlaz/clanovi.json
  python preuzmi.py uzivo    satno: skripte/uzivo.js (posljednja mjerenja ZHMS) -> izlaz/uzivo.json

Skripte čitaju stranice ZHMS-a relativnim adresama, kao i sama stranica ZHMS-a, pa moraju da rade unutar meteo.co.me.
Klimatske normale 1991-2020 se čuvaju u cache/normale.json i preuzimaju ponovo jednom mjesečno.
PROGNOZA_DANA (npr. 90) traži duži niz mjerenja ZHMS-a i prognoza za jednokratnu dopunu arhive.
"""
import asyncio, json, os, sys, time
from playwright.async_api import async_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OUT = os.environ.get('PROGNOZA_OUT', 'izlaz')
CACHE = os.path.join(ROOT, 'cache', 'normale.json')
MODE = sys.argv[1] if len(sys.argv) > 1 else 'puni'
os.makedirs(OUT, exist_ok=True)


async def open_zhms(p):
    browser = await p.chromium.launch()
    page = await browser.new_page(locale='sr-ME', timezone_id='Europe/Podgorica')
    last = None
    for _ in range(2):
        try:
            await page.goto('https://www.meteo.co.me/', wait_until='domcontentloaded', timeout=60000)
            return browser, page
        except Exception as e:  # ZHMS sajt zna da odgovara sporo
            last = e
            await asyncio.sleep(15)
    await browser.close()
    raise SystemExit(f'meteo.co.me nije dostupan: {last}')


async def open_plain(p):
    """Without meteo.co.me: a page on Open-Meteo's own domain, so the model part of refresh.js still runs."""
    browser = await p.chromium.launch()
    page = await browser.new_page(locale='sr-ME', timezone_id='Europe/Podgorica')
    try:
        await page.goto('https://api.open-meteo.com/v1/forecast?latitude=42.1&longitude=19.1&current=temperature_2m',
                        wait_until='domcontentloaded', timeout=60000)
    except Exception:
        pass
    return browser, page


async def puni():
    zhms_err = None
    async with async_playwright() as p:
        try:
            browser, page = await open_zhms(p)
        except SystemExit as e:
            # Models and ensembles do not depend on ZHMS: they are still fetched and written, and this step still
            # ends with an error, so the unreachable ZHMS stays visible in Actions.
            zhms_err = str(e)
            browser, page = await open_plain(p)
        if os.path.exists(CACHE) and time.time() - os.path.getmtime(CACHE) < 32 * 86400:
            await page.evaluate('x => { window.__barNormals = x; }', json.load(open(CACHE, encoding='utf-8')))
        dana = int(os.environ.get('PROGNOZA_DANA') or 12)
        if dana > 12:
            await page.evaluate(f'window.__barDays = {dana}')
        summary = await page.evaluate(open(os.path.join(HERE, 'refresh.js'), encoding='utf-8').read())
        raw = await page.evaluate('window.__barOut')
        em = await page.evaluate('window.__barEM || null')
        norm = await page.evaluate('window.__barNormRaw || null')
        await browser.close()
    open(os.path.join(OUT, 'sirovo.json'), 'w', encoding='utf-8').write(raw)
    if em:
        open(os.path.join(OUT, 'clanovi.json'), 'w', encoding='utf-8').write(em)
    if norm and len(norm) > 100000:
        os.makedirs(os.path.dirname(CACHE), exist_ok=True)
        open(CACHE, 'w', encoding='utf-8').write(norm)
    print(json.dumps({k: summary.get(k) for k in ('bytes', 'models', 'ens', 'errs', 'pairDays', 'rpairDays', 'obsHours', 'now')}, ensure_ascii=False))
    if len(summary.get('models') or []) < 3:
        sys.exit('Stiglo je manje od 3 modela; ništa se ne upisuje.')
    if not any((summary.get('ens') or {}).values()):
        sys.exit('Ansambl nije vratio nijednog člana; ništa se ne upisuje.')
    open(os.path.join(OUT, 'stranica.ok'), 'w').write('1')  # the page data may be written
    if zhms_err:
        sys.exit(zhms_err + ' (prognoza modela je preuzeta i upisuje se bez novih podataka ZHMS)')


async def uzivo():
    async with async_playwright() as p:
        browser, page = await open_zhms(p)
        summary = await page.evaluate(open(os.path.join(HERE, 'uzivo.js'), encoding='utf-8').read())
        raw = await page.evaluate('window.__uzOut')
        await browser.close()
    open(os.path.join(OUT, 'uzivo.json'), 'w', encoding='utf-8').write(raw)
    print(json.dumps(summary, ensure_ascii=False))
    if not summary.get('stanica') and not summary.get('grupe'):
        sys.exit('ZHMS nije vratio nijedno mjerenje.')


asyncio.run(uzivo() if MODE == 'uzivo' else puni())
