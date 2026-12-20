"""Dijagnoza: da li Chromium (Playwright) otvara meteo.co.me i dobija podatke. Provjera sertifikata je uključena."""
import asyncio, sys, time
from playwright.async_api import async_playwright


async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch()
        for url, wait in (('https://www.meteo.co.me/', 'commit'), ('https://www.meteo.co.me/', 'domcontentloaded')):
            pg = await b.new_page()
            t = time.time()
            try:
                r = await pg.goto(url, wait_until=wait, timeout=45000)
                print(f'goto {wait}: status {r.status if r else None} za {time.time() - t:.1f} s')
                if wait == 'commit':
                    js = "fetch('/Meteorologija/aws_m.php').then(r => r.text()).then(t => t.length + ' bajta, posljednje: ' + (t.includes('var posljednje') ? 'da' : 'ne'))"
                    print('fetch aws_m.php:', await pg.evaluate(js))
            except Exception as e:
                print(f'goto {wait}: greška za {time.time() - t:.1f} s: {str(e).splitlines()[0][:200]}')
            await pg.close()
        await b.close()

asyncio.run(main())
