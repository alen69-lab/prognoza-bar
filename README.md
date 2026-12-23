# Prognoza za Bar

Dugoročni projekat, najmanje godinu dana. Svaki proračun svakog modela se arhivira, 15–16 dana unaprijed, za Bar i šest susjednih stanica ZHMS (Virpazar, Ulcinj, Budva, Cetinje, Podgorica, Herceg Novi). Uz to idu satna mjerenja tih stanica i SYNOP izvještaji stanice Bar (13461). Koriste se samo dani od početka projekta, 31.10.2026. Iz te arhive se vidi:

- koliko je koji model tačan za svaki dan unaprijed;
- kako se prognoza za isti dan mijenjala dok se taj dan približavao;
- koliko pomaže kalibracija;
- da li model napravljen samo za Bar, iz svih modela i mjerenja, može da pobijedi svaki pojedinačni model.

Napredak se prati u nedjeljnom PDF izvještaju. Obavještenja na telefon nema.

**Sadržaj:** [Šta se čuva](#šta-se-čuva) · [Podešavanje](#podešavanje-jednom) · [Faze i uslovi](#faze-i-uslovi) · [Metodologija](#metodologija) (podaci, mjere tačnosti, provjera, korekcije, metode vjerovatnoće, kalibracija, model za Bar, literatura) · [Struktura](#struktura) · [Napomene](#napomene) · [Licenca](#licenca)

Sve radi na GitHubu, bez ikakvog računara:

| Šta | Kada (zimsko vrijeme) | Gdje |
|---|---|---|
| Arhiva proračuna svih modela, ansambla, ZHMS WRF i službene prognoze | svaka 3 sata, od 02:40 (GitHub dio zakazanih pokretanja preskoči) | `.github/workflows/prognoza.yml` |
| Dopuna starih proračuna iz arhive Open-Meteo | uz svaki proračun, dok ne stigne do početka arhive | isto |
| SYNOP izvještaji crnogorskih stanica (OGIMET), zadnja 3 dana | uz svaki proračun | isto |
| Mjerenja ZHMS (sve veličine, udari vjetra) i novi ansambli | svaki sat u :37 | `.github/workflows/uzivo.yml` |
| Nedjeljni izvještaj u PDF-u, sa zaključkom na kraju | ponedjeljkom u 06:47 | `.github/workflows/izvjestaj.yml` → `docs/izvjestaji/` |
| Jednokratna dopuna dužim nizom | kad je pokreneš | `.github/workflows/dopuna.yml` |
| Stranica s prognozom i napretkom projekta | stalno | `https://<korisnik>.github.io/prognoza-bar/` |

Mjerenja u arhivi počinju 31.10.2026. (Bar) i 3.11.2026. (susjedne stanice). Praćenje je stalo 18.12.2026. ZHMS čuva satna mjerenja samo 12 dana unazad, pa sistem treba pokrenuti do 29.12.2026. Tada se mjerenja od 18.12. dopune sama. Projekat ide unaprijed: stariji dani od 31.10.2026. se ne dopunjuju i ne ulaze u obuku ni u provjeru (odluka od 23.12.2026.). Iz arhive Open-Meteo dopunjuju se samo proračuni od 15.10.2026, potrebni za prognoze tih dana do 16 dana unaprijed, i oni koje je propustio neki zakazani posao. Ansambl po članovima postoji samo od pokretanja.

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
arhiva/synop/<godina>/<dan>.txt     SYNOP izvještaji stanica bloka 134 (Bar 13461, Podgorica 13463 i ostale), poruke
                                    u izvornom obliku kako ih daje OGIMET, jedan red po izvještaju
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

### 4. Pokretač na svaki sat

GitHub zakazana pokretanja (cron) kasne ili ih preskače, a ansambl i udari vjetra koji se propuste ne mogu se skinuti naknadno. Zato posao **Pokretač** (`sat.yml`) sam zakazuje svoj sljedeći krug i pokreće ostale:

1. **Settings › Environments › New environment**, ime `svaki-sat`.
2. Uključi **Wait timer**, upiši `55`, pa **Save protection rules**.
3. **Actions › Pokretač › Run workflow**.

Krug čeka 55 minuta i to ne zauzima server. Zatim pokreće mjerenja, svaka 3 sata proračun, a ponedjeljkom izvještaj. Ako Wait timer nije podešen, krug završi greškom i ne zakazuje sljedeći. Ako lanac stane, ponovo ga pokreću satni posao i proračun. Cron ostaje kao rezerva.

### 5. Prva pokretanja

U kartici *Actions*, redom:

1. **Prognoza za Bar › Run workflow.** Prvi proračun i prvih 100 starih proračuna modela. Traje 5–10 minuta.
2. **Mjerenja ZHMS svaki sat › Run workflow.** Traje 1–2 minuta.
3. **Dopuna arhive › Run workflow**, ostavi `365` i `600`. Ovo provjerava da li ZHMS daje više od 12 dana satnih mjerenja, i preuzima do 600 proračuna koji fale od 15.10.2026. Može se pokrenuti više puta; urađeno se ne ponavlja. Isto se skupi i samo, uz redovne proračune.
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

## Metodologija

Ovdje su sve metode, formule i parametri koje sistem koristi, onako kako su napisani u kodu. Uz svaku metodu stoji skripta u kojoj je.

### 1. Podaci

**Lokacija.** Prognoza se računa za tačku 42,1056° N, 19,0896° E, u centru Bara. Mjerenja su sa automatskih stanica ZHMS:

| Šifra | Stanica |
|---|---|
| 02BAR010 | Bar (ciljna) |
| 02BUDV20 | Budva |
| 02ULCN10 | Ulcinj |
| 02VIRP20 | Virpazar |
| 02CTNJ10 | Cetinje |
| 02PDGR10 | Podgorica |
| 02HNOV10 | Herceg Novi |

Susjedne stanice služe za obuku: metode se uče na svih 7 stanica zajedno, a prognoziraju za Bar. Tako se uzorak poveća oko sedam puta, a za razlike u klimi stanica statistički modeli imaju poseban dodatak po stanici.

**Mjerenja ZHMS** (`refresh.js`, `uzivo.js`, `uzivo.py`):

- **Satne serije** dolaze iz `aws-graph.php`, za 12 dana unazad: temperatura, vlažnost, kiša, vjetar i sve ostale serije koje stanica daje.
- **Posljednje očitavanje** dolazi iz `aws_m.php`: vrijeme, temperatura, kiša, vjetar, smjer i udar. Snima se svaki sat, jer ZHMS ne čuva niz udara.
- **Vrijeme mjerenja** (`zhms_sat.py`). Oznaka uz satnu vrijednost ZHMS-a je kraj sata u UTC+2, iako je izvor daje kao UTC. Stvarni kraj sata je zato 2 h prije oznake. Ključ sata u obradi je kraj sata po lokalnom vremenu, isto kao kiša kod Open-Meteo (zbir prethodnog sata).
  - Utvrđeno je 23.12.2026. poređenjem sa SYNOP izvještajima. Za temperaturu je odstupanje najmanje baš pri pomaku od 2 h: 0,38 °C u Baru i 0,57 °C u Podgorici (standardna devijacija razlike), prema 1,06 i 1,55 °C pri 1 h. Zbirovi kiše daju isto. Pomak je isti u svim danima od 31.10.2026.
  - Do tada je računat pomak od 1 h, pa su mjerenja kasnila sat prema modelima. Stari parovi su ispravljeni, svaki takav fajl ima polje `sat: 2`. Izvještaj br. 1 je računat prije ispravke.
  - Sirova arhiva `arhiva/mjerenja` čuva oznake kako ih ZHMS daje.
  - Pomak se provjerava uz svaku analizu na zadnjih 14 dana. Ako više nije 2 h, na primjer poslije prelaska na ljetnje vrijeme 28.3.2027, izvještaj to javlja.
- **Dnevne vrijednosti** se računaju po lokalnom danu (Europe/Podgorica):
  - kiša: zbir 24 sata, samo ako postoje najmanje 23 sata;
  - najviša i najniža temperatura: iz najmanje 20 sati;
  - srednja vlažnost i srednji vjetar: iz najmanje 18 sati;
  - najjači udar: iz najmanje 12 satnih očitavanja.
- **Kontrola kvaliteta** (`uzivo.py`) samo označava sumnjive vrijednosti, ništa ne briše. Označene vrijednosti se ne koriste u provjeri.

| Veličina | Označava se kad je |
|---|---|
| temperatura | van −25 do 45 °C, skok veći od 8 °C za sat, ili ista vrijednost 12 sati zaredom |
| vlažnost | van 1 do 100 % |
| kiša | van 0 do 100 mm za sat |
| vjetar | van 0 do 60 m/s |

**Numerički modeli**, preko Open-Meteo:

- **Deterministički (10):**
  - globalni: ECMWF IFS, ECMWF AIFS, ICON global, GFS, GEM, UKMO;
  - regionalni: ICON-EU, ICON-2I, HARMONIE (DMI), ARPEGE Europe.
  
  Regionalni idu 2–5 dana unaprijed, globalni 7–16.
- **ZHMS WRF** u dvije varijante, pokretan sa GFS i sa ECMWF: dnevna kiša i temperatura za 5 dana, kiša po 3 sata za prva 3 dana. Čita se iz tabela ZHMS-a.
- **Ansambli (6, ukupno 212 članova):** ECMWF ENS, ECMWF AIFS ENS, ICON-EPS, GEFS, MOGREPS-G (UKMO), GEPS (GEM). Svi članovi se koriste kao jedan veliki ansambl, ravnopravno, osim kad se uključe težine izvora (odjeljak 5).
- **Duži rok:** EC46 (sedmične anomalije temperature i kiše) i SEAS5 (mjesečne anomalije).
- **SYNOP izvještaji** (`synop.py`): ZHMS svaki sat šalje Svjetskoj meteorološkoj organizaciji izvještaj u kodu FM 12 SYNOP. Sistem ih preuzima preko OGIMET-a: za zadnja 3 dana sve stanice bloka 134, a u dopuni unazad samo Bar 13461 (42°06′ N, 19°06′ E, 4 m) i Podgorica-Grad 13463, koje se koriste u analizi. OGIMET dozvoljava jedan duži upit na 20 sekundi sa iste adrese, pa između upita čeka 21 s. Spor je i za duge periode, pa dopuna traži po nekoliko dana: dužina se skrati poslije greške ili prekoračenog vremena i produži dok upiti idu brzo. Trajanje upita i greške zadnjeg pokretanja pišu u `arhiva/_stanje_synop.json`. Za razliku od `meteo.co.me`, OGIMET odgovara sa svih GitHub servera, a arhiva mu seže godinama unazad. Poruke se čuvaju u izvornom obliku, pa se dekodiranje uvijek može ponoviti.
  - Dekodiraju se grupe iRixhVV, Nddff, 1sTTT, 2sTdTdTd, 3PPPP, 4PPPP, 6RRRtR i 7wwW1W2 iz odjeljka 1, i 1snTxTxTx, 2snTnTnTn, 6RRRtR, 7R24R24R24R24, 910ff i 911ff iz odjeljka 3. Vlažnost se računa iz temperature i rosne tačke (Magnusova formula).
  - Kiša RRR: 001–988 je količina u mm, 990 su tragovi (0), a 991–999 je 0,1–0,9 mm. Period tR: 1 = 6 h, 2 = 12 h, 4 = 24 h, 5 = 1 h, 7 = 3 h. Ako je iR = 3, kiše nije bilo.
  - Bar javlja kišu za 12 h u 06 i 18 UTC i za 24 h u 06 UTC, Tx u 18 UTC i Tn u 06 UTC. Zato se dnevne vrijednosti računaju za klimatološki dan 06–06 UTC (odjeljak 2).
  - Kiša za dan se dobija slaganjem prijavljenih perioda tako da tačno pokriju 06–06 UTC, prvo najduži. Ako se period ne može pokriti, dan ostaje bez vrijednosti.
  - **Kontrola**: udar iznad 45 m/s se odbacuje kao greška u kodiranju, dnevna kiša iznad 400 mm takođe.
- **Klimatske normale 1991–2020** dolaze iz arhive Open-Meteo, iz reanalize za istu tačku. Za svaki dan uzima se prosjek dana u prozoru ±7 dana oko istog datuma, svih 30 godina. Na stranici normala daje i učestalost kišnih dana (≥1 mm).

**Prognoze iz prošlosti:**

- **„Previous runs“ API** daje prognoze izdate 1–7 dana ranije, po satu, za Bar i stanice. Iz njih se prave parovi prognoza–mjerenje za metode 1–7 dana (`docs/data/pairs`, `rpairs`).
- **„Single runs“ API** daje cijeli pojedinačni proračun po vremenu izdavanja. Sistem iz njega dopunjuje proračune od 00 i 12 UTC, najviše do 16 dana prije prvog mjerenja u projektu, dakle od 15.10.2026 (`arhiviraj.py`).

**Arhiva svakog proračuna** (`arhiviraj.py`):

- Svaki run se čuva jednom, pod svojim vremenom izdavanja iz `meta.json` modela. Ako `meta.json` ne odgovori, vrijeme se procijeni i fajl se tako označi.
- Od vremena proračuna, prva 73 sata se čuvaju po satu, a dalje blokovi od 3 sata do kraja proračuna:
  - kiša: zbir 3 sata;
  - udar: najveći u 3 sata;
  - ostalo: vrijednost na kraju bloka.
- Dnevne vrijednosti po lokalnom danu se računaju iz punog satnog niza prije sažimanja, s istim uslovima kao kod mjerenja.
- Ansambl se čuva za proračune od 00 i 12 UTC, po članu: kiša po 3 sata za 7 dana i dnevne vrijednosti za 15–16 dana.

### 2. Oznake i definicije

- **Dan unaprijed** $`L`$: razlika između ciljanog lokalnog dana i datuma proračuna od 00 UTC. $`L = 0`$ je prognoza za isti dan.
- **Kišni dan**: dnevni zbir $`\ge 1`$ mm.
- **Bez kiše**: zbir $`< 0{,}2`$ mm u posmatranom prozoru. Za suv radni dan prozor je 07–17 h, za 24 h od 07 h do 07 h, za 48 h dva dana od 07 h.
- **Pada** u bloku od 3 sata: $`\ge 0{,}5`$ mm.
- **Sredina modela**: aritmetička sredina modela dostupnih za taj dan i taj dan unaprijed. Računa se samo kad ih ima bar 3.
- **Klimatološki dan (SYNOP)**: od 06 UTC dana D do 06 UTC dana D+1, što je 07–07 h po zimskom vremenu. Za taj dan:
  - kiša je zbir u tom periodu;
  - najviša temperatura se traži od 06 do 18 UTC;
  - najniža temperatura od 18 UTC prethodnog dana do 06 UTC.
  
  Prognoza se računa za tačno iste periode iz satnih i 3-satnih vrijednosti proračuna, koje su u arhivi u UTC.
- **Ansambl 212**: svi članovi svih ansambala zajedno. Šansa je udio članova iznad praga, a količina je medijan i 10. i 90. percentil članova.

### 3. Mjere tačnosti

Za $`n`$ parova prognoze $`f_i`$ i mjerenja $`o_i`$:

```math
\mathrm{MAE} = \frac{1}{n}\sum_i |f_i - o_i|, \qquad \mathrm{pomak} = \frac{1}{n}\sum_i (f_i - o_i)
```

Za kišu kao događaj ($`\ge 1`$ mm), sa $`a`$ pogođenih kišnih dana, $`b`$ lažnih najava, $`c`$ promašenih kišnih dana i $`d`$ pogođenih suvih dana:

```math
\text{tačno} = \frac{a+d}{n}, \qquad \mathrm{POD} = \frac{a}{a+c}, \qquad \mathrm{FAR} = \frac{b}{a+b}
```

**Brierov skor** za šansu $`p_i`$ i ishod $`o_i \in \{0,1\}`$ (Brier 1950), i njegova vještina prema klimatologiji:

```math
\mathrm{BS} = \frac{1}{n}\sum_i (p_i - o_i)^2, \qquad \mathrm{BSS} = 1 - \frac{\mathrm{BS}}{\mathrm{BS}_{\text{klim}}}
```

Klimatologija je učestalost kiše u danima obuke na istoj stanici, skupljena prema svim stanicama sa težinom od 5 dana.

**Murphyjeva podjela** (Murphy 1973), sa šansama razvrstanim u 10 razreda $`k`$ po $`n_k`$ slučajeva:

```math
\mathrm{BS} = \underbrace{\tfrac{1}{n}\textstyle\sum_k n_k(\bar p_k - \bar o_k)^2}_{\text{pouzdanost}} - \underbrace{\tfrac{1}{n}\textstyle\sum_k n_k(\bar o_k - \bar o)^2}_{\text{rezolucija}} + \underbrace{\bar o(1-\bar o)}_{\text{neizvjesnost}}
```

**AUC** je površina ispod ROC krive. Računa se preko rangova (Mann–Whitney): to je vjerovatnoća da kišni dan dobije veću šansu od suvog.

**CRPS** je greška cijele raspodjele (Gneiting i Raftery 2007). Za ansambl od $`M`$ članova $`x_j`$ (Hersbach 2000):

```math
\mathrm{CRPS}(F, y) = \int_{-\infty}^{\infty} \big(F(x) - \mathbf 1\{x \ge y\}\big)^2\,dx, \qquad
\mathrm{CRPS}_{\text{ens}} = \frac1M\sum_j |x_j - y| - \frac{1}{2M^2}\sum_{j,k}|x_j - x_k|
```

Za raspodjele zadate na pragovima $`q_j \in \{0{,}2;\ 0{,}5;\ 1;\ 2;\ 3;\ 5;\ 7{,}5;\ 10;\ 15;\ 20;\ 30;\ 40;\ 60;\ 80\}`$ mm koristi se približni CRPS. To je zbir Brierovih skorova po pragovima, puta širina intervala oko praga (`vjerovatnoca.py`).

**Ocjena za kišu sa epizodama** (`learn.py`, prvi poredak modela na stranici), za 14 dana i 1–3 dana unaprijed. Ukupna ocjena je

```math
\text{ocjena} = 0{,}4 \cdot \text{epizode} + 0{,}3 \cdot \text{dani} + 0{,}3 \cdot \text{količina}
```

Pojedini dijelovi su:

- **Epizoda** je niz blokova od 3 h sa $`\ge 0{,}5`$ mm. Spaja se preko najviše jednog suvog bloka i ukupno mora imati $`\ge 1`$ mm.
- **Epizode** = pogođene / (pogođene + promašene + lažne). Epizoda je pogođena ako se prognozirana i izmjerena preklapaju u okviru ±2 bloka (±6 h).
- **Dani** = udio dana u kojima je tačno pogođeno kiša ili suvo.
- **Količina**: za svaku izmjerenu epizodu (±6 h) računa se $`1 - |F - O|/(F + O)`$, pa se uzme prosjek.

Ako neki dio nema podataka, težine ostalih se normalizuju.

**Skakanje između proračuna** (`analiza.py`): $`\overline{|f(d, L) - f(d, L+1)|}`$, prosječna promjena prognoze za isti dan $`d`$ između proračuna od 00 UTC u dva uzastopna dana.

### 4. Provjera na nezavisnim danima

Svaka metoda se ocjenjuje samo na danima koje u obuci nije vidjela:

- **Sedmični pomak:** dani se dijele u sedmice, a svaka sedmica se prognozira sa parametrima izračunatim samo iz ranijih dana. Prva provjerena sedmica dolazi poslije 14 dana obuke za metode 1–7 dana, a poslije 30 dana za kalibraciju 0–15 dana.
- **Mjesečni pomak** se koristi za mašinsko učenje: počinje od četvrtog mjeseca arhive, sa najmanje 200 redova obuke.
- **Težine u obuci** (`vjerovatnoca.py`): redovi za Bar imaju težinu 2. Kad arhiva pređe 300 dana, dodaje se i sezonska težina $`0{,}15 + \exp\!\big(-\tfrac12(\Delta/45)^2\big)`$, gdje je $`\Delta`$ razlika u danu u godini. Tako jesenji dani više uče jesenje prognoze.
- **Blok-bootstrap** (Künsch 1989): razlika Brierovih skorova dvije metode računa se po danu, pa se 2000 puta uzorkuju cijele sedmice sa ponavljanjem, jer su susjedni dani povezani. Izlaz je udio uzoraka u kojima je nova metoda bolja i interval od 5. do 95. percentila.

**Uključivanje.** Nova metoda zamjenjuje staru tek kad je dokazano bolja na nezavisnim danima:

| Šta | Uslov |
|---|---|
| kombinacija vjerovatnoće 1–7 dana | bolja od trenutne metode u ≥ 90 % bootstrap uzoraka; ≥ 30 provjerenih prognoza za Bar 1–3 dana, od toga ≥ 10 kišnih |
| kalibracija šanse ansambla (stranica) | ≥ 40 parova (1–5 dana) i ≥ 10 kišnih dana |
| težine izvora u ansamblu | ≥ 20 kišnih dana na stanicama |
| faktor količine kiše | ≥ 15 kišnih dana i ≥ 15 parova |
| kiša u naredna 3 sata | ≥ 500 provjerenih sati, ≥ 40 sa kišom, bolja i od perzistencije i od samih modela |
| kalibracija prozora bez kiše | ≥ 60 slučajeva, ≥ 10 u svakoj klasi, bolja od nekalibrisane |
| kalibracija za dan unaprijed $`L`$ | > 30 dana sa prognozom i mjerenjem za taj $`L`$ |
| model za Bar, mašinsko učenje | ≥ 120 dana mjerenja s arhiviranim prognozama |

### 5. Korekcije koje koristi stranica (`learn.py`, `docs/index.html`)

**Temperatura, pomak po dijelu dana.** Za svaki model i svaki od 4 dijela dana (00–06, 06–12, 12–18, 18–24 h) računa se ponderisani prosjek greške za 1 dan unaprijed. Težine eksponencijalno opadaju, sa poluživotom od 21 dan:

```math
b_{m,q} = \frac{\sum_i w_i (f_i - o_i)}{\sum_i w_i}, \qquad w_i = 0{,}5^{\,\text{starost}_i/21}
```

Pomak važi kad ima bar 24 sata u tom dijelu dana. Stranica oduzima pomak od svakog modela i prikazuje medijan modela.

**Temperatura za naredne sate.** Ako je mjerenje ZHMS svježe (mlađe od 3 h), razlika $`\delta`$ između mjerenja i ispravljenog medijana modela se dodaje prognozi i gasi se sa vremenom: $`\delta \cdot e^{-\Delta t / 6\,\mathrm h}`$.

**Šansa za kišu iz ansambla, kalibracija.** Parovi (šansa ansambla, ishod) za 1–5 dana unaprijed se dijele u razrede 0–10, 10–30, 30–50, 50–70, 70–90 i 90–100 %. U svakom razredu sa $`n`$ parova, prosječnom šansom $`\bar x`$ i učestalošću kiše $`\bar o`$, kalibrisana vrijednost se skuplja prema samoj šansi:

```math
y = \bar x + (\bar o - \bar x)\,\frac{n}{n+10}
```

Zatim se algoritmom PAV (Ayer i dr. 1955) vrijednosti poravnaju tako da ne opadaju, a stranica linearno interpolira između razreda.

**Težine izvora u ansamblu.** Svaki ansambl dobija težinu prema ocjeni za kišu svog determinističkog para, podijeljenoj sa prosjekom ocjena, ograničenu na 0,5–1,5:

| Ansambl | Deterministički par |
|---|---|
| ECMWF ENS | ECMWF IFS |
| ICON-EPS | ICON-EU |
| GEFS | GFS |
| MOGREPS-G | UKMO |

AIFS ENS i GEPS imaju težinu 1.

**Faktor količine kiše.** Za dane 1–3 dana unaprijed, u kojima je izmjereno ili prognozirano (medijan ansambla) bar 1 mm, faktor je $`(\sum O + 10)/(\sum F + 10)`$, ograničen na 0,6–2,0. Množi medijan i 90. percentil.

**Režimi vjetra**, prema smjeru vjetra modela: bura 10–80°, jugo 100–170°. Greške modela se posebno računaju po režimu.

**Suvi prozori za rad**: između 06 i 18 h, uzastopni blokovi od 3 h u kojima je šansa ansambla za kišu manja od 20 %, najmanje 6 h zaredom.

**Kiša u okolini**: zbir izmjerene kiše na stanicama za zadnjih 1, 3, 6 i 24 sata.

### 6. Vjerovatnoća kiše 1–7 dana (`vjerovatnoca.py`)

Ulaz su dnevni zbirovi kiše iz 7 modela izdati $`L`$ dana ranije, za Bar i 6 stanica. Za svaki dan unaprijed uzimaju se modeli koji postoje u bar 80 % slučajeva. Za jedan dan potrebno je bar 60 % tih modela, a najmanje 2. Oznake: $`\bar f`$ je sredina modela, $`u`$ udio modela sa $`\ge 1`$ mm, a $`F(q) = P(Y < q)`$ raspodjela dnevne kiše.

**Proširena logistička regresija** (Wilks 2009). Jedna jednačina daje šansu za sve pragove, pa se šanse za različite pragove nikad ne sijeku:

```math
\operatorname{logit} P(Y < q) = c\sqrt{q} - \big(b_0 + b_1 \bar f^{1/3} + b_2 u + s_{\text{st}}\big), \qquad c > 0
```

Pragovi za obuku su 0,2, 1, 2, 5, 10 i 20 mm. $`s_{\text{st}}`$ je dodatak za stanicu, sa kaznom $`2\sum s_{\text{st}}^2 / n`$. Parametri se dobijaju najvećom vjerodostojnošću (L-BFGS).

**BMA, Bayesovo usrednjavanje modela** (Raftery i dr. 2005; Sloughter i dr. 2007). Raspodjela je mješavina po modelima $`k`$, sa težinama $`w_k`$:

```math
F(q) = \sum_k w_k \Big[ P_{0k} + (1 - P_{0k})\, G_k\big(q^{1/3} - 0{,}2^{1/3}\big) \Big]
```

```math
\operatorname{logit} P_{0k} = a_0 + a_1 f_k^{1/3} + a_2\,\mathbf 1\{f_k = 0\}
```

Ovdje je $`P_{0k}`$ šansa za dan bez kiše ($`< 0{,}2`$ mm). $`G_k`$ je gama raspodjela količine na skali kubnog korijena, sa srednjom vrijednošću $`b_0 + b_1 f_k^{1/3}`$ i varijansom $`c_0 + c_1 f_k`$. Koeficijenti $`a`$ i $`b`$ su zajednički za sve modele i dobijaju se logističkom i ponderisanom linearnom regresijom. Težine modela $`w_k`$ i varijansa se računaju EM algoritmom (do 40 koraka). Kad model nedostaje, težine ostalih se normalizuju.

**Izotonična distributivna regresija** (Henzi, Ziegel i Gneiting 2021). Ne pretpostavlja oblik raspodjele, samo pravilo „više kiše u modelima, više kiše izmjereno“:

- za svaki prag $`q`$, $`P(Y \ge q \mid \bar f)`$ se procjenjuje kao neopadajuća funkcija od $`\bar f`$ (PAV po pragu);
- između tačaka obuke linearno se interpolira;
- dok je uzorak mali, rezultat se skuplja prema klimatologiji sa težinom $`\alpha = 10/(10 + n/10)`$.

**Analogni ansambal** (Delle Monache i dr. 2013). Za današnju prognozu traže se prošli dani sa najsličnijom prognozom svih modela, i uzima se šta je tih dana izmjereno:

- **Udaljenost** do svakog prošlog dana:

  ```math
  d = \sqrt{\tfrac1K \textstyle\sum_k \big((f_k^{1/3} - f_{k,t}^{1/3})/\sigma_k\big)^2} + 0{,}25\,\mathbf 1\{\text{druga stanica}\}
  ```

  $`\sigma_k`$ je standardna devijacija kubnog korijena prognoze modela $`k`$ u obuci, uvećana za 0,05.
- **Broj analoga** je $`\min(30, \max(8, \sqrt n))`$.
- **Raspodjela**: $`F(q) = \big(\#\{y_j < q\} + 2F_{\text{klim}}(q)\big)/(K + 2)`$.

**Ansambl 212, beta kalibracija** (Kull i dr. 2017), samo za Bar i prag 1 mm, kad ima bar 25 slučajeva:

```math
\operatorname{logit} p' = a \ln p - b \ln(1-p) + c, \qquad a, b \ge 0
```

Kazna vuče parametre prema $`a = b = 1, c = 0`$, gdje je $`p' = p`$.

**Trenutna metoda**, za poređenje: ista PAV kalibracija ansambla kao na stranici, iz odjeljka 5, od 40 slučajeva.

**Kombinacija** se pravi u dva koraka:

- **Linearni pul** raspodjela četiri metode (Ranjan i Gneiting 2010): $`F = \sum_m w_m F_m`$. Težine minimizuju približni CRPS na nezavisnim danima. Redovi za Bar se broje tri puta, a dodatni član $`0{,}1\sum_m (w_m - \tfrac14)^2`$ ih vuče prema jednakim. U provjeri težine za svaku sedmicu dolaze samo iz ranijih sedmica.
- **Miješanje sa kalibrisanim ansamblom**: $`p_1 = (1-\lambda)\,p_{\text{pul}} + \lambda\, p_{\text{ens}}`$. $`\lambda`$ se bira između 0 i 1, u koracima od 0,05, prema najmanjem Brierovom skoru, a dok ima manje od 20 slučajeva, $`\lambda = 0{,}5`$. Cijela raspodjela se miješa u istom omjeru sa raspodjelom ansambla. Raspodjela ansambla se dobija iz šansi za 0,2, 1, 5, 10 i 25 mm i 10., 50. i 90. percentila, interpolacijom po $`\ln q`$, sa repom $`\propto q^{-2}`$.

**Prozori bez kiše, kopula ansambla ECC-Q** (Schefzik, Thorarinsdottir i Gneiting 2013). Kalibrisana raspodjela daje dnevnu količinu, a ansambl redoslijed i satni tok:

- Za svaki dan se iz kalibrisane raspodjele uzme $`M`$ kvantila, na nivoima $`(r - \tfrac12)/M`$.
- Članovi ansambla se poređaju po svojoj dnevnoj količini, a jednake vrijednosti se razdvajaju nasumično.
- Član na mjestu $`r`$ dobija $`r`$-ti kvantil, a njegov satni tok se skalira na tu količinu.
- Ako je član bio suv, a kvantil kaže kišu, preuzima satni tok nasumično izabranog kišnog člana.
- Iz tako dobijenih scenarija broji se udio u kojima prozor ostaje bez kiše.

Kad bude bar 60 slučajeva, šanse se dodatno kalibrišu Plattovom metodom (Platt 1999), $`\operatorname{logit} p' = \alpha + \beta \operatorname{logit} p`$, sa provjerom tako što se izostavlja po jedna sedmica.

**Kiša u naredna 3 sata** (`vjerovatnoca.py` obuka, `uzivo.py` primjena, `skoro.py` prediktori). Logistička regresija sa kaznom $`\lambda = 1`$, na standardizovanim prediktorima. Cilj je $`\ge 0{,}2`$ mm u Baru u naredna 3 sata. Prediktori:

1. kiša u Baru u zadnjem satu, da ili ne ($`\ge 0{,}1`$ mm);
2. $`\ln(1 + \text{kiša u Baru u zadnja 3 sata})`$;
3. $`\ln(1 + \text{najviše}`$ na Budvi, Ulcinju ili Virpazaru u zadnja 3 sata$`)`$;
4. udio tih stanica sa kišom u zadnjem satu;
5. udio modela sa $`\ge 0{,}2`$ mm u naredna 3 sata;
6. $`\ln(1 + \text{medijan modela za naredna 3 sata})`$.

Za obuku se koriste prognoze izdate 1 dan ranije, a za primjenu posljednji proračun. Poredi se sa dvije jednostavnije metode:

- **perzistencija**: učestalost kiše posle sata sa kišom, odnosno bez nje;
- **samo modeli**: logistička regresija samo na prediktorima 5 i 6.

### 7. Naknadna obrada, ručno (`postobrada.py`)

- **MOS po modelu i višemodelski MOS** (Glahn i Lowry 1972), ridge regresija:

  ```math
  T_{\text{izm}} = b_0 + b_1 T_{\text{model}} + \text{dnevni hod (sin, cos)} + \text{bura} + \text{jugo}\ [+\ \text{vjetar modela}]
  ```

- **EMOS za temperaturu** (Gneiting i dr. 2005): $`T \sim \mathcal N(\mu, c^2 + d^2 s^2)`$. $`\mu`$ dolazi iz višemodelskog MOS-a, a $`s^2`$ je varijansa modela. $`c`$ i $`d`$ se biraju minimumom CRPS-a na greškama unakrsne provjere.
- **EMOS za kišu sa cenzurisanom, pomjerenom gama raspodjelom** (Scheuerer i Hamill 2015): $`Y = \max(0, X + \delta)`$, gdje je $`X \sim \Gamma(k, \theta)`$, $`k = (\mu/\sigma)^2`$ i $`\theta = \sigma^2/\mu`$:

  ```math
  \mu = \operatorname{softplus}\big(a_0 + (a_1 + s_{\text{st}})\bar f\big), \quad
  \sigma = \operatorname{softplus}(b_0 + b_1\,\mathrm{MD} + b_2 \bar f), \quad
  \delta = -\operatorname{softplus}(c_0)
  ```

  MD je srednja apsolutna razlika prognoza modela. Parametri se biraju minimumom CRPS-a, uz kaznu $`\lambda \sum s_{\text{st}}^2`$ na dodatak nagibu za stanicu.

### 8. Analiza dugoročne arhive, 0–15 dana (`analiza.py`)

**Dva izvora mjerenja.** Sve ispod se računa dva puta:

- prema satnim mjerenjima ZHMS, za lokalni dan 00–24 h;
- prema SYNOP izvještajima stanice Bar, za klimatološki dan 06–06 UTC.

Tako se svaki rezultat provjerava prema dva mjerenja iste stanice. ZHMS satna mjerenja služe i za satne i 3-satne provjere. Ansambl prema SYNOP-u se provjerava za prvih 6 dana, dokle seže kiša po 3 sata u arhivi.

**Verifikacija.** Za svaki model, sredinu modela i ansambl 212, i za svaki dan unaprijed od 0 do 15, računaju se MAE i pomak za:

- kišu;
- najvišu i najnižu temperaturu;
- vlažnost;
- vjetar;
- udar.

Za kišu se računaju i tačno, POD i FAR, a za ansambl još Brierov skor i CRPS po članovima. Koriste se proračuni od 00 UTC.

**Promjena prognoze.** Za svaki dan prošle sedmice niže se šta je prognozirano 15, 14, … 0 dana ranije: ansambl (medijan i 10–90 %), svaki model i izmjereno.

**Kalibracija po danu unaprijed** se računa posebno za svaki $`L`$, sa sedmičnim pomakom, od 30 dana:

- **Pomak najboljeg modela**: uzima se model sa najmanjom greškom na danima obuke, i od njega oduzima njegova prosječna greška na zadnjih 30 dana obuke.
- **Model za Bar, statistički, za temperaturu**: ridge regresija ($`\lambda = 3`$, standardizovani prediktori) na:
  - svim modelima (koji nedostaje, zamijeni se sredinom ostalih);
  - sredini ansambla;
  - danu u godini, preko $`\sin`$ i $`\cos`$ od $`2\pi\cdot\text{dan}/365{,}25`$.
- **Model za Bar, statistički, za kišu $`\ge 1`$ mm**: logistička regresija ($`\lambda = 1`$) na:
  - udjelu modela sa $`\ge 1`$ mm;
  - $`\bar f^{1/3}`$;
  - logitu šanse ansambla (ograničene na 2–98 %).

**Model za Bar, mašinsko učenje.** Gradient boosting stablima odlučivanja (Friedman 2001), u izvedbi scikit-learn `HistGradientBoosting`.

- **Parametri**: 300 koraka, stopa učenja 0,05, do 15 listova po stablu, L2 = 1. Za temperaturu se minimizuje apsolutna greška, za kišu je klasifikator za $`\ge 1`$ mm.
- **Prediktori**:
  - 6 veličina × 10 modela: kiša, najviša i najniža temperatura, vlažnost, vjetar i udar;
  - šansa ansambla i sredina najviše temperature u ansamblu;
  - dan unaprijed;
  - dan u godini, preko $`\sin`$ i $`\cos`$.
- **Prazna polja**: kad model nema prognozu, polje ostaje prazno, i algoritam ga obrađuje sam.
- **Obuka**: svi dani unaprijed zajedno, tako da model sam nauči kako greška raste sa danom unaprijed.

**Poređenje** u izvještaju je uvijek na istim danima provjere, po grupama 0–2, 3–6, 7–10 i 11–15 dana. Upoređuju se:

- najbolji pojedinačni model;
- najbolji model sa pomakom;
- sredina modela ili ansambl;
- model za Bar, statistički;
- model za Bar, mašinsko učenje.

### 9. Literatura

- Ayer, M. i dr. (1955). An empirical distribution function for sampling with incomplete information. *Ann. Math. Statist.* 26, 641–647.
- Brier, G. W. (1950). Verification of forecasts expressed in terms of probability. *Mon. Wea. Rev.* 78, 1–3.
- Delle Monache, L., Eckel, F. A., Rife, D. L., Nagarajan, B., Searight, K. (2013). Probabilistic weather prediction with an analog ensemble. *Mon. Wea. Rev.* 141, 3498–3516.
- Friedman, J. H. (2001). Greedy function approximation: a gradient boosting machine. *Ann. Statist.* 29, 1189–1232.
- Glahn, H. R., Lowry, D. A. (1972). The use of Model Output Statistics (MOS) in objective weather forecasting. *J. Appl. Meteor.* 11, 1203–1211.
- Gneiting, T., Raftery, A. E. (2007). Strictly proper scoring rules, prediction, and estimation. *J. Amer. Statist. Assoc.* 102, 359–378.
- Gneiting, T., Raftery, A. E., Westveld, A. H., Goldman, T. (2005). Calibrated probabilistic forecasting using ensemble model output statistics and minimum CRPS estimation. *Mon. Wea. Rev.* 133, 1098–1118.
- Henzi, A., Ziegel, J. F., Gneiting, T. (2021). Isotonic distributional regression. *J. R. Stat. Soc. B* 83, 963–993.
- Hersbach, H. (2000). Decomposition of the continuous ranked probability score for ensemble prediction systems. *Wea. Forecasting* 15, 559–570.
- Kull, M., Silva Filho, T., Flach, P. (2017). Beta calibration: a well-founded and easily implemented improvement on logistic calibration for binary classifiers. *AISTATS 2017*, PMLR 54.
- Künsch, H. R. (1989). The jackknife and the bootstrap for general stationary observations. *Ann. Statist.* 17, 1217–1241.
- Murphy, A. H. (1973). A new vector partition of the probability score. *J. Appl. Meteor.* 12, 595–600.
- Platt, J. (1999). Probabilistic outputs for support vector machines and comparisons to regularized likelihood methods. U: *Advances in Large Margin Classifiers*, MIT Press.
- Raftery, A. E., Gneiting, T., Balabdaoui, F., Polakowski, M. (2005). Using Bayesian model averaging to calibrate forecast ensembles. *Mon. Wea. Rev.* 133, 1155–1174.
- Ranjan, R., Gneiting, T. (2010). Combining probability forecasts. *J. R. Stat. Soc. B* 72, 71–91.
- Schefzik, R., Thorarinsdottir, T. L., Gneiting, T. (2013). Uncertainty quantification in complex simulation models using ensemble copula coupling. *Statist. Sci.* 28, 616–640.
- Scheuerer, M., Hamill, T. M. (2015). Statistical postprocessing of ensemble precipitation forecasts by fitting censored, shifted gamma distributions. *Mon. Wea. Rev.* 143, 4578–4596.
- Sloughter, J. M., Raftery, A. E., Gneiting, T., Fraley, C. (2007). Probabilistic quantitative precipitation forecasting using Bayesian model averaging. *Mon. Wea. Rev.* 135, 3209–3220.
- Wilks, D. S. (2009). Extending logistic regression to provide full-probability-distribution MOS forecasts. *Meteorol. Appl.* 16, 361–368.
- WMO (2019). *Manual on Codes, Volume I.1: International Codes, Part A*, WMO-No. 306 (FM 12 SYNOP). Svjetska meteorološka organizacija, Ženeva.

### 10. Ograničenja i otvorena pitanja

- **Oznaka vremena ZHMS-a** je određena poređenjem sa SYNOP-om, ali samo za zimsko vrijeme. Da li se mijenja ljeti, treba potvrditi sa ZHMS-om ili kontrolom poslije 28.3.2027.
- **Potpunost.** GitHub preskače dio zakazanih pokretanja, pa neki ansambli i očitavanja udara fale. Koliko ih fali, piše u izvještaju i u `docs/data/projekat.json` pod `potpunost`.
- **Ciljna tačka je jedna stanica.** Greška u ocjeni modela zato je velika dok je dana malo, i poredak modela se može mijenjati iz sedmice u sedmicu. Poredak treba čitati zajedno sa brojem provjerenih dana, koji izvještaj uvijek navodi.
- **Do pune godine sezonske razlike nisu u obuci.** Zimske greške modela ne važe nužno ljeti.
- **Ansambl po članovima postoji samo od pokretanja arhive**, jer ga Open-Meteo ne čuva unazad. Proračuni od 06 i 18 UTC se takođe ne dopunjuju.
- **SYNOP i satna mjerenja ZHMS se ne poklapaju potpuno.** Dan je pomjeren (06–06 UTC prema 00–24 h lokalno), a kiša se javlja po 12 h. Noću ponekad nema izvještaja (NIL), pa tada vlažnost i vjetar za dan ostaju prazni. Zato se rezultati vode odvojeno, a ne miješaju.
- **Normale su iz reanalize**, ne iz mjerenja stanice Bar, pa mogu odstupati od klime same stanice.

## Struktura

```
.github/workflows/prognoza.yml   svaka 3 sata: stranica, arhiva proračuna, dopuna, statistika
.github/workflows/uzivo.yml      svaki sat: mjerenja ZHMS
.github/workflows/izvjestaj.yml  ponedjeljkom: analiza i PDF
.github/workflows/dopuna.yml     ručno: duži niz mjerenja i više starih proračuna
skripte/refresh.js, preuzmi.py   preuzimanje u pregledniku na meteo.co.me (Playwright, Chromium)
skripte/uzivo.js, uzivo.py       satna mjerenja, kontrola kvaliteta, stanje sada
skripte/arhiviraj.py             arhiva svakog proračuna, ansambla, ZHMS WRF i teksta; dopuna iz Open-Meteo
skripte/synop.py                 SYNOP preko OGIMET-a: preuzimanje, dekodiranje, dan 06-06 UTC
skripte/pokretac.py              Pokretač: sam zakazuje sljedeći krug i pokreće poslove na redu
skripte/zhms_sat.py              vrijeme uz mjerenja ZHMS-a: pravilo, ispravka starih parova, stalna kontrola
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
- Izvori: mjerenja, upozorenja i WRF tabele ZHMS (meteo.co.me); SYNOP izvještaji ZHMS-a preko OGIMET-a (ogimet.com); modeli i ansambli preko Open-Meteo (CC BY 4.0).
- Dugi koraci imaju vremensko ograničenje (dopuna starih proračuna 15 min u redovnom proračunu i 60 min u dopuni, SYNOP 10 i 30 min), da bi posao uvijek stigao do upisa. Stari proračuni se preuzimaju po četiri istovremeno: jedan traje 20 do 70 sekundi, jer Open-Meteo svaki proračun čita iz arhive. Ako GitHub prekine posao na ukupnom ograničenju, ništa se ne upiše. Nedovršeno se nastavlja u sljedećem pokretanju. Trajanje svakog dijela piše u `docs/data/projekat.json` pod `zadnje.trajanje_s`.
- Dio GitHub servera (Amazon) ne dobija vezu sa meteo.co.me. Tada satni posao ZHMS-a padne, a propuštene sate nadoknadi prvo sljedeće uspješno pokretanje, jer ZHMS drži 12 dana. OGIMET i Open-Meteo rade sa svih servera. Kad meteo.co.me ne odgovara, proračun modela se ipak preuzima i stranica se osvježava; dio ZHMS-a (upozorenja, tekst prognoze) ostaje iz prethodnog uspješnog preuzimanja, a korak preuzimanja se označi kao neuspješan.

## Licenca

- **Kod** je pod licencom PolyForm Noncommercial 1.0.0 (`LICENSE`): smije da se koristi, mijenja i dijeli za nekomercijalne svrhe, uz navođenje autora. To obuhvata i državne ustanove, škole i istraživačke organizacije, dakle i ZHMS. Komercijalna upotreba traži pisanu dozvolu autora.
- **Izvještaji, tekstovi i rezultati analize** su pod CC BY-NC 4.0.
- **Podaci ZHMS-a i modela** nisu obuhvaćeni ovim licencama, vidi `NOTICE.md`.
- Verzije do 23.12.2026. (zaključno sa `faca1f7`) bile su pod MIT licencom.

Kako navesti projekat piše u `CITATION.cff`, a na GitHubu preko dugmeta *Cite this repository*.

## Odricanje odgovornosti

Ovo je privatni istraživački projekat, a ne službena prognoza ni upozorenje, i nije povezan sa ZHMS-om. Rezultati ne smiju biti jedini osnov za odluke o bezbjednosti, betoniranju ili skidanju oplate. Cijeli tekst je u `DISCLAIMER.md`.
