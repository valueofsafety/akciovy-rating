# Akciový rating – vlastná verzia Value Line

Dvakrát týždenne stiahne verejné dáta pre ~850 akcií (500 najväčších z S&P 500, 150 amerických small capov z S&P 600 a 200 najväčších európskych firiem zo STOXX Europe 600 + tvoje akcie), vypočíta ranky v štýle Value Line a vygeneruje report, ktorý otvoríš v prehliadači.

- **Výkazy za 10+ rokov:** SEC EDGAR (oficiálne 10-K podania, zadarmo)
- **Ceny, konsenzus analytikov, odhady EPS, revízie, prekvapenia, výkazy európskych firiem, menové kurzy:** Yahoo Finance (knižnica yfinance, zadarmo)
- **Zoznamy firiem:** Wikipédia (S&P 500, S&P 600, STOXX Europe 600)

---

## 0. Beh na GitHube (bez počítača)

Workflow `.github/workflows/weekly.yml` beží každú stredu a sobotu ráno a po každej zmene kódu. Sám stiahne dáta, prepočíta ranky a zverejní report na **https://valueofsafety.github.io/akciovy-rating/** (CSV pre Excel: `/ranking.csv`, súhrn pre portfolio tracker: `/rating.json`). Sťahovanie má časový limit 230 minút; čo nestihne, dostiahne v ďalšom behu (cache sa ukladá aj pri chybe). Kópia sa uloží aj do vetvy **`report`**. Stiahnuté dáta a história rankov sú v cache GitHub Actions.

Voliteľne: ak chceš SEC posielať vlastný e-mail namiesto predvoleného, pridaj v **Settings → Secrets and variables → Actions** secret `SEC_USER_AGENT` s hodnotou `Meno Priezvisko tvoj@email.sk`.

## 1. Inštalácia na vlastnom PC (raz)

