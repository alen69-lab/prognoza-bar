# Prognoza za Bar

Dugoročni projekat, najmanje godinu dana. Svaki proračun svakog modela se arhivira, 15–16 dana unaprijed, za Bar i šest susjednih stanica ZHMS (Virpazar, Ulcinj, Budva, Cetinje, Podgorica, Herceg Novi), uz satna mjerenja tih stanica. Iz te arhive se vidi:

- koliko je koji model tačan za svaki dan unaprijed;
- kako se prognoza za isti dan mijenjala dok se taj dan približavao;
- koliko pomaže kalibracija;
- da li model napravljen samo za Bar, iz svih modela i mjerenja, može da pobijedi svaki pojedinačni model.

Napredak se prati u nedjeljnom PDF izvještaju. Obavještenja na telefon nema.

Sve radi na GitHubu, bez ikakvog računara:

| Šta | Kada (zimsko vrijeme) | Gdje |
|---|---|---|
| Arhiva proračuna svih modela, ansambla, ZHMS WRF i službene prognoze | 4 puta dnevno: 02:40, 08:40, 14:40, 20:40 | `.github/workflows/prognoza.yml` |
| Dopuna starih proračuna iz arhive Open-Meteo | uz svaki proračun, dok ne stigne do početka arhive | isto |
| Mjerenja ZHMS (sve veličine, udari vjetra) | svaki sat u :37 | `.github/workflows/uzivo.yml` |
| Nedjeljni izvještaj u PDF-u | ponedjeljkom u 06:47 | `.github/workflows/izvjestaj.yml` → `docs/izvjestaji/` |
| Jednokratna dopuna dužim nizom | kad je pokreneš | `.github/workflows/dopuna.yml` |
| Stranica s prognozom i napretkom projekta | stalno | `https://<korisnik>.github.io/prognoza-bar/` |

Mjerenja u arhivi počinju 31.10.2026. (Bar) i 3.11.2026. (susjedne stanice). Praćenje je stalo 18.12.2026. ZHMS čuva satna mjerenja samo 12 dana unazad, pa sistem treba pokrenuti do 29.12.2026. Tada se mjerenja od 18.12. dopune sama. Proračune svih modela od 15.10.2026. sistem uzima iz arhive Open-Meteo, a ansambl po članovima postoji samo od pokretanja.

## Šta se čuva

```
arhiva/runovi/<model>/<godina>/<YYYY-MM-DDTHH>.json.gz
    jedan proračun jednog modela (10 modela: ECMWF IFS, ECMWF AIFS, ICON-EU, ICON global, ICON-2I,
    HARMONIE, ARPEGE, UKMO, GFS, GEM), za Bar i 6 stanica. Od trenutka proračuna 72 h po satu,
    dalje u blokovima od 3 h do kraja. Uz to dnevne vrijednosti po lokalnom danu: kiša, najviša i
    najniža temperatura, srednja vlažnost, srednji vjetar, najjači udar.
    Bar: temperatura, vlažnost, kiša, vjetar, smjer, udari, pritisak, oblačnost.
    Stanice: temperatura, vlažnost, kiša, vjetar, udari. Vremena su u UTC.
arhiva/ansambl/<ansambl>/<godina>/<YYYY-MM-DDTHH>.json.gz
    proračuni od 00 i 12 UTC svih 6 ansambala (212 članova) za Bar: kiša po 3 h za 7 dana i dnevne
    vrijednosti po članu za 15-16 dana
arhiva/mjerenja/<stanica>/<YYYY-MM>.json
    sve satne serije koje ZHMS daje, vremena u UTC kako ih ZHMS daje; kontrola kvaliteta označava
    sumnjive vrijednosti (qc) i ništa ne briše
arhiva/zivo/<godina>/<dan>.json     posljednja očitavanja svakog sata (udar i smjer vjetra)
arhiva/zhms_wrf/, zhms_tekst/, sezonsko/
    ZHMS WRF (GFS i ECMWF), službena prognoza i upozorenja, EC46 i SEAS5
docs/data/                          podaci za stranicu i metode 1-7 dana
docs/izvjestaji/                    nedjeljni PDF izvještaji
```

Isti proračun se nikad ne čuva dvaput.

## Podešavanje (jednom)

### 1. Repozitorijum

Napravi novi repozitorijum `prognoza-bar`, **Public**, bez README fajla, bez .gitignore i sa licencom **None**. Licenca je već u folderu (fajl `LICENSE`), a ako je GitHub napravi pri otvaranju repozitorijuma, prvo slanje iz GitHub Desktop-a se neće poklopiti. GitHub Actions je besplatan za javne repozitorijume.

Ubaci sadržaj ovog foldera. Najlakše preko GitHub Desktop: *File › Add local repository*, izaberi raspakovani folder `prognoza-bar`, potvrdi *create a repository*, pa *Publish repository* (isključi *Keep this code private*).

Ili iz komandne linije, u raspakovanom folderu:

```
git init -b main
git add .
git commit -m "Prognoza za Bar"
git remote add origin https://github.com/<korisnik>/prognoza-bar.git
git push -u origin main
```

### 2. Dozvola za upis

*Settings › Actions › General › Workflow permissions* › **Read and write permissions** › *Save*.

### 3. Stranica

*Settings › Pages › Build and deployment*: Source **Deploy from a branch**, Branch **main**, folder **/docs** › *Save*.

### 4. Prva pokretanja

U kartici *Actions*, redom:

1. **Prognoza za Bar › Run workflow.** Prvi proračun i prvih 100 starih proračuna modela. Traje 5–10 minuta.
2. **Mjerenja ZHMS svaki sat › Run workflow.** Traje 1–2 minuta.
3. **Dopuna arhive › Run workflow**, ostavi `365` i `600`. Ovo provjerava da li ZHMS daje više od 12 dana satnih mjerenja i preuzima 600 starih proračuna odjednom. Može se pokrenuti više puta; urađeno se ne ponavlja.
4. **Nedjeljni izvještaj › Run workflow**, ako ne želiš da čekaš ponedjeljak.

Ako korak *Preuzimanje za stranicu* javi da meteo.co.me nije dostupan, ZHMS sajt ne prima zahtjeve sa GitHub servera. Arhiva proračuna modela ipak radi, jer ne zavisi od ZHMS-a.

## Faze i uslovi

| Faza | Uključuje se | Šta radi |
|---|---|---|
| 1. Prikupljanje i verifikacija | odmah | tačnost svakog modela, ansambla i sredine modela za 0–15 dana; promjena prognoze iz dana u dan; skakanje između proračuna |
| 2. Kalibracija po danu unaprijed | od 30 dana sa prognozom i mjerenjem, posebno za svaki dan unaprijed | pomak najboljeg modela; višemodelska regresija za temperaturu; logistička regresija za kišu |
| 3. Model za Bar, mašinsko učenje | od 120 dana | gradient boosting na svim modelima, svim veličinama, šansi ansambla, danu unaprijed i dijelu godine |
| Cilj | 365 dana | sva godišnja doba u obuci i provjeri |

Svaka metoda se ocjenjuje samo na danima koje u obuci nije vidjela: obuka ide na danima prije provjeravane sedmice, odnosno mjeseca kod mašinskog učenja. U izvještaju je uvijek poređenje sa najboljim pojedinačnim modelom na istim danima. Za 1–7 dana i dalje radi pet metoda vjerovatnoće kiše (`skripte/vjerovatnoca.py`), s rezultatima na stranici.

## Struktura

```
.github/workflows/prognoza.yml   4 puta dnevno: stranica, arhiva proračuna, dopuna, statistika
.github/workflows/uzivo.yml      svaki sat: mjerenja ZHMS
.github/workflows/izvjestaj.yml  ponedjeljkom: analiza i PDF
.github/workflows/dopuna.yml     ručno: duži niz mjerenja i više starih proračuna
skripte/refresh.js, preuzmi.py   preuzimanje u pregledniku na meteo.co.me (Playwright, Chromium)
skripte/uzivo.js, uzivo.py       satna mjerenja, kontrola kvaliteta, stanje sada
skripte/arhiviraj.py             arhiva svakog proračuna, ansambla, ZHMS WRF i teksta; dopuna iz Open-Meteo
skripte/analiza.py               verifikacija 0-15 dana, promjena prognoze, kalibracija, model za Bar
skripte/izvjestaj.py             nedjeljni PDF
skripte/spremi.py, statistika.py, learn.py, vjerovatnoca.py, skoro.py   stranica i metode 1-7 dana
skripte/postobrada.py            MOS i EMOS, ručno
docs/index.html                  stranica
```

## Napomene

- Raspored je u UTC. Ljeti se sve pomjera za sat kasnije, jer GitHub ne poznaje ljetnje računanje vremena. GitHub zakazana pokretanja znaju da kasne nekoliko minuta.
- GitHub gasi zakazana pokretanja u javnom repozitorijumu poslije 60 dana bez aktivnosti. Ovdje se podaci upisuju svaki sat, pa se to ne dešava dok sistem radi.
- Arhiva raste oko 250 MB godišnje. GitHub to dozvoljava; poslije 2–3 godine starije godine treba prebaciti u *Releases*.
- Open-Meteo je besplatan za nekomercijalnu upotrebu do 10.000 poziva dnevno. Ovaj sistem troši oko 1.500, a dok traje dopuna starih proračuna oko 2.500.
- Ako neko pokretanje ne uspije, propušteni proračuni modela od 00 i 12 UTC se kasnije dopune iz arhive Open-Meteo, a mjerenja iz 12-dnevnog niza ZHMS-a. Trajno se gube samo proračuni od 06 i 18 UTC i ansambl tog termina.
- Izvori: mjerenja, upozorenja i WRF tabele ZHMS (meteo.co.me); modeli i ansambli preko Open-Meteo (CC BY 4.0).

## Licenca

Kod (skripte, stranica, workflowi) je pod MIT licencom, vidi `LICENSE`: svako, i ZHMS, smije da ga koristi, mijenja i dijeli, uz navođenje autora. Licenca ne obuhvata tuđe podatke u repozitorijumu. Mjerenja, upozorenja i WRF tabele ZHMS ostaju podaci ZHMS-a i uz njih se navodi ZHMS kao izvor. Prognoze modela preko Open-Meteo su pod CC BY 4.0 i traže navođenje izvora.