1. Nainštaluj **Python 3.11 alebo novší** z [python.org/downloads](https://www.python.org/downloads/).
   Na Windows pri inštalácii zaškrtni **„Add python.exe to PATH“**.
2. Rozbaľ tento priečinok niekam, napr. `Dokumenty\akciovy_rating`.
3. Otvor `config.toml` v Poznámkovom bloku a v sekcii `[sec]` vyplň svoje meno a e-mail:
   ```toml
   user_agent = "Meno Priezvisko tvoj@email.sk"
   ```
   SEC to vyžaduje od každého, kto sťahuje ich dáta. Údaj ide **len na sec.gov**.
4. V tom istom súbore si skontroluj zoznam `moje = [...]`. Tieto akcie budú v reporte zvýraznené.

## 2. Spustenie

| Systém | Ako |
|---|---|
| Windows | dvojklik na **`run_windows.bat`** |
| Mac | v Termináli: `bash run_mac.sh` |

Pri prvom spustení sa nainštalujú knižnice (1–2 min). **Prvý plný beh trvá 20–40 minút**, lebo sťahuje všetko. Ďalšie behy sú rýchlejšie, pretože výkazy sa držia v cache 14 dní a konsenzus 6 dní. Na konci sa report otvorí v prehliadači.

Užitočné prepínače (v príkazovom riadku, napr. `run_windows.bat --limit 30`):

| Prepínač | Čo robí |
|---|---|
| `--limit 30` | rýchly test na 30 firmách + tvojich akciách (ranky sú vtedy menej zmysluplné) |
| `--demo` | ukážka s fiktívnymi dátami, bez internetu |
| `--refresh-universe` | znovu zostaví zoznam firiem podľa aktuálnej kapitalizácie (inak raz za 30 dní) |
| `--no-open` | neotvára prehliadač |

## 3. Výstupy

- `output/report.html` – hlavný report (tabuľka + detail každej akcie po kliknutí). Funguje offline, dá sa poslať aj e-mailom.
- `output/ranking.csv` – to isté pre Excel (oddeľovač `;`, desatinná čiarka).
- `history/ranks_RRRR-MM-DD.csv` – ranky z každého behu. Z nich report ukazuje zmeny ▲▼ a históriu rankov.

**Odporúčanie:** spúšťaj raz týždenne, napr. v sobotu. Na Windows to vieš zautomatizovať cez *Plánovač úloh* → *Vytvoriť základnú úlohu* → týždenne → akcia *Spustiť program* → `run_windows.bat`, a do argumentov daj `--no-open`.

## 3a. Prepojenie s portfolio trackerom

`tools/rating_json.py` vytiahne z `report.html` súhrn rankov (bez detailov) do `rating.json` (~150 kB). Naplánovaná úloha v Claude ho po každom behu (streda, sobota) nahrá k stránke „Moje portfólio“, kde sekcia **Rating** ukazuje ranky tvojich pozícií a kandidátov, ktoré ešte nemáš.

```
python tools/rating_json.py output/report.html rating.json
```

---

## 4. Metodika

Všetky ranky sú **relatívne**: akcia sa porovnáva s ostatnými v zozname (americké a európske spolu). Rozdelenie rankov 1–5 kopíruje Value Line (100 / 300 / 900 / 300 / 100 z 1 700 akcií), teda **6 % / 18 % / 52 % / 18 % / 6 %**.

### Načasovanie (Timeliness) 1–5 – relatívny vývoj ceny na 6–12 mesiacov

| Zložka | Váha | Vstupy |
|---|---|---|
| Zisky vs. cena dlhodobo | 40 % | rast EPS mínus rast ceny za 10 rokov (3-ročné priemery na začiatku a na konci) + aktuálne P/E voči mediánu vlastného P/E za 10 rokov |
| Cenové momentum | 25 % | výnos za 12 mesiacov bez posledného mesiaca |
| Čerstvé zisky | 20 % | medziročný rast čistého zisku posledného kvartálu + revízia konsenzu EPS za 90 dní |
| Prekvapenia | 15 % | priemerné prekvapenie EPS za 4 kvartály (najnovší má najväčšiu váhu) |

Value Line uvádza, že hlavným faktorom je 10-ročný relatívny vývoj ziskov a cien. Ďalej rozhodujú cenové momentum, kvartálne výsledky a prekvapenia. Presné váhy nezverejňuje, tieto sú naše.

### Bezpečnosť 1–5
50 % **stabilita ceny** (volatilita týždenných výnosov za 5 rokov) + 50 % **finančná sila**.

### Finančná sila A++ až C
Veľkosť firmy (25 %), dlh / kapitál (20 %), krytie úrokov prevádzkovým ziskom (20 %), ziskové roky za 10 rokov (15 %), hotovosť / aktíva (10 %), bežná likvidita (10 %). Známky podľa percentilu: A++ top 5 %, A+ ďalších 10 %, A 15 %, B++ 20 %, B+ 20 %, B 15 %, C++ 8 %, C+ 5 %, C 2 %.

### Technický rank 1–5
Relatívna sila ceny voči S&P 500 v 10 obdobiach za posledný rok (4 až 52 týždňov).

### Indexy 5–100
- **Stabilita ceny**: nízka volatilita = vysoké číslo.
- **Perzistencia rastu ceny**: ako často (v 52-týždňových obdobiach za 10 rokov) akcia porazila medián zoznamu.
- **Predikovateľnosť ziskov**: stabilita medziročných zmien EPS.

### Beta
Týždenné výnosy za 5 rokov voči S&P 500 (SPY), upravená ako u Value Line: 0,67 × beta + 0,33.

### Projekcia na 3–5 rokov
EPS = konsenzus na budúci rok × (1 + g)³, kde g je priemer: konsenzu dlhodobého rastu (ak je), ročného rastu od posledného skutočného EPS po konsenzus na budúci rok a vlastného 5-ročného rastu EPS.
Cieľová cena = EPS × historické P/E pásmo (25. percentil – medián – 75. percentil za 10 rokov; strop 25 / 30 / 35, teda predpoklad návratu k rozumným násobkom). Vlastný historický rast EPS sa použije len pri aspoň 6 rokoch histórie; rast je obmedzený na 0–20 %.
Ročný celkový výnos = (cieľ / cena)^(1/4) − 1 + dividendový výnos.

### Európske akcie a meny
Yahoo pri európskych akciách mieša meny: cena je v mene kotácie (Londýn v pencách), výkazy a odhady EPS v mene výkazov (napr. Shell a AstraZeneca v USD). Preto:
- ceny z Londýna sa delia 100 (pence → libry),
- výkazy sa prepočítajú do meny kotácie priemerným kurzom daného roka, odhady analytikov aktuálnym kurzom, takže P/E, projekcia aj cieľ sedia,
- momentum, beta a relatívna sila sa počítajú z cien prepočítaných na USD (spoločný základ pre americké aj európske akcie), volatilita v domácej mene,
- kapitalizácia všetkých firiem je v USD.

### Konsenzus
Priemerné odporúčanie analytikov (1 = Strong Buy … 5 = Sell), počet analytikov, priemerná, nízka a vysoká cieľová cena, odhady EPS na tento a budúci rok, revízie a prekvapenia. Všetko z Yahoo Finance.

---

## 5. Rozdiely oproti Value Line

- Value Line má vlastných analytikov a ich **vlastné 3–5-ročné odhady**. My ich nahrádzame verejným konsenzom a historickým P/E.
- Ranky sú relatívne voči ~850 akciám (USA + Európa), nie voči 1 700 americkým.
- Fiškálne roky sú priradené ku kalendárnym (SEC „frames“). Pri firmách s posunutým fiškálnym rokom (napr. NVDA, končí v januári) je rok v tabuľke „najbližší kalendárny“.
- SEC odmieta požiadavky zo serverov GitHubu (chyba 403). Na GitHube sa preto výkazy berú z Yahoo (posledné 4–5 rokov) a 10-ročné metriky chýbajú. Na vlastnom PC so skutočným e-mailom v `user_agent` funguje plná 10-ročná história zo SEC.
- Európske firmy majú výkazy len z Yahoo (4–5 rokov). Firmy, ktoré podávajú 20-F podľa IFRS (napr. NU), môžu mať neúplné výkazy. Report vtedy upozorní na krátku históriu.
- Banky a poisťovne nemajú klasické tržby, maržu ani bežnú likviditu. Tieto políčka budú prázdne a finančná sila sa počíta zo zvyšku.

## 6. Riešenie problémov

| Problém | Riešenie |
|---|---|
| „Chýba identifikácia pre SEC“ | vyplň `user_agent` v `config.toml` |
| Chyby „Too Many Requests“ / „Rate limited“ | Yahoo dočasne obmedzil požiadavky. Skript sám počká. Ak sa to opakuje, zvýš `yahoo_pause_sec` na 1.5–2 a spusti znova; cache pokračuje tam, kde skončil. |
| `python` nie je rozpoznaný príkaz | preinštaluj Python so zaškrtnutým „Add to PATH“ |
| Chcem začať odznova | zmaž priečinok `cache` |

Testy: `python -m pytest tests` (treba `pip install pytest`).

---

*Kvantitatívny model z verejných dát. Nie je to investičné odporúčanie. Dáta môžu obsahovať chyby; pred rozhodnutím si čísla over v originálnych výkazoch.*
