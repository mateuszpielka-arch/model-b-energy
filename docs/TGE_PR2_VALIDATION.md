# PR #2: walidacja przed wdrożeniem — 2026-11-01

Status: NO-GO dla produkcji. PR #2 pozostaje DRAFT i otwarty.
Baza: PR head 5e993ee966458af7457a074c6083e3cf383d6ca9; main 28469149f83445458034d8444cc98d027dccbe58.
Zmiany wyłącznie w gałęzi testowej; bez podłączenia parsera do kolektora.

## Wykonane i dowody
- Odczyt konfiguracji Railway: tge-collector co 15 minut, forecast 06:40 UTC.
- Log audytu READ ONLY z 2026-11-01 17:04:58 UTC: 51 snapshotów / 46 dat,
  1080 cen / 45 dat (19.09–02.11), brak history_hourly i tabeli stored scores
  według audytu. Okna 30/60/90: 0 dni zaakceptowanych przez kontrolę jakości.
  Jest to wynik istniejącego audytu, nie nowy pełny audyt SQL ani dowód braku historii CSV.
- Na 02.11 audyt pokazuje 24 ceny po 60; kolektor raportuje COMPLETE.
- 25.10: 25 wierszy JWCD, 24 odrębne etykiety; tylko 24 ceny actual.
- Oryginalne 5 testów PR przechodzi. Po zmianach 10 testów przechodzi:
  `python -m unittest discover -s tests -v`.
- Zapisany surowy HTML TGE i manifest SHA256/czas/URL. Parser zwraca na 02.11
  dokładnie 24/24 cen zgodnych z istniejącym reference CSV (porównanie Decimal).
  To regresja na jednym rzeczywistym snapshotcie, nie pełna walidacja historyczna.
- Dodano blokadę niekompletnych dób i obu zmian czasu, odrzucenie wadliwej ceny.
  DST jest blokowane, NIE zaimplementowane. Wrapper nie potwierdza rynku/sekcji.

## Ryzyka znalezione w kodzie
1. Parser PR zakłada trzecią komórkę bez identyfikacji tabeli i nagłówków Fixing I.
   Zmiana kolumn lub obca tabela może dać poprawnie wyglądające błędne ceny.
2. Kolektor produkcyjny używa innego parsera regex; PR sam go nie naprawia.
3. Kolektor ma ON CONFLICT DO UPDATE cen actual. Komplet 24 nie certyfikuje jakości.
4. Scoring w kodzie kolektora sprawdza liczbę actual, wybiera pierwszy FROZEN bez
   jawnego model_version, nie wymaga jakości ani zgodności zbiorów kluczy; brak MAPE/WAPE.
5. forecast.py pobiera najnowszy snapshot bez ograniczenia czasem publikacji/pozyskania
   w zapytaniu; cutoff w kodzie to 10:20, nie wymagane 09:50. Nie zmieniono go.

## Bramki i kolejność — jeszcze do wykonania

### A. Parser i źródła
- Wybrać tabelę przez stabilny identyfikator + sprawdzić wielopoziomowe nagłówki:
  instrument, 60 minut, Fixing I, kurs PLN/MWh. Zmiana układu = błąd i kwarantanna.
- Dodać testy obcej tabeli (MC/Fixing II), zamiany kolejności kolumn, braku nagłówka,
  przerwanego HTML, pustej ceny, różnych duplikatów, H00/H25 i błędnej daty.
- Dodać surowe odpowiedzi dla minimum 7 kolejnych dni: dzień roboczy/weekend,
  cena zerowa/ujemna (jeżeli dostępne), brak publikacji oraz odpowiedzi 429/5xx/timeout.
  Nie rekonstruować HTML z CSV i nie nazywać go źródłem rzeczywistym.
- Osobno pozyskać oficjalne okresy 25.10.2026 i 29.03.2026. Mapować okres na
  start/end UTC + lokalną etykietę i offset/fold. Nigdy nie sklejać powtórzonej godziny.
- Dla każdej daty niezależnie odczytać oficjalny Fixing I z tabeli/eksportu TGE,
  potwierdzić datę dostawy, jednostkę i nagłówek. Porównać KAŻDY okres, nie średnią.
  Raport: expected, parsed, delta, klucz okresu, SHA źródła, wersja parsera.
  Akceptacja: identyczne klucze i zero różnic w publikowanej precyzji ceny;
  wewnętrznie Decimal. Ceny 60 i 2026 nie są same w sobie dowodem błędu.

### B. Archiwum — testy na izolowanym PostgreSQL
- Osobne tabele staging/quarantine, osobna rola bez UPDATE/DELETE na actual/FROZEN.
  Tryb dry-run domyślny. Bez produkcyjnego DATABASE_URL w testach.
- Zapisuj niezmienny surowy snapshot, SHA256, URL, czas pobrania, datę dostawy,
  parser_version, market, resolution, status walidacji i porównanie referencyjne.
- Zapis całej zweryfikowanej doby atomowo. Idempotencja po source hash/okresie;
  konflikt innej ceny = kwarantanna i alarm, nigdy automatyczny UPDATE.
- Testy transakcji: błąd w połowie = zero częściowych zapisów; równoległe uruchomienia,
  powtórzenie identycznego źródła, konflikt ceny, timeout i retry z backoff.
- Obecne archiwum pozostaje nietknięte. Odtworzenie błędnych dni wymaga osobnego
  manifestu stara/nowa wartość + dowód źródłowy i zgody użytkownika.

### C. Historia PK5/JWCD
- Read-only inwentaryzacja CSV/XLS i bazy osobno: zakresy, braki, duplikaty,
  23/24/25 okresów; powiązanie UTC zamiast samego numeru godziny.
- Dla historycznej prognozy D użyj snapshotu D dostępnego przed D-1 09:50 Warsaw:
  publication_ts ORAZ retrieved_at <= cutoff. Brak historycznego czasu dostępności
  = nieweryfikowalny backtest, nie dowód braku leakage.
- Raport pokrycia wszystkich dat i konfliktów źródeł; nie nadpisuj archiwum.

### D. Scoring
- Tylko zweryfikowany kompletny actual + kompletny forecast z identycznymi okresami,
  forecast_id/model_version/status i dowodem utworzenia przed cutoff. SHADOW osobno.
- error = forecast - actual; MAE = mean(abs(error)); bias = mean(error).
  MAPE = 100*mean(abs(error)/abs(actual)) dla actual != 0, z podaniem liczby
  wyłączonych zer i pokrycia. Dla braku niezerowych actual: NULL.
  WAPE = 100*sum(abs(error))/sum(abs(actual)); mianownik 0 => NULL.
- Testy ręcznie policzone: actual [0,-100,100], forecast [10,-80,90]:
  MAE=40/3, bias=20/3, MAPE=15% (2/3 okresów), WAPE=20%.
- Testy zer, cen ujemnych, braków/duplikatów, DST, złego modelu, późnego FROZEN,
  konfliktów i ponownego scoringu. Unikalny wynik per forecast_id + actual_version
  + scoring_version, bez aktualizacji dawnych wyników.

### E. SHADOW i ranking
- Tylko OLS JWCD 30/60/90D, dni podobne i mediana; bez Ridge/PV/wiatru/P1/P2.
- Walk-forward: trening wyłącznie na zakończonych, zweryfikowanych dniach z ceną
  dostępną przed cutoff danej prognozy. Selekcja sąsiadów i ustawień tylko w przeszłości.
- Jawnie ustalić okna kolejnych dni kalendarzowych; brak wymaganych danych = brak
  wyniku z przyczyną, bez cichego skracania okna. Dni podobne: metryka JWCD i k
  ustalone przed testem. Mediana wyłącznie kompletnych prognoz ustalonego składu.
- Porównanie na wspólnych datach/okresach wszystkich modeli, MAE jako metryka główna,
  WAPE/MAPE/bias pomocniczo; raport pokrycia, liczby dni, per godzina/weekend/DST.
  Obecny FROZEN 90D jako osobny benchmark; nie utożsamiać stałych współczynników
  produkcji z przetrenowywanym walk-forward OLS 90D. Nie publikować rankingu bez danych.

## Zgoda na wdrożenie — dopiero po dowodach
Warunki: wszystkie testy wyżej, 7 dni SHADOW bez rozbieżności, audyt uprawnień,
próba rollbacku aplikacji bez cofania danych, CI bez sekretów produkcji oraz
osobna zgoda użytkownika. PR #2 pozostaje otwarty. Produkcja, model 90D, FROZEN
oraz istniejące archiwa bez zmian. Brak nowego projektu Railway.

## Raportowanie
Utrzymać istniejące zadania, nie tworzyć duplikatów: prognoza D+1 gotowa i
sprawdzona do 09:50 Europe/Warsaw, raport postępu 18:00. Sprawdzić rzeczywisty
czas zakończenia i dostarczenie, retry oraz alarm przy braku danych przed 09:50.
Stały cron UTC nie jest dowodem dostarczenia. Harmonogramów w tej zmianie nie zmieniono.

## Checkpoint 2026-11-03 — zapis sesji walidacyjnych

- Narzędzie `tools/capture_tge_validation.py` wymaga nowej ścieżki w
  `--output`. Zajmuje ją przed pobieraniem i odrzuca istniejący katalog,
  także pusty. Kolejne uruchomienie zachowuje wcześniejszy HTML, CSV i manifest.
- Test CLI porównuje zawartość wszystkich trzech plików bajt po bajcie.
  Lokalnie uruchomiono 133 testy, z których 108 przeszło, a 25 testów
  PostgreSQL pominięto z powodu braku lokalnej instancji testowej.
- Manifest sesji jest publikowany atomowo po zapisaniu kompletnego JSON.
  Testy potwierdzają poprawny odczyt oraz brak manifestu po błędzie serializacji.
  Lokalnie przeszło 110 testów, a 25 testów PostgreSQL pominięto.

## Checkpoint 2026-11-03 — scalone komórki danych RDN

Parser SHADOW odrzuca `colspan` w komórkach danych RDN, bo może przesunąć
kolumnę ceny względem nagłówka. Test modyfikuje pojedynczą komórkę w rzeczywistej
sesji dla dostawy 02.11.2026. Lokalnie przeszło 111 testów, w tym porównanie
168 cen z siedmiu zapisanych sesji. Pominięto 25 testów PostgreSQL.

## Checkpoint 2026-11-03 — szerokość wiersza godzinowego RDN

Parser SHADOW porównuje liczbę komórek każdego wiersza godzinowego z nagłówkiem.
Test na zmodyfikowanym HTML rzeczywistej sesji odtwarza brak komórki ceny oraz
liczbowy wolumen w jej miejscu. Lokalnie przeszło 112 testów, w tym porównanie
168 cen z siedmiu zapisanych sesji. Pominięto 25 testów PostgreSQL.

## Checkpoint 2026-11-03 — jednoznaczny nagłówek Fixing I

Parser SHADOW wymaga dokładnie dwóch kolumn pod nagłówkiem Fixing I.
Test na zmodyfikowanej sesji dostawy 02.11.2026 potwierdza odrzucenie drugiej
grupy o tej samej nazwie. Lokalnie przeszło 113 testów, w tym porównanie
168 cen z siedmiu zapisanych sesji. Pominięto 25 testów PostgreSQL.
- Ekstraktor referencyjny lxml również wymaga jednej grupy Fixing I
  z dwiema kolumnami. Test potwierdza odczyt 24 cen z oryginalnej sesji
  i odrzucenie jej kopii z powtórzonym nagłówkiem. Lokalnie przeszło
  114 testów, a 25 testów PostgreSQL pominięto.
- Test ponownie uruchamia ekstraktor lxml na siedmiu zapisanych plikach HTML.
  Potwierdza zgodność dat, kolejności okresów i wszystkich 168 cen z CSV
  dla dostaw 27.10–02.11.2026. HTML i CSV pochodzą z tej samej publikacji TGE.
  Lokalnie przeszło 115 testów, a 25 testów PostgreSQL pominięto.
- Ekstraktor lxml odrzuca skrócone i scalone wiersze godzinowe. Test
  usuwa komórkę ceny z zapisanej sesji, pozostawiając liczbowy wolumen.
  Lokalnie przeszło 116 testów, a 25 testów PostgreSQL pominięto.
- Ekstraktor lxml odrzuca scalenia nagłówków przesuwające Fixing I.
  Test zmienia colspan pierwszej komórki nagłówka w zapisanej sesji.
  Lokalnie przeszło 117 testów, a 25 testów PostgreSQL pominięto.

## Checkpoint 2026-11-03 — sprzeczne snapshoty JWCD

Selekcja SHADOW blokuje dobę, gdy najnowsze dopuszczone snapshoty mają
identyczne czasy rozpoczęcia i zakończenia pobrania, ale różne wartości JWCD.
Snapshoty z identycznymi wartościami pozostają dopuszczalne. Dwa testy
potwierdzają oba przypadki. Lokalnie przeszło 119 testów, 25 pominięto.
- Raport walk-forward wskazuje odrzucone snapshoty dnia docelowego i ich
  przyczyny przed dopasowaniem modeli. Test konfliktu potwierdza wyłączenie
  tej doby ze wspólnej próby wszystkich modeli. Lokalnie przeszło 120
  testów, a 25 testów PostgreSQL pominięto.
- Raport walk-forward zachowuje przyczyny odrzucenia snapshotów również
  dla dni uwzględnionych w rankingu. Test potwierdza, że wadliwy kandydat
  jest widoczny w raporcie, a obie doby pozostają we wspólnej próbie.
  Lokalnie przeszło 120 testów, a 25 testów PostgreSQL pominięto.
- Raport walk-forward zapisuje dla użytego snapshotu JWCD najpóźniejszy
  czas publikacji oraz początek i koniec pobrania w UTC. Test porównuje
  raport z danymi wejściowymi i granicą emisji. Lokalnie przeszło 121 testów,
  a 25 testów PostgreSQL pominięto.
- Raport walk-forward zapisuje wersję i moment dostępności cen Fix1
  użytych w rankingu. Test sprawdza zgodność z danymi wejściowymi oraz
  przedział od symulowanej emisji do oceny. Lokalnie przeszły 122 testy,
  a 25 testów PostgreSQL pominięto.
- Walk-forward odrzuca ceny Fix1 oznaczone jako dostępne dokładnie
  w chwili symulowanej emisji D-1 09:50. Test potwierdza, że taka doba
  nie trafia do rankingu. Lokalnie przeszły 123 testy, a 25 testów
  PostgreSQL pominięto.
- Wspólny dobór danych treningowych OLS i dni podobnych odrzuca ceny
  historyczne oznaczone jako dostępne przed emisją lub w chwili emisji
  dla własnej doby dostawy. Test OLS sprawdza obie granice. Lokalnie
  przeszły 124 testy, a 25 testów PostgreSQL pominięto.

## Checkpoint 2026-11-04 — pokrycie historii do backtestu

Audyt CSV liczy najdłuższą serię kolejnych dób spełniających jego kryteria
oraz ile dób brakuje w tej serii do pierwszego porównania 30D, 60D i 90D.
To pomiar pokrycia, a kwalifikację treningową nadal sprawdza walk-forward.
Na zapisanych źródłach TGE dla 27.10–03.11 audyt znalazł 192 ceny w 8 dobach
i zero dni z potwierdzonymi danymi JWCD. Test regresji potwierdza, że luka
przerywa serię. Lokalnie przeszło 125 testów, 25 PostgreSQL pominięto.

Audyt CSV rozdziela brak znaczników czasu, błędny format lub kolejność
oraz zakończenie pobrania po D-1 09:50. Test potwierdza wszystkie kategorie
i dopuszczenie pobrania zakończonego dokładnie o 09:50. Lokalnie przeszło
126 testów, a 25 testów PostgreSQL pominięto.

Audyt CSV obsługuje również pole `retrieved_at`. Jeżeli oba warianty
nazwy są obecne, muszą wskazywać ten sam moment. Test obejmuje równoważne
offsety i konflikt. Lokalnie przeszło 127 testów, 25 PostgreSQL pominięto.

Audyt CSV wymaga dowodu dostępności cen Fix1 po symulowanej emisji.
Pole `actual_available_at` musi zawierać znacznik czasu ze strefą.
Test potwierdza blokadę braku pola i znacznika dokładnie o 09:50.
Lokalnie przeszło 128 testów, a 25 testów PostgreSQL pominięto.

Audyt CSV wymaga jednej wspólnej wersji cen Fix1 dla wszystkich godzin doby.
Test wykrywa brak wersji i mieszanie wersji. Lokalnie przeszło 129 testów,
a 25 testów PostgreSQL pominięto.

Audyt CSV wskazuje pierwszą możliwą dobę porównania dla 30D, 60D i 90D.
Wymaga dostępności wszystkich cen treningowych do emisji dnia docelowego.
Test potwierdza, że spóźnienie ceny o sekundę eliminuje kandydata pomimo
31 kolejnych kompletnych dób. Lokalnie przeszło 130 testów, 25 pominięto.

Audyt CSV zwraca wszystkie daty spełniające kryteria pokrycia i czasu
dla 30D, 60D i 90D. Test wykazuje, że opóźniona cena usuwa tylko datę,
której okno zależy od tej ceny. Lokalnie przeszło 130 testów, 25 pominięto.

Audyt CSV wykrywa mieszanie różnych okien pobrania JWCD w jednej dobie.
Test potwierdza blokadę mimo 24 okresów dostępnych do D-1 09:50.
Zgodne czasy same nie dowodzą tożsamości snapshotu. Lokalnie przeszło
131 testów, a 25 testów PostgreSQL pominięto.

Audyt CSV wymaga jednej niepustej wartości `jwcd_snapshot_id` w całej dobie.
Test wykrywa brak i mieszanie identyfikatorów mimo zgodnych czasów.
Lokalnie przeszły 132 testy, a 25 testów PostgreSQL pominięto.

## Checkpoint 2026-11-04 — audyt przekazanej historii

Audyt rozdziela doby z kompletem par JWCD/Fix1 od dób gotowych do
backtestu. Po odczycie 51 705 wierszy arkusza KSEdo10 potwierdził 2 122
kompletne doby i zero kandydatów do porównania 30D/60D/90D ze względu
na brak dowodów dostępności. Arkusz i wartości pozostają poza repozytorium.
Lokalnie przeszły 133 testy, a 25 testów PostgreSQL pominięto.

Audyt przyjmuje kolumnę `fix1_pln_mwh` z prywatnego eksportu. Na tym
CSV potwierdził 2 122 kompletne doby oraz zero dób z udokumentowaną
dostępnością. Lokalnie przeszły 134 testy, 25 PostgreSQL pominięto.

Audyt CSV porównuje etykietę godziny z okresem UTC dla dób 24-godzinnych.
Test wykrywa zamianę okresów pomimo kompletu 24 odrębnych kluczy.
Lokalnie przeszło 135 testów, a 25 testów PostgreSQL pominięto.
Audyt rozróżnia komplet okresów UTC od błędnego przypisania godzin.
Test potwierdza osobną diagnozę bez dopuszczenia błędnych par.
Lokalnie przeszło 135 testów, a 25 testów PostgreSQL pominięto.

Audyt CSV podaje listy brakujących, zduplikowanych i nadmiarowych okresów
UTC. Test sprawdza oba dni zmiany czasu, bez wnioskowania o mapowaniu
etykiet TGE. Lokalnie przeszło 136 testów, 25 PostgreSQL pominięto.

Audyt odrzuca zduplikowane nagłówki CSV przed odczytem wierszy.
Test potwierdza, że druga kolumna JWCD nie nadpisuje pierwszej.
Lokalnie przeszło 137 testów, 25 PostgreSQL pominięto.

Audyt CSV odrzuca wiersze z nadmiarem lub niedoborem pól względem
nagłówka. Jawnie puste komórki nadal podlegają audytowi jakości.
Lokalnie przeszło 138 testów, 25 PostgreSQL pominięto.

Audyt używa ścisłego odczytu CSV. Test potwierdza odrzucenie
niedomkniętego cudzysłowu. Lokalnie przeszło 139 testów,
25 testów PostgreSQL pominięto.

Audyt CSV sprawdza zgodność wypełnionych kolumn cen Fix1. Test obejmuje
równoważne zapisy liczbowe, pustą kolumnę alternatywną oraz konflikt.
Lokalnie przeszło 140 testów, 25 PostgreSQL pominięto.

Audyt CSV podaje okresy UTC z konfliktem między kolumnami cen Fix1,
jeżeli okres da się odczytać. Test potwierdza wskazanie właściwej godziny.
Lokalnie przeszło 140 testów, 25 PostgreSQL pominięto.

Test rankingu dla doby z samymi cenami zerowymi potwierdza, że wszystkie
modele zachowują MAE i bias, a MAPE i WAPE pozostają niezdefiniowane.
Lokalnie przeszło 141 testów, 25 PostgreSQL pominięto.

Test rankingu potwierdza, że identyczne MAE daje wspólną pozycję
i że po remisie na pierwszym miejscu następny model zajmuje trzecie.
Lokalnie przeszły 142 testy, a 25 testów PostgreSQL pominięto.

Raport walk-forward podaje liczbę okresów w każdej przyjętej dobie
i we wspólnej próbie. Test potwierdza 49 okresów dla dób 24 i 25 h.
Lokalnie przeszły 142 testy, a 25 testów PostgreSQL pominięto.

Raport walk-forward grupuje pominięte doby według etapu odrzucenia.
Test rozróżnia brak snapshotu JWCD i brak danych dnia docelowego.
Lokalnie przeszły 143 testy, a 25 testów PostgreSQL pominięto.

Brak pola snapshotów JWCD skutkuje pominięciem odpowiedniej doby
w walk-forward. Testy obejmują brak danych docelowych i treningowych.
Lokalnie przeszły 144 testy, 25 testów PostgreSQL pominięto.

Selekcja JWCD odrzuca pole snapshotów o błędnym typie. Test potwierdza,
że uszkodzona doba trafia do raportu, a poprawna pozostaje w rankingu.
Lokalnie przeszło 145 testów, 25 testów PostgreSQL pominięto.

Brak pola cen Fix1 w danych docelowych lub treningowych pomija
dotkniętą dobę w walk-forward. Dwa testy potwierdzają diagnostykę.
Lokalnie przeszło 147 testów, 25 PostgreSQL pominięto.

Walidacja cen odróżnia błędną kolekcję od błędnego wiersza. Test
walk-forward potwierdza pominięcie wadliwej doby i ocenę poprawnej.
Lokalnie przeszło 148 testów, 25 PostgreSQL pominięto.

Raport walk-forward wskazuje datę doby treningowej z brakującym JWCD,
brakującymi lub spóźnionymi cenami Fix1 oraz pierwszy brak w oknie.
Testy potwierdzają wskazanie daty dla obu brakujących zestawów.
Lokalnie przeszło 148 testów, 25 PostgreSQL pominięto.

Raport walk-forward dołącza przyczyny odrzucenia snapshotów JWCD do daty
doby treningowej. Test obejmuje zakończenie pobrania po granicy 09:50.
Lokalnie przeszło 149 testów, 25 PostgreSQL pominięto.

Scoring dobowy i ranking walk-forward używają tych samych zwalidowanych
cen Fix1. Test z jednorazowym iteratorem daje wyniki identyczne z listą.
Lokalnie przeszło 150 testów, 25 PostgreSQL pominięto.

Walk-forward zachowuje snapshoty JWCD przekazane jako jednorazowy iterator
do wielokrotnego odczytu przez selekcję, trening i scoring. Test dla dwóch
dób porównuje cały raport wszystkich sześciu modeli z wynikiem dla list.
Lokalnie przeszło 151 testów, 25 PostgreSQL pominięto.

### Wejście CSV do walk-forward SHADOW

`python shadow_walkforward_csv.py --evaluated-at 2026-11-05T07:00:00Z historia.csv`
uruchamia audyt i zwraca JSON z gotowością poszczególnych dób oraz rankingiem
na wspólnej próbie. CSV musi zawierać ceny Fix1, JWCD, wersję i czas dostępności
Fix1 oraz identyfikator snapshotu JWCD i czasy publikacji, rozpoczęcia i
zakończenia pobrania. Na dobach DST wymagane są jawne okresy UTC. Audyt
sprawdza spójność deklarowanych metadanych, a ich pochodzenie wymaga dowodu
ze źródła. Runner ponownie sprawdza dostępność przy granicy D-1 09:50.

Test syntetyczny przeszedł od 91 dób CSV do rankingu sześciu modeli dla doby
25h. Spóźnione pobranie w oknie 90D wykluczyło ranking. Osobny przebieg CLI
na ośmiu rzeczywistych referencjach TGE (27.10–03.11.2026) potwierdził 192
poprawne ceny godzinowe, zero dób gotowych do porównania z powodu braku
danych i metadanych JWCD oraz pusty ranking. Lokalnie przeszły 153 testy,
25 integracyjnych testów PostgreSQL pominięto.

### Audyt paczki ZIP PK5/Fix1

`python shadow_history_bundle.py historia.zip` sprawdza SHA-256 CSV i XLSB
względem manifestu oraz liczbę wierszy, liczbę dób i skrajne daty CSV. Następnie
uruchamia audyt godzin UTC i dostępności danych. Nie rozpakowuje plików, a
wynik zawiera wyłącznie agregaty i listy dat kwalifikujących się do porównania.
Sumy kontrolne dowodzą zgodności zawartości z manifestem. Pochodzenie danych
oraz zgodność komórek XLSB z CSV wymagają odrębnej weryfikacji.

Przebieg na rzeczywistej paczce potwierdził 50 928 par JWCD/Fix1 w 2 122
kompletnych dobach 24h od 01.01.2021 do 04.11.2026. CSV pomija sześć dób 23h
i sześć dób 25h. Brak metadanych publikacji i pobrania JWCD oraz weryfikacji,
wersji i czasu dostępności Fix1 oznacza zero kwalifikujących się dób dla 30D,
60D i 90D. Testy sprawdzają odczyt bez zapisów, wykrywanie brakującej doby
25h, odrzucenie zmienionego CSV i rozbieżności z manifestem. Lokalnie przeszło
155 testów, 25 integracyjnych testów PostgreSQL pominięto.

Opcja `--reference plik1.csv plik2.csv` w audycie ZIP porównuje kompletne
ceny Fix1 okres po okresie w UTC. Raport rozdziela rozbieżne okresy oraz doby
brakujące lub niepoprawne w historii. Odrzuca niekompletną lub niejednoznaczną
referencję. Na rzeczywistej paczce ceny za 27.10–03.11.2026 zgodziły się
z referencjami TGE we wszystkich 192 okresach (8 dób, zero różnic).
Zgodność wartości nie ustala historycznych czasów publikacji lub pobrania
i nie odblokowuje rankingu. Test regresji wykrył zmienioną cenę, brak doby
i powielony okres referencyjny. Lokalnie przeszło 156 testów, a 25
integracyjnych testów PostgreSQL pominięto.

Audyt SQL w trybie read-only pokazuje dla raw.snapshots czas zapisu i wersję
źródła, o ile kolumny istnieją. Wskazuje daty z potencjalnym dowodem zakończenia
pobrania: energy-collector-v3 otwiera transakcję zapisu po zakończeniu pobierania.
Kandydat wymaga startu i zapisu do D-1 09:50 oraz jawnych znaczników publikacji
we wszystkich wierszach, najpóźniej w chwili zapisu. Pole created_at jest
wskazówką wymagającą weryfikacji pochodzenia rekordu (np. brak późnego importu
z historycznym timestampem). Nie zastępuje tej weryfikacji ani mapowania godzin
UTC. Test PostgreSQL obejmuje zapis na granicy, po granicy, przed startem,
obcą wersję i brak czasu publikacji. Kod sprawdzono bez połączenia z produkcją.

Audyt read-only PK5 pokazuje pokrycie jawnych `period_start_utc` dla dób
23/24/25h, w tym brakujące, nadmiarowe i powtórzone okresy. Oddziela kandydatów
czasowych od snapshotów z kompletem godzin UTC i skończonymi wartościami JWCD.
Etykiety legacy nie służą do odtwarzania brakującego UTC. Testy syntetyczne
obejmują obie zmiany czasu, podmianę okresu na duplikat i znaczniki bez strefy.
Test SQL potwierdza, że sam poprawny czas archiwizacji nie wystarcza do
zakwalifikowania snapshotu jako kompletnego. Weryfikacja pochodzenia danych
pozostaje oddzielnym warunkiem dopuszczenia do rankingu.

Audyt SQL stosuje tę samą regułę wyboru co SHADOW do kompletnych kandydatów
PK5. W raporcie wskazuje wstępny identyfikator lub konflikt, gdy snapshoty
z tym samym najpóźniejszym czasem zapisu i rozpoczęcia pobrania różnią się
wartościami JWCD. Równe wartości po normalizacji UTC i liczb oraz starsze
wersje nie blokują wyboru. W teście na izolowanym PostgreSQL snapshot po
09:50 nie wpływa na wybór. Jest to diagnostyka oparta na czasie zapisu.
Pochodzenie rekordu nadal wymaga weryfikacji przed dopuszczeniem do rankingu.

Selekcja SHADOW i audyt SQL zgłaszają teraz CONFLICTING_JWCD_PUBLICATION,
gdy najnowszy dostępny kandydat i inny kompletny snapshot przypisują różne
wartości JWCD temu samemu okresowi UTC i znacznikowi publikacji. Późniejsze
pobranie tej samej publikacji nie rozstrzyga konfliktu. Odrębna publikacja
pozostaje dopuszczalną rewizją, a dane po D-1 09:50 są wykluczone z porównania.
Testy obejmują te przypadki oraz raport odrzuceń w izolowanym PostgreSQL.

Selekcja SHADOW odrzuca jako SUPERSEDED_JWCD_PUBLICATIONS snapshot, gdy
inny kompletny snapshot dostępny do D-1 09:50 ma równie nowe publikacje dla
wszystkich godzin UTC i nowszą publikację dla co najmniej jednej godziny.
Chroni to przed przywróceniem starszej wersji po jej ponownym pobraniu.
Jeśli oba snapshoty mają nowsze publikacje dla różnych godzin, nadal
decyduje czas pobrania, a model korzysta z jednego pełnego snapshotu.
Regułę sprawdzono na danych syntetycznych, także w audycie PostgreSQL.

Audyt PostgreSQL przyjmuje opcjonalne granice daty dostawy `--start-day`
i `--end-day`. Filtry trafiają do obu zapytań SQL przed pobraniem danych PK5
i agregacją Fix1. Daty graniczne są włączone, a raport zapisuje użyty zakres.
Test na izolowanej bazie sprawdza dobę zmiany czasu, zakres jednodniowy,
filtry jednostronne, pełny odczyt i odrzucenie odwróconych granic.

Raport SQL zawiera `delivery_coverage` dla każdej daty obecnej w co najmniej
jednym źródle. Pokazuje brakujące PK5 lub Fix1, brak kompletnego kandydata JWCD,
odrzucenie kandydatów, wstępny wybór oraz niekompletne lub strukturalnie kompletne
ceny Fix1. Statusy diagnostyczne nie potwierdzają pochodzenia danych ani ich
gotowości do rankingu. Test SQL obejmuje dni z tylko jednym źródłem, dobę 25h
z niekompletnym Fix1 i zmianę statusu PK5 po wykryciu konfliktu.

Raport SQL podaje `missing_delivery_ranges`, czyli przedziały dat dostawy
nieobecnych zarówno w PK5, jak i Fix1. Uwzględnia wskazane granice włącznie.
Brakującą granicę wyznacza pierwsza lub ostatnia zaobserwowana data.
Gdy oba źródła są puste, cały przedział zostanie wskazany, jeśli podano obie
granice. Test PostgreSQL obejmuje pusty przedział oraz luki na początku,
w środku i na końcu zakresu. Raport nie tworzy sztucznych rekordów dziennych.

Audyt Fix1 rozdziela komplet godzin od kompletu prawidłowych cen. Wskazuje
liczbę brakujących cen oraz wartości NaN i ±Infinity oraz status INVALID_PRICES,
jeśli doba z kompletem godzin ma niepoprawną cenę. Zera i ceny ujemne są
akceptowane. Test na izolowanym PostgreSQL obejmuje wszystkie te przypadki.
Poprawność techniczna cen nadal nie potwierdza ich pochodzenia.

Audyt SQL Fix1 rozdziela najpóźniejsze czasy pierwszego zapisu i pobrania
aktualnie zapisanych cen. Liczy wiersze bez metadanych czasu, z odwróconą
kolejnością znaczników oraz z ponownym pobraniem. Późniejsze pobranie
może nadpisać cenę w archiwum legacy. Samo przesunięcie znacznika nie
dowodzi jednak zmiany ceny, a pierwszy zapis nie ustala dostępności
aktualnej wartości. Test obejmuje obie wersje schematu na izolowanym PostgreSQL.

Audyt Fix1 liczy zapisane pary adresu źródła i odcisku SHA-256 oraz wiersze
bez użytecznych metadanych. Wskazuje, czy komplet godzin ma jedną parę, bez
ujawniania adresów ani odcisków. To kontrola zapisanych metadanych. Zgodność
z zawartością źródła nadal wymaga odrębnego sprawdzenia. Test na izolowanym
PostgreSQL obejmuje schemat legacy, jednolite i mieszane metadane oraz
nieprawidłowy odcisk.

Audyt Fix1 pokazuje, czy najpóźniejsze pobranie aktualnie zapisanej ceny
mieści się po granicy 09:50 dla prognozy ocenianej doby i do granicy
09:50 dla prognozy kolejnej doby. Braki lub błędna kolejność znaczników
oraz niekompletne godziny lub ceny wykluczają kandydata czasowego. Test
PostgreSQL sprawdza obie granice, brak znacznika i jesienną zmianę czasu.
Wynik jest diagnostyką czasu pobrania, a weryfikacja pochodzenia cen
i mapowania godzin nadal warunkuje ich użycie w walk-forward.

Audyt SQL wylicza wstępne pokrycie wspólnych danych PK5/Fix1: liczbę
sparowanych dób, najdłuższą serię i możliwe daty porównania 30/60/90D.
Wymaga wstępnego wyboru JWCD, jednego zapisanego źródła kompletu Fix1
oraz spójnego czasu pobrania cen po granicy własnej prognozy. Każda doba
treningowa musi być dostępna do D-1 09:50 ocenianej prognozy. Test na 91
syntetycznych dobach sprawdza kompletne okna, spóźnioną cenę i lukę.
Pokrycie jest diagnostyką, a dopuszczenie danych nadal wymaga odrębnej
weryfikacji źródeł i mapowania godzin.

Audyt PostgreSQL przyjmuje `--reference plik.csv` i porównuje ceny Fix1
z niezależną referencją godzinowo, wewnątrz tej samej transakcji tylko do
odczytu. SQL pobiera ceny wyłącznie dla dat z referencji. Doby 23/25h z
samymi numerami godzin nie mają wystarczającego mapowania UTC do porównania.
Test w izolowanym PostgreSQL używa zapisanej referencji TGE z 03.11.2026,
porównuje 24 ceny i wykrywa zmienioną godzinę. Wynik porównania pozostaje
oddzielony od kwalifikacji cen do walk-forward i nie zmienia archiwum.

Jeśli podano referencje TGE, audyt wyklucza ze wstępnego pokrycia 30/60/90D
doby z różnicą ceny albo bez kompletu porównywalnych godzin. Wykluczona
doba nie może być celem ani częścią okna treningowego. Zgodność referencji
nie nadaje danym statusu zweryfikowanego. Doby bez podanej referencji nadal
podlegają dotychczasowym kryteriom wstępnego audytu. Testy obejmują lukę
w oknie oraz zmianę pojedynczej ceny z referencji 03.11.2026 w izolowanej bazie.

Gdy audyt otrzyma referencje TGE, raport pokazuje również
`reference_matched_comparison_coverage`: daty dla okien 30/60/90D, w których
cel i każda doba treningowa mają pełną zgodność godzinową Fix1 z referencją.
Testy pokazują, że brak jednej referencji przerywa okno, a wybrane krótsze
okna pozostają dostępne. Jest to pokrycie diagnostyczne po kontroli czasu
pobrania. Nie nadaje ono danym statusu dopuszczającego je do rankingu.

Porównanie SQL z referencją uwzględnia kolumnę `period_start_utc`, gdy
istnieje w archiwum Fix1. Pozwala porównać doby 23/25h z jawnymi godzinami
UTC po obu stronach i rozróżnić powtórzoną godzinę lokalną. Brak lub
duplikat okresu UTC w takiej dobie wyklucza porównanie. Test na izolowanym
PostgreSQL porównuje syntetyczne doby 23h i 25h. Ścieżka nie dodaje kolumn
do archiwum ani nie zmienia zasad dopuszczenia do rankingu.

Audyt kompletności Fix1 wykorzystuje jawne okresy UTC, gdy doba zawiera
przynajmniej jeden taki znacznik. Wymaga wtedy kompletu poprawnych okresów.
Pozwala odróżnić powtórzoną godzinę lokalną w dobie 25h od duplikatu UTC.
W zwykłej dobie sprawdza także zgodność podanych numerów godzin z UTC.
Dla danych bez znaczników zachowuje osobno oznaczoną diagnostykę legacy.
Test PostgreSQL potwierdza spójność z porównaniem referencji dla dób 23/25h.

Audyt CSV i porównanie z referencją stosują tę samą regułę co audyt SQL:
gdy doba ma jawny okres UTC, każda godzina tej doby musi mieć taki znacznik.
Dla doby 24h w całości zapisanej jako H01–H24 dotychczasowa ścieżka nadal
działa. Testy sprawdzają częściową dobową mapę UTC oraz odrzucenie jej przy
porównaniu z referencją TGE na izolowanym PostgreSQL.

Wstępne okna porównań SQL wymagają jawnej i kompletnej mapy UTC Fix1 dla
dób 23/25h. Sam komplet numerów legacy wystarcza w tej diagnostyce tylko
dla doby 24h. Test regresji sprawdza obie zmiany czasu oraz zwykłą dobę.

Raport SHADOW zapisuje posortowane klucze UTC wspólnej próby dla każdej
ocenionej doby. Test jesiennej zmiany czasu porównuje te klucze z wyjściem
każdego modelu. Test wiosennej zmiany czasu sprawdza 47 godzin w dwóch
dobach i wyklucza dobę 23h z rankingu wszystkich modeli po podmianie jednego
klucza UTC w prognozie jednego modelu. Testy używają danych syntetycznych.

Pierwszy przebieg testu 23h wykazał, że wymóg identycznego zbioru godzin
lokalnych wykluczał zwykłe doby z sąsiedztwa wiosennej doby DST. SHADOW
porównuje teraz profile po godzinach doby docelowej, zarówno dla odległości
poziomów, jak i średniej używanej do centrowania kształtu. Sąsiad nadal musi
mieć każdą wymaganą godzinę. Zmieniono wersje SHADOW dni podobnych i mediany.

Walk-forward odczytuje jednorazowe iteratory cen Fix1 raz na dobę i używa
tych samych wartości w treningu oraz scoringu. Test porównuje pełne raporty
dla dwóch kolejnych dób, z których pierwsza wchodzi do treningu drugiej.
Wyniki dla iteratorów i list są identyczne. Kontrola dostępności ceny
względem granicy D-1 09:50 działa także przy ponownym użyciu danych.

Raport walk-forward zachowuje wersje danych treningowych oraz dodaje czasy
dla każdego użytego snapshotu JWCD i zestawu cen Fix1. Pokazuje publikację,
początek i koniec pobrania, granicę JWCD dla własnej doby i dostępność cen
dla trenowanego modelu. Test syntetyczny potwierdza wybór wcześniejszego
snapshotu mimo spóźnionej rewizji i dopuszczenie cen dostępnych dokładnie
na granicy treningu. Mediana nadal odsyła do raportów modeli składowych.

Scoring i raport SHADOW korzystają ze znaczników czasu zwróconych razem
z wybranym snapshotem docelowym przez selekcję as-of. Test potwierdza, że
spóźniona rewizja nie zmienia czasów przekazanych do scoringu żadnego
z sześciu modeli ani czasów zapisanych w raporcie.

Scoring SHADOW sprawdza najpóźniejsze czasy publikacji i zakończenia pobrania
JWCD z wejścia docelowego i treningu danego modelu. Mediana dziedziczy
maksima swoich czterech modeli składowych. Raport zachowuje czasy snapshotu
docelowego oddzielnie od czasów przekazanych do scoringu. Test z wcześnie
pobranym snapshotem docelowym potwierdza użycie późniejszych czasów danych
treningowych, nadal mieszczących się przed granicą D-1 09:50.

Raport odrzuceń SHADOW zapisuje nazwę modelu, jeśli błąd wystąpi przy
sprawdzaniu czasu wejść lub scoringu. Nadal wyklucza całą dobę ze wspólnej
próby. Testy wskazują wariant dni podobnych z błędną godziną UTC oraz
OLS 60D z czasem pobrania treningowego o sekundę po D-1 09:50.

Scoring dobowy i ranking walk-forward sumują wartości w stałej kolejności
okresów UTC. Przed poprawką odwrócenie kolejności wierszy cen zmieniało
końcowe cyfry metryk przez zaokrąglenia Decimal. Testy potwierdzają
identyczny WAPE dobowy i identyczny pełny raport dla dwóch syntetycznych
dób niezależnie od kolejności wierszy Fix1.

Izolowany zapis scoringu normalizuje zapis dziesiętny cen i metryk bez
zaokrąglania. Równoważne wartości, w tym zera ze znakiem i końcowe zera,
nie tworzą konfliktu przy ponownym zapisie nowych wyników. Wyniki zapisane
wcześniej z odciskiem zależnym od formatu nadal obsługują powtórkę oryginalnych
danych. Równoważnego zapisu w innym formacie nie da się potwierdzić na
podstawie samego starego odcisku. Testy sprawdzają oba warianty na izolowanej
bazie oraz zachowanie istniejącego wiersza.

Izolowany scoring rozróżnia konflikt odcisku wejść od niezgodności metryk
przy zgodnym odcisku. Test PostgreSQL symuluje zmianę zapisanej wartości
MAE i potwierdza, że ponowny scoring zgłasza przyczynę konfliktu oraz
zachowuje wiersz. Oddzielny test sprawdza komunikat przy zmianie prognozy.

## Checkpoint 2026-11-06 — trzy dodatkowe sesje Fixing I

Pobrano trzy odpowiedzi HTTP 200 z oficjalnej tabeli RDN TGE dla dostaw
04–06.11.2026. Test porównuje wszystkie 72 ceny godzinowe z CSV uzyskanym
osobną ekstrakcją lxml z tego samego HTML. Sprawdza też sumy SHA-256,
powiązanie daty sesji z dostawą i dopuszczenie trzech kompletnych paczek
przez walidator archiwizacji. Pliki gzip zachowują bajty odpowiedzi HTTP.
Pobranie historyczne nie dokumentuje dostępności danych wejściowych
przed D-1 09:50 i nie jest dowodem gotowości do backtestu.

Test integracyjny zapisuje w izolowanym PostgreSQL trzy paczki TGE dla
dostaw 04–06.11.2026 i ponawia każdą z nich. Sprawdza 72 ceny z kluczami UTC,
trzy oryginalne odpowiedzi HTTP wraz z sumami SHA-256 i czasami pobrania
oraz brak wpisów w kwarantannie po identycznym ponowieniu.

Test kwarantanny symuluje rewizję rzeczywistej sesji dla dostawy
04.11.2026 przez zmianę ceny H01 o 0,01 PLN/MWh w kopii HTML i CSV.
Izolowany PostgreSQL zachowuje oryginalne 24 ceny i ich powiązanie
z oryginalnym HTML. Zapisuje dowody zmienionej paczki w jednym wpisie
kwarantanny także po jej ponowieniu.

Test scoringu na izolowanym PostgreSQL używa 24 rzeczywistych cen Fixing I
dla dostawy 04.11.2026 i syntetycznej prognozy stałej 1000 PLN/MWh.
Sprawdza zapis MAE, MAPE, WAPE i bias względem wartości obliczonych
niezależnie z referencji CSV, powiązanie wyniku z HTML TGE oraz ponowienie
bez duplikatu. Syntetyczny czas pobrania na granicy D-1 09:50 przechodzi,
a sekundę później blokuje zapis. Test nie ocenia trafności modelu.

Audyt porównania z TGE rozdziela braki w zakresie historii od dat poza
jego granicami. Test obejmuje brakującą dobę 25h wewnątrz zakresu oraz
dzień po jego końcu. Ponowny audyt pełnej kopii przekazanego ZIP potwierdził
24 z 24 zgodnych cen dla dostawy 04.11.2026. Dostawy 05–06.11.2026
wypadają poza zakresem pliku, który kończy się 04.11.2026.
Wynik potwierdza ceny, a liczba dób z udokumentowaną dostępnością do
backtestu pozostaje równa zero.

Audyt CSV i ZIP liczy brakujące znaczniki czasu osobno dla publikacji
JWCD, początku i końca pobrania JWCD oraz dostępności cen Fix1.
Raport CSV pokazuje także liczniki dobowe. Test odróżnia brak znacznika
od nieprawidłowego formatu i przekroczenia granicy D-1 09:50.
Audyt pełnego ZIP wykazał brak każdego z czterech znaczników we wszystkich
50 928 wierszach. Liczba dób gotowych do backtestu pozostaje równa zero.

Audyt CSV, ZIP i wstępny audyt SQL podają dla okien 30D, 60D i 90D
doby docelowe z kompletem danych, które odpadły przez zbyt późną
dostępność cen Fix1 z treningu. Przy każdej podają daty spóźnionych
cen. Testy obejmują cenę dostępną dokładnie o D-1 09:50, sekundę
później oraz okno z luką w historii.

Raport walk-forward z CSV pokazuje osobno liczbę dni źródłowych i dni
dopuszczonych oraz daty i przyczyny odrzuceń na etapie audytu.
Test potwierdza rozdzielenie odrzuceń audytu od pominięć w samym
walk-forward. Na przekazanym ZIP wykluczono w audycie 2122 z 2122
dób i nie utworzono rankingu.

CLI walk-forward z CSV przyjmuje `--target-from` i `--target-to` jako
włączne granice dat dostawy do oceny. Wcześniejsze doby nadal wchodzą
do treningu, jeśli spełniają warunki dostępności dla danej prognozy.
Test z 90 dobami treningowymi i docelową dobą 25h potwierdza identyczny
ranking sześciu modeli po ograniczeniu oceny do tej jednej doby.

Raport walk-forward z CSV podaje zwarte przedziały brakujących dat
dostawy w zakresie oceny. Daty obecne w CSV, które odrzucił audyt,
pozostają w wykazie odrzuceń. Testy obejmują rzeczywiste referencje TGE
przycięte do zakresu oceny oraz pusty zbiór z zadanym zakresem.

Ranking SHADOW podaje liczbę wspólnie ocenionych dób 23h, 24h i 25h.
W jednym przebiegu na danych syntetycznych sześć modeli oceniono na
tych samych 72 godzinach z trzech dób różnej długości. Test z błędnym
kluczem UTC potwierdza, że odrzucona doba nie zwiększa żadnego licznika.

Raport rankingu deklaruje MAE jako kryterium kolejności. Test dwóch
syntetycznych dób 24h i 25h porównuje MAE, MAPE, WAPE i bias wszystkich
sześciu modeli z niezależnym obliczeniem na ułamkach dokładnych. Próba
obejmuje 49 godzin, w tym ceny ujemne i dwa zera pomijane tylko w MAPE.

Walk-forward SHADOW odczytuje zawartość paczek tylko dla zadanych dób
oceny i ich maksymalnie 90-dniowych okien treningowych. Test podstawia
nieczytelne iteratory dla przyszłej doby i doby sprzed 91 dni.
Raport, prognozy i ranking sześciu modeli dla wcześniejszej doby
pozostają identyczne.

Błąd odczytu iteratora cen lub snapshotów wyklucza całą wadliwą paczkę
z walk-forward. Raport wskazuje jej datę i pole, a doby bez zależności
od tej paczki nadal podlegają ocenie. Test obejmuje błąd po odczytaniu
pierwszego elementu w danych doby docelowej i w danych treningowych.

Selekcja JWCD odrzuca snapshot, którego iterator wierszy zgłasza
błąd odczytu. Test potwierdza wybór kompletnego wcześniejszego
snapshotu i odrzucenie uszkodzonego bez wykorzystania jego części.
Drugi test potwierdza odrzucenie spóźnionego snapshotu jeszcze przed
odczytem wierszy.

Walk-forward zachowuje wynik pierwszego odczytu iteratora wierszy
snapshotu JWCD na potrzeby kolejnych modeli i dób. Test porównuje
całe raporty dla list i iteratorów. Drugi potwierdza, że uszkodzony
snapshot nie wpływa na ranking przy kompletnej wersji zastępczej,
a snapshot po D-1 09:50 pozostaje nieodczytany.

Dla sobotniej dostawy 07.11.2026 zapisano osobno odpowiedź HTTP 200
z sesji TGE 06.11.2026. Test porównuje wszystkie 24 ceny Fixing I
z niezależną ekstrakcją lxml z tego samego HTML, weryfikuje oba SHA-256
i potwierdza dopuszczenie paczki przez walidator archiwizacji.

Test integracyjny uruchamia cztery równoczesne importy paczki TGE
dla dostawy 07.11.2026 na osobnych połączeniach z izolowanym PostgreSQL.
Sprawdza jeden zapis, trzy ponowienia, 24 ceny przypisane do jednej
paczki dowodowej i pustą kwarantannę.

Importer manifestu SHADOW obsługuje HTML zapisany jako gzip. Odczyt
wymaga podanej w manifeście długości po rozpakowaniu i ogranicza ją
do 8 MiB. SHA-256 nadal dotyczy oryginalnej odpowiedzi HTML. Suchy
przebieg oficjalnej sesji dla dostawy 07.11.2026 potwierdza 24 ceny.
Testy odrzucają ucięty gzip, błędną długość i błędny SHA-256 przed
inicjalizacją bazy.

Importer manifestu stosuje ścisły odczyt referencyjnego CSV.
Test na kopii sesji 07.11.2026 odrzuca powielony nagłówek ceny,
nadmiarowe lub brakujące pole, niedomknięty cudzysłów i brak
wymaganego nagłówka. Błędy blokują zapis przed inicjalizacją
bazy również wtedy, gdy SHA-256 pliku zgadza się z manifestem.

Zapis wszystkich sesji manifestu SHADOW ma wspólną transakcję.
Blokady dni są zakładane w kolejności dat dostawy. Test na siedmiu
rzeczywistych sesjach wymusza błąd PostgreSQL przy drugiej dobie,
potwierdza brak zapisanych paczek, cen i wpisów kwarantanny, a po
usunięciu wymuszonego błędu sprawdza zapis wszystkich 168 cen.

Raport importu manifestu rozdziela liczbę sesji według wyniku oraz
liczbę faktycznie dopisanych godzin od liczby godzin sprawdzonych.
Test na siedmiu sesjach TGE obejmuje w jednej transakcji pięć zapisów,
jedno ponowienie i jedną kwarantannę. Powtórka nie dopisuje cen ani
kolejnego wpisu kwarantanny, a konfliktowa cena pozostaje bez zmian.

Scoring w izolowanym PostgreSQL sprawdza również format SHA-256
referencji i obsługiwaną wersję parsera przed zapisem lub ponowieniem
wyniku. Test modyfikuje w bazie testowej HTML, odcisk referencji
i wersję parsera po zapisie wyniku. Każdy przypadek blokuje ponowienie,
a zapisany wynik pozostaje bez zmian. Odcisk referencji w bazie
poświadcza identyfikator pliku. Ponowne sprawdzenie jego treści wymaga CSV.

Scoring SHADOW przyjmuje opcjonalnie oryginalne bajty CSV referencji.
Przed zapisem sprawdza SHA-256 z archiwum oraz zgodność wszystkich
cen CSV z zachowanym HTML i wierszami bazy. Test rzeczywistej sesji
odrzuca zmienioną cenę H01 zarówno przy starym, jak i podmienionym
odcisku referencji. Tryb bez CSV pozostaje dostępny dla starszych wywołań.

Scoring w izolowanym PostgreSQL odrzuca archiwalny odczyt Fix1 z czasem
pobrania wcześniejszym niż wydanie prognozy lub równym mu. Test obejmuje
sekundę przed, dokładny czas wydania i sekundę po nim oraz zachowanie
wcześniej zapisanego wyniku przy odrzuconym ponowieniu. Czas odczytu
archiwalnego nie określa czasu publikacji ceny przez TGE.

Scoring SHADOW może przyjąć jawny czas oceny. Odczyt Fix1 dokonany
później blokuje zapis i ponowienie. Test obejmuje sekundę przed
odczytem, dokładną chwilę zapisaną z innym przesunięciem UTC i sekundę
po odczycie. Czas oceny ogranicza dostępność odczytu. Kontrola
kwarantanny nadal uwzględnia bieżący stan bazy.

Dla niedzielnej dostawy 08.11.2026 zapisano osobną odpowiedź HTTP 200
z sesji TGE 07.11.2026, CSV i manifest. Test porównuje wszystkie 24 ceny
Fixing I z osobną ekstrakcją lxml z tego samego HTML i weryfikuje oba
SHA-256. Importer potwierdził komplet cen w suchym przebiegu.

Importer sprawdza, czy `session_date` w manifeście przypada dzień
przed datą dostawy. Test na kopii oficjalnej sesji dla 08.11.2026
potwierdza odrzucenie brakującej lub błędnej daty przed inicjalizacją
bazy, mimo prawidłowego URL i niezmienionych plików HTML oraz CSV.

Importer wymaga, aby pole `hours` było liczbą całkowitą zgodną z liczbą
zweryfikowanych okresów Fixing I. Test regresji na oficjalnej sesji dla
08.11.2026 potwierdza, że brak pola, błędna liczba godzin i niewłaściwy
typ wartości zatrzymują import przed inicjalizacją bazy.

Importer manifestu wymaga historycznego adresu TGE z parametrem
`dateShow` zgodnym z sesją. Test na oficjalnej dostawie 08.11.2026
potwierdza 24 ceny dla poprawnego adresu oraz odrzucenie braku adresu,
adresu bieżącej strony, innej daty i powtórzonego parametru przed
inicjalizacją bazy. Bezpośrednia walidacja paczek nadal dopuszcza
adres bieżącej strony w dotychczasowych wywołaniach.

Selekcja JWCD zgłasza `CONFLICTING_LATEST_SNAPSHOTS`, gdy kompletne,
nierozstrzygnięte wersje mają te same czasy rozpoczęcia i zakończenia
pobrania przed D-1 09:50, lecz różne znaczniki publikacji w godzinach
UTC. Test używa identycznych wartości MW i potwierdza, że kolejność
wejściowa nie rozstrzyga sprzecznych metadanych. Reguła wyboru przy
różnych czasach pobrania pozostaje taka sama.

Adapter zapisu SHADOW sprawdza rzeczywisty adres IP połączenia PostgreSQL
przed wykonaniem SQL. Przy otwieraniu połączenia jawnie ustawia adres
loopback, aby `PGHOSTADDR` nie przekierował lokalnego DSN. Nazwa
`localhost` bez jawnego adresu używa IPv4. Dla IPv6 można podać `::1`.
Testy obejmują odrzucenie zdalnego `hostaddr` przed połączeniem i przed
SQL oraz połączenie z izolowanym PostgreSQL mimo wartości w środowisku.

Dla dostawy 25.10.2026 porównano wszystkie 25 etykiet i cen Fixing I
z niezależną ekstrakcją lxml. Test odtwarza porównanie z utrwalonej
odpowiedzi TGE, sprawdza jej SHA-256 i odrzuca brak H02a. Ponowny odczyt
tej samej sesji z TGE 08.11.2026 dał identyczne etykiety i ceny mimo
różnicy w bajtach HTML. Weryfikacja dotyczy kolejności etykiet TGE.
Mapowanie na UTC i zapis dób zmiany czasu pozostają zablokowane.

Tryb `--autumn-label-reference --days 1` zapisuje dla doby 25h osobny
CSV z kolumną `tge_hour_label`. Test na odpowiedzi TGE dla 25.10.2026
potwierdza osobne wartości dla H02 i H02a oraz SHA-256 CSV.
Manifest oznacza tę paczkę jako `TGE_LABEL_ONLY`. Importer odrzuca ją
przed inicjalizacją bazy, ponieważ paczka nie zawiera mapowania UTC.

Eksport referencji odróżnia brak godzin dla żądanej dostawy od
niekompletnego lub przestawionego zestawu. Test na odpowiedzi TGE
dla 02.11.2026 sprawdza poprawne 24 godziny, brak danych dla innej
dostawy i odrzucenie zestawu po usunięciu H01.

Audyt ZIP pokazuje teraz liczbę obecnych dób według długości oraz
dokładne zakresy brakujących dat. W pełnej kopii paczki z 04.11.2026
wykazał 2122 doby 24h i 12 pojedynczych luk (po sześć dób 23h i 25h).
Test obejmuje także ciągłą lukę zawierającą dobę 23h i dobę 24h.
Rozszerzone porównanie referencji TGE potwierdziło 216 zgodnych cen
z 27.10–04.11.2026. Doby 05–08.11.2026 są poza zakresem paczki.
Brak historycznych znaczników dostępności nadal wyklucza ranking.
SHA-256 paczki przed audytem i po nim był identyczny.

Audyt PostgreSQL zachowuje raport o pozostałych danych, gdy legacy PK5
nie ma kolumny `retrieved_at_utc` lub zawiera NULL. Taki snapshot otrzymuje
status `UNPROVEN_NO_VALID_RETRIEVAL_START` i odpada z selekcji przed
D-1 09:50. Test w izolowanym PostgreSQL obejmuje oba przypadki i potwierdza,
że audyt nadal zwraca dane Fix1 dla tej samej doby.

Audyt Fix1 używa do oceny dostępności tylko kolumn PostgreSQL
`timestamptz`. Starsze `timestamp` bez strefy są liczone jako brak
wiarygodnego czasu. Test na pełnej dobie 24h potwierdza, że zmiana typu
każdego z dwóch znaczników wyklucza dobę z kandydatów czasowych,
zachowując informację o komplecie cen.

Audyt Fix1 w PostgreSQL porównuje teraz okresy UTC z referencją również
w schemacie bez kolumny legacy `hour`. Test na izolowanej bazie obejmuje
72 okresy w dobach 23h, 24h i 25h z jawnymi znacznikami UTC. Audyt
nie wyprowadza mapowania UTC z samych etykiet TGE.

Audyt Fix1 w trybie tylko do odczytu traktuje wartości PostgreSQL
`infinity` i `-infinity` jako brak wiarygodnego czasu dostępności.
Test na izolowanej bazie zachowuje komplet 24 cen i najpóźniejsze
poprawne znaczniki, lecz wyklucza dobę z kwalifikacji czasowej.

Walk-forward SHADOW raportuje przy scoringu każdego modelu najpóźniejszy
czas dostępności cen Fix1 wykorzystanych w treningu. Dla mediany stosuje
najpóźniejszy czas spośród modeli składowych. Dodatkowa kontrola scoringu
usuwa dobę ze wspólnego rankingu, jeśli choć jeden model zgłosi ceny
treningowe dostępne po D-1 09:50. Testy obejmują dokładny cutoff i sekundę
po nim na syntetycznej historii z udokumentowanymi znacznikami.

Walk-forward sprawdza dostępność Fix1 przed odczytaniem iteratorów
danej paczki. Test potwierdza, że ceny i snapshoty doby dostępnej
sekundę po czasie oceny pozostają nieodczytane, a wcześniejsza doba
zachowuje identyczne prognozy, scoring i ranking.

Walk-forward odrzuca metadane Fix1 datowane na czas wydania prognozy
lub wcześniej przed odczytem cen i snapshotów. Test z syntetyczną
paczką potwierdza brak odczytu zarówno przy ocenie przed D-1 09:50,
jak i po tym czasie.

Po pojawieniu się cen dla dostawy 09.11.2026 zapisano oficjalny HTML
sesji TGE z 08.11.2026, referencję CSV i manifest. Test porównuje
wszystkie 24 ceny Fixing I z osobną ekstrakcją lxml z tego samego HTML,
sprawdza oba SHA-256 i potwierdza komplet w importerze w trybie bez
zapisu. Manifest zawiera czas pobrania, bez ustalania czasu publikacji.

Test integracyjny importuje manifest rzeczywistej sesji dla dostawy
09.11.2026 do izolowanego PostgreSQL. Pierwszy import zapisuje 24 ceny,
ponowienie dopisuje zero. Oba przebiegi sprawdzają ceny i okresy UTC
względem CSV, jeden zachowany komplet dowodów i pustą kwarantannę.

Test scoringu po imporcie manifestu 09.11.2026 używa oficjalnych
24 cen oraz syntetycznej prognozy 1500 PLN/MWh. Sprawdza MAE, MAPE,
WAPE i bias względem obliczeń na ułamkach z CSV. Sekundę przed
pobraniem TGE wynik nie powstaje. W chwili pobrania wynik zapisuje
się raz, a powtórzenie zwraca ten sam wynik.

Scoring SHADOW bez referencji CSV sprawdza teraz także zapisany adres
źródła. Test na izolowanym PostgreSQL potwierdza odrzucenie obcej domeny
i niewłaściwej daty sesji przy ponowieniu oceny. Zapisany wynik pozostaje
nienaruszony. Poprawny adres jest warunkiem walidacji pochodzenia,
a sam adres nie potwierdza treści odpowiedzi.

Importer manifestu SHADOW wymaga czasu pobrania Fix1 ze strefą, ściśle
po D-1 09:50 Europe/Warsaw. Na kopii oficjalnej sesji dla 09.11.2026
test odrzuca brak strefy oraz czas przed granicą lub równy granicy
przed inicjalizacją bazy. Zmieniony znacznik sekundę po granicy
przechodzi suchy przebieg. Jest to test chronologii metadanych,
a nie ustalenie rzeczywistej chwili publikacji.

Scoring z izolowanego archiwum sprawdza, czy Fix1 pobrano ściśle po
D-1 09:50, również gdy prognozę wydano wcześniej. Test na PostgreSQL
odrzuca pobranie sekundę przed granicą i w chwili granicznej, a sekundę
później zapisuje wynik. Kontrola dotyczy czasu pobrania.

Bezpośredni zapis paczki Fix1 do izolowanego PostgreSQL stosuje ten
sam warunek czasu pobrania co importer manifestu. Test modyfikuje
wyłącznie znacznik paczki opartej na oficjalnym HTML. Przed D-1 09:50
i dokładnie o 09:50 nie powstaje paczka, cena ani wpis kwarantanny.
Znacznik sekundę po granicy pozwala zapisać komplet 24 cen.

Archiwum SHADOW odrzuca jako konflikt dobę z cenami przypisanymi do
różnych paczek dowodowych lub do paczki z innej daty dostawy.
Test na oficjalnych cenach w izolowanym PostgreSQL podmienia
powiązanie jednej godziny bez zmiany ceny. Dwa ponowienia zostawiają
jeden wpis kwarantanny i zachowują istniejące wiersze.

Narzędzie pobierania referencji sprawdza końcowy URL odpowiedzi przed
odczytem HTML. Przekierowanie na stronę bez daty, inną sesję lub inną
domenę nie tworzy plików HTML ani CSV. Ponowny odczyt oficjalnej
sesji TGE z 08.11.2026 przeszedł kontrolę i zwrócił 24 ceny dla
dostawy 09.11.2026.

Importer ogranicza również nieskompresowany HTML do 8 MiB i sprawdza
deklarowaną długość, jeśli manifest ją podaje. Test na oficjalnej sesji
potwierdza akceptację poprawnego pliku oraz odrzucenie błędnej długości
i przekroczenia limitu przed inicjalizacją bazy, również przy zgodnym
SHA-256 nadmiarowego pliku.

Importer odrzuca powielone pola JSON w manifeście. Test na kopii
oficjalnej sesji dla 09.11.2026 dodaje wcześniejszy `retrieved_at_utc`
przed poprawnym znacznikiem. Oba wpisy powodują odrzucenie manifestu
przed inicjalizacją bazy, zamiast cichego przyjęcia ostatniej wartości.

Pobieranie referencji ogranicza odpowiedź HTTP TGE do 8 MiB, zgodnie
z importerem. Test odrzuca HTTP 206 przed odczytem treści i zatrzymuje
nadmiarową odpowiedź przed parserem oraz zapisem. Kontrolny odczyt
oficjalnej sesji 08.11.2026 zwrócił ten sam CSV z 24 cenami dla dostawy
09.11.2026, a manifest przeszedł import w trybie bez zapisu.

Porównanie archiwum z referencją Fix1 zachowuje wiersze odczytane z
jednorazowego iteratora na potrzeby sprawdzenia kompletności i cen.
Test używa oficjalnego CSV dla 09.11.2026. Potwierdza porównanie 24
okresów i wskazanie tylko ostatniej godziny UTC po zmianie jednej ceny
w kopii historii.

Test współbieżności archiwum i scoringu wykorzystuje oficjalny HTML
Fixing I oraz testową zmianę ceny H01. PostgreSQL potwierdza, że ponowna
ocena czeka na blokadzie doby, gdy zapis konfliktu jest w toku. Po
zatwierdzeniu kwarantanny scoring odrzuca ponowienie i zachowuje
wcześniejszy wynik bez zmian.

Scoring SHADOW sprawdza poziom izolacji aktywnej transakcji przed
blokadą doby. Wymaga `READ COMMITTED`, aby po oczekiwaniu odczytać
kwarantannę zatwierdzoną przez archiwum. Test integracyjny obejmuje
domyślne `REPEATABLE READ` sesji i aktywną transakcję `SERIALIZABLE`
przy domyślnym `READ COMMITTED`. Po odrzuceniu obu przypadków
potwierdza poprawny zapis i ponowienie w `READ COMMITTED`.

Archiwizacja i scoring SHADOW używają tej samej blokady doby i sprawdzają
`READ COMMITTED` w aktywnej transakcji. Test na dwóch połączeniach
izolowanego PostgreSQL otwiera migawkę `REPEATABLE READ` przed zapisem
pełnej doby na drugim połączeniu. Próba archiwizacji z tej migawki jest
odrzucana. Ponowienie w `READ COMMITTED` zwraca `REPLAY` i pozostawia
jedną partię, 24 ceny oraz pustą kwarantannę.

Audyt SQL tylko do odczytu klasyfikuje braki względem pierwszej i ostatniej
doby Fix1 w audytowanym zakresie, także gdy żadna data referencji nie ma
wierszy w bazie. Test na izolowanym PostgreSQL z oficjalnymi CSV TGE
rozpoznaje 09.11.2026 jako lukę między wpisami 08 i 10.11.2026, a
07.11.2026 jako datę poza zakresem. Oba rozpoznania korzystają z tej samej
migawki audytu.

Scoring walk-forward weryfikuje chronologię JWCD zwróconą przez model
względem D-1 09:50 Europe/Warsaw osobno dla każdej doby treningowej.
Test dopuszcza pobranie zakończone dokładnie o granicy. Publikacja,
początek lub koniec pobrania sekundę po granicy treningowej wykluczają
dobę ze wspólnego rankingu, nawet jeśli mieszczą się przed granicą
doby docelowej. Raport wskazuje model i dobę treningową.

Audyt PostgreSQL tylko do odczytu odrzuca nieskończone znaczniki
`retrieved_at_utc` i `created_at` snapshotów PK5 przed odczytem
wyników zapytania. Tak jak w audycie Fix1, uznaje wyłącznie skończone
wartości `timestamptz`. Test izolowanej bazy potwierdza, że taki
snapshot nie jest kandydatem czasowym, a raport nadal zwraca 25 wierszy
PK5 i dane Fix1 dla tej samej doby.

Audyt CSV i ZIP rozróżnia brak czasu dostępności ceny Fix1, niepoprawny
znacznik oraz czas równy D-1 09:50 Europe/Warsaw lub wcześniejszy.
Test CSV sprawdza osobno brak wartości, datę bez strefy oraz czasy
sekundę przed granicą, dokładnie na granicy i sekundę po niej.
Liczniki są dostępne dla każdej doby w audycie CSV i w podsumowaniach.

Importer SHADOW sprawdza zgodność opcjonalnej kolumny
`period_start_utc` z etykietą godziny referencji Fix1. Test na kopii
oficjalnej sesji dla 09.11.2026 przyjmuje 24 prawidłowe okresy, a przed
inicjalizacją bazy odrzuca przesuniętą godzinę, znacznik bez strefy
i pustą wartość. Każdy wariant ma aktualny SHA-256 w manifeście.

Eksport walidacyjny SHADOW dopisuje początek okresu UTC do referencji
Fix1 dla standardowej doby 24h. Test odtwarza oficjalny HTML sesji dla
dostawy 09.11.2026, porównuje wszystkie 24 ceny z zapisaną referencją
i sprawdza import bez zapisu. Ścieżka standardowa odrzuca doby 23h i 25h
przed pobraniem. Osobny eksport jesienny zachowuje same etykiety TGE.

Eksport walidacyjny tworzy pliki dowodowe wyłącznie pod wolnymi nazwami.
Jeśli CSV już istnieje lub jego zapis się nie powiedzie, wycofuje nowy
HTML tej próby. Test na zapisanym oficjalnym HTML dla 02.11.2026 sprawdza
kolizję zarówno z istniejącym HTML, jak i CSV oraz zachowanie ich treści.

Pobrano oficjalną sesję TGE z 25.10.2026 dla dostawy 26.10.2026,
pierwszej standardowej doby po jesiennej zmianie czasu. Zapisano HTML,
CSV i manifest z rzeczywistym czasem pobrania 09.11.2026. Test porównuje
24 ceny parsera z osobną ekstrakcją lxml z tego samego HTML, sprawdza
okresy UTC od 25.10 23:00 i potwierdza przyjęcie w imporcie bez zapisu.

Pobrano oficjalną sesję TGE z 09.11.2026 dla dostawy 10.11.2026.
Zapisano HTML, CSV z okresami UTC i manifest z rzeczywistym czasem
pobrania. Test porównuje wszystkie 24 ceny parsera z osobną ekstrakcją
lxml z tego samego HTML. Test na izolowanym PostgreSQL sprawdza zapis
24 cen, ponowienie bez dopisania wierszy, zachowanie dowodów i pustą
kwarantannę.

Test scoringu dla oficjalnej dostawy Fix1 10.11.2026 porównuje MAE,
MAPE, WAPE i bias syntetycznej prognozy z obliczeniem na ułamkach
z CSV. Następnie zmienia tylko okres UTC H01 i uaktualnia hash
referencji w izolowanej bazie. Scoring odrzuca niespójny okres mimo
zgodnego hasha i pozostawia poprzedni wynik.

Walk-forward przed scoringiem potwierdza, że każdy z sześciu modeli
wskazuje ten sam docelowy snapshot JWCD wybrany na D-1 09:50
Europe/Warsaw. Test wstrzykuje inny identyfikator w prognozie dni
podobnych według poziomu. Taka doba odpada dla wszystkich modeli
przed liczeniem metryk, a druga doba zachowuje wspólne 24 okresy.

Audyt SQL Fix1 zlicza niepoprawne jawne okresy UTC i zachowuje raport,
gdy baza zwraca nieskończone znaczniki lub kolumnę bez strefy.
Pełne etykiety legacy nie zastępują błędnych okresów. Test na izolowanym
PostgreSQL porównuje 24 ceny z oficjalną referencją, a po zmianie
okresów wyklucza dobę z porównania.

Audyt SQL Fix1 wskazuje konkretne brakujące, nadmiarowe i powtórzone
okresy UTC według tej samej reguły co audyt PK5. Dla danych opartych
wyłącznie na etykietach godzin pole diagnostyki UTC ma wartość null.
Test na izolowanym PostgreSQL sprawdza brak godziny w dobie 23h oraz
duplikat i okres spoza doby 25h przy zachowanej liczbie wierszy.
Sesja bazy pracuje w Europe/Warsaw, a raport podaje okresy w UTC.

Scoring walk-forward odrzuca metadane treningowe wskazujące dobę
docelową lub późniejszą. Dla wcześniejszej doby wymaga dostępności
Fix1 ściśle po jej własnej granicy D-1 09:50 Europe/Warsaw.
Test regresji sprawdza obie błędne daty oraz czas równy granicy
i sekundę po niej. Odrzucona doba nie trafia do metryk żadnego modelu.

Selekcja JWCD odrzuca całą listę snapshotów, jeśli jej odczyt
przerwie się w połowie. Test zwraca najpierw kompletny snapshot
sprzed D-1 09:50, a potem zgłasza błąd odczytu. Selekcja nie używa
pierwszego snapshotu, ponieważ dalsze rewizje pozostają nieznane.

Walk-forward odczytuje wiersze leniwie ładowanego snapshotu JWCD tylko
raz po weryfikacji czasu dostępności. Test podstawia źródło, które przy
kolejnym odczycie zmieniłoby wartości pod tym samym identyfikatorem.
Modele zachowują identyczne wyniki i ranking jak przy stałej liście
wierszy, również gdy ta sama doba służy później do treningu.

Walk-forward utrwala po pierwszym odczycie leniwie ładowane listy
snapshotów JWCD i cen Fix1 dla danej doby. Test symuluje źródła, które
przy kolejnym odczycie zwróciłyby pustą listę. Każde źródło jest czytane
raz, a wynik scoringu, treningu i wspólnego rankingu zgadza się ze stałą
kopią danych. Dotychczasowa kontrola dostępności poprzedza odczyt.

Raport walk-forward z CSV pokazuje oddzielnie doby docelowe odrzucone
przez audyt danych oraz daty całkowicie nieobecne w źródle. Test używa
oficjalnych cen TGE dla 09 i 10.11.2026. Zakres od 10.11 pokazuje brak
JWCD dla tej doby i lukę 11–12.11. Doba 09.11 pozostaje w audycie źródła
i jest poza zakresem raportu docelowego.

Walk-forward używa tych samych znormalizowanych cen prognozy w metrykach
doby i rankingu łącznym. Test podaje ceny modelu dni podobnych według
poziomu jako jednorazowy iterator. Wyniki dobowe i ranking dla 48
wspólnych okresów są identyczne jak dla zwykłej kolekcji.

Walk-forward utrwala ceny czterech modeli składowych przed liczeniem
mediany, aby scoring użył tych samych wartości. Rozszerzony test
podaje prognozy wszystkich sześciu modeli jako jednorazowe iteratory.
Mediana, wyniki dobowe i wspólny ranking dla 48 okresów pozostają
identyczne jak przy stałych kolekcjach.

Wspólna ścieżka treningu JWCD sprawdza czas dostępności historycznej
ceny Fix1 względem D-1 09:50 danej doby przed selekcją jej snapshotów.
Test bezpośredniego wywołania OLS potwierdza, że dla znacznika równego
granicy lub wcześniejszego nie odczytuje ani snapshotów, ani cen.
Komunikat wskazuje datę odrzuconej doby.

Audyt SQL Fix1 uznaje komplet etykiet godzin bez znaczników UTC
tylko dla standardowej doby 24h. Test na izolowanym PostgreSQL
sprawdza, że zestawy 23 i 25 ponumerowanych wierszy zachowują
licznik pokrycia, ale są raportowane jako niekompletne. Zestaw
24h nadal przechodzi kontrolę struktury.

Audyt SQL Fix1 wskazuje oczekiwaną i zapisaną etykietę godziny
dla każdego niezgodnego okresu UTC w standardowej dobie 24h.
Test na izolowanym PostgreSQL zamienia H01 i H02 w kopii oficjalnej
referencji dla 10.11.2026. Audyt wskazuje oba okresy i wyklucza dobę
z porównania mimo kompletnej listy UTC i zgodnych cen.

Importer SHADOW ogranicza odczyt referencji CSV Fix1 do 64 KiB,
a wspólny parser CSV stosuje ten sam limit przy scoringu. Test na
kopii oficjalnego manifestu dla 10.11.2026 przyjmuje oryginalny plik
i odrzuca większy przed inicjalizacją bazy, mimo zgodnego SHA-256.

Izolowane archiwum nie przywraca do cen partii będącej już w
kwarantannie, nawet gdy brakuje wszystkich wierszy tej doby. Test
na oficjalnej sesji 10.11.2026 symuluje ubytek wierszy wyłącznie
w bazie testowej. Dwa ponowienia nie dopisują cen i zachowują
pierwotny wpis kwarantanny.

Kwarantanna doby blokuje uzupełnienie pustej tabeli cen również
nową partią z innym SHA-256. Test na sesji 10.11.2026 zmienia tylko
zakończenia linii referencji CSV. Izolowany PostgreSQL zapisuje
nową partię dowodową w kwarantannie raz, zachowuje pierwotny wpis
i pozostawia tabelę cen pustą.

Archiwum SHADOW wykrywa całkowity ubytek cen, jeśli zachowała się
partia źródłowa dla tej doby. Test na oficjalnej sesji 10.11.2026
usuwa 24 wiersze wyłącznie w izolowanym PostgreSQL i ponawia import.
Pierwsza próba zapisuje kwarantannę, druga zachowuje ten sam wpis.
Obie pozostawiają ceny puste i zachowują metadane partii źródłowej.

Audyt read-only Fix1 raportuje najwcześniejszy czas pobrania cen
i wyklucza z pokrycia porównania doby, w których część cen pobrano
do D-1 09:50 Europe/Warsaw włącznie, a część po tej granicy.
Testy na izolowanym PostgreSQL sprawdzają granicę dla doby 25h
oraz wykluczenie doby 24h mimo pełnej zgodności cen z referencją TGE.

Walk-forward raportuje osobne rankingi MAE dla dób 23, 24 i 25h.
Każda grupa pokazuje też MAPE, WAPE, bias oraz liczbę wspólnych
okresów. Testy porównują metryki z wynikami dobowymi i potwierdzają,
że odrzucona doba 23h nie trafia do rankingu żadnego modelu.

Walk-forward rozdziela ranking na dni od poniedziałku do piątku
oraz weekendy według lokalnej daty dostawy w Europe/Warsaw.
Testy obejmują 49 wspólnych okresów w weekend zmiany czasu
i 24 w poniedziałek. Cena zerowa z poniedziałku pomniejsza
licznik okresów MAPE wyłącznie w grupie dni od poniedziałku do piątku.

Walk-forward pokazuje ranking według lokalnej godziny początku okresu
w Europe/Warsaw. Drugie wystąpienie 02:00 jesienią ma osobną grupę
`02:00[fold=1]`, a brak 02:00 wiosną nie zwiększa pokrycia.
Test dla dób 23/24/25h potwierdza sumę 72 wspólnych okresów oraz
osobne rozliczenie ceny zerowej w powtórzonej godzinie.

Walk-forward przyjmuje opcjonalne archiwalne prognozy FROZEN JWCD 90D
i zestawia ich wyniki dobowe z OLS90 na tych samych cenach i okresach
UTC. Benchmark jest oddzielny od rankingu sześciu modeli SHADOW.
Test z danymi syntetycznymi potwierdza zgodność okresów i odrzuca
prognozę FROZEN wystawioną sekundę po D-1 09:50 Europe/Warsaw.
Znaczniki publikacji, pobrania i wystawienia muszą pochodzić z archiwum.

Benchmark FROZEN JWCD 90D / OLS90 raportuje łączne MAE, MAPE,
WAPE i bias wyłącznie dla wspólnych okresów dopuszczonych do obu ocen.
Test syntetyczny liczy metryki z 49 okresów dób 24h i 25h,
odrzuca spóźnioną trzecią prognozę i sprawdza ranking SHADOW osobno.

Dla dostawy 11.11.2026 zapisano odpowiedź HTTP 200 TGE z sesji
10.11.2026, manifest SHA-256 i 24 ceny z okresami UTC.
CSV pochodzi z osobnej ekstrakcji XPath tej samej odpowiedzi HTML.
Test porównuje wszystkie ceny oraz sprawdza H07, gdzie Fixing I
to 950,67 PLN/MWh, a notowania ciągłe 953,00 PLN/MWh.
Drugi test sprawdza zapis i ponowienie na izolowanym PostgreSQL.

Polecenie `python shadow_walkforward_csv.py --evaluated-at CZAS --frozen-90d-json PLIK historia.csv`
uruchamia benchmark z lokalnego eksportu JSON. Plik zawiera tablicę
rekordów z polami `delivery_date`, `forecast_id`, `forecast_status`,
`model_version`, `issued_at`, `publication_ts`, `retrieved_at`
oraz `prices` jako listę par [start UTC, cena]. Test CLI sprawdza
25 okresów doby zmiany czasu oraz odrzucenie duplikatu daty dostawy.

Narzędzie walidacyjne TGE ponawia odczyt po timeoutach oraz HTTP
429, 500, 502, 503 i 504, maksymalnie do trzech prób. Uwzględnia
Retry-After, a przy żądanym oczekiwaniu ponad 10 s kończy pobieranie.
Testy symulują błędy HTTP i sieci, sprawdzają brak plików po porażce
oraz zgodne SHA-256 HTML i CSV dostawy 11.11.2026 po udanym ponowieniu.

Walidacyjny odczyt TGE ponawia pobranie uciętej odpowiedzi HTTP,
także gdy sam parser widzi wszystkie 24 ceny Fixing I. Test na HTML
dostawy 11.11.2026 usuwa końcówkę po tabeli, zachowuje deklarowaną
długość i sprawdza brak zapisu po trzech niepełnych próbach.
Gdy trzecia próba jest pełna, zapisany HTML i CSV mają zgodne SHA-256.

Importer SHADOW wymaga jawnej pustej tablicy `errors` i niepustej
tablicy obiektów dowodowych `entries`. Test na kopii manifestu dostawy
11.11.2026 potwierdza poprawny import bez zapisu i odrzuca brak pola,
błędne typy oraz zgłoszone błędy przed odczytem HTML lub otwarciem
transakcji.

Audyt CSV wymaga jawnego potwierdzenia weryfikacji Fix1 oraz
tekstowej wersji danych. Test z 24 oficjalnymi cenami dostawy
11.11.2026 i syntetycznymi metadanymi JWCD potwierdza, że wartości
liczbowe w tych polach wykluczają dobę z treningu mimo kompletu cen
i dostępności JWCD do D-1 09:50 Europe/Warsaw.

Importer JSON benchmarku FROZEN odrzuca powtórzone klucze
i wymaga, by każda para [okres UTC, cena] była tablicą.
Test CLI podaje sprzeczne znaczniki wystawienia, publikacji
i pobrania względem D-1 09:50 Europe/Warsaw. Każdy duplikat
blokuje benchmark przed oceną, a poprawny eksport nadal obejmuje 25 okresów.

Archiwum SHADOW ogranicza oczekiwanie na blokady PostgreSQL do 5 s
w transakcji i respektuje krótszy limit połączenia testowego.
Test blokuje drugą dobę siedmiodniowego manifestu TGE i potwierdza
wycofanie całego zapisu po timeout. Po zwolnieniu blokady ponowienie
zapisuje 168 okresów, a kolejny import nie dopisuje rekordów.

Importer SHADOW przyjmuje opcjonalne `--retry-lock` dla zapisu
w izolowanej bazie. Po błędzie blokady ponawia cały manifest
po 250 i 500 ms, za każdym razem po wycofaniu transakcji.
Test potwierdza limit trzech prób, pustą bazę przed ponowieniem,
zapis 168 okresów po zwolnieniu blokady i brak duplikatów.

Scoring PostgreSQL SHADOW normalizuje wejściowe ceny prognozy
raz dla metryk i skrótu wejścia. Test na oficjalnej sesji TGE
dla dostawy 02.11.2026 zapisuje wynik z jednorazowych iteratorów,
a potem potwierdza idempotencję przy odwróconej kolejności i
równoważnym przesunięciu strefy czasowej. Test starszego skrótu
nadal sprawdza odczyt zapisanego wyniku.

Audyt SQL read-only pokazuje dla wybranego kandydata PK5/JWCD
czas pobrania, najpóźniejszej publikacji, zapisu w archiwum i granicę
D-1 09:50 Europe/Warsaw. Czas zapisu jest granicą pomocniczą,
a kandydat nadal wymaga weryfikacji przed treningiem.
Testy obejmują dobę 25h z zapisem na granicy i dobę 24h,
gdzie spóźniony zapis oraz konflikt wersji nie dostają metadanych wyboru.

Eksport JSON walk-forward zapisuje wyniki dobowe jako obiekty
z metrykami i identyfikatorami prognozy, modelu i actual.
Test CLI dla doby 25h odczytuje te pola bez parsowania tekstowej
reprezentacji Pythona i potwierdza identyczny wynik OLS90 w dobie
oraz w parze benchmarku FROZEN. Decimal zachowuje zapis tekstowy.

Benchmark FROZEN sprawdza chronologię przed odczytaniem cen.
Wspólna walidacja ze scoringiem wymaga publikacji i pobrania
najpóźniej w chwili wystawienia, do D-1 09:50 Europe/Warsaw włącznie.
Test udostępnia spóźnioną prognozę jako iterator zgłaszający błąd
przy odczycie. Doba zostaje wykluczona, a 49 wcześniejszych
wspólnych okresów zachowuje wynik benchmarku.

Wspólna walidacja cen SHADOW odrzuca słowniki podane jako kolekcja
cen lub jako para [okres UTC, cena]. Klucze słownika nie mogą udawać
danych cenowych. Testy obejmują prognozę i actual oraz zapis wyniku
w izolowanym PostgreSQL przed i po poprawnym scoringu. Jednorazowe
iteratory par pozostają obsługiwane.

Walk-forward i wspólny trening JWCD sprawdzają tekstową wersję
zweryfikowanych cen Fix1 przed odczytem cen i snapshotów.
Test z trzema dobami potwierdza, że liczbowa wersja wyklucza
dobę z oceny oraz z treningu następnej prognozy. Wcześniejsza
doba zachowuje 24 wspólne okresy w rankingu.

Audyt SQL read-only inwentaryzuje teraz starszą tabelę `history.hourly`
według zakresu dostaw. Raport podaje luki, oczekiwane 23/24/25 okresów
i liczbę poprawnych wartości JWCD oraz Fix1. Numery godzin i komplet cen
nie potwierdzają dostępności względem D-1 09:50 Europe/Warsaw.
Test na izolowanym PostgreSQL łączy oficjalną dobę 11.11.2026
z przypadkami zmiany czasu oraz sprawdza wartości NaN i nieskończone.

Audyt read-only porównuje ceny Fix1 z `history.hourly` z przekazaną
referencją TGE w ramach tego samego odczytu. Test na izolowanym
PostgreSQL potwierdza zgodność 24 cen dostawy 11.11.2026 i wskazuje
dokładny okres UTC po zmianie H07. Zgodność cen nie potwierdza
dostępności danych do treningu przed D-1 09:50 Europe/Warsaw.

Audyt read-only `history.hourly` liczy etykiety godzin z jednocześnie
skończonym JWCD i Fix1. Dla doby 24h podaje też etykiety bez pary.
Dla dób 23h i 25h lista braków ma wartość null, ponieważ etykiety
legacy nie identyfikują okresów UTC. Test na izolowanym PostgreSQL
sprawdza obie doby zmiany czasu oraz dobę TGE 11.11.2026 z błędnym
JWCD w H01 i Fix1 w H02. Po 23 poprawne wartości każdej serii
dają 22 wspólne godziny.

Audyt danych wejściowych walk-forward sprawdza identyfikator snapshotu
JWCD według tych samych reguł co wybór snapshotu. Dopuszcza niepusty
tekst lub liczbę całkowitą. Test na cenach TGE z 11.11.2026 i syntetycznym
JWCD potwierdza wykluczenie doby z błędnym typem identyfikatora, nawet
gdy wszystkie 24 okresy spełniają granicę D-1 09:50 Europe/Warsaw.

Odczyt CSV pomija komentarze przed nagłówkiem i między rekordami.
Wielowierszowe pola w cudzysłowie zachowują linie zaczynające się od `#`.
Test na 24 cenach TGE z 11.11.2026 i syntetycznych metadanych sprawdza,
że zachowana linia rozróżnia wersje Fix1, a konflikt wyklucza dobę
z walk-forward mimo terminowej dostępności wszystkich wartości JWCD.

Audyt read-only ZIP historii PK5/Fix1 odrzuca powtórzone klucze
manifestu, również wewnątrz mapy SHA-256. Test tworzy izolowane ZIP-y,
w których druga wartość liczby dób lub skrótu CSV/XLSB zgadza się
z zawartością, a pierwsza jest sprzeczna. Każdy taki manifest jest
odrzucany, a bajty archiwum pozostają identyczne.
Zaostrzony audyt przeszedł również na oryginalnym ZIP z 04.11.2026
(50 928 wierszy, 216/216 cen zgodnych z referencją TGE, identyczny
SHA-256 ZIP po audycie). Brak znaczników dostępności nadal wyklucza
te dane z treningu względem D-1 09:50 Europe/Warsaw.

Opcja `python shadow_history_bundle.py historia.zip --verify-workbook`
porównuje w trybie read-only zapisane wartości komórek arkusza
`KSEdo10` (B, C, J, V) z parami JWCD/Fix1 eksportu CSV dla dób 24h.
Wymaga opcjonalnego `pyxlsb` w środowisku audytu. Raport podaje liczbę
zgodnych par, braków, duplikatów i różnic dla każdej serii. Kontrola
sprawdza wyłącznie wiersze objęte eksportem i korzysta z wartości
zapisanych w XLSB, bez przeliczania formuł.

Na oryginalnym ZIP z 04.11.2026 zgodnych było 50 928 z 50 928 par,
bez braków, duplikatów lub różnic. SHA-256 ZIP przed audytem i po nim
był identyczny. Zgodność komórek nie dokumentuje publikacji ani pobrania
JWCD do D-1 09:50 Europe/Warsaw, więc audyt nadal dopuszcza 0 dób do treningu.

Audyt `--verify-workbook` pokazuje także wiersze i etykiety godzin
z XLSB dla dób zmiany czasu pominiętych przez CSV. W oryginalnym
archiwum z 04.11.2026 wszystkie sześć dób 23h i pięć z sześciu dób
25h ma po 24 wiersze. Tylko 30.10.2022 ma 25 wierszy, w tym liczbową
etykietę 25. Każdy z tych wierszy ma skończone JWCD i Fix1.
Same etykiety nie potwierdzają mapowania na UTC ani dostępności do
D-1 09:50 Europe/Warsaw. Wynik standardowych dób nadal wynosi
50 928 zgodnych par, a SHA-256 źródłowego ZIP był identyczny po audycie.

Audyt read-only PK5/JWCD pokazuje najpóźniejszą odczytaną publikację
dla każdego snapshotu oraz przyczyny wykluczenia kandydata czasowego.
Test izolowanego PostgreSQL dla doby 25h odróżnia publikację po zapisie
archiwalnym, ale przed D-1 09:50 Europe/Warsaw, od spóźnionego zapisu,
braku pełnych znaczników i nieobsługiwanego źródła. Zapis dokładnie
o 09:50 nadal przechodzi kontrolę pomocniczą i wymaga weryfikacji pochodzenia.
Znacznik spoza zakresu po konwersji na UTC jest liczony jako
niezweryfikowany. Test potwierdza, że odczyt raportu trwa dalej.

Dla dostawy 12.11.2026 zapisano oficjalny HTML TGE z sesji 11.11,
pobrany o 12:20:00 Europe/Warsaw, oraz CSV i manifest SHA-256.
Parser zgadza się w 24 okresach UTC z osobną ekstrakcją XPath
tej samej odpowiedzi. H10 zachowuje 2 700,83 PLN/MWh z Fixing I
przy 2 700,70 PLN/MWh z notowań ciągłych. Test integracyjny sprawdza
zapis 24 okresów oraz zero nowych wierszy przy ponowieniu manifestu
na izolowanym PostgreSQL.

Scoring archiwalny sprawdza wystawienie, publikację i pobranie względem
D-1 09:50 Europe/Warsaw przed odczytem prognozy lub blokadą doby.
Test izolowanego PostgreSQL używa oficjalnych 24 cen TGE z 12.11.2026
i syntetycznej prognozy 1 000 PLN/MWh. Sprawdza MAE, MAPE, WAPE i bias
względem obliczeń na ułamkach dokładnych, a następnie odrzuca każdy
z trzech znaczników przesunięty o sekundę po granicy i zachowuje
wcześniejszy wynik przy ponowieniu.

Wspólna konwersja timestampów do UTC zgłasza błąd walidacji przy
wyjściu poza zakres dat. Test doby 25h odrzuca dwa wadliwe snapshoty
JWCD po błędnej publikacji lub pobraniu i zachowuje poprawne 25 okresów.
Test scoringu potwierdza odrzucenie wadliwych metadanych przed odczytem cen.

Selekcja as-of JWCD sprawdza datę dostawy i dostępność pobrania do
D-1 09:50 Europe/Warsaw przed kontrolą duplikatów identyfikatora.
Test dób 23h i 25h potwierdza, że spóźniony snapshot lub snapshot
innej doby z tym samym identyfikatorem nie zmienia poprawnego wyboru.
Dwa duplikaty dostępne przed granicą nadal są odrzucane przed odczytem danych.

Selekcja as-of traktuje przerwany odczyt niestandardowego źródła
wierszy JWCD jako wadę pojedynczego snapshotu. Test dla doby 25h
sprawdza przerwanie po pierwszym wierszu, odrzucenie częściowej
wersji i zachowanie pełnej wersji dostępnej do D-1 09:50 Europe/Warsaw.

Walk-forward nie odczytuje cen ani snapshotów paczki używanej wyłącznie
do treningu, jeśli ceny Fix1 pojawiły się po D-1 09:50 Europe/Warsaw
dla wszystkich prognoz, których okna obejmują tę paczkę. Test z dwoma
oknami zachowuje diagnostykę spóźnionych cen. Dodatkowa prognoza poza
oknem 90 dni nie powoduje odczytu tej paczki.
Przy dostępności dokładnie o 09:50 do oceny przechodzi późniejsza
prognoza i jej 24 wspólne okresy.

Walk-forward ogranicza odczyt paczek treningowych także do prognoz,
których granica D-1 09:50 Europe/Warsaw już minęła lub przypada
dokładnie w chwili oceny. Test potwierdza brak odczytu paczki potrzebnej
wyłącznie przyszłej prognozie i zachowanie wcześniejszych 24 okresów
w rankingu wszystkich sześciu modeli.

Porównanie offline z archiwalnym FROZEN 90D wyklucza dobę po
przerwanym odczycie prognozy, jeśli metadane przeszły kontrolę
D-1 09:50 Europe/Warsaw. Test syntetyczny przerywa odczyt doby
25h po pierwszym okresie i zachowuje 24 okresy wcześniejszej doby
w benchmarku. Ranking sześciu modeli SHADOW nadal obejmuje 49 okresów.

Benchmark offline FROZEN 90D pokazuje pokrycie osobno dla dób 23h,
24h i 25h. Liczy doby ocenione w SHADOW, doby sparowane z FROZEN,
doby bez pary oraz okresy wspólne. Testy sprawdzają odrzuconą dobę
25h przy zachowanej dobie 24h oraz eksport JSON z pełną parą 25h.

Raport importu SHADOW wskazuje blokadę scoringu przez kwarantannę
także przy ponowieniu oryginalnego zapisu po odrzuceniu sprzecznej
rewizji. Test na oficjalnym HTML TGE i syntetycznej zmianie jednej
ceny zachowuje status REPLAY, wcześniej zapisany wynik i blokadę.
Dwie kolejne doby tego manifestu zapisują się bez blokady.
Dry-run podaje null, ponieważ nie odczytuje stanu bazy.

Import manifestu SHADOW inicjalizuje schemat testowy w tej samej
transakcji co ceny i kwarantannę. Test pustej bazy potwierdza, że
błąd na drugiej dobie wycofuje zapis pierwszej doby wraz z utworzeniem
schematu. Po ustąpieniu błędu ten sam manifest zapisuje 168 okresów.
Próba dwóch równoczesnych pierwszych importów na lokalnym PostgreSQL
16.2 dała siedem zapisanych dób i siedem ponowień. Blokada inicjalizacji
jest odrębna od blokad dób i obowiązuje tylko przy brakującym schemacie
lub tabeli.

Parser SHADOW sprawdza fizyczną grupę Fixing I z colspan=2 i pojedyncze
komórki nagłówka kolumn. Test na HTML TGE dla dostawy 12.11.2026
odczytuje 24 ceny z oryginału. Podział nagłówka na dwie identycznie
opisane komórki przy niezmienionych danych powoduje odrzucenie tabeli.

Parser SHADOW wymaga nagłówków Fixing I w sekcji thead i odczytuje
ceny wyłącznie z tbody. Test na oficjalnym HTML TGE dla dostawy
02.11.2026 potwierdza komplet 24 cen w oryginale. Przeniesienie
nagłówków lub cen do tfoot blokuje przyjęcie doby.

Bezpośredni zapis dowodu Fix1 stosuje wspólną walidację czasu UTC
dla pobrania, tak jak import manifestu. Testy na HTML TGE dla dostawy
02.11.2026 zachowują identyczny wynik dla równoważnych stref czasowych.
Znacznik poza zakresem UTC jest odrzucany przed blokadą doby.
Test PostgreSQL potwierdza zachowanie 24 cen, jednej paczki i pustej
kwarantanny oraz poprawne ponowienie.

Walidowany parser RDN odrzuca wiersz godzinowy dla wybranej dostawy,
jeśli typ instrumentu różni się od 60 minut. Test na oficjalnym HTML
dla 12.11.2026 potwierdza komplet 24 cen i odrzucenie doby po dodaniu
drugiego wiersza H10 z typem 15 minut. Wiersze kwadransowe z własnymi
etykietami pozostają poza odczytem Fix1.

Parser RDN wymaga komórek td w tbody oraz zgodnych znaczników
otwarcia i zamknięcia komórek. Test na oficjalnym HTML dla dostaw
02.11.2026 i 25.10.2026 potwierdza odczyt odpowiednio 24 i 25 cen.
Zamiana komórki ceny na th lub domknięcie td znacznikiem </th>
powoduje odrzucenie tabeli, także dla powtórzonego okresu H02a.

Audyt CSV rozróżnia pominięte i puste pola czasu pobrania od
nieprawidłowych wartości. Nieprawidłowa wartość logiczna lub zero w retrieved_at albo
retrieved_at_utc wyklucza dobę z walk-forward, nawet gdy drugie pole
zawiera poprawny czas. Test syntetyczny dla dób 23h i 25h potwierdza
przyjęcie zgodnych znaczników dokładnie o D-1 09:50 Europe/Warsaw
oraz wykluczenie każdej doby po zmianie jednego pola.

Scoring dobowy liczy MAE, MAPE, WAPE i bias z precyzją 34 cyfr
i zaokrągleniem ROUND_HALF_EVEN niezależnie od ustawień arytmetyki
wywołującego. Test na izolowanym PostgreSQL używa cen z archiwum TGE
dla 02.11.2026 i syntetycznej prognozy 1 000 PLN/MWh. Zmiana
zaokrąglenia i włączenie wyjątku dla wyniku niedokładnego zachowuje
status REPLAY, zapisany odcisk wejścia i zapisane metryki.

Odcisk i metryki nowego scoringu PostgreSQL zapisują wykładniki z E
niezależnie od ustawień Decimal wywołującego. Ponowienie rozpoznaje
także wcześniejszy zapis z małym e bez zmiany jego odcisku lub metryk.
Testy na cenach TGE z 02.11.2026 i syntetycznej prognozie 1 000 PLN/MWh
sprawdzają obie ścieżki oraz zgodność odcisku z kanonicznym zapisem.

Walk-forward SHADOW korzysta z tych samych ustawień Decimal co
scoring dobowy. Test syntetyczny dla dób 24h i 25h potwierdza te same
prognozy sześciu modeli, cztery metryki i ranking na 49 wspólnych
okresach po zmianie ustawień wywołującego. Porównanie offline
z syntetyczną prognozą oznaczoną FROZEN zachowuje 25 okresów.

Audyt SQL read-only pomija przy odczycie znaczniki PostgreSQL spoza
zakresu dat Pythona w UTC. Błędne czasy PK5 wykluczają kandydata,
błędne czasy dostępności Fix1 trafiają do braków, a jawny wadliwy okres
Fix1 blokuje uznanie doby za kompletną. Testy izolowanego PostgreSQL
obejmują daty p.n.e. i rok 10000 oraz potwierdzają zachowanie strefy
sesji po zakończeniu audytu.

Pierwsze utworzenie tabeli scoringu korzysta z tej samej blokady
transakcyjnej co inicjalizacja archiwum SHADOW. Test PostgreSQL
na 24 cenach TGE z 02.11.2026 potwierdza, że przy zajętej blokadzie
tabela nie powstaje. Po jej zwolnieniu cztery równoległe wywołania
dają jeden INSERT i trzy REPLAY, zachowując 24 ceny i jeden wynik.

Bezpośrednie wywołania OLS 30/60/90D, dni podobnych i mediany
korzystają z tych samych ustawień Decimal co walk-forward.
Test syntetyczny dla doby 25h potwierdza identyczne wyniki wszystkich
sześciu wariantów po zmianie trybu zaokrąglania i włączeniu wyjątku
dla wyniku niedokładnego u wywołującego.

Dla dostawy 13.11.2026 dodano oficjalny HTML TGE z sesji 12.11,
pobrany o 11:17:05 Europe/Warsaw, oraz referencję XPath i manifest
SHA-256. Parser i ekstrakcja XPath zgadzają się dla wszystkich
24 okresów UTC. H08 zachowuje cenę Fixing I 711,58 PLN/MWh mimo
braku wolumenu w tej kolumnie i ceny 712,00 PLN/MWh w notowaniach
ciągłych. Test PostgreSQL sprawdza import i ponowienie tej paczki.

Scoring archiwalny sprawdza komplet okresów UTC prognozy przed
blokadą doby i odczytem cen Fix1. Test PostgreSQL na cenach TGE
z 13.11.2026 odrzuca brak jednego okresu oraz okres z innej doby przy
zachowanej liczbie 24 wierszy. Wynik zapisany dla kompletnej
syntetycznej prognozy pozostaje dostępny przez REPLAY.

Selekcja snapshotów JWCD i audyt CSV tak samo normalizują
identyfikatory przed kontrolą duplikatów. Test dla dób 23h i 25h
potwierdza odrzucenie pary identyfikatorów 17 i „ 17 ” bez odczytu
wierszy, gdy oba snapshoty były dostępne do D-1 09:50 Europe/Warsaw.
Duplikat dostępny sekundę po granicy nie wpływa na wybór.

Ekstraktor XPath sprawdza format cen Fixing I przed zapisem HTML i CSV.
Test na kopii oficjalnej odpowiedzi dla dostawy 13.11.2026 zachowuje
24 ceny z oryginału i poprawnie czyta grupowanie tysięcy spacją
nierozdzielającą. Błędne grupowanie lub więcej niż cztery cyfry po
przecinku w H08 przerywa zapis przed utworzeniem plików.

Ekstraktor XPath sprawdza także jednostkę wolumenu w nagłówku
Fixing I. Test na oficjalnym HTML dla dostawy 13.11.2026 potwierdza
odczyt 24 cen z oryginału. Zmiana nagłówka wolumenu z MW na MWh
blokuje utworzenie plików HTML i CSV.

Audyt CSV liczy skrajne daty dostawy, dla których nie da się ustalić
granic doby lub D-1 09:50 Europe/Warsaw, jako błędne rekordy.
Test dodaje osobno 01.01.0001 i 31.12.9999 do referencji TGE
z 13.11.2026. W obu przypadkach raport zachowuje wszystkie 24 ceny
i oznacza dokładnie jeden błędny wiersz daty.

Audyt PostgreSQL w trybie tylko do odczytu pomija nieobsługiwane daty
dostawy w raw.snapshots, actual.tge_fix1 i history.hourly. Raport
liczy takie wiersze osobno dla każdej tabeli, niezależnie od filtra dat.
Test na izolowanej bazie dodaje po pięć wadliwych rekordów do każdego
źródła i potwierdza, że raport prawidłowych dostaw nadal się generuje.

Nowe manifesty standardowych dób deklarują EXPLICIT_UTC.
Import wymaga wtedy kolumny period_start_utc i jej zgodności z H01–H24.
Test na kopii paczki TGE z 13.11.2026 potwierdza odrzucenie brakującej
kolumny mimo zgodnego SHA-256. Starsza paczka bez deklaracji przechodzi
dotychczasową walidację. Nieznana deklaracja jest odrzucana przed
odczytem HTML.

Walk-forward raportuje wszystkie brakujące daty w niepełnym oknie
treningowym modelu, który zablokował ocenę. Test syntetycznej doby
25h potwierdza, że dwie luki poza oknami 30D i 60D są wskazane
chronologicznie przy OLS 90D. Doba z niepełnym oknem nie trafia
do rankingu na wspólnych okresach.

Raport walk-forward dla CSV rozróżnia brakujące daty treningowe
od dostaw obecnych w pliku, które odrzucił audyt. Dla odrzuconych
dat zwraca przyczyny. Test z cenami TGE z 12–13.11.2026 i syntetycznym
JWCD dla daty ocenianej wykazuje 29 nieobecnych dat oraz jedną dobę
z cenami, lecz bez JWCD. OLS 30D blokuje wspólny ranking.

Audyt CSV raportuje osobno, ile rekordów JWCD przekroczyło D-1 09:50
Europe/Warsaw w polach `publication_ts`, `retrieved_at` i
`retrieval_completed_at`, dla każdej doby i dla całego pliku. Liczniki
mogą się nakładać i obejmują tylko rekordy z poprawną chronologią.
Test obejmuje doby 23h, 24h i 25h oraz znaczniki dokładnie na granicy
i sekundę po niej. Doba 24h używa cen TGE z 13.11.2026 i syntetycznych
znaczników JWCD.

Walk-forward rozróżnia nieobecną dobę treningową od obecnej paczki,
której nie udało się odczytać. Dla wadliwej paczki podaje datę i pole
(`actual` lub `snapshots`). Test syntetycznej doby 25h potwierdza,
że brak jednej doby i błąd odczytu drugiej są raportowane osobno
w oknie OLS 90D. Taka doba nie wchodzi do wspólnego rankingu.

Dla kompletnego okna treningowego walk-forward raportuje wszystkie
daty, których ceny Fix1 stały się dostępne po D-1 09:50 Europe/Warsaw
dla ocenianej dostawy. Test syntetycznej doby 25h wykazuje dwa
spóźnione zestawy cen w oknie OLS 90D. Zestaw dostępny dokładnie
o 09:50 mieści się w limicie, a doba z dwoma spóźnionymi zestawami
nie trafia do wspólnego rankingu.

Scoring PostgreSQL odrzuca pusty identyfikator, nieprawidłową wersję
modelu lub niedozwolony status prognozy przed transakcją, blokadą doby
i odczytem cen. Test integracyjny potwierdza brak próby blokady
i ponowne odtworzenie zapisanego wyniku dla poprawnej prognozy.

Przed potwierdzeniem ponownego importu zgodnych cen Fix1 archiwum
testowe sprawdza SHA-256 zapisanego HTML paczki, z której pochodzą ceny.
Test PostgreSQL na paczce TGE z 02.11.2026 potwierdza, że zmieniony HTML
skutkuje jedną kwarantanną także przy powtórzeniu importu. Zachowane
zostają ceny i zastane bajty HTML.

Ponowny import zgodnych cen zwraca QUARANTINE, gdy inna paczka
dla tej samej doby jest już w kwarantannie. Test na cenach TGE
z 13.11.2026 potwierdza zachowanie 24 zapisanych cen i brak duplikatu
wpisu kwarantanny po dwóch powtórzeniach importu.

Import manifestu wymaga daty dostawy w zapisie YYYY-MM-DD oraz
obsługiwanych granic doby. Test na manifeście TGE z 13.11.2026
potwierdza odczyt 24 cen z oryginału i odrzucenie m.in. daty
tygodniowej ISO i dat skrajnych przed odczytem plików dowodowych.

Audyt porównujący historię z cenami referencyjnymi Fix1 rozróżnia
nieobecną dobę od doby z niekompletnymi lub nieprawidłowymi cenami.
Test na cenach TGE z 11–13.11.2026 potwierdza porównanie 24 cen
z pełnej doby i osobne wykazanie luki oraz doby bez jednej godziny.

Audyt PostgreSQL zachowuje informację o obecności doby z błędnymi
okresami UTC, również gdy pomija odczyt jej cen do porównania z TGE.
Test integracyjny sprawdza, że taka doba trafia do listy nieprawidłowych
cen i nie jest liczona jako brak całej doby.

Przy ponownym imporcie zgodnych cen Fix1 archiwum testowe porównuje
je z cenami z zapisanego HTML, jeśli jego SHA-256 różni się od SHA-256
importowanej paczki. Test na danych TGE z 13.11.2026 zmienia cenę H01
w zapisanym HTML i przelicza jego hash. Dwie próby importu pozostawiają
24 ceny i zmienione bajty HTML oraz zapisują jeden wpis kwarantanny.

Ponowny import zgodnych cen Fix1 sprawdza czas pobrania zapisanej
paczki. W izolowanym PostgreSQL test z cenami TGE dla 13.11.2026
obejmuje czas sekundę przed D-1 09:50 Europe/Warsaw, dokładnie o 09:50
oraz nieskończony znacznik PostgreSQL. Każdy przypadek daje jeden
wpis kwarantanny po dwóch próbach i zachowuje ceny, HTML oraz metadane.

Scoring z archiwum PostgreSQL sygnalizuje brak obsługi dób 23h i 25h
przed blokadą doby. Test integracyjny podaje komplet prognoz dla obu
zmian czasu i potwierdza, że zachowany wynik doby 24h nadal daje REPLAY.
Obsługa 23h i 25h przez scoring walk-forward na jawnych okresach UTC
pozostaje dostępna.

Scoring archiwalny odrzuca nieskończone czasy pobrania Fix1 i daty
spoza zakresu UTC obsługiwanego przez Pythona. Test na cenach TGE
z 02.11.2026 sprawdza zachowanie zapisanego wyniku przy czterech
błędnych znacznikach i poprawny REPLAY w sesji Europe/Warsaw.

Scoring archiwalny sprawdza okresy dostawy Fix1 w UTC. Odrzuca
zapisane okresy poza dobą, nieskończone i przesunięte o minutę.
Test na cenach TGE z 02.11.2026 sprawdza zachowanie wyniku oraz
poprawny REPLAY w sesji Europe/Warsaw po wycofaniu wadliwych danych.

Ponowny import paczki Fix1 kwalifikuje okresy poza granicami doby
do kwarantanny przed przekazaniem znaczników do Pythona. Test na
paczce TGE z 13.11.2026 potwierdza jeden wpis po dwóch próbach dla
czterech błędnych znaczników, w tym wartości nieskończonych. Zapisane
wiersze są zachowane. Po wycofaniu zmian testowych import daje REPLAY
w sesji Europe/Warsaw.

Sesję TGE z 13.11.2026 dla dostawy 14.11.2026 pobrano o 11:15
Europe/Warsaw. Zapisano oryginalny HTML w gzip, CSV z 24 okresami
UTC i manifest SHA-256. Wszystkie ceny Fixing I zgadzają się
z niezależną ekstrakcją XPath z tej samej odpowiedzi, w tym H17
z ceną 1105,60 PLN/MWh. Test PostgreSQL sprawdza INSERT i REPLAY
bez powielenia cen.

Scoring archiwalny odrzuca próbę oceny przed czasem wydania prognozy
jeszcze przed blokadą doby. Test na cenach TGE z 14.11.2026 używa
syntetycznej prognozy o 09:50 Europe/Warsaw i potwierdza, że próba
sekundę wcześniej nie zapisuje wyniku. Ocena w chwili pobrania
cen daje INSERT, a powtórzenie REPLAY bez duplikatu.

Walk-forward podaje wszystkie daty treningowe bez dopuszczonego
snapshotu JWCD oraz przyczyny odrzucenia poszczególnych snapshotów.
Test syntetycznej doby 25h sprawdza dwie daty w oknie OLS 90D.
Obejmuje publikację po zakończeniu pobrania i pobranie po D-1 09:50
Europe/Warsaw. Zawartość spóźnionego snapshotu nie jest odczytywana.

Raport JWCD wskazuje osobno publikację po D-1 09:50 Europe/Warsaw,
spóźnione rozpoczęcie lub zakończenie pobrania oraz odwróconą
kolejność znaczników pobrania. Testy syntetyczne dla dób 23h i 25h
potwierdzają te przyczyny oraz dopuszczenie kompletu danych
dostępnego dokładnie o 09:50.

Audyt CSV zlicza osobno rozpoczęcie pobrania i publikację JWCD
po zakończeniu pobrania. Liczniki mogą się nakładać. Test na 24
cenach TGE z 14.11.2026 i syntetycznych znacznikach JWCD potwierdza
dopuszczenie danych na granicy 09:50 i odrzucenie doby z trzema
wierszami o nieprawidłowej chronologii.

Audyt CSV wskazuje osobno brakujące wiersze godzinowe i obecne okresy
UTC bez prawidłowej ceny Fix1 lub wartości JWCD. Test na cenach TGE
z 14.11.2026 i syntetycznym JWCD wykazuje trzy różne okresy dla
brakującego wiersza, pustej ceny oraz wartości JWCD NaN.

Audyt PK5 PostgreSQL w trybie tylko do odczytu wskazuje obecne
okresy UTC bez prawidłowej wartości JWCD. Test doby 25h rozróżnia
dwa wystąpienia lokalnej godziny 02:00: brak wiersza w pierwszym
i wartość NaN w drugim. Test integracyjny potwierdza, że snapshot
z kompletem okresów i brakującym JWCD nie przechodzi wyboru.

Audyt Fix1 w PostgreSQL wskazuje okresy z jawnym UTC, dla których
istnieje wiersz bez skończonej ceny. Test na cenach TGE z 14.11.2026
rozróżnia NULL, NaN oraz brak całego wiersza. Ocena kompletności
okresów i ocena kompletności cen pozostają odrębnymi wynikami.

Audyt PK5 w PostgreSQL zlicza osobno brakujące i błędne znaczniki
publikacji. Test obejmuje brak pola, NULL, pusty tekst, błędne typy
JSON oraz publikację dokładnie o D-1 09:50 Europe/Warsaw i minutę
później. Niepełne znaczniki nadal wykluczają snapshot z wyboru.

Audyt PK5 w PostgreSQL zlicza publikacje po zapisaniu snapshotu
osobno od publikacji po D-1 09:50 Europe/Warsaw. Brak czasu zapisu
daje wartość nieustaloną. Test doby 25h sprawdza oba liczniki,
równość na obu granicach oraz odrzucenie snapshotu.

Audyt PK5 w PostgreSQL wskazuje jawne okresy UTC z publikacją po
D-1 09:50 Europe/Warsaw. Test doby 25h ustawia publikację dokładnie
o 09:50 dla pierwszego wystąpienia 02:00 i sekundę później dla
drugiego. Raport wskazuje tylko drugi okres UTC.

Audyt PK5 w PostgreSQL wskazuje okresy UTC z istniejącym wierszem
i brakującym lub błędnym znacznikiem publikacji. Test doby 25h
rozróżnia brak całego wiersza, brak znacznika i błędny typ JSON.
Dwa wystąpienia 02:00 mają osobne klucze, a prawidłowa publikacja
dokładnie o D-1 09:50 Europe/Warsaw nie trafia na listę błędów.

Audyt Fix1 w PostgreSQL wskazuje jawne okresy UTC z pobraniem po
09:50 Europe/Warsaw w dniu dostawy, czyli po granicy wydania
prognozy na następną dobę. Test doby 25h odróżnia dwa wystąpienia
02:00 i potwierdza, że lista wykrytych spóźnień pozostaje dostępna,
gdy inny wiersz nie ma czasu pobrania.

Audyt Fix1 w PostgreSQL wskazuje okresy UTC, dla których brakuje
wiarygodnego czasu pierwszej obserwacji lub pobrania albo zapisano
pobranie przed pierwszą obserwacją. Test doby 25h rozróżnia
odwróconą chronologię pierwszego 02:00, spóźnione pobranie drugiego
02:00 i brak czasu pobrania w ostatnim okresie.

Audyt history.hourly w PostgreSQL podaje powtórzone etykiety,
etykiety poza zakresem liczby okresów danej doby oraz liczbę
wierszy bez etykiety. Test doby 25h obejmuje powtórzoną etykietę
2, etykiety 25 i 26 oraz NULL. Etykiety nie ustalają kluczy UTC.

Audyt history.hourly liczy odrębne etykiety oraz etykiety z parą
skończonych wartości JWCD i Fix1 według długości doby. Na
izolowanym PostgreSQL test sprawdza uwzględnienie etykiety 25
jesienią oraz pominięcie etykiety 24 w dobie 23h. Obie doby
pozostają bez potwierdzonego mapowania UTC.

Audyt history.hourly wskazuje etykiety z różnymi skończonymi
wartościami JWCD lub Fix1 w obrębie jednej doby. Test doby 25h
sprawdza konflikt JWCD przy etykiecie 2, konflikt Fix1 przy
etykiecie 3 oraz zgodne powtórzenie etykiety 25.

Audyt PostgreSQL podaje zakresy brakujących dat osobno dla PK5
i Fix1 we wspólnym przedziale kalendarzowym. Test obejmuje daty
obecne tylko w jednym źródle, odrzucone snapshoty PK5 oraz pusty
przedział z podanymi granicami. Odrzucony snapshot liczy się jako
obecny w inwentaryzacji.

Audyt PostgreSQL rozróżnia brak klucza pk5l-wp, nieprawidłowy
typ danych i zapisaną pustą tablicę PK5. Test doby 25h sprawdza
wszystkie przypadki i potwierdza, że istniejące rekordy pozostają
widoczne w inwentaryzacji, lecz nie tworzą kandydata JWCD.

Audyt Fix1 wskazuje okresy UTC, dla których zapisano pobranie
w chwili wydania prognozy na tę samą dobę (D-1 09:50 Europe/Warsaw)
lub wcześniej. Test doby 25h sprawdza pojedynczy okres na granicy
oraz przypadek z pobraniem wszystkich okresów o 09:50.

Audyt Fix1 w PostgreSQL wskazuje okresy UTC z różnymi skończonymi
cenami. Test na cenach TGE dla 14.11.2026 rozróżnia zgodne
powtórzenie od konfliktu ceny dla tego samego okresu UTC.

Audyt PK5 wskazuje okresy UTC z różnymi skończonymi wartościami
JWCD w jednym snapshotcie. Test doby 25h wykrywa konflikt w drugim
wystąpieniu 02:00. Pierwsze zawiera równoważne zapisy liczbowe
i NaN, a raport wskazuje je jako duplikat bez konfliktu wartości.

Audyt PK5 podaje powody odrzucenia godzinowego kandydata JWCD.
Raport uwzględnia chronologię, kompletność okresów UTC i poprawność
wartości JWCD. Test doby 25h sprawdza osobno brak kluczy UTC
i brak wartości JWCD oraz pustą listę powodów dla pełnej doby.

Audyt CSV uwzględnia w licznikach znaczników po D-1 09:50
Europe/Warsaw także wiersze z odwróconą chronologią JWCD.
Klasyfikacja wierszy nadal rozróżnia złą chronologię i spóźnioną
kompletną sekwencję. Test na cenach TGE z 14.11.2026 sprawdza
oba liczniki przy syntetycznych znacznikach JWCD.

Pobrano oficjalny HTML sesji TGE z 14.11.2026 dla dostawy
15.11.2026 o 11:19 Europe/Warsaw. Zapisano HTML w gzip, CSV
i manifest SHA-256. Parser Fixing I daje 24 ceny zgodne z niezależną
ekstrakcją XPath z tej samej odpowiedzi, w tym H01 763,14 PLN/MWh.
Test izolowanego PostgreSQL sprawdza INSERT i REPLAY bez duplikatów.

Ponowny import w izolowanym archiwum waliduje URL źródłowy zapisanej
paczki Fix1. Test na cenach TGE dla 15.11.2026 podmienia URL zapisanej
paczki na adres innej sesji. Dwie próby importu dają jeden wpis
kwarantanny i zachowują 24 zapisane ceny wraz z ich powiązaniami.

Ponowny import w izolowanym archiwum sprawdza format SHA-256
referencyjnego CSV zapisanej paczki Fix1. Test na cenach TGE dla
15.11.2026 używa 64 znaków spoza alfabetu szesnastkowego. Dwa
ponowienia tworzą jeden wpis kwarantanny i zachowują 24 ceny
z pierwotnymi powiązaniami.

Ponowny import w izolowanym archiwum sprawdza zgodność wersji
parsera zapisanej paczki z wersją zweryfikowanej paczki wejściowej.
Test na cenach TGE dla 15.11.2026 potwierdza REPLAY przy zgodnej
wersji i jeden wpis kwarantanny po dwóch próbach z obcą wersją.
Zapisane ceny i ich powiązania są zachowane.

Ponowny import w izolowanym archiwum zapisuje osobny powód
kwarantanny dla nieskończonych cen lub NaN. Test na cenach TGE dla
15.11.2026 sprawdza NaN, +Infinity i -Infinity, dwie próby bez
powielenia kwarantanny oraz REPLAY po wycofaniu zmian testowych.

Scoring w izolowanym PostgreSQL odrzuca NaN i obie nieskończoności
w zapisanych cenach Fix1 przed ponownym odczytem HTML. Test na cenach
TGE dla 15.11.2026 i syntetycznej prognozie potwierdza zachowanie
zapisanego wyniku i REPLAY po wycofaniu zmian testowych.

Scoring w izolowanym PostgreSQL porównuje zapisane okresy UTC Fix1
z pełnym kalendarzem dostawy przed odczytem HTML. Test potwierdza
odrzucenie nieskończonych znaczników, daty spoza zakresu i przesunięcia
o minutę oraz zachowanie wyniku i REPLAY po wycofaniu zmian testowych.

Importer manifestu Fix1 sprawdza nazwy obu plików dowodowych przed
odczytem HTML lub inicjalizacją bazy. Test na kopii manifestu TGE
dla 15.11.2026 obejmuje brak pola, błędne typy, pustą nazwę
i niedozwolony znak. Oryginalny manifest daje 24 okresy w dry-run.

Importer manifestu Fix1 wymaga kodu HTTP 200 jako liczby całkowitej
przed otwarciem plików. Test na kopii manifestu TGE dla 15.11.2026
obejmuje brak pola, błędne typy oraz kody 204, 429 i 503.
Oryginalny manifest daje 24 okresy w dry-run.

Importer manifestu sprawdza format obu sum SHA-256 przed otwarciem
plików HTML i CSV. Test na manifeście TGE dla 15.11.2026 obejmuje
brak pola, zły typ, długość i alfabet zapisu. Oryginalny manifest
przechodzi walidację 24 okresów z porównaniem obu sum do plików.

Importer Fix1 sprawdza adres sesji TGE przed otwarciem plików
dowodowych. Test na manifeście dostawy 08.11.2026 obejmuje
inną domenę, błędną ścieżkę, datę innej sesji i powtórzony
parametr daty. Oryginalny manifest przechodzi dry-run dla 24 okresów.

Importer manifestu dla standardowej doby sprawdza deklarację
24 okresów przed otwarciem plików. Test na manifeście TGE dla
08.11.2026 obejmuje brak pola, wartości 23 i 25 oraz błędne typy.
Parser nadal niezależnie sprawdza pełny zestaw cen godzinowych.

Importer manifestu wyznacza długość doby dostawy w Europe/Warsaw
przed odczytem HTML i CSV. Dla ścieżki archiwizacji 24h odrzuca
29.03.2026 (23 okresy) i 25.10.2026 (25 okresów), nawet gdy manifest
deklaruje 24. Test potwierdza brak próby otwarcia obu plików.

Parser Fixing I odrzuca cenę, której zapis liczbowy po konwersji
daje nieskończoność. Test na kopii oficjalnego HTML dla 02.11.2026
sprawdza oba znaki na zmodyfikowanej cenie H01. Oryginalna sesja
nadal zwraca 24 okresy, z ceną H01 równą 687,34 PLN/MWh.

Archiwum i scoring SHADOW porównują ceny z HTML jako Decimal
bez zaokrąglenia przez float. Test podmienia cenę H01 w kopii
oficjalnego HTML z 02.11.2026 i sprawdza odrzucenie referencji
różniącej się na czwartej pozycji po przecinku. Domyślne wywołania
parsera nadal zwracają float.

Parser Fixing I przekazuje wiersze zweryfikowanej tabeli RDN
bezpośrednio do walidacji cen, bez ponownego składania i parsowania
HTML. Test na zmodyfikowanej kopii oficjalnej sesji dla 15.11.2026
sprawdza zachowanie czwartego miejsca po przecinku po zapisie
w PostgreSQL i przy scoringu z referencyjnym CSV oraz bez niego.

Zapisano oficjalny HTML sesji TGE z 15.11.2026 dla dostawy
16.11.2026, pobrany o 22:19 Europe/Warsaw. Parser Fixing I zwraca
24 ceny zgodne z niezależną ekstrakcją XPath z tego HTML. Cena H01
to 471,34 PLN/MWh. Manifest wiąże HTML i CSV sumami SHA-256.
Test izolowanego PostgreSQL sprawdza INSERT i REPLAY bez duplikatów.

Scoring dla oficjalnych cen TGE z dostawy 16.11.2026 porównano
z niezależnym rachunkiem na ułamkach dla syntetycznej prognozy
650 PLN/MWh. Test izolowanego PostgreSQL sprawdza wszystkie cztery
metryki, brak zapisu mikrosekundę przed pobraniem cen oraz INSERT
i REPLAY dokładnie w chwili pobrania.

Audyt CSV zlicza poprawne znaczniki JWCD po D−1 09:50 Europe/Warsaw
także wtedy, gdy inne pole w tym samym wierszu jest puste lub błędne.
Sprzeczne wartości początku pobrania nie są uwzględniane w liczniku
`retrieved_at`. Test na cenach TGE z 16.11.2026 i syntetycznych
znacznikach JWCD potwierdza, że takie wiersze nie potwierdzają dostępności.

Audyt CSV podaje liczbę niepoprawnych znaczników JWCD osobno dla
publikacji, początku i końca pobrania. Pole jest liczone również
w wierszu z brakującym innym znacznikiem. Testy na syntetycznych
dobach 23h i 25h sprawdzają m.in. sprzeczne aliasy początku pobrania
i zachowanie dotychczasowej kwalifikacji całego wiersza.

Raport audytu ZIP pokazuje liczniki błędnych i spóźnionych znaczników
JWCD według pól oraz liczbę publikacji i początków pobrania po
zakończeniu pobrania. Test wykorzystuje ceny TGE z 16.11.2026
i syntetyczne znaczniki JWCD wokół D−1 09:50 Europe/Warsaw.
Ponowny odczyt archiwum z 04.11.2026 potwierdził brak wszystkich
wymaganych znaczników w 50 928 wierszach i 0 dób gotowych do backtestu.
Sprawdzono sumę SHA-256 ZIP przed audytem i po nim.

Audyt PostgreSQL wskazuje okresy UTC PK5 z publikacją po zapisaniu
snapshotu. Test doby 25h rozróżnia oba wystąpienia lokalnej godziny
02:00, odróżnia zapis snapshotu od granicy D−1 09:50 Europe/Warsaw
i sprawdza przypadki równości oraz braku czasu zapisu.

Audyt PostgreSQL wskazuje okresy UTC Fix1, w których
`retrieved_at_utc` jest późniejszy niż `first_seen_at_utc`.
Test doby 25h przypisuje ponowne pobranie do drugiego wystąpienia
02:00 oraz rozróżnia brak kolumny czasu od braku ponownych pobrań.

Zapis manifestu walidacyjnego publikuje gotowy JSON atomowo
i odrzuca zapis, gdy manifest już istnieje. Test dwóch równoczesnych
zapisów z manifestem sesji dla 16.11.2026 potwierdza jeden kompletny
wynik i usunięcie obu plików tymczasowych.

Importer walidacyjny odczytuje manifest w UTF-8 i odrzuca plik
większy niż 1 MiB przed odczytem HTML i CSV oraz przed pracą z bazą.
Test na kopii manifestu dostawy 16.11.2026 potwierdza poprawny tryb
dry-run przy dokładnie 1 MiB i odrzucenie po dodaniu jednego bajtu.

Archiwizacja testowa sprawdza zgodność HTML również wtedy, gdy
klucz wskazuje zapisany wcześniej pakiet referencyjny, z którego
nie pochodzą przyjęte ceny. Test na dostawie 16.11.2026 potwierdza
kwarantannę po zmianie HTML w takim pakiecie, bez nadpisania dowodów
lub cen i bez duplikowania wpisu w kwarantannie.

Ponowny import do izolowanej bazy sprawdza czas pobrania i URL
także dla dodatkowego pakietu dowodowego, z którego nie pochodzą
przyjęte ceny. Test na dostawie 16.11.2026 potwierdza kwarantannę
dla czasu równego D−1 09:50 Europe/Warsaw, nieskończonego czasu
i URL innej sesji, z zachowaniem cen i zapisanych metadanych.

Odpowiedź HTTP 200 z [sesji TGE 16.11.2026](https://tge.pl/energia-elektryczna-rdn?dateShow=16-11-2026)
z godz. 10:43:18 Europe/Warsaw zawierała `-` w polach ceny Fixing I
dla wszystkich 24 okresów dostawy 17.11.2026. Surowy HTML zachowano
jako fixture regresyjne. Ekstraktor referencji wskazuje teraz brak ceny
i konkretny okres. Test potwierdza odrzucenie odpowiedzi przez parser
oraz brak zapisu HTML i CSV przez ścieżkę pobierania cen.

Drugie pobranie [tej samej sesji TGE](https://tge.pl/energia-elektryczna-rdn?dateShow=16-11-2026)
o 11:34:27 Europe/Warsaw potwierdziło 24 ceny Fixing I dla 17.11.2026.
Zapisano HTML, CSV z okresami UTC i manifest z sumami SHA-256. Parser
zgadza się z niezależną ekstrakcją XPath z tej odpowiedzi. Cena H01 to
738,93 PLN/MWh. Test w izolowanym PostgreSQL sprawdza INSERT i REPLAY
oraz zachowanie czasu drugiego pobrania w zapisanym pakiecie.

Nowe wyniki scoringu SHADOW zapisują czas pobrania cen Fix1 w UTC
i wiążą go z sumą kontrolną wejścia. Test na sesji dla 17.11.2026
przesuwa czas pobrania o sekundę w izolowanym PostgreSQL i potwierdza
odrzucenie ponownego scoringu oraz zachowanie zapisanego wyniku.
Starsze rekordy można nadal odtworzyć bez zmiany ich formatu.

Scoring wskazuje, które znaczniki prognozy przekroczyły D−1 09:50
Europe/Warsaw. Test cen TGE dla 17.11.2026 potwierdza odrzucenie
publikacji i pobrania spóźnionych o mikrosekundę oraz przyjęcie obu
znaczników na granicy. MAE, MAPE, WAPE i bias dla syntetycznej
prognozy 650 PLN/MWh porównano z niezależnym rachunkiem na ułamkach.

Audyt CSV wskazuje zaobserwowane okresy UTC bez terminowych
znaczników JWCD oraz bez znacznika Fix1 po D−1 09:50 Europe/Warsaw.
Test odróżnia brak dowodu czasowego od braku całego wiersza.
Obejmuje ceny TGE dla 17.11.2026 i syntetyczne doby 23h i 25h,
w tym oba wystąpienia 02:00 przy jesiennej zmianie czasu.

Audyt CSV wskazuje osobno okresy UTC, w których powtórzone wiersze
mają różne skończone ceny Fix1 lub różne JWCD. Kontrola obejmuje ceny
TGE dla 17.11.2026 i dobę 25h z syntetycznymi danymi. Równe wartości
o różnym zapisie pozostają duplikatami bez konfliktu wartości.

Raport walk-forward z CSV podaje liczbę wszystkich dni w badanym
zakresie oraz rozkład na dni bez rekordu, odrzucone w audycie,
dopuszczone bez wyniku i ocenione przez wszystkie modele. Test
na cenach TGE dla 17.11.2026 bez JWCD odróżnia dzień odrzucony
od dwóch brakujących dni. Test syntetyczny sprawdza też wspólną
próbę z dobą 25h i zakres ograniczony do tej doby.

Ponowne pobranie [sesji TGE z 16.11.2026](https://tge.pl/energia-elektryczna-rdn?dateShow=16-11-2026)
o 17:26:30 Europe/Warsaw dało inny surowy HTML i identyczny CSV
24 cen Fixing I dla 17.11.2026. Zachowano oba HTML i ich czasy pobrania.
Test izolowanego PostgreSQL sprawdza dwa ponowne importy późniejszego
HTML, dwa pakiety dowodowe i jeden zestaw 24 cen powiązany z pierwszym
pobraniem, bez kwarantanny.

Raport importu do izolowanego PostgreSQL podaje sumę SHA-256 i czas UTC
pobrania przypisanego do przyjętych cen. Przy ponownym imporcie późniejszego
HTML z 17.11.2026 raport zachowuje skrót złożonego pakietu i wskazuje
wcześniejsze pobranie jako źródło cen. Pole pozostaje puste w trybie
dry-run oraz przy kwarantannie.

Test scoringu dla 17.11.2026 importuje dwa rzeczywiste pobrania TGE
w obu kolejnościach. W każdej kolejności ocena jest możliwa dokładnie
od czasu pobrania pakietu, z którego zapisano ceny. Mikrosekundę
wcześniej baza pozostaje bez wyniku. Ponowne obliczenie zachowuje
pierwotny czas pobrania i sumę kontrolną zapisanego wyniku.

Walk-forward sprawdza przed scoringiem, czy każdy model udokumentował
czas dostępności danych dla wszystkich dni swojego okna 30D, 60D lub
90D. Brak dnia, duplikat albo data spoza okna wykluczają dobę docelową
ze wspólnego rankingu. Test usuwa, powiela lub przesuwa poza okno dowód
czasowy OLS 60D i potwierdza, że scoring tego dnia się nie rozpoczyna.

Walk-forward odrzuca dobę docelową, gdy model zwróci wadliwy dowód
czasowy treningu. Raport wskazuje model oraz błędne pole, jeśli data
dowodu jest poprawna. Test OLS 60D obejmuje błędną datę, brak czasu Fix1
i znacznik pobrania JWCD bez strefy. Druga doba zachowuje komplet
ocen wszystkich modeli.

Raport CSV walk-forward pokazuje pokrycie danych w badanym zakresie
osobno dla zaobserwowanych dób 23h, 24h i 25h. Test zawiera ocenioną
dobę 25h i doby 24h dopuszczone bez wyniku. Osobny przypadek z cenami
TGE z 17.11.2026 sprawdza liczenie doby odrzuconej przez brak JWCD.

Przy braku dni treningowych raport walk-forward podaje pokrycie CSV
oddzielnie dla całych okien 30D, 60D i 90D, także gdy wykonanie kończy
się na pierwszym modelu. Liczniki pokazują dni nieobecne, odrzucone
przez audyt i przyjęte przez audyt. Test wykorzystuje dwa rzeczywiste
dni Fix1, z których jeden nie ma JWCD, i sprawdza wszystkie trzy okna.

Raport luk treningowych podaje, ile dni przyjętych przez audyt CSV
miało ceny Fix1 dostępne dopiero po D−1 09:50 Europe/Warsaw dla
doby ocenianej. Test z cenami TGE i syntetycznymi znacznikami
odróżnia czas równy granicy od spóźnienia o mikrosekundę.

Raport okien treningowych pokazuje datę i znacznik UTC dla każdej
doby z cenami Fix1 dostępnymi po granicy prognozy. Test doby 25h
z kompletną syntetyczną historią sprawdza odrzucenie rankingu oraz
wskazanie spóźnionej doby sprzed 31 dni tylko w oknach 60D i 90D.

Audyt CSV i importer referencji Fix1 wskazują linię, w której zaczyna
się wadliwy rekord, również gdy pole w cudzysłowie zajmuje kilka linii.
Test na kopii referencji TGE z 17.11.2026 potwierdza odrzucenie
uszkodzonego CSV mimo zgodnej sumy SHA-256 w manifeście.

Audyt ZIP sprawdza typ liczby wierszy, liczby dni i mapy sum
SHA-256 przed odczytem arkusza. Test odrzuca m.in. wartość
logiczną zamiast liczby dni i liczbę zmiennoprzecinkową zamiast
liczby wierszy. Bajty badanego ZIP pozostają identyczne.

Parser odrzuca tabelę RDN z dwoma atrybutami id, niezależnie
od ich kolejności. Test na kopii HTML TGE z cenami dla 17.11.2026
sprawdza, że taki układ blokuje przygotowanie pakietu do archiwizacji.
Oryginalna odpowiedź nadal daje komplet 24 cen Fixing I.

Parser blokuje archiwizację, gdy komórka tabeli RDN ma powtórzony
colspan lub rowspan albo colspan bez wartości. Test na kopii HTML
TGE dla 17.11.2026 sprawdza odrzucenie wszystkich trzech wariantów
i poprawny odczyt 24 cen z oryginalnej odpowiedzi.

Parser odrzuca wiersze tabeli RDN osadzone poza thead, tbody lub tfoot.
Test na kopii HTML TGE dla 17.11.2026 dodaje przed thead wiersz H01
z inną ceną i potwierdza odrzucenie pakietu. Oryginał daje 24 ceny.

Parser odrzuca godzinowe wiersze RDN umieszczone w stopce tabeli.
Test na kopii HTML TGE dla 17.11.2026 sprawdza, że stopka z wierszem
podsumowania zachowuje 24 ceny, a wpis H01 w stopce blokuje pakiet.

Parser odrzuca komórki RDN umieszczone bezpośrednio w thead, tbody
lub tfoot. Test na kopii oficjalnego HTML TGE dla 17.11.2026
potwierdza blokadę przygotowania pakietu w każdym z tych przypadków.
Oryginalna odpowiedź daje komplet 24 cen Fixing I.

Parser odrzuca samozamykające się znaczniki sekcji, wierszy i komórek
w tabeli RDN. Test na kopii oficjalnego HTML TGE dla 17.11.2026
sprawdza cztery warianty w stopce i potwierdza zgodność kompletu 24 cen
po dodaniu zwykłego podsumowania z łamaniem linii.

Parser odrzuca znaczniki script i style wewnątrz komórek tabeli RDN.
Test na oficjalnym HTML TGE dla 17.11.2026 sprawdza, że tekst ukryty
w tych znacznikach nie może zostać przyjęty jako cena H01. Cena w
zwykłym znaczniku span nadal daje komplet tych samych 24 cen.

Niezależny ekstraktor XPath odrzuca script i style w komórkach wiersza
godzinowego Fixing I. Test na kopiach HTML TGE dla 17.11.2026 potwierdza,
że narzędzie pobierające nie zapisuje HTML ani CSV dla obu wariantów.
Referencja z ceną w zwykłym span nadal zgadza się z oryginałem.

Audyt CSV zachowuje prawidłowy okres UTC w inwentaryzacji, gdy jego
etykieta godzinowa jest błędna. Taka doba nie kwalifikuje się do
backtestu. Test na cenach TGE dla 17.11.2026 i syntetycznych danych
JWCD rozróżnia błędną etykietę od brakującego okresu UTC.

Audyt CSV liczy publikacje i początki pobrania JWCD późniejsze niż
koniec pobrania także wtedy, gdy trzeci znacznik jest pusty lub błędny.
Test na cenach TGE z 17.11.2026 i syntetycznych znacznikach sprawdza
obie pary oraz brak rozstrzygnięcia przy nieznanym końcu pobrania.
Klasyfikacja dostępności całego wiersza pozostaje taka sama.

Audyt CSV wskazuje okresy UTC, w których publikacja lub początek
pobrania JWCD nastąpiły po końcu pobrania. Test doby 25h rozróżnia oba
wystąpienia 02:00 i potwierdza, że wiersz z błędnym kluczem UTC liczy się
w statystyce błędów bez przypisania do okresu dostawy.

Audyt CSV pokazuje okresy UTC osobno dla publikacji, początku i końca
pobrania JWCD po D−1 09:50 Europe/Warsaw. Testy obejmują doby 23h
i 25h oraz ceny TGE z 13.11 i 16.11.2026. Rozróżniają znaczniki
dokładnie na granicy, brakujące znaczniki czasu i sprzeczne aliasy.

Audyt CSV wskazuje okresy UTC z błędnym znacznikiem JWCD osobno
dla publikacji, początku i końca pobrania. Testy dób 23h i 25h
sprawdzają publikację bez strefy, sprzeczne aliasy początku i błędny
koniec pobrania w wierszu z brakującym znacznikiem publikacji.

Test izolowanego PostgreSQL uruchamia równocześnie import oficjalnego
pobrania dla 17.11.2026 i jego syntetycznej rewizji ceny H01. Sprawdza
jeden pełny zestaw 24 cen, dwa zachowane HTML i kwarantannę przegranego
importu. Ponowienie obu importów zachowuje ceny i jeden wpis kwarantanny.

Test scoringu w izolowanym PostgreSQL uruchamia równocześnie dwie
różne prognozy o tej samej tożsamości. Sprawdza jeden zapis wyniku,
odrzucenie konkurencyjnego wejścia, REPLAY zwycięskiej prognozy
i zachowanie skrótu oraz metryk po ponowieniu przegranej prognozy.
Prognozy mają syntetyczne błędy +5 i +6 PLN/MWh względem cen fixture.

Walk-forward sprawdza dostępność wszystkich cen treningowych przed
uruchomieniem scoringu któregokolwiek modelu. Rozszerzony test OLS 60D
potwierdza, że dowód dostępności po D−1 09:50 blokuje scoring całej doby,
również wcześniejszego w kolejności OLS 30D. Ranking pozostaje pusty.

Walk-forward porównuje okresy UTC prognoz wszystkich sześciu modeli
z kalendarzem dostawy przed pierwszym scoringiem. Test usuwa jeden okres
z prognozy dni podobnych level i potwierdza brak scoringu całej doby oraz
pusty wspólny ranking. Dane i prognoza w tym teście są syntetyczne.

Test walk-forward sprawdza granicę dostępności treningowego Fix1
dla każdego okna OLS 30D, 60D i 90D. Dowód dokładnie o D−1 09:50
dopuszcza wspólną ocenę sześciu modeli. Spóźnienie o mikrosekundę
w dowolnym oknie blokuje wszystkie wywołania scoringu tej doby.
Test wykorzystuje syntetyczną historię i znaczniki czasu.

Pobrano oficjalny HTML sesji TGE z 17.11.2026 dla dostawy 18.11.2026
o 22:11:47 Europe/Warsaw. Zapisano HTML gzip, CSV z okresami UTC i
manifest SHA-256. Test porównuje 24 ceny parsera z ekstrakcją XPath
tej samej odpowiedzi oraz sprawdza INSERT i REPLAY w izolowanym PostgreSQL.
H01 wynosi 619,88, a H24 589,64 PLN/MWh.

Scoring oficjalnych cen dla 18.11.2026 sprawdzono względem niezależnego
rachunku na ułamkach dla syntetycznej prognozy 650 PLN/MWh. Test PostgreSQL
odrzuca ocenę mikrosekundę przed pobraniem Fix1 i przyjmuje ją dokładnie
w chwili pobrania. Ścieżki z referencyjnym CSV i bez niego odtwarzają
ten sam zapis MAE, MAPE, WAPE i bias bez powielenia wyniku.

Walk-forward sprawdza wersje wszystkich modeli przed scoringiem doby.
Brak wersji w prognozie dni podobnych level wyklucza tę dobę z porównania
i pozwala kontynuować ocenę następnej. Test na syntetycznej historii
potwierdza sześć wywołań scoringu wyłącznie dla poprawnej doby.

Walk-forward przekazuje brak pola cen prognozy do istniejącej walidacji
kolekcji cen. Wadliwa doba jest odrzucana z powodem w raporcie, a kolejna
może zostać oceniona. Test usuwa prices z prognozy dni podobnych level
i potwierdza wspólny ranking sześciu modeli tylko dla poprawnej doby.
Historia i prognozy w teście są syntetyczne.

Walk-forward sprawdza datę dostawy zadeklarowaną przez każdy model przed
scoringiem. Test zmienia wyłącznie datę prognozy dni podobnych level przy
poprawnych okresach UTC i identyfikatorze snapshotu. Wadliwa doba jest
wykluczana, a następna otrzymuje wspólny ranking sześciu modeli.
Test wykorzystuje syntetyczną historię.

Test walk-forward sprawdza znaczniki publikacji, początku i zakończenia
pobrania treningowego JWCD w obu wariantach dni podobnych, shape i level.
Znaczniki dokładnie na granicy D−1 09:50 doby treningowej dopuszczają
wspólną ocenę. Spóźnienie o mikrosekundę blokuje scoring wszystkich modeli.
Test wykorzystuje syntetyczną historię i dowody czasowe.

Walk-forward odrzuca wynik modelu, który nie jest obiektem z polami
prognozy. Test zwraca None z dni podobnych shape i z mediany w pierwszej
dobie. Każdy przypadek daje powód odrzucenia tej doby oraz wspólną ocenę
sześciu modeli w następnej. Historia w teście jest syntetyczna.

Test OLS 30D/60D/90D sprawdza publikację treningowego JWCD niezależnie
od znaczników pobrania. Publikacja dokładnie o D−1 09:50 doby treningowej
dopuszcza wspólny ranking. Publikacja mikrosekundę późniejsza blokuje
scoring całej doby także przy terminowych znacznikach pobrania.
Historia i zmieniane dowody czasowe w teście są syntetyczne.

Raport walk-forward wskazuje brakujące i nadmiarowe okresy UTC prognozy
wykluczonej ze wspólnego scoringu. Testy obejmują brak ostatniego okresu
w dobie 24h oraz przesunięty pierwszy okres doby 23h. Ranking uwzględnia
wyłącznie kompletne doby. Historia w testach jest syntetyczna.

Test wspólnego rankingu obejmuje błędny okres UTC w obu dobach zmiany
czasu, 23h i 25h. Jesienią zastępuje drugie lokalne 02:00 kluczem spoza
doby i sprawdza dokładne wskazanie brakującego oraz nadmiarowego okresu.
W obu przypadkach wszystkie modele są oceniane tylko na poprawnej dobie.
Historia i prognozy w teście są syntetyczne.

Walk-forward zamienia przerwanie odczytu iteratora cen prognozy przez
RuntimeError lub OSError na błąd walidacji. Test walk-forward przerywa strumień prognozy
po pierwszej cenie i potwierdza brak częściowego scoringu, odrzucenie
wadliwej doby oraz wspólny ranking następnej. Dane są syntetyczne.

Pobranie sesji TGE z 18.11.2026 o 09:11:38 Europe/Warsaw zwróciło
HTTP 200 i znak "-" we wszystkich 24 cenach Fixing I dla 19.11.2026.
Zachowano surowy HTML gzip oraz metadane URL, czasu i SHA-256.
Test sprawdza odrzucenie przez parser oraz brak zapisu paczki HTML/CSV
przez narzędzie pobierające ceny.

Raport walk-forward wskazuje daty bez dowodu czasowego treningu, gdy
okno modelu jest niekompletne. Rozszerzony test OLS 60D sprawdza listę
wszystkich 60 dat przy braku dowodów oraz pojedynczą brakującą datę.
Brak dowodu nadal blokuje scoring całej doby. Historia jest syntetyczna.

Drugie pobranie sesji TGE z 18.11.2026 o 11:18:01 Europe/Warsaw
zawiera 24 ceny Fixing I dla 19.11.2026. Zapisano HTML gzip, referencyjny
CSV z okresami UTC i manifest SHA-256. Test wiąże oba pobrania z tym samym
URL i sprawdza zgodność parsera z ekstrakcją XPath oraz INSERT/REPLAY
w izolowanym PostgreSQL. H01 wynosi 623,98, a H24 765,41 PLN/MWh.

Test scoringu oficjalnych cen dla 19.11.2026 porównuje MAE, MAPE, WAPE
i bias z niezależnym rachunkiem na ułamkach dla syntetycznej prognozy
600, 610, ... 830 PLN/MWh. Sprawdza brak wyniku przed pobraniem cen,
odrzucenie spóźnionych publikacji/pobrania prognozy oraz INSERT/REPLAY
na granicy dostępności Fix1, z CSV i bez niego.

Test granicy zapisu archiwum używa rzeczywistego HTML bez cen dla
19.11.2026 i zgodnej z nim sumy SHA-256, połączonych z cenami późniejszego
pobrania. Writer odrzuca taką spreparowaną paczkę przed blokadą doby.
Test na izolowanym PostgreSQL sprawdza pustą i zapełnioną bazę, zachowanie
wszystkich trzech tabel oraz REPLAY prawidłowej paczki.

Audyt CSV wskazuje okresy UTC z brakującym znacznikiem publikacji,
początku/końca pobrania JWCD oraz dostępności Fix1, osobno dla pól.
Test obejmuje doby 23h i 25h oraz rzeczywiste ceny TGE dla 19.11.2026
z syntetycznymi znacznikami JWCD. Odróżnia brak znacznika od braku
całego wiersza i zachowuje wykluczenie niegotowej doby z backtestu.

Audyt CSV wskazuje okresy UTC z czasem dostępności Fix1 równym
D−1 09:50 lub wcześniejszym. Testy rozróżniają granicę i czas wcześniejszy
w dobie 24h oraz lokalizują drugie jesienne 02:00 w dobie 25h.
Wiersz z błędnym kluczem UTC liczy się bez przypisania do okresu.
Dane w tych testach są syntetyczne.

Audyt CSV wskazuje okresy UTC z niepoprawnym czasem dostępności Fix1.
Testy dób 23h i 25h oraz cen TGE dla 19.11.2026 sprawdzają czas bez
strefy, błędny tekst i wiersz bez prawidłowego klucza UTC. Licznik
uwzględnia wszystkie wadliwe znaczniki, a lista okresów tylko znane klucze.
Znaczniki czasu i JWCD w testach są syntetyczne.

Test scoringu cen TGE dla 19.11.2026 wymusza błąd PostgreSQL po INSERT
wyniku. Sprawdza wycofanie wyniku i zachowanie cen oraz surowych dowodów.
Po usunięciu testowego triggera ta sama prognoza daje INSERT i REPLAY.
Całość działa w izolowanym PostgreSQL z syntetyczną prognozą 650 PLN/MWh.

Test kwarantanny na bazie oficjalnego HTML dla 19.11.2026 wymusza błąd
PostgreSQL po INSERT konfliktu. Potwierdza wycofanie nowych dowodów oraz
zachowanie zaakceptowanych cen i wcześniejszego scoringu. Ponowienie zapisuje
jedną kwarantannę z osobnym HTML konfliktu, bez zmiany cen ani wyniku.
Kolejne próby nie powielają zapisów, a kwarantanna blokuje REPLAY scoringu.
Konflikt ceny H01, prognoza 650 PLN/MWh i awaria triggera są syntetyczne;
wszystkie operacje testu dotyczą wyłącznie izolowanego PostgreSQL.

Walidator read-only shadow_tge_candidate zwraca teraz listę 24 okresów UTC
z etykietami TGE i dokładnymi cenami, zachowując dotychczasowy słownik prices.
Test porównuje cały raport z referencyjnym CSV oficjalnego pobrania dla
19.11.2026, sprawdza SHA-256 surowych bajtów i serializację JSON. Dodatkowe
testy odrzucają wcześniejsze rzeczywiste pobranie bez cen i obie doby DST
2026 (23/25h). Raport potwierdza wyłącznie układ i kompletność; nie stanowi
dowodu dostępności o 09:50 ani zgody na zapis archiwum lub scoring.

Raport walk-forward podaje requested_periods i excluded_periods oraz
coverage_by_hours: żądane, wspólne i wykluczone doby/okresy osobno dla
23/24/25h. Pokrycie liczy unikalne żądane daty również bez paczki danych,
bez dopisywania ich do rankingu. Test łączy brak paczki doby 25h, brak
kwalifikowanego JWCD doby 23h i poprawną dobę 24h: 72 żądane okresy,
24 wspólne, 48 wykluczonych. Sprawdza też powtórzoną datę, pełne pokrycie
i pusty backtest. Historia w tych testach jest syntetyczna.

Test scoringu oficjalnych cen dla 19.11.2026 zajmuje rzeczywistą blokadę
advisory doby w osobnym połączeniu izolowanego PostgreSQL. Zarówno przed
pierwszym INSERT wyniku, jak i przed REPLAY wymusza lock_timeout 100ms.
Sprawdza SQLSTATE 55P03, niezmienność czterech tabel, zachowanie krótszego
limitu sesji i przydatność tego samego połączenia po rollbacku. Po zwolnieniu
blokady ponowienie daje odpowiednio INSERT/REPLAY i jeden wynik.
Prognoza 650 PLN/MWh i zajęcie blokady są syntetyczne; produkcji nie dotyczy.

Opcjonalne porównanie XLSB z CSV wskazuje issue_periods_utc osobno dla
brakujących i powielonych kluczy skoroszytu oraz rozbieżności JWCD/Fix1.
Liczniki pozostają zachowane. Testy sprawdzają mapowanie do UTC przed i po
jesiennej zmianie czasu. Nowy test używa rzeczywistych cen TGE dla 19.11.2026
oraz syntetycznych wierszy skoroszytu i usterek; nie jest nowym audytem
rzeczywistego XLSB. Istniejący test ZIP potwierdza zachowanie pliku bajtowo.
Okresy pominiętych dób DST nadal nie są mapowane z niezweryfikowanych etykiet.

Późne pobranie oficjalnej sesji 18.11 dla dostawy 19.11.2026 o
23:11:43 Europe/Warsaw zwróciło nowy HTML (425987 bajtów), ale identyczny
referencyjny CSV wszystkich 24 cen względem pobrania o 11:18. Zapisano osobno
HTML gzip, CSV i manifest w tge_delivery_2026-11-19_late. SHA-256 HTML:
2ff5b758c36378a8cb48e314e7cc00bac26fbeb8c5d9e47d9616bf62a6e61c03.
Test porównuje parser i ekstrakcję XPath z referencją. Test PostgreSQL
sprawdza obie kolejności importu: INSERT/REPLAY, dwa niezmienne dowody,
24 ceny wskazujące pierwsze zaakceptowane pobranie i brak kwarantanny.
Jest to ponowne pobranie tej samej sesji, nie nowy niezależny dzień obserwacji.

Porównanie historii Fix1 z referencją pokazuje price_differences dla każdego
rozbieżnego okresu UTC: reference_price_pln_mwh, history_price_pln_mwh oraz
history_minus_reference_pln_mwh. Różnica ma znak historia minus referencja;
wartości są tekstami Decimal i nie zależą od precyzji ustawionej przez wywołującego.
Test na referencji TGE dla 19.11.2026 wprowadza syntetyczne różnice +0.01/-0.01,
sprawdza dokładne kwoty przy precyzji 2 i aktywnej pułapce Inexact oraz
niezmienność wejścia. Test ZIP sprawdza również różnicę przy cenach ujemnych.
Nie zmieniono istniejących cen ani dowodów; to rozszerzenie raportu read-only.

Raport CSV dodaje calendar_target_coverage_by_hours, obejmujące również
całkowicie brakujące daty w żądanym zakresie. Osobno dla 23/24/25h podaje
kalendarzowe doby i okresy, brakujące doby oraz okresy ocenione i nieocenione.
Dotychczasowe observed_target_coverage_by_hours pozostaje zachowane.
Testy pustych trzydniowych zakresów wokół obu zmian czasu potwierdzają
71 okresów wiosną i 73 jesienią. Test rzeczywistych cen TGE z 17.11 bez JWCD
rozróżnia jedną dobę wykluczoną przez audyt i dwie nieobecne, łącznie 72
nieocenione okresy. Braki nie są dopisywane do rankingu ani historii.

Samodzielna mediana sprawdza teraz obiekt kolekcji, obiekty wszystkich
czterech prognoz, daty dostawy, niepuste tekstowe model_version i wspólny
niepusty tekstowy target_snapshot_id przed odczytem cen któregokolwiek członka.
Nie przyjmuje już bool/liczb/list/słowników jako wersji lub identyfikatora.
Brak prices zgłasza błąd walidacji zamiast KeyError. Testy sprawdzają każdy
z czterech modeli i iteratory cen, których nie wolno odczytać przy wadliwych
metadanych. Dane są syntetyczne. Skład i obliczanie poprawnej mediany bez zmian.

Samodzielna mediana zamienia przerwanie iteratora cen przez RuntimeError lub
OSError na ValueError wskazujący konkretnego członka, z zachowaniem przyczyny.
Nie zwraca częściowej prognozy. Test przerywa strumień po pierwszej cenie
dla każdego z czterech modeli i dób 23/24/25h, potwierdza brak wejścia
w obliczanie mediany i poprawne ponowienie z kompletnymi danymi.
Wszystkie dane i przerwania strumieni w tym teście są syntetyczne.

Walk-forward izoluje wyjątki arytmetyki Decimal przy przygotowaniu prognoz
lub scoringu doby: raportuje numeric_error i etap, wyklucza dobę ze wspólnego
rankingu i kontynuuje kolejne. Test odtworzył wcześniejsze przerwanie całego
przebiegu przez Overflow w OLS 30D dla skończonego syntetycznego JWCD 9E999999.
Po poprawce doba 23h jest wykluczona przed scoringiem, a niezależna doba 25h
zachowuje identyczne prognozy i wyniki oraz sześć wywołań scoringu.
Nie zmieniono reguł dostępności danych, modeli ani parametrów obliczeń.

Opcjonalny benchmark FROZEN 90D w offline walk-forward izoluje również
błędy Decimal podczas oceny syntetycznego rekordu porównawczego.
Test odtworzył przerwanie całego raportu przez Overflow przy sumie błędów
prognozy 9E999999. Po poprawce tylko ta para benchmarku jest wykluczona
z podaniem przyczyny; pełne 49 okresów i wszystkie wyniki SHADOW pozostają
identyczne z przebiegiem bez benchmarku. Wcześniejsza poprawna para 24h
pozostaje w rankingu porównawczym. Test potwierdza niezmienność rekordów.
Historia i rekordy benchmarku są syntetyczne; produkcyjnego FROZEN nie zmieniano.

Pobranie URL sesji 19.11.2026 o 06:12:00 Europe/Warsaw dla dostawy 20.11
zwróciło HTTP 200, ale tabela RDN zawierała tylko 24 ceny dla 19.11.
Zapisano oryginalny HTML gzip i metadane w tge_delivery_2026-11-20_prepublication.
SHA-256 HTML: 15b2ae7452ffe23ac736d7eca7a0c26e950767859cbf47cf8b4034f9e632cdb6.
Test sprawdza zgodność poprzedniej doby z zapisaną referencją TGE, odrzucenie
żądanej doby przez parser oraz brak zapisu paczki HTML/CSV przez capture.
HTTP 200 i poprawny URL sesji nie wystarczają do przyjęcia cen dostawy.
Nie przypisano wcześniejszych cen do nowej doby ani nie wymyślono czasu publikacji.

Ekstraktor referencyjny przy braku godzin żądanej dostawy podaje daty
rzeczywiście znalezionych godzin w RDN. Test na oficjalnym HTML pobranym
19.11 o 06:12 wskazuje żądaną dostawę 20.11 i znalezioną 19.11.
Nowy test PostgreSQL próbuje przyjąć ten HTML z prawidłowym SHA-256,
syntetycznie późniejszym czasem pobrania i cenami przesuniętymi na UTC 20.11.
Writer odrzuca paczkę przed blokadą doby, zachowuje wszystkie trzy tabele
w pustej i zapełnionej bazie oraz umożliwia REPLAY prawidłowej paczki.
Zmodyfikowane metadane i klucze są syntetyczne; HTML pozostaje oryginalny.

## Checkpoint 2026-11-19 — rzeczywisty kandydat PK5 przed 09:50

Zapisano surowy JSON gzip i metadane publicznego PSE pk5l-wp dla dostawy
20.11.2026: 24 wiersze, publikacja 19.11 o 08:12:42.328 Europe/Warsaw,
początek pobrania 08:15:56.761896 i koniec 08:16:03.547940. SHA-256 JSON:
492b6aac88c8aafa77c767aecc2ffd4e02c8b97d513ea2a7a6a22f7fef4c3709.

Nowy czysty adapter shadow_pk5_snapshot.py przyjmuje wyłącznie kompletne
doby 24h z tego endpointu i filtrem business_date. Sprawdza etykiety godzin,
lokalne końce okresów i jawne plan_dtime_utc, zgodność lokalnej publikacji
z publication_ts_utc, kompletność i unikalność UTC, a następnie istniejącą
bramkę publication/retrieved/completed <= D−1 09:50. JWCD pochodzi wyłącznie
z fcst_gen_unit_stor_prov. Doby DST są blokowane do osobnej weryfikacji.

Cztery testy obejmują rzeczywisty zapis, dokładną granicę i mikrosekundę
spóźnienia oraz syntetyczne braki, konflikty dat/okresów, paginację i duplikaty
pól JSON. Adapter nie czyta bazy ani sieci i nie zapisuje prognoz. To jeden
rzeczywisty kandydat JWCD, nie komplet historycznych okien 30/60/90D.

Drugie rzeczywiste pobranie PK5 dla dostawy 20.11.2026 zakończono 19.11
o 09:15:43.960574 Europe/Warsaw; publikacja 09:12:42.315, nadal przed 09:50.
Zachowano osobno JSON gzip i metadane (SHA-256:
dc2a104bc21897d58fff74b60cf7f5e59546b911ec3b75fbacc13762289aab3b).
Test obu kolejności wybiera nową publikację i nie modyfikuje obserwacji.

Poprawiono identyfikator adaptera PK5: obejmuje teraz hash bajtów oraz początek
i koniec pobrania w UTC. Sam hash treści zlewał dwie różne obserwacje tych samych
bajtów, co uruchamiało blokadę powielonych ID w selektorze. Test odtworzył
kolizję na rzeczywistych bajtach z syntetycznie zmienionym czasem, a po poprawce
potwierdza wybór późniejszego pobrania i stabilne ID dla tej samej obserwacji,
także przy równoważnym zapisie czasu w strefie Warsaw. Reguły cutoff i konfliktów
publikacji nie zostały poluzowane. To dwie obserwacje jednej doby, nie nowe okna treningu.

Adapter PK5 sprawdza teraz kolejność i termin rozpoczęcia/zakończenia pobrania
przed dekodowaniem JSON. Testy potwierdzają brak wywołania dekodera dla początku
lub końca pobrania mikrosekundę po 09:50 oraz odwróconej kolejności czasów.
Zachowano też rzeczywiste pobranie dla 20.11 zakończone 19.11 o 10:12:58.490960
Europe/Warsaw (publikacja 10:03:21.316), SHA-256:
98d6dca193c83caeb70caf44325671b04936a4800abbda87ec86520f1cd22c7c.
Test tego zapisu potwierdza odrzucenie po czasie pobrania bez dekodowania cen.
Plik jest wyłącznie negatywnym dowodem walidacyjnym, nie kandydatem do prognozy
09:50. Dwa wcześniejsze rzeczywiste snapshoty pozostają niezmienione.

Pobranie oficjalnej sesji TGE 19.11 dla dostawy 20.11.2026 zakończono
o 11:17:54.057511 Europe/Warsaw. Zapisano HTML gzip, CSV z UTC i manifest;
SHA-256 HTML: 6ab99a8520bc0414f84c6be6f3a6fc71536b28e4640d680a26ddc231b34f3b66.
H01: 716.72, H24: 655.39 PLN/MWh. Test porównuje wszystkie 24 ceny parsera
z ekstrakcją XPath i zachowanym CSV oraz wiąże URL z wcześniejszą odpowiedzią
bez wierszy żądanej dostawy. Wspólny test potwierdza identyczne klucze UTC
rzeczywistego PK5 pobranego o 09:15 i Fix1 pobranego po cutoff, bez użycia
późnego PK5. Test PostgreSQL sprawdza INSERT/REPLAY, niezmienne dowody i 24 ceny.
To walidacja źródeł i ich osi czasu, nie wynik prognozy ani historyczny ranking.

Test scoringu dla 20.11.2026 łączy rzeczywisty PK5 pobrany o 09:15 z
rzeczywistym Fix1 pobranym o 11:17. Prognoza kontrolna to wyłącznie syntetyczny
stały wzór JWCD / 20, nie model uczony ani rzeczywiście wydana prognoza.
Niezależny rachunek Fraction według etykiet PSE i referencyjnego CSV daje:
MAE 331.522083333333; MAPE 35.005439476079%; WAPE 35.172766527800%;
bias -331.522083333333 PLN/MWh. Test PostgreSQL sprawdza te metryki,
brak zapisu mikrosekundę przed pobraniem Fix1, INSERT dokładnie w chwili
jego dostępności oraz REPLAY z CSV i bez niego przy jednym trwałym wyniku.
To dowód poprawności scoringu i czasu dostępności, nie ocena skuteczności modeli.

Nowy czysty moduł shadow_source_history.py przygotowuje kanoniczne wiersze
historii CSV z oryginalnych bajtów PK5 i Fix1 oraz referencji CSV z UTC.
Ponownie waliduje paczkę actual, hash i zgodność referencji z surowym HTML,
a następnie bramkę PK5. Zachowuje rzeczywiste publication_ts i czasy pobrania
JWCD oraz konserwatywny czas dostępności Fix1 z zakończenia pobrania.
Nie czyta plików/bazy/sieci i nie dopisuje prognoz ani brakujących dat.

Cztery testy obejmują rzeczywistą dobę 20.11, round-trip przez CSV i audyt,
odrzucenie zmienionych bajtów oraz zmian ceny/UTC nawet przy dopasowanym hashu
referencji i spóźnionego PK5. Audyt dopuszcza 24 pary jako jedną dobę, ale
walk-forward zachowuje pusty ranking i jawnie wykazuje brak 30/60/90 dób CSV.
To przygotowanie danych do backtestu, nie dowód gotowości historycznych okien.

Dodano jawny lokalny eksport CLI:
`python shadow_source_history.py --pk5-capture katalog/capture.json katalog/manifest.json`.
Weryfikuje metadane HTTP/URL, rozmiar i SHA-256 PK5 oraz istniejący manifest
Fix1, po czym używa sprawdzonego połączenia źródeł. Wypisuje kompletny CSV
na stdout dopiero po walidacji całości. Nie łączy się z siecią lub bazą,
nie odczytuje DATABASE_URL i nie zmienia plików wejściowych.
Test subprocess na rzeczywistych źródłach 20.11 potwierdza zgodność eksportu
z funkcją i niezmienność plików. Błędny hash, HTTP, URL odpowiedzi i powielony
znacznik pobrania kończą się kodem 2 i pustym stdout, bez częściowego CSV.

Naprawiono obcinanie precyzji czasu w adapterze PK5: datetime.fromisoformat
przyjmował syntetyczną publikację 09:50:00.0000001 jako 09:50:00 i dopuszczał
ją na granicy cutoff. Adapter wymaga teraz pełnej daty i czasu z sekundami
oraz najwyżej sześcioma cyframi ułamkowymi, zarówno w polach UTC, jak i
lokalnej publikacji. Znaczniki date-only nie są uzupełniane domyślną północą.
Test odtworzył wcześniejsze błędne przyjęcie, potwierdza odrzucenie nadmiarowej
precyzji i niepełnego czasu oraz akceptację dokładnego 09:50:00.000000.
Rzeczywiste zapisane formaty PSE nadal przechodzą walidację. Zmiany dotyczą SHADOW.

Naprawiono analogiczne obcinanie precyzji w CLI odczytującym metadane pobrania
PK5. Nowy parse_capture_timestamp wymaga pełnego czasu z jawną strefą i najwyżej
sześcioma cyframi ułamkowymi. CLI używa go dla retrieved_at_utc i
retrieval_completed_at_utc, zamiast bezpośredniego datetime.fromisoformat.
Test subprocess odtworzył wcześniejszy eksport CSV po 09:50:00.0000001 dla
obu pól. Po poprawce nadmiarowa precyzja daje kod 2 i pusty stdout, natomiast
dokładne 09:50:00.000000 pozostaje dopuszczalne. Zmienione czasy są syntetyczne;
rzeczywiste pliki źródłowe i granica 09:50 pozostają zachowane.


## Checkpoint 2026-11-19 — precyzja dostępności Fix1 w manifeście

Loader manifestu wymaga teraz pełnego czasu pobrania Fix1 z sekundami, jawną
strefą i najwyżej sześcioma cyframi ułamkowymi. Nie pozwala datetime.fromisoformat
obciąć dostępności actual ani dopisać brakujących sekund. Reguła sprawdzana jest
przed odczytem HTML/CSV i przed inicjalizacją lub zapisem do bazy.

Dwa nowe testy na kopii rzeczywistej paczki TGE 20.11 odtworzyły wcześniejsze
przyjęcie syntetycznego czasu 10:17:54.0575119 UTC oraz eksport CSV z obciętym
znacznikiem. Po poprawce loader odrzuca także dziewięć cyfr ułamka i czas bez
sekund przed I/O dowodów/zapisem; subprocess CLI zwraca kod 2 i pusty stdout.
Oryginalny czas 10:17:54.057511+00:00 nadal dopuszcza 24 okresy. Lokalnie 9/9
testów test_shadow_source_history przeszło. Zmienione znaczniki są syntetyczne;
oryginalne pliki, archiwa, prognozy i konfiguracja produkcji pozostają bez zmian.


## Checkpoint 2026-11-19 — wybór kompletnego pobrania PK5 do historii

Dodano czyste API prepare_history_rows_from_captures w shadow_source_history.
Przyjmuje jawną niepustą listę/krotkę źródłowych pobrań jednej doby, ponownie
waliduje każdy JSON, UTC, publikację i początek/koniec pobrania względem 09:50,
a następnie korzysta z istniejącego selektora publikacji i konfliktów. Eksportuje
całą wybraną obserwację z jej ID i czasami, bez mieszania okresów różnych pobrań.
Dotychczasowe API pojedynczego pobrania deleguje do tej samej ścieżki.
CLI nadal przyjmuje jedno capture.json; obsługa wielu plików nie jest tu wdrożona.

Cztery nowe testy potwierdzają wybór rzeczywistej publikacji PK5 z 09:12,
pobranej o 09:15 dla 20.11, w obu kolejnościach z wcześniejszą obserwacją.
Syntetyczne późniejsze pobranie starszych oryginalnych bajtów nie cofa publikacji.
Konflikt wartości przy tej samej publikacji i powielony identyfikator blokują
wynik; spóźniony kandydat nie jest po cichu pomijany. Nieprawidłowa kolekcja
lub zestaw pól jest odrzucany. Dane wejściowe pozostają niezmienione.
Lokalnie 13/13 testów test_shadow_source_history przeszło. Konflikt i przesunięcia
czasów są syntetyczne; to nadal jedna doba danych, bez okien treningowych ani rankingu.


## Checkpoint 2026-11-19 — wiele plików PK5 w lokalnym eksporcie CLI

CLI shadow_source_history.py przyjmuje teraz powtarzalny --pk5-capture:
`python shadow_source_history.py --pk5-capture pierwsze/capture.json --pk5-capture drugie/capture.json fix1/manifest.json`.
Każdy plik przechodzi walidację metadanych, SHA-256, daty i źródłowego JSON,
a wybór pełnego pobrania odbywa się przez prepare_history_rows_from_captures.
Nie ma domyślnego pomijania wcześniejszych argumentów ani wadliwych kandydatów.
CSV trafia na stdout dopiero po walidacji całej paczki; pojedynczy plik nadal działa.

Dwa nowe testy subprocess obejmują oba rzeczywiste pobrania PK5 dla 20.11,
obie kolejności argumentów i bajtową niezmienność wejścia. Drugi test sprawdza
obie kolejności dla złego hashu, HTTP, daty, spóźnienia, duplikatu i konfliktu
tej samej publikacji: kod 2, pusty stdout i właściwa przyczyna. Przed poprawką
odtworzono ignorowanie pierwszego argumentu i eksport starszej publikacji,
gdy jej plik był ostatni. Usterki i konflikt są syntetyczne; oryginalne źródła
pozostają zachowane. Lokalnie 15/15 testów test_shadow_source_history przeszło.
To obsługa jednej doby i jej rewizji, nie nowe historyczne okna ani ranking.


## Checkpoint 2026-11-19 — precyzja czasu w audycie CSV i dopuszczeniu walk-forward

Parser czasu _stamp w read-only shadow_history_audit wymaga teraz pełnego
tekstu daty/czasu z sekundami, jawną strefą i najwyżej sześcioma cyframi ułamka.
Zachowuje wsparcie aware datetime oraz równoważnych zapisów UTC/Warsaw.
Nie obcina ułamków ani nie dopisuje brakujących sekund. To bramka offline;
produkcja i istniejące archiwa nie są modyfikowane.

Trzy nowe testy odtworzyły wcześniejsze przyjęcie syntetycznego czasu
09:50:00.0000001 jako dokładnego cutoff. Osobno dla publication_ts, retrieved_at
i retrieval_completed_at w dobach 23/24/25h audyt wskazuje wadliwy znacznik
i właściwy okres UTC, a evaluate_csv_rows wyklucza dobę bez dopisania rankingu.
Testy odrzucają również nadmiarową precyzję actual_available_at i klucza UTC
oraz czas bez sekund; poprawny dokładny cutoff nadal przechodzi.
Sprawdzono niezmienność wejścia. Lokalnie 3/3 testy nowego modułu
test_shadow_history_timestamp_precision przeszły. Dane są syntetyczne,
nie stanowią nowej walidacji historycznej dostępności ani mapowania źródłowego DST.


## Checkpoint 2026-11-19 — raport dowodów wyboru źródeł historii

Dodano czyste prepare_history_report_from_captures oraz opcję --format json
lokalnego CLI shadow_source_history.py. Domyślny CSV i API zwracające wiersze
zachowują dotychczasowy wynik. JSON zawiera te same wiersze oraz cutoff,
wybrane snapshot ID, metadane/hash obu pobrań PK5, oznaczenie wybranego,
powody odrzucenia starszych kandydatów i hashe/referencję/parser/czas pobrania
Fix1. Kolejność kandydatów w raporcie jest deterministyczna.

Dwa nowe testy na zapisanych rzeczywistych pobraniach 20.11 porównują cały
raport w obu kolejnościach wejścia, SHA-256 z oryginalnymi bajtami, wybraną
publikację 09:12 i pominiętą starszą obserwację. Potwierdzają JSON round-trip,
niezmienność wejścia oraz subprocess --format json, który przy duplikacie
zwraca kod 2 i pusty stdout. Lokalnie 17/17 testów test_shadow_source_history
przeszło. Raport jest read-only i nie zapisuje plików ani bazy; hashe i spójność
nie uwierzytelniają niezależnie podanych czasów pobrania. Nie dodano dób
treningowych, prognoz ani rankingu.


## Checkpoint 2026-11-19 — atomowe dodawanie doby do rankingu SHADOW

Walk-forward przygotowuje teraz sumy wspólnego rankingu na odłączonej kopii:
ogółem, według 23/24/25h, typu dnia oraz lokalnej godziny/fold. Dopiero po
powodzeniu wszystkich okresów i sześciu modeli publikuje sumy oraz liczniki.
DecimalException na tym etapie wyklucza całą dobę ze stage=aggregation i
numeric_error, bez częściowego rankingu, po czym przebieg kontynuuje kolejne dni.
Parowanie opcjonalnego benchmarku odbywa się dopiero po udanej agregacji SHADOW.

Nowa regresja odtworzyła wcześniejsze przerwanie całego przebiegu przez Overflow
wstrzyknięty po częściowej aktualizacji ostatniego modelu doby 25h. Po poprawce
wcześniejsza i następna doba 24h zachowują dokładnie te same accepted oraz
rankingi ogólny, 23/24/25h, weekday/weekend i lokalnej godziny jak przebieg bez
wadliwej doby. Wykluczono dokładnie 25 okresów; historia pozostaje niezmieniona.
Lokalnie 67/67 testów test_shadow_walkforward przeszło. Historia i wstrzyknięta
awaria są syntetyczne; produkcyjnych prognoz i FROZEN nie zmieniano.


## Checkpoint 2026-11-19 — atomowe sumowanie par benchmarku offline

Opcjonalne porównanie z dostarczonymi lokalnie rekordami FROZEN przygotowuje
teraz sumy obu modeli na odłączonej kopii. Sumy i paired_days aktualizowane są
dopiero po powodzeniu całej pary. Błąd Decimal w agregacji trafia do excluded_days
tylko tej pary; wcześniejsze sumy oraz pełny ranking SHADOW zostają zachowane,
a przebieg ocenia kolejne doby. Zmiana dotyczy wyłącznie read-only benchmarku.

Nowa regresja odtworzyła wcześniejsze przerwanie całego przebiegu przez Overflow
wstrzyknięty po częściowym sumowaniu drugiego modelu pary w dobie 25h.
Po poprawce raport SHADOW jest dokładnie identyczny z przebiegiem bez benchmarku:
trzy doby, 73 okresy. Ranking par ma wyłącznie wcześniejszą i następną dobę 24h,
łącznie 48 okresów, i odpowiada referencji bez wadliwej pary. Rekordy i historia
pozostają niezmienione. Lokalnie 68/68 testów test_shadow_walkforward przeszło.
Historia, rekordy porównawcze i awaria są syntetyczne. Produkcyjnych modeli,
FROZEN i istniejących archiwów nie zmieniano.


## Checkpoint 2026-11-20 — procenty rankingu bez przepełnienia wyniku pośredniego

Ranking oblicza MAPE/WAPE z dwoma dodatkowymi pozycjami wykładnika wyłącznie
na czas mnożenia przez 100 i dzielenia. Precyzja pozostaje bez zmian, a wynik
końcowy ponownie podlega pierwotnemu kontekstowi Decimal. Usuwa to fałszywy
Overflow dla skończonych sum i procentów mieszczących się w dotychczasowym
zakresie. Nie zmieniono definicji MAE/MAPE/WAPE/bias ani wspólnej próby.

Trzy nowe testy obejmują naturalny Overflow przy syntetycznych dużych sumach,
który przed poprawką przerywał _rank mimo końcowego WAPE=50 oraz skończonego
MAPE. Potwierdzają dokładne metryki, niezmienność sum i kontekstu wywołującego,
zachowanie Overflow dla rzeczywiście zbyt dużego procentu oraz None przy
zerowych mianownikach i jawne zero_actual_periods. Lokalnie 3/3 nowe testy
i 68/68 testów test_shadow_walkforward przeszło. To testy granic arytmetyki
na syntetycznych sumach, nie wyniki modeli ani nowe dane historyczne.


## Checkpoint 2026-11-20 — gotowość historii w raporcie źródłowym JSON

Raport prepare_history_report_from_captures i CLI --format json zawiera teraz
history_audit dla dokładnie tych wierszy, które eksportuje. Używa istniejącego
audytora read-only: pokazuje kompletność par, bramki dostępności, najdłuższy
ciąg gotowych dób oraz braki do pierwszego porównania 30/60/90D. Wynik CSV
pozostaje taki sam. Podsumowanie dotyczy wyłącznie tej paczki, nie zewnętrznych
archiwów ani całego projektu.

Rozszerzony test na rzeczywistych źródłach 20.11 potwierdza 24 poprawne pary
Fix1/JWCD, jedną dobę bez problemów audytu, ciąg długości 1, brak kandydatów do
porównania i deficyt 30/60/90 dób. Test subprocess porównuje pełny JSON wraz
z audytem w obu kolejnościach pobrań PK5. Lokalnie 17/17 testów
test_shadow_source_history przeszło. Nie dopisano brakujących dat, prognoz
ani rankingu; sprawdzenie spójności metadanych nie zastępuje ich uwierzytelnienia.


## Checkpoint 2026-11-20 — wspólne obliczanie procentów scoringu i rankingu

Przeniesiono pomocnicze obliczanie procentu do shadow_scoring._percentage
i użyto go również w score_day dla MAPE/WAPE. Ranking korzysta z tej samej
funkcji. Rozszerzenie wykładnika dotyczy tylko mnożenia przez 100 i dzielenia;
precyzja oraz ograniczenie końcowego wyniku pozostają takie same.

Nowa regresja odtworzyła naturalny Overflow scoringu pełnych dób 23/24/25h
dla syntetycznych cen forecast=1E999997, actual=2E999997, mimo że końcowe
MAPE/WAPE wynoszą 50%. Po poprawce dokładne MAE=1E999997 i bias=-1E999997
oraz wszystkie liczniki okresów są poprawne. Test zachowuje wejście i kontekst
wywołującego; drugi potwierdza błąd dla rzeczywiście niemieszczącego się procentu.
Lokalnie przeszło 18/18 testów scoringu, 3/3 procentów rankingu i 68/68 walk-forward.
To graniczne testy arytmetyki, nie wyniki skuteczności ani nowe dane historyczne.
Produkcyjnych prognoz, konfiguracji i archiwów nie zmieniano.


## Checkpoint 2026-11-20 — ścisły czas dowodów treningowych przed scoringiem

Walk-forward używa teraz wspólnego parsera shadow_scoring._evidence_timestamp
przy ponownym sprawdzaniu training_timing. Wymaga pełnego czasu z sekundami,
jawną strefą i najwyżej sześcioma cyframi ułamka, bez obcinania precision.
Istniejący audyt CSV korzysta z tego samego parsera pod dotychczasową nazwą _stamp.
Reguły cutoff, modeli i ich okien pozostają bez zmian.

Nowa regresja odtworzyła błędne dopuszczenie 0.1 mikrosekundy po cutoff dla
OLS 30/60/90D i similar shape/level. Każdy model sprawdzono osobno dla czasu
dostępności treningowego Fix1 oraz publikacji, rozpoczęcia i końca pobrania JWCD:
łącznie 20 wariantów syntetycznie zmienionego training_timing. Po poprawce
wadliwa doba jest wykluczona przed scoringiem ze wskazaniem modelu, daty i pola,
a następna zachowuje identyczny pełny wynik. Historia pozostaje niezmieniona.
Lokalnie przeszło 69/69 testów walk-forward i 3/3 testy precyzji czasu audytu.
To testy dowodów treningowych na syntetycznej historii, nie nowe źródła ani ranking modeli.


## Checkpoint 2026-11-20 — rzeczywiste późne pobranie Fix1 dla 20.11

Ponowne pobranie oficjalnego URL sesji 19.11 zakończono 20.11.2026 o
04:20:41.999315 Europe/Warsaw (HTTP 200). Zachowano osobno surowy HTML gzip,
CSV z jawnymi UTC i manifest w tge_delivery_2026-11-20_late. HTML ma 424909 bajtów,
SHA-256 5cc0193cd1969f6bc447a8d6ae3837955f2f761c00ca6f8cca1d740b7c6d04e6.
CSV wszystkich 24 cen jest bajtowo identyczny z pobraniem 19.11 o 11:17:
SHA-256 e336b1d4a87d6385d62e97c0e1478fb837a33efbe81e7128753a6008e00ad72e.
H01=716.72, H24=655.39 PLN/MWh.

Nowy test porównuje parser, niezależny XPath, referencyjny CSV, hashe i przyjęcie
paczki. Lokalnie przeszedł 1/1. Nowy test PostgreSQL obejmuje obie kolejności
importu: INSERT/REPLAY, dwa niezmienne dowody, 24 ceny wskazujące pierwsze
zaakceptowane pobranie, ponowny REPLAY obu i brak kwarantanny. Ten test działa
wyłącznie na izolowanym PostgreSQL CI. To nowe rzeczywiste pobranie tej samej
sesji, nie dodatkowa doba ani dowód dostępności JWCD przed cutoff. Wcześniejsze
pliki, archiwa i produkcja pozostają zachowane.


## Checkpoint 2026-11-20 — rzeczywisty PK5 przed cutoff dla dostawy 21.11

Pobrano publiczne PSE pk5l-wp z filtrem business_date=2026-11-21: HTTP 200,
24 wiersze, publikacja 20.11 o 05:13:06.844 Europe/Warsaw, rozpoczęcie pobrania
05:14:53.205545 i zakończenie 05:14:59.091799, przed D−1 09:50. Zachowano
oryginalny JSON gzip oraz capture.json w pse_pk5_delivery_2026-11-21.
JSON ma 18624 bajty, SHA-256:
58bf3545c5c2aaec8a3c0a9355efa9bec5c36c6e67870f7e975824963b314935.

Dwa nowe testy sprawdzają pełny adapter i selekcję tej doby, publikację/czasy,
początek i koniec UTC oraz wartości JWCD z fcst_gen_unit_stor_prov.
H01=8655.00000, H24=6983.00000 MW. Obserwacje rzeczywistych dostaw 20.11 i 21.11
pozostają oddzielone w obu kolejnościach: obca doba ma WRONG_DELIVERY_DATE.
Wejście pozostaje niezmienione. Lokalnie 12/12 testów test_shadow_pk5_snapshot
przeszło. To druga rzeczywista doba kandydata JWCD; nie dodano ceny Fix1 dla
21.11, prognozy, rankingu ani okien treningowych. Późniejsze rewizje PK5 mogą
być osobnymi obserwacjami; tego pobrania nie nadpisano.


## Checkpoint 2026-11-20 — odpowiedź TGE przed publikacją dostawy 21.11

Oficjalny URL sesji 20.11 pobrany o 06:16:45.733107 Europe/Warsaw zwrócił
HTTP 200, ale tabela RDN zawierała wyłącznie 24 ceny dostawy 20.11 i zero
wierszy 21.11. Zachowano oryginalny HTML gzip i capture.json osobno w
tge_delivery_2026-11-21_prepublication, bez tworzenia referencji cen dla 21.11.
HTML: 387471 bajtów, SHA-256:
d58c035787c5db16a5b114846b4d357d5b82b743aa86082a5a1aea15a1a67975.

Nowy test sprawdza hashe, daty wszystkich godzin RDN, zgodność cen poprzedniej
doby z referencją 20.11 oraz odrzucenie dostawy 21.11 przez parser i read-only
validate_candidate. Narzędzie capture nie zapisuje częściowej paczki i podaje
żądaną/znalezioną datę. Drugi nowy test subprocess łączy rzeczywisty PK5 dla
21.11 z manifestem Fix1 20.11: oba formaty CSV/JSON zwracają kod 2 i pusty stdout.
Lokalnie przeszedł 1 test nowego pobrania oraz 18/18 testów eksportu historii.
To rzeczywisty negatywny dowód układu przed publikacją, nie nowe ceny ani prognoza.
Poprzednich dowodów i produkcji nie zmieniano.


## Checkpoint 2026-11-20 — druga rzeczywista rewizja PK5 dla dostawy 21.11

Zachowano osobno nowszy JSON gzip i capture.json w
pse_pk5_delivery_2026-11-21_second. Publikacja 20.11 o 07:03:47.124
Europe/Warsaw, początek pobrania 07:17:50.784033, koniec 07:17:57.987761,
HTTP 200, 24 wiersze, przed cutoff D−1 09:50. Surowy JSON ma 18624 bajty,
SHA-256 c4b87119b2cb2c82d1d3a9cd985d79710c8222c0108e770b4dd083f6902248eb.

Względem wcześniejszej rzeczywistej publikacji zmieniły się wszystkie 24
wartości JWCD; H01=8735.00000, H24=6970.00000 MW. Nowy test wybiera całe
nowsze pobranie w obu kolejnościach, wskazuje starsze jako
SUPERSEDED_JWCD_PUBLICATIONS, sprawdza cutoff, hashe oraz niezmienność obu
obserwacji. Lokalnie 13/13 testów test_shadow_pk5_snapshot przeszło.
To dwie rewizje jednej doby, nie dodatkowy dzień treningowy. Nie zapisano
prognozy ani ceny Fix1 21.11; wcześniejsze źródła pozostają zachowane.


## Checkpoint 2026-11-20 — jawne narzędzie walidacyjnego pobrania PK5

Dodano tools/capture_pk5_validation.py:
`python -m tools.capture_pk5_validation --day YYYY-MM-DD --output NOWY_KATALOG`.
Narzędzie wykonuje jeden jawny GET publicznego pk5l-wp z filtrem business_date.
Sprawdza zwykłą dobę 24h i cutoff przed siecią, HTTP 200 bez przekierowania,
limit 8 MiB i pełny Content-Length, a następnie istniejący adapter PK5.
Dopiero po walidacji zapisuje gzip oryginalnych bajtów i capture.json z SHA-256,
rzeczywistym początkiem/końcem pobrania oraz snapshot ID. Nie pobiera sekretów,
nie zapisuje bazy ani prognoz i nie uruchamia harmonogramów.

Zapis jest wyłączny: ponowienie nie nadpisuje dowodów, a błąd zapisu metadanych
usuwa właśnie utworzony raw, zachowując wcześniejszy capture.json. Trzy nowe
testy z emulowanym HTTP i zegarem na oryginalnych bajtach drugiego pobrania PK5
21.11 potwierdzają zgodność wszystkich metadanych i treści, brak plików przy
spóźnieniu, złym HTTP/URL, uciętej lub nadmiernej odpowiedzi i niepełnym JSON,
brak żądania przy późnym starcie, ochronę ponowienia i wycofanie raw.
Lokalnie 3/3 testy oraz uruchomienie CLI --help przeszły. W tym kroku nie
wykonano nowego pobrania źródła ani nie zmieniono produkcyjnych collectorów.


## Checkpoint 2026-11-20 — rzeczywiste uruchomienie narzędzia PK5 przed 09:50

Uruchomiono nowe CLI capture_pk5_validation dla dostawy 21.11 na publicznym
PSE. HTTP 200; publikacja 20.11 o 09:12:56.224 Europe/Warsaw, początek pobrania
09:13:37.534340, koniec 09:13:47.559972, przed cutoff 09:50. CLI samo zwalidowało
i zapisało 24 wiersze, gzip oraz capture.json ze snapshot ID w
pse_pk5_delivery_2026-11-21_third. Surowy JSON: 18624 bajty, SHA-256
4f0202160c8035e2b7d43095cf807a20bfa357ae8ad4965a466eab607209cb5a.
H01=8571.00000, H24=6846.00000 MW.

Nowy test sprawdza zgodność ID z metadanymi CLI, dokładną publikację,
chronologię, 24 wartości i wybór tego całego pobrania we wszystkich sześciu
kolejnościach trzech rzeczywistych obserwacji. Obie starsze publikacje są
wskazane jako SUPERSEDED_JWCD_PUBLICATIONS, bez zmiany wejścia.
Lokalnie 14/14 testów test_shadow_pk5_snapshot przeszło. To rzeczywiste
jednorazowe pobranie walidacyjne, nie uruchomienie produkcyjnego collectora
ani prognozy 09:50. Nadal nie dodano Fix1 dla 21.11 ani kolejnej doby treningu.


## Checkpoint 2026-11-20 — pełne etykiety 21.11 bez opublikowanych cen Fix1

Oficjalny URL sesji 20.11 pobrany o 10:19:00.593702 Europe/Warsaw zwrócił
HTTP 200 i już 24 etykiety godzin dostawy 21.11, ale wszystkie ceny Fixing I
były oznaczone '-'. Zachowano oryginalny HTML gzip i capture.json w
tge_delivery_2026-11-21_unpriced. HTML ma 258957 bajtów, SHA-256:
9e5f092b2dcebda28c1290fd248335c40dab005a5aad2203136802ee2024b9c7.
Nie utworzono referencji cen ani manifestu gotowej paczki.

Nowy test porównuje hash, liczbę bajtów i wszystkie 24 brakujące ceny,
potwierdza odrzucenie przez parser i brak plików z narzędzia capture.
Lokalnie przeszedł 1/1. Drugi test na izolowanym PostgreSQL próbuje związać
prawdziwy nieopublikowany HTML z syntetycznie przesuniętymi cenami 20.11:
sprawdza odrzucenie przed blokadą, niezmienność trzech tabel w pustej i
zapełnionej bazie oraz REPLAY prawidłowej wcześniejszej paczki.
To kolejny rzeczywisty stan strony przed cenami, a nie ceny Fix1 21.11,
prognoza ani powód zmiany istniejących archiwów.


## Checkpoint 2026-11-20 — rzeczywisty kompletny Fix1 dostawy 21.11

Narzędzie capture_tge_validation pobrało oficjalny URL sesji 20.11 z kompletem
24 cen Fixing I o 11:14:16.158611 Europe/Warsaw. Zapisano osobno oryginalny HTML
gzip, CSV z UTC i manifest w tge_delivery_2026-11-21. HTML: 280139 bajtów,
SHA-256 a2eb6068abbca961fcba56f17a9cca5f183b1d890fd0066aa7831e2109faa9e5.
SHA-256 CSV: 5c19435fcfe1e883b16b860bf2beec71a3a17f06e5cb9833595ade98097fb708.
H01=783.16, H24=552.65 PLN/MWh. Czas pobrania jest konserwatywną dostępnością
actual, nie domniemanym czasem publikacji TGE.

Trzy nowe testy sprawdzają parser vs niezależny XPath i referencję 24 cen/UTC,
połączenie rzeczywistych źródeł z PK5 21.11 pobranym o 09:13 oraz archiwizację.
Dwie sparowane doby 20/21.11 dają 48 unikalnych okresów i ciąg gotowości 2,
ale brakuje 29/59/89 dób do pierwszego porównania 30/60/90D: ranking nadal pusty.
Lokalnie dwa testy źródeł przeszły; test PostgreSQL jest przeznaczony dla CI
i sprawdza INSERT/REPLAY, 24 niezmienne ceny, oryginalny HTML i brak kwarantanny.
Nie zmieniono wcześniejszych dowodów braku cen ani produkcji. Nie wydano
prognozy i nie zastąpiono porannego raportu.


## Checkpoint 2026-11-20 — scoring kontrolny rzeczywistych źródeł 21.11

Dodano niezależny rachunek Fraction łączący etykiety okresów surowego PK5
pobranego o 09:13 z oficjalnym referencyjnym CSV Fix1 21.11. Prognoza kontrolna
to wyłącznie syntetyczny stały wzór JWCD/20, bez uczenia i bez rzeczywistego wydania.
Wynik kontrolny: MAE 209.985416666667 PLN/MWh; MAPE 34.502647436342%;
WAPE 35.376391638237%; bias -209.985416666667 PLN/MWh; 24 okresy niezerowe.

Nowy test czystego scoringu sprawdza zgodność czterech metryk z oraclem
Fraction i utrwalonymi wartościami kontrolnymi. Nowy test izolowanego PostgreSQL
sprawdza brak wyniku 1 mikrosekundę przed pobraniem actual, INSERT dokładnie
w chwili dostępności, te same metryki oraz REPLAY z referencją i bez niej:
jeden trwały wynik, niezmienione ceny i brak kwarantanny. Lokalnie przeszły
3 testy źródeł/scoringu; dwa testy PostgreSQL wymagają CI.
To walidacja mechanizmu scoringu na realnych źródłach, nie ocena skuteczności
OLS/dni podobnych ani zamiennik porannej prognozy.


## Checkpoint 2026-11-20 — kwarantanna blokuje także wcześniej zapisany scoring

Dodano regresję izolowanego PostgreSQL dla pełnego cyklu rzeczywistych źródeł
21.11: przyjęcie oryginalnego Fix1, zapis kontrolnego scoringu JWCD/20, następnie
konflikt jednej ceny H01 (+1 PLN/MWh). Konflikt jest jawnie syntetyczny:
zmienione kopie HTML/CSV przechodzą normalną walidację paczki; nie przedstawiono
ich jako kolejnej publikacji TGE i nie zmieniono oryginalnych fixture.

Test wymaga zachowania oryginalnych cen, dowodu i całego zapisanego wyniku,
utrwalenia osobnego HTML/hash referencji konfliktu oraz jednej kwarantanny.
Po konflikcie ponowny scoring jest odrzucany zarówno dla starego, jak i nowego
forecast_id, z referencją CSV i bez niej. Ponowienia obu paczek pozostają
QUARANTINE i nie zmieniają żadnej z czterech tabel; prawidłowa paczka nie usuwa
kwarantanny. Nie zmieniono kodu produkcyjnego ani reguł archiwizacji/scoringu.

Lokalnie 3 testy źródeł/scoringu przeszły; 3 testy PostgreSQL pominięto z braku
lokalnej bazy. Dodatkowo wykonano przygotowanie syntetycznego konfliktu aż do
granicy połączenia: walidacja i dokładna różnica jednego okresu przeszły.
Pełną regresję bazy uruchamia istniejący CI na izolowanym PostgreSQL 16.
To test niezmienności i blokady wyniku po konflikcie, nie nowa doba historii
ani ocena skuteczności modeli.


## Checkpoint 2026-11-20 — zgodność deklarowanego snapshot ID przy eksporcie historii

CLI shadow_source_history sprawdza teraz opcjonalne snapshot_id z capture.json
względem ID wyliczonego przez istniejący adapter PK5 z oryginalnych bajtów oraz
dokładnego początku/końca pobrania. Wcześniej deklarowane ID było pomijane.
Błędne, puste, null lub nienapisowe ID blokuje cały eksport przed stdout.
Starsze metadane bez tego pola pozostają obsługiwane; zasady publication_ts,
retrieved_at, końca pobrania i cutoff D−1 09:50 pozostają bez zmian.

Nowa regresja używa rzeczywistego pobrania PK5 21.11 o 09:13 i pełnego Fix1
tej dostawy. Sprawdza poprawne ID oraz cztery błędne wartości w obu formatach:
CSV i JSON. Poprawne wejście eksportuje 24 wiersze z identycznym ID, błędne
zwraca kod 2 i pusty stdout; oryginalne źródła pozostają niezmienione.
Lokalnie przeszło 19/19 testów test_shadow_source_history, również starsze
pobrania bez snapshot_id. Sprawdzenie wiąże deklarację z treścią, nie uwierzytelnia
niezależnie czasów HTTP. Nie dodano danych historycznych, prognoz ani wdrożenia.


## Checkpoint 2026-11-20 — wielodniowa kolekcja zweryfikowanych źródeł

Dodano czystą funkcję prepare_history_collection(days=...) przyjmującą listę
lub krotkę kompletnych paczek: kandydaci PK5, batch Fix1, raw i referencja.
Każda paczka przechodzi istniejące pełne sprawdzenie źródeł oraz selekcję
publication_ts/retrieved_at/końca pobrania względem własnego D−1 09:50.
Wynik porządkuje doby, zachowuje osobne raporty dowodów, łączy wiersze i liczy
wspólny history_audit. Duplikat dostawy lub błędna paczka odrzuca całą kolekcję.
Funkcja nie wykonuje I/O, nie zwraca częściowego wyniku i nie zmienia wejścia.

Trzy nowe testy na rzeczywistych źródłach 20/21.11 sprawdzają obie kolejności,
48 unikalnych UTC, identyczne raporty dzienne, serializację JSON, ciąg gotowości 2,
braki 29/59/89 dób do pierwszego porównania oraz przyjęcie obu dni przez
walk-forward z zerem wspólnych okresów i pustym rankingiem. Spóźniona paczka
jest odrzucana w obu kolejnościach, duplikaty i błędny kształt wejścia również;
oryginalne dane pozostają niezmienione. Lokalnie przeszło 3/3 nowych testów.
To API do składania już zweryfikowanych dób; nie dodano historii, CLI ani prognozy.
Produkcja, FROZEN i istniejące archiwa pozostają bez zmian.


## Checkpoint 2026-11-20 — jawny wielodniowy eksport CLI bez częściowych wyników

Dodano shadow_source_collection.py. Wywołanie:
`python shadow_source_collection.py --day MANIFEST_20 CAPTURE_20 [CAPTURE_20B] --day MANIFEST_21 CAPTURE_21 --format json`.
Domyślnie eksportuje CSV; JSON zachowuje raporty dobowych dowodów i wspólny
audyt. Kolejność grup nie zmienia chronologii wierszy. Dla jednej doby można
podać kilka kandydatów PK5; selekcja nadal wybiera całe pobranie po publikacji.

Wydzielono load_history_day ze starszego CLI, zachowując dotychczasowe kontrole
hashy, rozmiarów, HTTP/URL, dat, pełnych czasów, opcjonalnego snapshot_id oraz
referencji Fix1. Oba CLI używają tego samego loadera. Nowe CLI odczytuje wyłącznie
jawnie wskazane lokalne pliki i przygotowuje całą kolekcję oraz tekst wyjściowy
przed stdout. Nie czyta bazy, sekretów, sieci ani harmonogramów.

Trzy nowe testy subprocess obejmują rzeczywiste źródła 20/21.11: oba porządki,
CSV/JSON, 48 wierszy, selekcję nowszej publikacji PK5 20.11 spośród dwóch,
niezmienność źródeł i zgodność audytu. Błędny hash, snapshot_id lub poprawnie
uporządkowane pobranie po cutoff w dowolnej grupie zwracają kod 2 bez stdout.
Tak samo odrzucane są duplikaty dostawy i brak ścieżki capture. Lokalnie
przeszło 25/25 testów eksportu, w tym wszystkie 19 wcześniejszych regresji
jednodniowego CLI i 3 testy kolekcji. Nie dodano doby historii ani rankingu.
Produkcja, FROZEN i dotychczasowe archiwa pozostają bez zmian.


## Checkpoint 2026-11-20 — jawna ocena walk-forward z kolekcji źródeł

CLI shadow_source_collection otrzymało opcję
`--format json --walk-forward-at PEŁNY_CZAS_ZE_STREFĄ`.
Po pełnej walidacji kolekcji wywołuje istniejące evaluate_csv_rows na dokładnie
eksportowanych wierszach i zakresie od pierwszej do ostatniej dostawy. JSON
zawiera evaluation z jawnym evaluated_at_utc, audytem, przyjęciem CSV oraz
wynikiem istniejącego walk-forward OLS 30/60/90D, podobnych dób i mediany.
Nie dodano modelu ani zastępczych danych. Bez opcji wynik eksportu pozostaje
bez zmian; opcja z CSV jest odrzucana, aby nie zgubić raportu oceny.

Czas oceny używa wspólnego ścisłego parsera: sekundy, jawna strefa, maksymalnie
6 cyfr ułamka. Wynik budowany jest w całości przed stdout; serializacja korzysta
z dotychczasowego formatera raportów walk-forward, obsługującego Score/Decimal.

Dwie nowe regresje subprocess sprawdzają oba porządki rzeczywistych źródeł
20/21.11, normalizację +01:00 do UTC, pełną zgodność oceny z istniejącym API
i identyczny wcześniejszy eksport po usunięciu pola evaluation. Dwie doby są
przyjęte, ale 0 dni/0 okresów wspólnego scoringu, 2 pominięcia i pusty ranking:
nadal brakuje 29/59/89 dób do pierwszego porównania. CSV z opcją oraz czas bez
strefy, bez sekund lub o nadmiernej precyzji zwracają kod 2 bez częściowego
wyjścia. Lokalnie przeszło 27/27 testów eksportu i kolekcji.
Nie wydano prognozy, nie odczytano FROZEN i nie zmieniono produkcji ani archiwów.


## Checkpoint 2026-11-20 — ponowne rzeczywiste pobranie jesiennej doby 25h

Oficjalny URL sesji 24.10 pobrano ponownie 20.11.2026: HTTP 200 bez zmiany URL,
rozpoczęcie 18:17:34.502900 Europe/Warsaw, zakończenie 18:17:43.329801.
Zachowano osobno gzip oryginalnego HTML, CSV etykiet i capture.json w
`tests/fixtures/tge_delivery_2026-10-25_recaptured`. HTML ma 442277 bajtów,
SHA-256 b7dafaa12ad87c2934f5fdf6d7a1f6bf554eeb13c1b0ecf7cd55a08599c07126.
CSV SHA-256 0202bf39d6790d50a7ca76710ebecfda8bd067d92d96effd0fdf30cfc8a8c5fa.

Nowy HTML różni się bajtowo od dowodu pobranego 2.11, ale wszystkie 25 cen
Fixing I i etykiety H01/H02/H02a/H03..H24 są identyczne. Potwierdzono je przez
parser etykiet, niezależną ekstrakcję XPath i CSV. H02a=380.01,
H10=-13.46, H24=370.01 PLN/MWh; ceny ujemne nie są obcinane.

Dwa nowe testy sprawdzają hashe, kompletność i niezmienność cen między
pobraniami oraz blokadę parsera integer, standardowego przyjęcia 24h i zwykłej
referencji dla doby DST. Lokalnie 2/2 przeszły. Dowód jest TGE_LABEL_ONLY,
bez period_start_utc i bez manifestu gotowej paczki. Późne pobranie nie dowodzi
historycznej dostępności PK5 przed D−1 09:50; nie dodano go do treningu,
scoringu PostgreSQL ani rankingu. Wcześniejsze pliki i produkcja bez zmian.


## Checkpoint 2026-11-20 — rzeczywiste przekierowanie zamiast wiosennej sesji 23h

Sprawdzono oficjalny historyczny URL sesji 28.03 dla dostawy 29.03.2026.
20.11 pobranie rozpoczęto o 19:17:17.940181 Europe/Warsaw i zakończono
19:17:35.179365. Odpowiedź HTTP 200 pochodziła jednak po przekierowaniu z
https://tge.pl/ i nie zawierała tabeli RDN. To nie są ceny żądanej dostawy.
Zachowano oryginalny HTML gzip oraz metadane obu URL w osobnym katalogu
`tests/fixtures/tge_delivery_2026-03-29_redirected`, bez CSV i manifestu
przyjęcia. HTML: 257560 bajtów; SHA-256
8354293db9974600ee050478336fc809675c90fb245d149512fea52cf24e517b.

Dwa nowe testy sprawdzają hash/rozmiar, faktyczny brak tabeli i odrzucenie
niezależnej ekstrakcji. Odtworzenie zaobserwowanego statusu/końcowego URL
potwierdza odrzucenie przez _fetch_session przed odczytem body i bez retry.
Drugi test potwierdza zachowaną blokadę wiosennej konwencji etykiet oraz brak
żądań i częściowych plików przy próbie standardowego capture doby 23h.
Lokalnie 2/2 testy przeszły. Nie poszerzono obsługi parsera na podstawie
nieistniejących danych. Wiosenne etykiety i mapowanie UTC nadal niezweryfikowane;
nie dodano cen, historii treningowej, wyniku scoringu ani rankingu.
Produkcja i dotychczasowe archiwa pozostają bez zmian.


## Checkpoint 2026-11-20 — zakres celów oceny bez usuwania historii źródeł

CLI shadow_source_collection obsługuje teraz --target-from / --target-to
wymagające jawnego --walk-forward-at. Zakres ogranicza wyłącznie cele oceny;
wszystkie przyjęte wiersze i dowody źródeł pozostają w raporcie oraz historii
przekazywanej do istniejącego evaluate_csv_rows. Pominięta granica domyślnie
odpowiada pierwszej/ostatniej dostawie kolekcji. Odwrócony zakres, niepoprawna
data lub zakres bez oceny są odrzucane bez częściowego stdout.

Dwie nowe regresje subprocess na rzeczywistych danych 20/21.11 sprawdzają
obie kolejności paczek i identyczny pełny eksport poza polem evaluation.
Dla celu 21.11 pomijana jest tylko ta doba: 20.11 nadal figuruje jako 1 dzień
przyjęty do historii okna 30D, a brakujących jest 29. Ocena wyłącznie 22.11
pokazuje 1 brakującą dobę kalendarzową i pusty ranking, bez tworzenia danych
lub sztucznego skipped dla nieobecnego źródła. Pełne wyniki porównano z API
walk-forward wywołanym na wszystkich 48 wierszach i tym samym zakresie.
Lokalnie 29/29 testów eksportu/kolekcji przeszło. Dwie doby nadal nie wystarczają
do treningu wymaganych okien. Produkcja, FROZEN i archiwa pozostają bez zmian.


## Checkpoint 2026-11-20 — rzeczywisty wczesny PK5 weekendowej dostawy 22.11

Uruchomiono istniejące capture_pk5_validation dla dostawy 22.11. Publiczny
PSE pk5l-wp zwrócił HTTP 200 i komplet 24 okresów. Publikacja: 20.11 o
21:02:37.114 Europe/Warsaw; początek pobrania 21:20:32.063933, koniec
21:20:40.007491. To pobranie dzień wcześniej niż własny cutoff tej dostawy:
21.11 o 09:50 Europe/Warsaw. Zachowano oryginalny JSON gzip i capture.json
ze snapshot ID w tests/fixtures/pse_pk5_delivery_2026-11-22.
Surowy JSON: 18621 bajtów; SHA-256
ab47fe9dd17f9f13df01963097c616227f305f3578de291f8793722633ac8892.
H01 JWCD=6192.00000, H24=9701.00000 MW; zmienna wyłącznie fcst_gen_unit_stor_prov.

Dwa nowe testy sprawdzają rozmiar/hash/ID, pełne 24 wartości względem surowego
JSON, publikację, chronologię, własny cutoff oraz skrajne UTC okresów. Rzeczywiste
kandydaty dostaw 21/22.11 w obu kolejnościach wybierają wyłącznie własną dobę,
a obca ma WRONG_DELIVERY_DATE. Wejście jest niezmienione; syntetyczne przesunięcie
pobrania 22.11 o 1 mikrosekundę po jej cutoff jest odrzucane. Lokalnie 2/2 testy
przeszły. To wczesna obserwacja PK5; późniejsze rewizje mogą być nowsze.
Nie dodano Fix1 dla 22.11, sparowanej doby treningu, prognozy ani rankingu.
Produkcja, poranne wydanie i istniejące archiwa pozostają bez zmian.


## Checkpoint 2026-11-20 — atomowy wyłączny zapis eksportu kolekcji

CLI shadow_source_collection ma opcjonalne --output NOWY_PLIK. Najpierw
waliduje całą kolekcję i przygotowuje pełny CSV/JSON, następnie zapisuje plik
tymczasowy w katalogu docelowym, flush/fsync i publikuje go atomowym link.
Istniejąca ścieżka docelowa nie jest nadpisywana, a staging jest sprzątany
również przy błędzie zapisu/publikacji. Katalog docelowy musi już istnieć.
Przy --output stdout pozostaje pusty; bez opcji dotychczasowy eksport stdout
pozostaje bez zmian. Nie zmieniono archiwizacji PostgreSQL ani produkcji.

Trzy nowe testy sprawdzają bajtową zgodność zapisanych CSV/JSON na rzeczywistych
źródłach 20/21.11 z dotychczasowym stdout, odmowę ponownego zapisu i zachowanie
pliku. Nieprawidłowa kolekcja nie tworzy pliku ani nie narusza już istniejącego.
Wstrzyknięte błędy fsync/link nie zostawiają stagingu; dwóch równoczesnych
lokalnych autorów publikuje dokładnie jeden kompletny wynik, drugi otrzymuje
FileExistsError, bez pozostałych plików. Lokalnie 32/32 testy eksportu/kolekcji
przeszły. Gwarancja dotyczy atomowej publikacji bez nadpisania; nie testowano
awarii zasilania ani trwałości wpisu katalogu po takiej awarii. Nie dodano danych,
prognozy ani rankingu; produkcyjne archiwa pozostają nietknięte.


## Checkpoint 2026-11-20 — read-only zgodność cen między manifestami Fix1

Dodano shadow_manifest_audit.py: jawny audyt jednego lub wielu lokalnych
manifestów bez bazy, sieci i zapisów. Każda paczka przechodzi istniejące
load_batches, zanim powstanie raport. Dowody grupowane są po dostawie, a dokładne
powtórzenia identity/czasu/URL są liczone osobno od odrębnych pobrań i dób.
Raport zawiera oryginalne hashe/czasy/URL, liczbę unikalnych okresów dostaw,
CONSISTENT albo CONFLICT i dokładne UTC okresów z różnymi cenami.
Nie wybiera zwycięskiego pobrania ani nie zmienia kwarantanny/archiwum.
first_observed_retrieved_at_utc oznacza najwcześniejsze pobranie w podanej
próbie, nie czas publikacji TGE ani historyczną dostępność JWCD.

Trzy nowe testy: rzeczywiste Fix1 20.11, jego późne pobranie i 21.11 oraz
powtórzone wejście dają 4 wpisy, 3 odrębne dowody, 2 doby i 48 unikalnych
okresów, bez konfliktów. Kolejność nie zmienia raportu i źródła pozostają
bajtowo niezmienione. Jawnie syntetyczna zmiana H01 21.11 o +1 PLN/MWh
we własnej kopii HTML/CSV jest przyjmowana przez normalną walidację, ale audyt
wskazuje konflikt dokładnie 2026-11-20T23:00:00+00:00 i zachowuje oba dowody.
Błędny manifest w dowolnej kolejności odrzuca całe CLI bez częściowego stdout.
Lokalnie 3/3 testy przeszły. Audyt dotyczy wyłącznie wskazanych paczek;
nie dodano ceny, doby treningu, prognozy ani rankingu. Produkcja bez zmian.


## Checkpoint 2026-11-21 — odtworzony audyt całego zachowanego korpusu manifestów

Uruchomiono nowy read-only audit_manifests dla wszystkich 20 manifestów
Fix1 obecnych w commicie 40cd54cbe8abec5feceb13335a0f853dd926599d.
Zapisano pełny, odtwarzalny wynik wraz z listą ścieżek i hashem commitu źródła
w docs/validation/fix1_capture_consensus_2026-11-21.json.

Wynik: 28 odrębnych dowodów pobrania, 26 unikalnych dób i 624 okresy,
0 powtórzonych wpisów wejścia oraz 0 dób z konfliktem cen. Zakres próby
26.10–21.11; nie obejmuje manifestu dostawy 3.11, więc nie jest pełnym ciągiem
kalendarzowym. Dostawy 19/20.11 mają po dwa różne pobrania zgodnych cen.
Każda paczka przeszła kontrolę oryginalnych hashy, referencji i parsera.

Dwie nowe regresje odtwarzają cały zapisany raport, również przy odwróconej
kolejności manifestów, oraz sprawdzają hashe wszystkich plików próby przed/po.
Podwojenie listy wejścia daje 56 wpisów i 28 duplikatów, ale nadal te same
28 dowodów, 26 dób, 624 okresy i identyczne raporty dobowe. Lokalnie 2/2 testy
przeszły. To spójność zachowanych źródeł Fix1, nie 26 nowych dni operacyjnej
obserwacji ani potwierdzenie PK5 przed D−1 09:50; nie zwiększono gotowości
treningu i nie wygenerowano rankingu. Produkcja i archiwa pozostają bez zmian.


## Checkpoint 2026-11-21 — kalendarzowe luki audytu manifestów z podziałem 23/24/25h

Read-only audit_manifests i jego CLI obsługują opcjonalne start_day/end_day
oraz --start-day/--end-day. W tym trybie raport dodaje calendar_coverage:
zakres, liczbę obserwowanych/brakujących dób, zwarte missing_ranges oraz
oczekiwane i brakujące okresy osobno dla kalendarzowych dób 23/24/25h.
Brakująca granica odpowiada skrajnej dacie źródeł. Pełne dane dowodów i zgodności
cen pozostają bez zmian; bez podania granic format wcześniejszego raportu
jest identyczny, więc utrwalony checkpoint 28 pobrań pozostaje odtwarzalny.

Dwie nowe regresje sprawdzają CLI i API w obu kolejnościach źródeł. Dla próby
rzeczywistych manifestów 20/21.11 i kalendarza 25.10–21.11: 28 dób kalendarzowych,
2 obserwowane, 26 brakujących; brakuje 25 okresów doby jesiennej oraz 600 okresów
zwykłych dób. Zakres wyłącznie 29.03 pokazuje brak jednej doby 23h, bez dopisania
jej danych lub mapowania źródłowego. Błędne typy/granice API i odwrócony zakres
są odrzucane przed odczytem dowodów; CLI zwraca kod 2 bez częściowego stdout.
Lokalnie 5/5 testów audytu manifestów przeszło. Zakres dotyczy wyłącznie
podanych paczek, nie zewnętrznej bazy ani całej historii projektu.
Nie poszerzono przyjęcia źródeł DST, gotowości treningu lub produkcji.


## Checkpoint 2026-11-21 — rzeczywisty PK5 z dwoma czasami publikacji w jednej dobie

Narzędzie capture_pk5_validation pobrało kolejną obserwację dostawy 22.11:
HTTP 200, 24 okresy, początek 21.11 o 02:14:07.280190 Europe/Warsaw,
koniec 02:14:14.746482, przed własnym cutoff 09:50. Zachowano oryginalny JSON
gzip i capture.json osobno w pse_pk5_delivery_2026-11-22_second.
JSON: 18622 bajty; SHA-256
a73dd820bfd6f81b077c9f344ba16c2a47a13bab66c0f8477131df3dae33898a.

To rzeczywisty przypadek mieszanych czasów publikacji w jednym kompletnym
pobraniu: 14 okresów opublikowano o 02:12:31.438, a 10 o 02:03:06.832
Europe/Warsaw. Każdy okres zachowuje swój czas; metadata selekcji używa maksimum.
W porównaniu z pobraniem 20.11 o 21:20 zmieniły się 23 wartości JWCD;
H01=6170.00000, H24=9472.00000 MW.

Nowa regresja sprawdza hash/rozmiar/ID, oba dokładne czasy i ich liczności,
zgodność wszystkich wartości i publikacji z oryginalnym JSON. Obie kolejności
kandydatów wybierają całe nowsze pobranie, starsze jest SUPERSEDED_JWCD_PUBLICATIONS,
nie mieszając okresów. Publikacja i zakończenie pobrania przechodzą bramki
chronologii/cutoff, a wejście pozostaje niezmienione. Lokalnie 3/3 testy
PK5 22.11 przeszły. Nie dodano Fix1 22.11, sparowanej doby treningu ani prognozy.
Starszy dowód pozostaje zachowany; produkcja i FROZEN bez zmian.


## Checkpoint 2026-11-21 — ceny i dowody źródłowe przy konflikcie Fix1

Read-only audyt manifestów dodaje teraz price_conflicts wyłącznie dla dób
z rzeczywistą rozbieżnością wartości. Dla każdego konfliktowego okresu UTC
wymienia posortowane numerycznie ceny oraz dowody każdej z nich: hash raw,
hash referencji, parser, URL i czas pobrania. Nie wybiera ceny poprawnej,
nie zapisuje bazy i nie modyfikuje kwarantanny. Doby bez konfliktu zachowują
identyczny dotychczasowy raport, w tym zapisany checkpoint korpusu 28 pobrań.

Rozszerzony test jawnie syntetycznej kopii H01 21.11 sprawdza dwie ceny
783.16 / 784.16 oraz dokładne powiązanie z obiema referencjami i raw HTML,
zgodność CLI/API i niezależność od kolejności. Źródła pozostają niezmienione.
Nowa regresja używa niezmienionego rzeczywistego HTML, zmieniając jedynie
zapis 783.16 na 783.1600 we własnej kopii CSV i jej hash: dwa różne dowody
referencji nadal mają CONSISTENT i zero konfliktów. Grupowanie cen używa
wartości Decimal, a nie tekstowej reprezentacji. Lokalnie 6/6 testów audytu
manifestów przeszło. Nie znaleziono ani nie zadeklarowano nowego konfliktu
oficjalnych cen; zmiana dotyczy diagnostyki. Produkcja i archiwa bez zmian.


## Checkpoint 2026-11-21 — audyt bez kumulowania raw HTML całego korpusu

Audyt manifestów przetwarza teraz paczki kolejno i zachowuje tylko zweryfikowane
ArchiveBatch oraz liczniki. Usunięto globalną listę wszystkich par batch/raw;
surowe HTML nie są już utrzymywane przez cały audyt. load_batches nadal
waliduje całą bieżącą paczkę, a raport powstaje dopiero po poprawnym odczycie
wszystkich manifestów. Wyniki, deduplikacja, diagnostyka konfliktów i zakres
kalendarza pozostają bez zmian. Nie zmieniono kodu zapisu ani PostgreSQL.

Nowa regresja na kopii rzeczywistego HTML 21.11 zmienia jedną cenę, zachowując
prawidłowy gzip i liczbę bajtów, ale pozostawiając oryginalny hash w manifeście.
Błąd hash odrzuca całe API i CLI w obu kolejnościach z prawidłowym manifestem;
stdout pozostaje pusty, a wszystkie źródła i wadliwa kopia są niezmienione.
Lokalnie 7/7 testów audytu przeszło.

Wykonano porównanie tracemalloc na trzech rzeczywistych manifestach 20/20-late/21.11
powtórzonych po 10 razy: 30 argumentów, 3 odrębne dowody. Raporty starej i nowej
wersji są dokładnie identyczne. Zaobserwowany szczyt alokacji Pythona spadł
z 11096500 do 1777249 bajtów. To pomiar jednej lokalnej próby, nie RSS procesu
ani gwarancja stałej pamięci: paczka bieżącego manifestu i dane wynikowe nadal
zajmują pamięć. Produkcja, FROZEN i istniejące archiwa bez zmian.


## Checkpoint 2026-11-21 — opcjonalny kod zakończenia dla konfliktu cen

CLI shadow_manifest_audit obsługuje --fail-on-conflict. Z tą opcją poprawnie
zwalidowany audyt bez rozbieżności kończy się kodem 0; wykryte konflikty cen
zwracają kod 3 po wypisaniu kompletnego raportu JSON z cenami i dowodami.
Błędne/niepełne wejście nadal zwraca kod 2 i pusty stdout. Bez opcji zachowano
dotychczasowy tryb diagnostyczny, API oraz format raportu. Ułatwia to jawne
rozróżnienie konfliktu danych od błędu ich walidacji przez narzędzie wywołujące.
Nie dodano zadań, zapisów PostgreSQL ani automatycznego rozstrzygania konfliktu.

Rozszerzona regresja syntetycznej zmiany H01 21.11 potwierdza kod 3 i dokładnie
ten sam pełny raport w obu kolejnościach paczek, przy pustym stderr i bez zmian
źródeł. Nowy test dla rzeczywistych manifestów 20/20-late/21.11 i duplikatu
potwierdza kod 0 oraz zgodność raportu z API. Wadliwy manifest przed/po prawidłowym
zwraca kod 2 bez częściowego JSON również z nową opcją. Lokalnie 8/8 testów audytu
przeszło. Nie zmieniono reguł publication_ts/retrieved_at ani cutoff D−1 09:50.
Produkcja, FROZEN, istniejące archiwa i PR #2 pozostają bez zmian.


## Checkpoint 2026-11-21 — trzecia rzeczywista rewizja PK5 dostawy 22.11

Narzędzie capture_pk5_validation pobrało komplet 24 okresów: publikacja
21.11 o 06:13:06.353 Europe/Warsaw, początek pobrania 06:18:25.318220,
koniec 06:18:32.987931, HTTP 200, przed cutoff 09:50. Zachowano oryginalny
JSON gzip i capture.json w pse_pk5_delivery_2026-11-22_third.
JSON ma 18623 bajty; SHA-256
368fbb5c84305d6b7e4da4739b2b65ee68496658ec84633779bc5a90b8c05bdc.
H01 JWCD=6198.00000, H24=9553.00000 MW. Wszystkie 24 wartości zmieniły się
wobec pobrania o 02:14, a każda publikacja okresu jest teraz taka sama.

Nowa regresja sprawdza hash/rozmiar/ID, publikacje wszystkich okresów, chronologię,
cutoff i dokładne wartości surowego JSON. We wszystkich sześciu kolejnościach
trzech rzeczywistych obserwacji selekcja wybiera całe trzecie pobranie, obie
starsze publikacje są SUPERSEDED_JWCD_PUBLICATIONS, bez mieszania okresów
ani zmiany wejścia. Lokalnie 4/4 testy PK5 22.11 przeszły.
To kolejna rewizja jednej doby, nie nowa doba treningu. Nie dodano Fix1 22.11,
nie wydano prognozy i nie zmieniono produkcji, FROZEN ani starszych dowodów.


## Checkpoint 2026-11-21 — ograniczone ponowienia otwarcia żądania PK5 przed cutoff

Narzędzie capture_pk5_validation ponawia teraz wyłącznie przejściowe błędy
urlopen: timeout połączenia oraz HTTP 429/500/502/503/504. Maksymalnie 3 próby;
podstawowe oczekiwanie 1 i 2 sekundy, Retry-After w sekundach respektowane
do limitu 5 sekund na oczekiwanie. Dłuższy lub nieobsługiwany nagłówek daty
nie powoduje ponowienia. HTTPError jest zamykany. Stałe błędy, przekierowania,
niepełne body, błędny JSON i niezgodność dowodów nie są ponawiane.

Przed oczekiwaniem sprawdzane jest, czy następna próba zmieści się przed
D−1 09:50 Europe/Warsaw; przed jej otwarciem cutoff jest sprawdzany ponownie.
Metadane zachowują konserwatywny początek przed pierwszą próbą oraz rzeczywisty
koniec poprawnego odczytu. Istniejąca końcowa walidacja publikacji i pobrania
pozostaje obowiązkowa; pliki powstają dopiero po niej. Nie zmieniono collectora
produkcyjnego ani harmonogramu.

Trzy nowe testy na zapisanych oryginalnych bajtach PK5 21.11 z emulowanym HTTP
obejmują 503 → timeout → sukces, dokładne czasy i treść zapisanych dowodów,
zamknięcie błędu HTTP, limit prób i odmowę długiego Retry-After/DNS/HTTP400.
Sprawdzono brak następnego żądania, gdy planowane oczekiwanie lub rzeczywiste
wybudzenie przekroczy cutoff, bez plików dowodów. Dotychczasowe testy nadal
potwierdzają odrzucenie niepełnego body/JSON/URL bez retry oraz ochronę istniejących
plików. Lokalnie 6/6 testów przeszło. Nie wykonano nowego pobrania sieciowego,
nie wydano prognozy i nie zmieniono produkcji, FROZEN ani archiwów.


## Checkpoint 2026-11-21 — rzeczywiste pobranie PK5 nowym narzędziem z retry

Uruchomiono aktualne capture_pk5_validation po dodaniu ograniczonych ponowień.
Publiczny PSE zwrócił HTTP 200 i 24 okresy dostawy 22.11: publikacja 21.11
08:02:42.387 Europe/Warsaw, początek pobrania 08:14:34.192048,
koniec 08:14:41.928655, przed cutoff 09:50. Zapisano osobno JSON gzip i
capture.json w pse_pk5_delivery_2026-11-22_fourth. To poprawny przebieg live,
nie dowód wystąpienia przejściowego błędu sieciowego podczas tego pobrania.
JSON: 18621 bajtów; SHA-256
a34eb8ec73462006cc7c43e509de77c685605b3c4ea82307cb06df466ebe398f.
H01 JWCD=6326.00000, H24=9744.00000 MW. Wszystkie 24 wartości różnią się od
poprzedniego pobrania o 06:18.

Nowa regresja sprawdza hash/rozmiar/ID, 24 publikacje i wartości surowego JSON,
chronologię i cutoff oraz wybór całego czwartego pobrania we wszystkich 24
kolejnościach czterech zachowanych rzeczywistych obserwacji. Wszystkie starsze
są SUPERSEDED_JWCD_PUBLICATIONS; brak mieszania okresów i zmian wejścia.
Lokalnie 5/5 testów PK5 22.11 przeszło. Nie dodano Fix1 22.11, doby treningu,
prognozy ani rankingu. Starsze dowody, produkcja, FROZEN i harmonogramy bez zmian.


## Checkpoint 2026-11-21 — ścisła składnia Retry-After w pobieraniu PK5

Narzędzie capture_pk5_validation akceptuje teraz Retry-After wyłącznie jako
nieujemne sekundy zapisane cyframi ASCII (z dopuszczalnym zewnętrznym białym
znakiem nagłówka). Wcześniejsze int() dopuszczało również znak liczby,
podkreślenia i cyfry Unicode. Takie niepoprawne nagłówki kończą teraz żądanie
bez sleep, następnego otwarcia i plików dowodów. Limit 5 sekund, maksymalnie
3 próby oraz oba sprawdzenia cutoff D−1 09:50 pozostają obowiązkowe.

Dwie nowe regresje z emulowanym HTTP i zachowanymi oryginalnymi bajtami PK5
21.11 obejmują sześć niepoprawnych zapisów oraz poprawne 0 / 2 / 005 sekund:
minimalne oczekiwanie 1 s, rzeczywiste oczekiwanie 2 i 5 s, dwa otwarcia,
niezmienione konserwatywne retrieved_at i koniec odczytu, dokładne zapisane raw.
Lokalnie 8/8 testów narzędzia przeszło. Nie wykonano nowego pobrania live;
nie dodano nowej doby treningu ani prognozy. Produkcja, FROZEN, archiwa,
harmonogramy i PR #2 pozostają bez zmian.


## Checkpoint 2026-11-21 — odczyt dowodów PK5 niezależnie od obecności Fix1

Wydzielono load_pk5_capture(path, day=...) ze wspólnego loadera historii.
Pozwala odczytać i zweryfikować zachowane PK5 przed pojawieniem się cen Fix1
tej samej doby. load_history_day korzysta z tej samej funkcji; zachowano
kontrakt paczki wejściowej i reguły eksportu po połączeniu źródeł.

Loader wymaga jawnej daty, lokalnej ścieżki, ograniczonego rozmiaru metadata/raw,
HTTP 200, zgodnego URL, 24 wierszy, daty, liczby bajtów, hash i tożsamości
snapshot, jeśli zadeklarowano ją w metadata. Walidacja oryginalnego JSON,
publikacji, początku/końca pobrania i własnego cutoff D−1 09:50 odbywa się
zawsze, również dla starszych metadata bez snapshot_id. Nie ma odczytu
sieci, bazy, sekretów ani zapisu. Spójność dowodów nie uwierzytelnia niezależnie
historycznych czasów zadeklarowanych przez dostawcę paczki.

Trzy nowe testy przeszły lokalnie (3/3). Cztery rzeczywiste obserwacje dostawy
22.11 przechodzą niezależnie od manifestu Fix1; obie kolejności wybierają
całe czwarte pobranie. Testy starszego formatu bez ID odrzucają pobranie po
cutoff i zmieniony hash. Błędne ID, data, status HTTP, URL, liczba wierszy,
rozmiar i wyjście ścieżki poza katalog są odrzucane bez zmian plików.
Błędny typ daty jest odrzucany przed otwarciem pliku. Nie dodano Fix1 22.11,
nowych obserwacji live, doby treningowej ani rankingu. Produkcja, FROZEN,
istniejące archiwa, harmonogramy i PR #2 bez zmian.


Pełne CI pierwszej wersji wykonało 566 testów i wykazało dwa niepowodzenia
podtestów CSV/JSON wyłącznie przez zmianę treści komunikatu niezgodnej daty.
Przywrócono dotychczasowy komunikat „PK5 capture delivery differs from Fixing I”,
zachowując istniejący interfejs diagnostyczny; testów eksportu nie zmieniono.


## Checkpoint 2026-11-21 — rzeczywisty Fix1 dostawy 22.11 połączony z PK5

Publiczna sesja TGE z 21.11 zwróciła HTTP 200 i komplet 24 cen Fixing I
na 22.11. Odczyt zakończono 21.11 o 11:19:39.063666 Europe/Warsaw.
Zachowano oryginalny HTML w gzip (mtime=0), CSV referencji XPath z tego
samego HTML i manifest w tests/fixtures/tge_delivery_2026-11-22.
Nie jest to niezależny eksport oficjalny; XPath i parser porównują ten sam raw.
HTML: 280499 bajtów, SHA-256
6435b1a6171a4c65bf04a3fa6aaf944e5c492651869d6146c645a2703a63291b.
CSV SHA-256:
f8fa69544585150148c84cf9114afb16faf5246c6062ac424f91a5ee7c1b8847.
H01=356.76, H24=686.52 PLN/MWh. Wszystkie 24 etykiety i ceny parsera
zgadzają się z XPath, CSV i jawną siatką UTC standardowej doby.

Nowe regresje łączą rzeczywisty Fix1 z czterema zachowanymi obserwacjami PK5
22.11. Obie kolejności wejścia dają identyczny raport i wybierają całe
czwarte pobranie: publikacja 08:02:42.387, początek 08:14:34.192048,
koniec 08:14:41.928655 Europe/Warsaw, przed własnym D−1 09:50.
Każdy okres zachowuje publikację i oba czasy pobrania; trzy starsze
obserwacje są SUPERSEDED_JWCD_PUBLICATIONS. H01 JWCD=6326.00000,
H24=9744.00000 MW. Dostępność Fix1 przyjęto dopiero od końca tego
rzeczywistego pobrania, bez cofania czasu do publikacji lub cutoff.

Lokalnie 3/3 nowe testy przeszły. Ta paczka wnosi jedną rzeczywistą
sparowaną dobę (24 okresy); sama nie tworzy okien treningu 30/60/90D.
Walk-forward przed i w chwili dostępności Fix1 nadal ma zero wspólnych
okresów i pusty ranking dla tej jedno-dobowej próbki. Nie wydano prognozy
ani nie zmieniono produkcji, FROZEN, starszych archiwów czy PR #2.
Historyczny zamrożony raport korpusu pozostawiono bez zmian; nowa paczka
może być jawnie dodana w kolejnym audycie.


## Checkpoint 2026-11-21 — atomowość i kwarantanna rzeczywistej paczki Fix1 22.11

Dodano tests/test_tge_november22_archive.py dla zachowanego oryginalnego HTML
i referencji dostawy 22.11. Zmiana dotyczy wyłącznie testów; adapter archiwum,
produkcja, FROZEN, konfiguracja Railway i istniejące dowody pozostają bez zmian.

Pierwszy test wymusza CheckViolation dokładnie na ostatnim okresie UTC
(22.11 22:00Z) w izolowanej tabeli cen. Sprawdza brak cen, paczek i kwarantanny
po błędzie transakcji. Po usunięciu testowego ograniczenia ponowienie ma dać
INSERT całych 24 okresów z oryginalnym HTML/hash/czasem pobrania, a następne
wywołanie REPLAY z identycznym stanem wszystkich trzech tabel.

Drugi test tworzy wyłącznie w pamięci jawnie syntetyczną zmianę H01
356.76 → 357.76 wraz z poprawnym raw i hashem referencji. Nie jest to
oficjalna korekta TGE i nie zmienia fixture. Sprawdza QUARANTINE, zachowanie
oryginalnych 24 cen i starej paczki, zapis dowodu konfliktu oraz trwałość
kwarantanny i identyczny stan przy ponowieniach obu paczek.

Lokalnie zweryfikowano przygotowanie rzeczywistej paczki i syntetycznej kopii:
24 okresy, różnica +1 tylko w H01, pozostałe 23 identyczne. PostgreSQL nie jest
dostępny lokalnie; dwa testy SQL zostały tam jawnie pominięte, a ich wykonanie
należy do istniejącego CI PostgreSQL 16 z osobną bazą fix1_shadow_test na loopback.
Nie wykorzystano sekretów ani bazy produkcyjnej. Nie dodano prognozy, score,
rankingu, pobrania sieciowego ani zadania automatycznego.


## Checkpoint 2026-11-21 — kontrolny scoring rzeczywistych źródeł 22.11

Dodano tests/test_tge_november22_scores.py. Jawnie syntetyczny wektor JWCD/20
korzysta wyłącznie z czwartego zachowanego PK5 dostawy 22.11, którego publikacja
i oba czasy pobrania poprzedzają D−1 09:50 Europe/Warsaw. Nie jest to
wytrenowany model ani wydana prognoza. Ceny rzeczywiste pochodzą z zachowanego
HTML/CSV Fix1 22.11; ich dostępność zaczyna się od pobrania 11:19:39.063666.

Niezależny rachunek Fraction łączy oryginalne etykiety PSE i CSV TGE
bez użycia wyniku score_day. Test sprawdza wszystkie cztery metryki do 12
miejsc dziesiętnych: MAE=195.941666666667 PLN/MWh,
bias=-195.941666666667 PLN/MWh, MAPE=28.062222694008%,
WAPE=31.997332761782%. Jest 24 okresów, wszystkie ceny rzeczywiste niezerowe.
Te liczby mierzą kontrolny wektor syntetyczny, nie skuteczność OLS lub produkcji.

Test integracyjny archiwizuje rzeczywistą paczkę wyłącznie w izolowanej bazie,
odrzuca scoring mikrosekundę przed dostępnością Fix1 i wymaga pustej tabeli
wyników. W chwili dostępności oczekuje INSERT jednego wyniku zgodnego z oracle,
następnie REPLAY z referencją oraz bez ponownego jej dostarczenia. Sprawdza
niezmieniony zapis wyniku, dokładne ceny archiwalne i brak kwarantanny.

Lokalny test czterech metryk przeszedł (1/1); SQL lokalnie jawnie pominięto
z powodu braku PostgreSQL, do wykonania w istniejącym CI PostgreSQL 16.
Nie zmieniono adapterów, produkcji JWCD 90D, FROZEN, Railway, archiwów,
PR #2 ani harmonogramów; nie dodano modeli lub pobrania sieciowego.


## Checkpoint 2026-11-21 — odtwarzalny audyt trzech rzeczywistych dób PK5/Fix1

Zapisano docs/validation/paired_source_audit_2026-11-22.json z jawną listą
paczek i source_commit 82b8d19823d9156433f2366df461d9c361eedbc1.
Zakres: dostawy 20/21/22.11, 72 unikalne okresy UTC, trzy kompletne pary,
trzy doby model_ready w samym audycie źródeł. Dla 20.11 użyto PK5 second,
dla 21.11 third, dla 22.11 porównano wszystkie cztery obserwacje i wybrano
całe fourth. Raport zachowuje hashe Fix1, referencje, czasy, cutoff,
wybrane ID oraz odrzucone rewizje PK5. Nie zastępuje wcześniejszych raportów.

Read-only walk-forward wykonano jawnie na cel 22.11 z oceną w chwili
pobrania Fix1: 21.11 11:19:39.063666 Europe/Warsaw. Wcześniejsze dwie doby
pozostają w historii treningowej; ich Fix1 jest dostępny przed cutoff celu.
Brakuje 28/58/88 wcześniejszych dni dla okien 30/60/90D; brak dopuszczonego
dnia porównania, wspólnych okresów i rankingu. model_ready oznacza poprawność
wierszy, nie gotowość okien treningu. Nie dopisano cen ani brakujących dat.

Dwa nowe testy przeszły lokalnie (2/2). Pełny zapisany raport odtwarza się
we wszystkich sześciu kolejnościach trzech paczek; hashe wszystkich plików
źródłowych pozostają identyczne. CLI i API dają identyczny pełny wynik
dla obu kolejności wejścia, normalizując czas Europe/Warsaw do UTC.
Zakres celu jest jednodniowy, ale eksport nadal zawiera całe 72 wiersze.
Nie odczytywano PostgreSQL ani sieci; produkcja JWCD 90D, FROZEN,
starsze archiwa, PR #2 i harmonogramy pozostają bez zmian.


## Checkpoint 2026-11-21 — uszkodzone gzip w read-only audycie manifestów

Rozszerzono testy audytu o dwa jawnie uszkodzone warianty kopii rzeczywistego
HTML 21.11: gzip ucięty do nagłówka oraz nieprawidłowy strumień DEFLATE
z zachowanym nagłówkiem/trailerem. To test odporności dowodów wejściowych,
nie nowa obserwacja TGE i nie zmiana ceny w archiwum.

Walidacja potwierdziła, że _read_raw_evidence już normalizuje EOFError i
zlib.error do ValueError('Invalid gzip HTML evidence'). Nowa regresja sprawdza
również dokładny typ wyjątku źródłowego w __cause__. Nie wprowadzono zbędnej
zmiany kodu wykonawczego. Dla obu uszkodzeń oraz obu kolejności z prawidłowym
manifestem CLI z --fail-on-conflict zwraca kod 2, pusty stdout i diagnostykę
bez traceback. Nie powstaje częściowy raport, także gdy poprawna paczka
występuje pierwsza. Wszystkie bajty oryginalnych źródeł oraz uszkodzonej
kopii pozostają identyczne po audycie.

Lokalnie 9/9 testów audytu manifestów przeszło. Zapis obejmuje wyłącznie
test i checkpoint. Nie użyto sieci ani PostgreSQL, nie zmieniono parsera,
archiwów, produkcji JWCD 90D, FROZEN, Railway, PR #2 ani harmonogramów.


## Checkpoint 2026-11-22 — kontrolowane błędy wejściowego CSV walk-forward

CLI shadow_walkforward_csv obejmuje teraz odczyt wszystkich CSV, ocenę i
serializację JSON wspólną obsługą OSError, ValueError i csv.Error. Błędy
struktury CSV, brak pliku oraz nieprawidłowy UTF-8 zwracają kod 2 i zwięzłą
diagnostykę argparse bez traceback. Cały wynik powstaje przed pierwszym
zapisem stdout; wadliwy późniejszy plik nie udostępnia częściowego raportu.
Wcześniej te błędy odczytu dawały nieobsłużony wyjątek i kod 1.

Dodano tests/test_walkforward_csv_cli_input_errors.py. Pięć przypadków
(duplikat kolumn, zła liczba pól, niedomknięty cudzysłów, błędne UTF-8,
brak pliku) sprawdzono przed i po prawidłowym rzeczywistym CSV Fix1 22.11.
Regresja wymaga kodu 2, pustego stdout, diagnostyki bez traceback i
niezmienionych źródeł. Poprawny CSV bez pełnego pochodzenia JWCD nadal
kończy się kodem 0 z pełnym audytem, zero dopuszczonych dób i pustym rankingiem,
dokładnie zgodnym z API; nie utożsamiono niegotowości modelu z błędem pliku.

Lokalnie 2/2 nowe testy przeszły. Nie zmieniono obliczeń OLS, selekcji PK5,
scoringu, bramek publication_ts/retrieved_at ani D−1 09:50 Europe/Warsaw.
Odczyt offline FROZEN i dane archiwalne pozostają bez zmian. Brak zapisów
PostgreSQL, pobrań live, zmian produkcji lub Railway i zmian PR #2/harmonogramów.


## Checkpoint 2026-11-22 — rzeczywisty wczesny PK5 dostawy 24.11

Narzędzie capture_pk5_validation pobrało z oficjalnego filtrowanego endpointu
PSE 24 okresy dostawy 24.11, HTTP 200 bez zmiany URL. Publikacja wszystkich
okresów: 22.11 22:05:07.376 Europe/Warsaw; początek pobrania
22:12:48.103863, koniec 22:12:55.417751. Własny cutoff to 23.11 09:50
Europe/Warsaw (08:50Z). Nie próbowano zastępować tej doby danymi 23.11.

Zachowano oryginalny JSON gzip (mtime=0) i capture.json w
tests/fixtures/pse_pk5_delivery_2026-11-24. Rozmiar raw: 18663 bajty,
SHA-256 f3a18364f4a41446dc67b163c3b258c5ce7665dd43ede9f0f705cc7ed88b55c5.
snapshot_id:
pk5-capture-sha256:7b073cbe000adecf5232208a45d48bc1430e17ca11f7d038e501819967e19e10.
H01 JWCD=8615.00000, H24=12155.00000 MW.

Dwa nowe testy przeszły lokalnie (2/2): dokładne hashe/rozmiar/ID i czasy,
24 wartości JWCD zgodne z raw, kompletna siatka UTC, 24 identyczne publikacje
oraz poprawna chronologia przed własnym cutoff. Drugi test odrzuca użycie
tej obserwacji dla dostawy 23.11 jako WRONG_DELIVERY_DATE i syntetyczne
przekroczenie początku/końca pobrania ponad własny cutoff. Wejście pozostaje
niezmienione, a oryginalna obserwacja nadal przechodzi selekcję.

To wczesne PK5, nie sparowana doba treningu: brak Fix1 24.11, brak nowej
prognozy, score lub rankingu. Nie zmieniono produkcji JWCD 90D, FROZEN,
Railway, istniejących archiwów, PR #2 ani harmonogramów.


## Checkpoint 2026-11-22 — osobny read-only audyt zapisanych obserwacji PK5

Dodano shadow_pk5_audit.py: jawny CLI --day YYYY-MM-DD CAPTURE.json [...]
oraz audit_pk5_captures(paths, day=...). Korzysta ze wspólnego loadera
dowodów PK5 i dotychczasowej selekcji całych obserwacji. Nie wymaga Fix1,
nie czyta sieci lub bazy i niczego nie zapisuje. Najpierw waliduje wszystkie
oryginalne paczki, dopiero potem tworzy kompletny JSON.

Raport zawiera własny cutoff D−1 09:50 Europe/Warsaw w UTC, wybrane ID,
hash raw i URL każdego kandydata, początek/koniec pobrania, liczności
czasów publikacji wszystkich okresów, odrzucone obserwacje z powodami oraz
24 wybrane wiersze UTC/JWCD/publikacja. Nie deklaruje gotowości treningu.
Brak zwycięzcy (np. duplikat ID) jest pełną diagnostyką z pustymi wybranymi
wierszami i kodem 0; nieprawidłowy lub spóźniony dowód zwraca kod 2,
pusty stdout i diagnostykę bez traceback, bez częściowego wyboru.

Lokalnie 3/3 nowe testy przeszły. Na czterech rzeczywistych rewizjach 22.11
wszystkie 24 kolejności dają identyczny raport i wybór fourth; zachowano
mieszane publikacje second (10+14 okresów). API i CLI są zgodne w obu
kolejnościach. Wczesne PK5 24.11 przechodzi bez Fix1, a jego duplikat
daje MISSING_OR_DUPLICATE_SNAPSHOT_ID bez wyboru. Wadliwy JSON, błędny hash
i koniec pobrania po cutoff zatrzymują cały audyt w obu kolejnościach.
Hashe źródeł oraz bajty wadliwych kopii pozostają niezmienione.

Nie zmieniono historycznych checkpointów, produkcji JWCD 90D, FROZEN,
archiwów PostgreSQL, Railway, PR #2 ani harmonogramów. Nie wydano prognozy
i nie dodano nowej obserwacji live ani doby treningowej.


## Checkpoint 2026-11-23 — druga rzeczywista rewizja PK5 dostawy 24.11

Publiczny PSE zwrócił HTTP 200 i komplet 24 okresów dostawy 24.11.
Publikacja wszystkich okresów: 23.11 00:14:20.888 Europe/Warsaw
(22.11 23:14:20.888Z). Pobranie rozpoczęto 00:16:29.078131 i zakończono
00:16:38.369227, przed własnym cutoff 23.11 09:50. Oryginalny JSON gzip
i capture.json zapisano osobno w pse_pk5_delivery_2026-11-24_second.

Raw: 18661 bajtów; SHA-256
ee1a8d8ff8066f343265285f2ba1fdc087a6d04369a020e0284e38dac1b98699.
snapshot_id:
pk5-capture-sha256:f19185d51f1e25ddfbde34e69fd3edef88cbb1b3db277ddf6654ac41e3863ad1.
H01 JWCD=8522.00000, H24=12169.00000 MW; wobec obserwacji 22.11 22:12
zmieniły się 23 wartości. Nie nadpisano wcześniejszych bajtów ani metadanych.

Nowa regresja potwierdza hash/rozmiar/ID, 24 publikacje, dokładne czasy
i chronologię/cutoff. Obie kolejności wybierają całe drugie pobranie,
wszystkie wartości zgadzają się z raw, a wcześniejsza obserwacja jest
SUPERSEDED_JWCD_PUBLICATIONS. Wejścia pozostają niezmienione, bez mieszania
okresów rewizji. Lokalnie 3/3 testy PK5 24.11 przeszły.

Nie dodano Fix1 24.11, sparowanej doby treningu, prognozy lub rankingu.
Produkcja JWCD 90D, FROZEN, Railway, starsze archiwa, PR #2 i harmonogramy
pozostają bez zmian.


## Checkpoint 2026-11-23 — opcjonalny wymagany wybór w audycie PK5

CLI shadow_pk5_audit obsługuje --require-selection. Po pełnej walidacji
i utworzeniu kompletnego JSON zwraca kod 3, gdy istniejąca selekcja nie
może wskazać całej obserwacji (np. duplikat ID lub konflikt). Udany wybór
zwraca 0, także jeśli raport wymienia starsze, prawidłowo zastąpione rewizje.
Wadliwy dowód nadal zwraca 2 i pusty stdout. Bez opcji zachowano dotychczasowy
tryb diagnostyczny, kody i identyczny JSON; API oraz bramki selekcji bez zmian.

Dwie nowe regresje sprawdzają kod 0 dla czterech rzeczywistych rewizji 22.11,
kod 3 i identyczny pełny raport przy duplikacie oraz kod 2 bez raportu przy
brakującym pliku. Drugi test tworzy wyłącznie w katalogu tymczasowym
syntetyczne JWCD H01 +1 z raw PK5 24.11, z aktualnym hashem/rozmiarem
i ponownie wyliczoną przez loader tożsamością. Czasy publikacji i pobrania
pozostają identyczne: selekcja zwraca CONFLICTING_LATEST_SNAPSHOTS, bez
wybranych wierszy. W obu kolejnościach --require-selection zwraca kod 3
i pełny raport zgodny z API; oryginalne źródło i syntetyczna kopia pozostają
niezmienione. Nie jest to nowa oficjalna rewizja ani kwarantanna PostgreSQL.

Lokalnie 5/5 testów audytu PK5 przeszło. Nie zmieniono reguł publication_ts,
retrieved_at, końca pobrania ani cutoff D−1 09:50 Europe/Warsaw. Brak nowych
pobrań live, zapisów bazodanowych, prognoz lub rankingu. Produkcja JWCD 90D,
FROZEN, Railway, istniejące archiwa, PR #2 i harmonogramy pozostają bez zmian.


## Checkpoint 2026-11-23 — trzecia rzeczywista rewizja PK5 dostawy 24.11

Oficjalny PSE zwrócił HTTP 200 i komplet 24 okresów dostawy 24.11.
Publikacja wszystkich okresów: 23.11 02:13:27.462 Europe/Warsaw.
Początek pobrania: 02:18:59.865233, koniec: 02:19:09.192381, przed
własnym cutoff 23.11 09:50. Oryginalny JSON gzip (mtime=0) i capture.json
zapisano osobno w pse_pk5_delivery_2026-11-24_third, bez zmian starszych dowodów.
Raw ma 18662 bajty, SHA-256:
8b585dc921d36ff5cf1acda0f3e0163d754161f8fba6248eae2657dbf6c37e7d.
snapshot_id:
pk5-capture-sha256:82207eb47c997127091073af89607944eb67dfffd8e0f97c914c4d983530374a.
H01 JWCD=8421.00000, H24=12057.00000 MW; wszystkie 24 wartości zmieniły
się względem drugiego pobrania o 00:16.

Nowa regresja sprawdza rozmiar/hash/ID, metadata HTTP/24 okresy, wszystkie
publikacje, dokładne czasy i chronologię/cutoff. We wszystkich sześciu
kolejnościach trzech rzeczywistych obserwacji selekcja wybiera całe trzecie
pobranie, a obie starsze są SUPERSEDED_JWCD_PUBLICATIONS. Wszystkie wartości
są zgodne z raw; nie miesza się okresów rewizji i nie zmienia wejścia.
Lokalnie 4/4 testy PK5 24.11 przeszły.

To kolejna obserwacja PK5 jednej doby, nie nowa para PK5/Fix1. Nie dodano
Fix1 24.11, okien treningu, prognozy, score ani rankingu. Produkcja JWCD 90D,
FROZEN, Railway, istniejące archiwa, PR #2 i harmonogramy pozostają bez zmian.


## Checkpoint 2026-11-23 — okresy różniące rewizje PK5 od wybranej obserwacji

Read-only audyt PK5 dodaje revision_differences_from_selected. Dla każdego
kandydata wymienia ID, liczbę changed_periods oraz posortowaną listę
changed_periods_utc, porównując wartości JWCD z całą wybraną obserwacją.
Porównanie jest liczbowe (Decimal), bez obliczania modelu, uśredniania lub
mieszania okresów. Wybrana obserwacja ma zero różnic względem siebie.
Przy braku zwycięzcy, również duplikacie lub konflikcie, pole ma null:
nie deklaruje zera zmian i nie wyznacza arbitralnej referencji.

Nowa regresja korzysta z oryginalnych JSON trzech obserwacji PK5 24.11.
Niezależnie zestawia ich wartości z siatką UTC i sprawdza dokładne listy
okresów: 23 zmiany pierwszej do drugiej oraz 24 drugiej do trzeciej.
Wszystkie sześć kolejności trzech paczek daje identyczny pełny raport;
CLI z --require-selection zgadza się z API. Hashe i bajty źródeł pozostają
niezmienione. Rozszerzono też kontrole duplikatu i syntetycznego konfliktu
o null zamiast pozornego wyniku porównania.

Lokalnie 6/6 testów audytu przeszło. Reguły selekcji, publikacji, początku
i końca pobrania oraz cutoff D−1 09:50 Europe/Warsaw pozostają bez zmian.
Nie wykonano nowego pobrania live, zapisu bazy, prognozy ani rankingu.
Produkcja JWCD 90D, FROZEN, Railway, istniejące archiwa, PR #2 i harmonogramy
pozostają bez zmian.


## Checkpoint 2026-11-23 — kolekcja źródeł bez kumulacji raw wszystkich dób

Dodano load_history_collection(groups), który wczytuje i waliduje jedną
paczkę PK5/Fix1 naraz, zachowując jedynie przygotowane raporty. Po walidacji
bieżącej doby zwalnia jej paczkę raw przed odczytem następnej. CLI
shadow_source_collection korzysta z nowego loadera zamiast wcześniejszej
listy wszystkich paczek z oryginalnym HTML/JSON w pamięci.

prepare_history_collection zachowuje dotychczasowy kontrakt list/tuple
gotowych paczek. Oba wejścia współdzielą końcową kontrolę duplikatów dób,
sortowanie, łączenie wierszy i audyt. Wynik pozostaje kompletny przed
jakimkolwiek stdout lub atomowym eksportem; nie zmieniono formatu raportu,
doboru rewizji, dostępności publikacji/pobrania ani cutoff D−1 09:50.

Lokalnie 3/3 testy checkpointu trzech dób przeszły. We wszystkich sześciu
kolejnościach paczek nowy loader daje dokładnie taki sam pełny raport jak
dotychczasowe API i odtwarza niezmieniony zapisany checkpoint 72 okresów.
CLI nadal zachowuje wcześniejsze wiersze treningowe przy ograniczeniu celu.
Nowy test odrzuca puste i błędne grupy ścieżek przed otwarciem źródeł.
Hashe wszystkich zapisanych źródeł pozostają niezmienione.

Po rozgrzaniu obu ścieżek wykonano jedną lokalną próbę tracemalloc na
rzeczywistych paczkach 20/21/22.11: szczyt śledzonych alokacji Pythona
wyniósł 17840896 bajtów dla listy wszystkich paczek oraz 17300151 dla
odczytu doba po dobie. SHA-256 znormalizowanych JSON obu pełnych raportów
jest identyczny: 7cc8197a1e81982f1ed97b518c931f64725314d6fc120f18e6bd8efa19193054.
To pomiar jednej próby, nie RSS ani gwarancja stałej pamięci: bieżąca
doba, parser i raporty wynikowe nadal wymagają pamięci.

Nie wykonano pobrań live lub zapisów PostgreSQL. Produkcja JWCD 90D,
FROZEN, Railway, istniejące archiwa, PR #2 i harmonogramy pozostają bez zmian.


## Checkpoint 2026-11-23 — czwarta rzeczywista rewizja PK5 dostawy 24.11

Pobrano komplet 24 okresów PK5 dostawy 24.11 z oficjalnego endpointu,
HTTP 200 bez zmiany URL. Publikacja wszystkich okresów: 23.11
05:13:37.112 Europe/Warsaw. Początek pobrania: 05:16:33.099925,
koniec: 05:16:40.125791, przed własnym cutoff 09:50. Oryginalny JSON gzip
i capture.json zapisano osobno w pse_pk5_delivery_2026-11-24_fourth.
Raw ma 18662 bajty, SHA-256:
b52e3be34a8134c6d138e1678a9a1c8e06b3b1534894fc4b760f7249f93262a7.
snapshot_id:
pk5-capture-sha256:84fc58e86395342b9d10855b5a36f38616e3ddec5844907048887642056ab498.
H01 JWCD=8396.00000, H24=12055.00000 MW. Wobec trzeciego pobrania
o 02:19 zmieniły się 23 wartości.

Nowa regresja sprawdza dokładny hash, rozmiar, ID, metadata HTTP/24 okresy,
publikacje, czasy i chronologię przed cutoff. Wszystkie 24 kolejności
czterech zachowanych obserwacji wybierają całe czwarte pobranie, trzy starsze
są SUPERSEDED_JWCD_PUBLICATIONS. Wartości wybranego wektora zgadzają się
z oryginalnym JSON; nie miesza się okresów ani nie zmienia wejścia.
Lokalnie 5/5 testów PK5 24.11 przeszło.

Nie nadpisano starszych dowodów, nie dodano Fix1 24.11 ani sparowanej doby
treningowej. Nie wydano prognozy lub rankingu i nie zmieniono produkcji
JWCD 90D, FROZEN, Railway, archiwów, PR #2 ani harmonogramów.


## Checkpoint 2026-11-23 — rzeczywisty Fix1 dostawy 23.11 i audyt samych cen

Oficjalna sesja TGE z 22.11 zwróciła HTTP 200 i komplet 24 cen Fixing I
dostawy 23.11. Odczyt zakończono 23.11 o 06:13:41.794372 Europe/Warsaw;
nie cofnięto tego czasu do wczorajszej publikacji. Zachowano oryginalny
HTML gzip (mtime=0), referencję CSV i manifest w tge_delivery_2026-11-23.
Referencja pochodzi z niezależnej ekstrakcji XPath TEGO SAMEGO HTML,
nie z odrębnego oficjalnego eksportu.

HTML: 426420 bajtów, SHA-256
ac5c3139d9e00c323f48475d899cda7af87f3c7114773c06da4fa62fdf6ab194.
CSV SHA-256:
68784f149172d92dcefd115c8ead9f522b9264cb71c7d1031b4fcd2539f0bebe.
H01=597.82, H24=468.67 PLN/MWh. Parser, XPath, CSV i jawna siatka UTC
są zgodne dla wszystkich 24 okresów.

Dwa nowe testy przeszły lokalnie (2/2). Read-only audyt jawnie wskazanych
manifestów 22/23.11 ma dwie doby, 48 okresów, brak luk kalendarza i zero
konfliktów cen, niezależnie od kolejności wejścia. Hashe źródeł nie zmieniają
się. Sam CSV cen 23.11 ma 24 prawidłowe Fix1, zero JWCD i zero model_ready
lub complete_pair_days: nowy komplet cen nie udaje sparowanej doby treningu.
Nie dodano ani nie odtworzono wstecznie dowodów przed-cutoff PK5 23.11.

Nie zmieniono wcześniejszych checkpointów korpusu, archiwów PostgreSQL,
produkcji JWCD 90D, FROZEN, Railway, PR #2 ani harmonogramów. Brak nowej
prognozy, score lub rankingu i brak zmian kodu parsera produkcyjnego.


## Checkpoint 2026-11-23 — atomowy import dwóch rzeczywistych dób Fix1

Dodano tests/test_real_two_day_manifest_archive.py. Test składa wyłącznie
w katalogu tymczasowym wspólny manifest zachowanych paczek 22/23.11, kopiując
oryginalne raw gzip i referencje CSV. Wpisy są celowo odwrócone, a loader
zwraca je w kolejności dat. Nie utworzono nowego oficjalnego dowodu ani
nie zmieniono istniejących fixture lub adaptera zapisu.

Test dry-run potwierdza pełną walidację dwóch dób / 48 okresów, zero zapisanych
okresów oraz identyczne bajty plików po odczycie. Test PostgreSQL wymusza
CheckViolation na ostatnim okresie drugiej doby, 23.11 22:00Z, i wymaga
wycofania cen, paczek i kwarantanny OBU dób, również pierwszej już przetworzonej.
Po usunięciu testowego ograniczenia ponowienie ma dać dwa INSERT / 48 okresów
z dokładnymi cenami, oryginalnym HTML i prawidłowymi hash/czasami zaakceptowanych
pobrań. Następny import ma dać dwa REPLAY / zero nowych okresów oraz
identyczny stan wszystkich trzech tabel.

Lokalny dry-run przeszedł (1/1); SQL jawnie pominięto z powodu braku lokalnego
PostgreSQL, do wykonania w istniejącym CI PostgreSQL 16 z bazą fix1_shadow_test
na loopback. Nie wykorzystuje się sekretów ani bazy produkcyjnej.
Nie zmieniono produkcji JWCD 90D, FROZEN, Railway, archiwów, PR #2,
harmonogramów lub reguł cutoff/publication_ts/retrieved_at. Nie dodano
sparowanej historii PK5, prognozy, score ani rankingu.


## Checkpoint 2026-11-23 — piąta rzeczywista obserwacja PK5 przed cutoff

Oficjalny PSE zwrócił HTTP 200 i 24 okresy dostawy 24.11. Publikacja
wszystkich okresów: 23.11 08:13:42.104 Europe/Warsaw. Początek pobrania
08:18:12.912361, koniec 08:18:19.542186, przed własnym cutoff 09:50.
Zachowano oryginalny JSON gzip (mtime=0) i capture.json osobno w
pse_pk5_delivery_2026-11-24_fifth, bez nadpisywania wcześniejszych obserwacji.

Raw: 18677 bajtów, SHA-256
5bc11ccd1a56b700fbffafb9d208c0b2ca95dc0bc6d47dc880304aa09c1fdc77.
snapshot_id:
pk5-capture-sha256:5e8bd37d651c7608c20935969b96a3ba5f115a81cecfe209c0536ab252eeb4b6.
H01 JWCD=8169.00000, H24=11982.00000 MW. Wszystkie 24 wartości zmieniły
się wobec pobrania o 05:16.

Nowa regresja potwierdza metadata HTTP/rozmiar/24 okresy, hash/ID, publikacje,
dokładne czasy i chronologię/cutoff. Wszystkie 120 kolejności pięciu zapisanych
obserwacji wybierają całe piąte pobranie; cztery starsze mają
SUPERSEDED_JWCD_PUBLICATIONS. Wybrane wartości zgadzają się z raw,
bez mieszania okresów i zmiany wejścia. Lokalnie 6/6 testów PK5 24.11 przeszło.

Brak jeszcze Fix1 24.11 do sparowania; nie dodano doby treningowej, prognozy,
score ani rankingu. Nie zastępuje to osobnego raportu 09:50. Produkcja
JWCD 90D, FROZEN, Railway, archiwa, PR #2 i harmonogramy pozostają bez zmian.


## Checkpoint 2026-11-23 — szósta rzeczywista obserwacja PK5 przed 09:50

Pobrano z oficjalnego PSE komplet 24 okresów dostawy 24.11, HTTP 200 bez
zmiany URL. Publikacja wszystkich okresów: 23.11 09:13:42.117 Europe/Warsaw.
Początek pobrania: 09:19:27.368850, koniec: 09:19:34.382677, przed
własnym cutoff 09:50. Oryginalny JSON gzip (mtime=0) i capture.json
zapisano osobno w pse_pk5_delivery_2026-11-24_sixth.

Raw: 18677 bajtów, SHA-256
1bfff18989de46fe2fb00df77e8dd936551e47d3875db3f90ee996bb103c05c6.
snapshot_id:
pk5-capture-sha256:c6fde113a3de2d6714c221404f38890e6ed1c5736cd50ae809a2d669cc5738b4.
H01 JWCD=8108.00000, H24=11941.00000 MW. Wszystkie 24 wartości zmieniły
się wobec pobrania o 08:18. Starszych danych i metadata nie nadpisano.

Nowa regresja potwierdza metadata HTTP/24 okresy/rozmiar, hash/ID, publikacje,
dokładne czasy i chronologię przed cutoff. We wszystkich 720 kolejnościach
sześciu zapisanych obserwacji selekcja wybiera całe szóste pobranie;
pięć starszych ma SUPERSEDED_JWCD_PUBLICATIONS. Wszystkie wybrane wartości
są zgodne z raw; nie miesza się okresów ani nie zmienia wejścia.
Lokalnie 7/7 testów PK5 24.11 przeszło.

To zapis dowodu przed-cutoff, nie poranna prognoza lub zamiennik raportu 09:50.
Brak jeszcze Fix1 24.11 do sparowania; nie dodano okien treningu, score ani
rankingu. Produkcja JWCD 90D, FROZEN, Railway, archiwa, PR #2 i harmonogramy
pozostają bez zmian.


## Checkpoint 2026-11-23 — rzeczywisty HTTP 200 TGE bez opublikowanych cen 24.11

Pobrano oficjalną sesję TGE 23.11 dla dostawy 24.11: początek
23.11 10:12:11.049087 Europe/Warsaw, koniec 10:12:20.779548, HTTP 200,
URL zgodny z żądaniem. Tabela rdn zawiera wszystkie etykiety H01..H24,
ale KAŻDA cena Fixing I ma znak „-”. HTTP 200 i obecność 24 etykiet nie
oznaczają opublikowanego kompletu cen.

Zachowano wyłącznie surowy HTML gzip i capture.json w
tge_delivery_2026-11-24_unavailable. Raw ma 258957 bajtów; SHA-256:
b4afb7c156c20545cd9827c2b3912e83aaadaa0f610b034e30d8d952494de933.
Metadata zawiera oryginalny błąd XPath:
Fixing I price unavailable for 2026-11-24_H01.
Nie utworzono CSV referencyjnego ani manifestu dopuszczenia do archiwizacji.

Dwie nowe regresje przeszły lokalnie (2/2). Pierwsza weryfikuje dokładne
czasy/hash/rozmiar/HTTP i wszystkie 24 rzeczywiste etykiety z ceną „-”:
parser oraz niezależna ekstrakcja XPath odrzucają odpowiedź. Druga podaje
te same oryginalne bajty narzędziu capture z emulowanym odczytem HTTP
i potwierdza brak jakichkolwiek plików zaakceptowanej paczki. Nie zamienia
się brakujących cen na zero ani na inny fixing. Dowód źródłowy nie zmienia się.

To dowód jednego odczytu przed dostępnością cen, nie ustalenie godziny
oficjalnej publikacji. Brak Fix1 24.11 do sparowania z zachowanym PK5;
nie utworzono doby treningowej, prognozy, score lub rankingu. Nie zmieniono
parsera produkcyjnego, JWCD 90D, FROZEN, Railway, archiwów, PR #2
ani harmonogramów. Nie zastępuje to porannego raportu ani raportu 18:00.


## Checkpoint 2026-11-23 — kompletny Fix1 24.11 po odpowiedzi z brakującymi cenami

Nowe pobranie oficjalnej sesji TGE 23.11 zwróciło HTTP 200 i 24 ceny
Fixing I dostawy 24.11. Odczyt zakończono 23.11 o 11:14:34.948376
Europe/Warsaw. Oryginalny HTML gzip (mtime=0), CSV XPath i manifest
zapisano osobno w tge_delivery_2026-11-24. Wcześniejszy dowód z 10:12,
w którym wszystkie ceny miały „-”, pozostaje niezmieniony i niedopuszczony.
Nie utożsamiono końca nowego pobrania z dokładnym czasem oficjalnej publikacji.

HTML: 281609 bajtów, SHA-256
4c5dfb6aaea7e753dabe720595abd59962b5047334105d6dcb42b8a262ca3279.
CSV SHA-256:
484d664e1f954e30545cb9c9842a41708cc8a9c723e4bc70ecb59b210c058488.
H01=692.18, H24=896.86 PLN/MWh. Parser, XPath, CSV i jawna siatka UTC
są zgodne dla wszystkich okresów. XPath czyta ten sam oryginalny HTML,
nie jest odrębnym oficjalnym eksportem.

Nowe testy łączą tę paczkę z sześcioma odrębnymi zapisanymi obserwacjami
PK5 24.11. Obie kolejności dają identyczny raport i wybór całego sixth:
publikacja 09:13:42.117, początek pobrania 09:19:27.368850,
koniec 09:19:34.382677 Europe/Warsaw, przed własnym cutoff 09:50.
Pięć starszych obserwacji ma SUPERSEDED_JWCD_PUBLICATIONS, bez mieszania
okresów. H01 JWCD=8108.00000, H24=11941.00000 MW.

Dostępność Fix1 przypisano dopiero do 11:14:34.948376, bez cofania przed
cutoff. Lokalnie 3/3 nowe testy przeszły. Paczka wnosi jedną rzeczywistą
parę / 24 okresy; sama nie tworzy okien treningu 30/60/90D. Walk-forward
dla tej pojedynczej paczki przed i w chwili dostępności Fix1 ma zero wspólnych
okresów i pusty ranking. Nie wydano prognozy ani nie zastąpiono raportu 09:50.

Produkcja JWCD 90D, FROZEN, Railway, starsze archiwa, checkpointy korpusu,
PR #2 i harmonogramy pozostają bez zmian.


## Checkpoint 2026-11-23 — scoring kontrolny rzeczywistych źródeł 24.11

Dodano tests/test_tge_november24_scores.py. Jawnie syntetyczny wektor
JWCD/20 korzysta z szóstego PK5 24.11, którego publikacja i oba czasy
pobrania poprzedzają cutoff 23.11 09:50 Europe/Warsaw. To kontrola
mechanizmu scoringu, nie wytrenowany model, ocena produkcji lub wydana prognoza.
Ceny Fix1 pochodzą z zachowanego HTML/CSV 24.11 z dostępnością dopiero
od końca pobrania 23.11 11:14:34.948376 Europe/Warsaw.

Niezależny rachunek Fraction łączy etykiety oryginalnego PSE i CSV TGE,
nie używając wyjścia score_day. Test sprawdza wszystkie metryki do 12 miejsc:
MAE=440.462500000000 PLN/MWh, bias=-440.462500000000 PLN/MWh,
MAPE=40.578297996866%, WAPE=41.498908656941%. Są 24 okresy i 24 niezerowe
ceny rzeczywiste. Wyniki dotyczą wyłącznie kontrolnego wektora JWCD/20.

Test integracyjny archiwizuje rzeczywistą paczkę w osobnej bazie testowej.
Mikrosekundę przed dostępnością Fix1 wymaga odmowy scoringu i pustej tabeli
wyników. W chwili dostępności ma powstać jeden INSERT z metrykami zgodnymi
z oracle; kolejne wywołania z referencją i bez niej mają dać REPLAY,
niezmieniony zapis wyniku, dokładne 24 ceny archiwalne i brak kwarantanny.

Lokalny test metryk przeszedł (1/1). SQL jawnie pominięto lokalnie przy braku
PostgreSQL; jego wykonanie przewidziano w istniejącym CI PostgreSQL 16
na loopback / fix1_shadow_test. Nie wykorzystuje się sekretów produkcyjnych.
Nie zmieniono adapterów scoringu, JWCD 90D, FROZEN, Railway, istniejących
archiwów, PR #2 ani harmonogramów; nie dodano rankingu lub pobrania live.


## Checkpoint 2026-11-23 — odtwarzalny audyt czterech sparowanych dób z luką 23.11

Zapisano nowy docs/validation/paired_source_audit_2026-11-24.json z jawnymi
ścieżkami paczek i source_commit a1a2c9883b8a3ada96a4e98c48b71d9054bad19f.
Obejmuje dostawy 20/21/22/24.11, 96 unikalnych okresów UTC, cztery kompletne
pary i cztery doby poprawne w audycie wierszy. Najdłuższy ciąg wynosi trzy
doby. Zachowano dowody Fix1 i kandydatów PK5; dla 24.11 sześć obserwacji
wybiera całe sixth sprzed cutoff. Starszego checkpointu trzech dób nie zmieniono.

Zakres celów 23–24.11 jawnie wykazuje brak SPAROWANEJ doby 23.11. Jej
rzeczywisty Fix1 jest zachowany osobno, lecz brak dowodu PK5 sprzed własnego
cutoff, więc nie dopisano go do model_ready ani nie uzupełniono interpolacją.
Ocena odbywa się na jawny czas dostępności Fix1 24.11:
23.11 11:14:34.948376 Europe/Warsaw. Dla celu 24.11 istnieją trzy wcześniejsze
doby źródłowe z cenami dostępnymi przed cutoff celu; brakuje 27/57/87 dni
w oknach 30/60/90D. Brak wspólnych okresów i rankingu sześciu modeli.
To poprawność źródeł, nie gotowość okien treningowych.

Lokalnie 2/2 nowe testy przeszły. Wszystkie 24 kolejności czterech paczek
odtwarzają zapisany raport; loader doba po dobie jest zgodny z dotychczasowym
API i nie zmienia hashy źródeł. CLI dla obu kolejności zachowuje 96 wierszy
historii mimo ograniczenia celu do dwóch dni i daje identyczny pełny wynik.
Pokrycie celu: dwa dni kalendarza, jeden bez pary, jeden dopuszczony źródłowo
ale niescorowany, zero dni na wspólnej próbce.

Brak nowych pobrań live lub zapisów PostgreSQL. Produkcja JWCD 90D, FROZEN,
Railway, istniejące archiwa, PR #2 i harmonogramy pozostają bez zmian.
Nie wydano prognozy ani nie zastąpiono raportu 09:50 lub 18:00.


## Checkpoint 2026-11-23 — walidacja granic dat przed odczytem historii

evaluate_csv_rows odrzuca granice inne niż dokładny typ date oraz date.min
i date.max przed materializacją wejściowych wierszy. None nadal oznacza
brak ograniczenia, a odwrócony zakres zachowuje dotychczasowy błąd.
Chroni to obliczenia kalendarza i cutoff przed skrajnymi datami oraz przed
przypadkowym przekazaniem datetime, tekstu lub bool do API.

Dwa nowe testy regresji obejmują obie granice API z iteratorem, którego
nie wolno odczytać, oraz CLI z datami 0001-01-01 / 9999-12-31 i nieistniejącym
CSV. CLI zwraca kod 2 z komunikatem walidacji, pustym stdout, bez traceback
i bez otwarcia pliku. Lokalnie wszystkie 4/4 testy modułu błędów wejścia CLI
przeszły, w tym wcześniejsze przypadki uszkodzonych CSV i pełny raport
diagnostyczny poprawnych, niekompletnych danych. Pełny zestaw i izolowany
PostgreSQL pozostają do sprawdzenia w istniejącym CI po zapisie commitu.

Nie zmieniono selekcji danych, definicji D-1 09:50 Europe/Warsaw ani metryk
i modeli. Brak nowych pobrań live. Produkcja JWCD 90D, FROZEN, Railway,
istniejące archiwa, PR #2 i harmonogramy pozostają bez zmian.


## Checkpoint 2026-11-23 — atomowy rollback kwarantanny przy imporcie dwóch rzeczywistych dób

Rozszerzono tests/test_real_two_day_manifest_archive.py o integrację paczek
Fix1 22/23.11 (48 okresów), bez modyfikacji zachowanych źródeł.
Test w osobnej bazie PostgreSQL wstawia 22.11, celowo zmienia jedną cenę
wyłącznie w tej bazie, a następnie importuje obie doby. Kwarantanna 22.11
powstaje przed kontrolowanym błędem CHECK na ostatnim okresie 23.11.
Po błędzie wszystkie trzy tabele mają być identyczne jak przed importem:
brak trwałej kwarantanny oraz brak częściowej doby 23.11.

Po usunięciu testowego CHECK cały manifest ma dać QUARANTINE dla 22.11
i INSERT 24 okresów 23.11. Konfliktowe ceny nie mogą zostać naprawione
ani nadpisane; raport blokuje ich scoring i nie podaje accepted_capture.
Zdrowa doba zachowuje dokładne ceny, surowy HTML i czas oryginalnego pobrania.
Dwa kolejne importy mają dać QUARANTINE + REPLAY, zero wstawionych okresów,
identyczne tabele (w tym kwarantanna z czasem utworzenia) i niezmienione pliki.

Lokalny dry-run obu rzeczywistych paczek przeszedł: 1 test OK, 2 integracje
SQL jawnie pominięte przy braku lokalnego PostgreSQL. Nowy scenariusz SQL
wymaga wykonania w istniejącym CI z izolowanym PostgreSQL 16 po zapisie.
Nie zmieniono kodu adaptera ani źródeł; to rozszerzenie weryfikacji atomowości
i idempotencji na zachowanych danych. Poprzedni commit b3518dc przeszedł
pełne CI: 607 testów OK (run 45182707614).

Produkcja JWCD 90D, FROZEN, Railway, istniejące archiwa, PR #2 i harmonogramy
pozostają bez zmian. Nie wykonano pobrań live ani oceny modeli na brakujących
oknach 30/60/90D.


## Checkpoint 2026-11-23 — read-only audyt historii PK5 bez wymagania Fix1

Dodano shadow_pk5_history_audit.py z API audit_pk5_history i CLI przyjmującym
powtarzalne --source-day YYYY-MM-DD capture.json [capture.json ...].
Każda jawna grupa przechodzi istniejący loader oryginalnego gzip/metadata,
kontrolę hashy, publikacji, początku i końca pobrania względem własnego
D-1 09:50 Europe/Warsaw oraz wybór jednej całej obserwacji. Wynik zawiera
pełne dotychczasowe raporty dobowe, liczbę wybranych/niewybranych dób
i okresów oraz luki między najwcześniejszą a najpóźniejszą podaną dostawą.
Luki opisują wyłącznie dostarczony zbiór, nie stan zewnętrznego archiwum.

API odrzuca puste/błędne grupy, nieobsługiwane daty i powtórzoną dobę przed
odczytem plików. Wszystkie źródła muszą przejść walidację przed zwróceniem
raportu; CLI przy błędzie ma kod 2 i pusty stdout. --require-selection
zwraca kod 3 z pełnym JSON, jeśli któraś dostarczona doba nie ma wyboru;
nie traktuje samej luki między grupami jako błędu walidacji źródła.
model_readiness_assessed=false: PK5 bez Fix1 nie jest gotową historią modelową.

Cztery testy lokalne przeszły. Oryginalne obserwacje second/fourth dla 22.11
oraz early/sixth dla 24.11 dają dwa wybory / 48 okresów PK5 i jawną lukę 23.11.
Wszystkie osiem kolejności grup i kandydatów zachowuje identyczne raporty,
wybór fourth/sixth i własne cutoff 21/23.11 08:50 UTC. CLI/API są zgodne.
Testy obejmują też duplikat ID bez wyboru, kod 3, uszkodzony hash w obu
kolejnościach grup bez częściowego JSON oraz niezmienność plików źródłowych.

Przykład audytu dwóch pojedynczych zachowanych obserwacji:
python shadow_pk5_history_audit.py --source-day 2026-11-22 tests/fixtures/pse_pk5_delivery_2026-11-22_fourth/capture.json --source-day 2026-11-24 tests/fixtures/pse_pk5_delivery_2026-11-24_sixth/capture.json --require-selection

Poprzedni etap 35386ba przeszedł pełne CI: 608 testów OK (run 45192025724),
w tym rzeczywisty scenariusz rollbacku kwarantanny w izolowanym PostgreSQL.
Nowy moduł nie wykonuje sieci/SQL/zapisów ani prognoz; nie pobrano nowych
danych i nie uzupełniono brakujących dni. Produkcja JWCD 90D, FROZEN,
Railway, istniejące archiwa, PR #2 i harmonogramy pozostają bez zmian.


## Checkpoint 2026-11-23 — kalendarzowe pokrycie PK5 dla dób 23/24/25h

Raport shadow_pk5_history_audit rozszerzono o calendar_coverage_by_hours.
Osobno dla 23/24/25h podaje doby kalendarza, brakujące w dostarczonym
zbiorze, dostarczone bez wyboru oraz wybrane, a także okresy kalendarza,
wybrane i niepokryte. Zakres nadal obejmuje tylko pierwszą–ostatnią podaną
dostawę; długość doby wynika z istniejącej siatki UTC Europe/Warsaw.
Brak grupy źródeł i grupa bez dopuszczonej obserwacji są rozróżnione.

Rzeczywiste obserwacje 22/24.11 dają trzy doby 24h: 72 okresy kalendarza,
48 wybranych i 24 niepokryte z powodu luki 23.11. Przy duplikacie ID dla
24.11 pozostaje 24 wybranych i 48 niepokrytych okresów, rozdzielonych
na jedną brakującą dobę i jedną dostarczoną bez wyboru. Dotychczasowe testy
sprawdzają nowe pola także we wszystkich kolejnościach paczek i przez CLI,
przy zachowaniu niezmienności plików źródłowych.

Dodano dwa testy: wyłącznie kalendarzowe luki wokół 29.03.2026 i 25.10.2026
mają odpowiednio 23 i 25 brakujących okresów (łącznie z sąsiednimi dobami
71/73 okresy), a pojedyncza dostarczona doba bez wyboru nie jest oznaczana
jako brakująca. Te testy nie zawierają nowych obserwacji PK5 ani dowodów
dopuszczenia rzeczywistych źródeł 23/25h. Lokalnie cały moduł: 6/6 OK.

Nie zmieniono wyboru snapshotów ani kontroli publication_ts i obu czasów
pobrania względem własnego D-1 09:50 Europe/Warsaw. PK5 nadal nie dowodzi
gotowości modelu bez Fix1 (model_readiness_assessed=false). Poprzedni commit
dd63158 przeszedł pełne CI: 612 testów OK (run 45203006580).
Brak nowych pobrań live, zapisów SQL, prognoz lub uzupełniania brakujących
dni. Produkcja JWCD 90D, FROZEN, Railway, istniejące archiwa, PR #2
i harmonogramy pozostają bez zmian.


## Checkpoint 2026-11-23 — kwarantanna po scoringu blokuje także REPLAY

Rozszerzono tests/test_tge_november24_scores.py o scenariusz integracyjny
na rzeczywistym Fix1 24.11 i szóstym PK5 z publikacją/pobraniem przed
własnym cutoff 23.11 09:50 Europe/Warsaw. Prognoza JWCD/20 pozostaje
wyłącznie syntetycznym wektorem kontrolnym, nie modelem lub wydaną prognozą.

Test najpierw zapisuje 24 ceny i wynik scoringu w chwili dostępności Fix1.
Dopiero potem celowo zmienia jedną cenę w izolowanej bazie testowej i przez
archive_batch wykrywa konflikt, tworząc kwarantannę bez nadpisania cen.
Cztery próby scoringu (dotychczasowy/nowy forecast_id, oryginalny CSV/brak
CSV) mają zostać odrzucone jako Quarantined delivery day, także sekundę po
dostępności Fix1. Istniejący wynik nie może pozwolić ominąć bieżącej kontroli
przez REPLAY. Test porównuje pełną zawartość scores/prices/batches/quarantine
przed i po odmowach, łącznie z hashami, payload i czasami zapisów.

Dwa kolejne importy tej samej paczki muszą nadal zwrócić QUARANTINE,
bez naprawiania celowo uszkodzonej ceny, usuwania kwarantanny lub zmiany
wcześniejszego wyniku. Stary wynik pozostaje zachowany jako zapis historyczny;
test sprawdza odmowę API scoringu, nie usuwa i nie przepisuje tabeli scores.

Lokalnie niezależny test czterech metryk na rzeczywistych źródłach przeszedł
(1 OK); dwie integracje PostgreSQL jawnie pominięto z powodu braku lokalnego
serwera. Nowy scenariusz wymaga pełnego istniejącego CI z izolowanym
PostgreSQL 16. Nie zmieniono adapterów scoringu ani archiwizacji.
Poprzedni etap 30cc046 przeszedł CI: 614 testów OK (run 45215625757).

Brak nowych pobrań live, produkcyjnych połączeń lub wydanych prognoz.
Produkcja JWCD 90D, FROZEN, Railway, istniejące archiwa i pliki źródłowe,
PR #2 oraz harmonogramy pozostają bez zmian.


## Checkpoint 2026-11-23 — rzeczywisty ponowny odczyt Fix1 24.11 i REPLAY

Oficjalna sesja TGE 23.11 została ponownie odczytana dla dostawy 24.11.
HTTP 200, odczyt zakończony 23.11 o 19:17:07.872014 Europe/Warsaw.
Nową paczkę zapisano osobno w tests/fixtures/tge_delivery_2026-11-24_recaptured:
dokładny HTML jako gzip mtime=0, CSV XPath z jawnymi okresami UTC i manifest.
Poprzedniej paczki z 11:14:34.948376 Europe/Warsaw nie zmieniono.
Końca pobrania nie utożsamiono z dokładnym czasem oficjalnej publikacji.

Nowy HTML: 425640 bajtów, SHA-256
f2bcba1575766fd4f7ee1bc0cd70d660b6cdc1510a2f11b6cabd659cb87f0cff.
Różni się od poprzedniego HTML (281609 bajtów), ale wszystkie 24 ceny
Fixing I są identyczne. CSV również jest identyczny bajtowo:
SHA-256 484d664e1f954e30545cb9c9842a41708cc8a9c723e4bc70ecb59b210c058488.
H01=692.18, H24=896.86 PLN/MWh. Parser, XPath oraz walidowane partie UTC
dają te same wartości. XPath czyta ten sam oficjalny HTML, nie osobny eksport.

Dodano tests/test_tge_november24_recapture.py: test źródeł porównuje cały
nowy HTML/CSV z wcześniejszym dowodem i sprawdza niezmienność plików.
Test PostgreSQL wstawia wyłącznie pierwszą paczkę, a następnie importuje
kolejno nową, pierwszą i nową. Każda ma dać REPLAY / zero wstawionych okresów,
bez kwarantanny; ceny i pierwotny wiersz źródła mają pozostać identyczne. accepted_capture
musi nadal wskazywać pierwszy hash i czas dostępności, bez przesunięcia go
na godzinę ponownego pobrania. Nowy raw jest zachowany jako druga obserwacja, bez przepinania 24 cen
na nowy batch. Kolejne importy mają pozostawić wszystkie tabele identyczne.

Lokalnie test źródeł przeszedł (1 OK); SQL jawnie pominięto przy braku
lokalnego PostgreSQL i pozostawiono do istniejącego izolowanego CI.
Poprzedni commit 5a8dbdc przeszedł CI: 615 testów OK (run 45225414738).
To kolejny odczyt tej samej doby, nie nowy dzień treningowy ani dowód
historycznego PK5; nie zwiększa kompletności okien 30/60/90D.

Nie zmieniono adapterów, produkcji JWCD 90D, FROZEN, Railway, istniejących
archiwów i wcześniejszych fixture, PR #2 ani harmonogramów. Nie wydano
prognozy i nie zastąpiono raportu 09:50 lub 18:00.


Weryfikacja SQL pierwszej wersji testu (run 45237109122) wykazała błędne
założenie testowe o braku dodatkowego batch przy REPLAY. Adapter zachowuje
nowy surowy dowód bez zmiany zaakceptowanych cen i źródła. Poprawiono test:
po pierwszym ponowieniu wymaga dwóch obserwacji raw, oryginalnego przypisania
cen i czasu accepted_capture, a kolejne importy porównują całe tabele bez
dalszych przyrostów. Kod adaptera pozostaje bez zmian.


## Checkpoint 2026-11-23 — scoring po REPLAY nie zmienia czasu dostępności

Dodano integrację w tests/test_tge_november24_recapture.py dla obu kolejności
rzeczywistych paczek Fix1 24.11: pierwsza obserwacja potem ponowny odczyt
oraz odwrotnie. Każda kolejność zaczyna się w czystej, izolowanej bazie.
Scoring używa zachowanego szóstego PK5 sprzed cutoff 23.11 09:50
Europe/Warsaw i jawnie syntetycznego wektora JWCD/20; nie jest to model
wytrenowany na oknie ani prognoza.

Test wymaga odmowy scoringu mikrosekundę przed czasem pierwszej
zaakceptowanej paczki i INSERT dokładnie w tym czasie. Po dodaniu drugiego
HTML przez REPLAY mają pozostać dwie obserwacje, 24 ceny i zero kwarantanny.
accepted_capture, actual_version wyniku i actual_captured_at_utc w payload
muszą nadal odnosić się do pierwszej zaakceptowanej paczki. Dotyczy to
zarówno braku przesunięcia czasu naprzód przez późniejszy odczyt, jak
i braku cofnięcia go przez wcześniej pobrany dowód dodany później.

Po REPLAY obie ścieżki (oryginalny CSV i ponowne parsowanie raw bez CSV)
nadal odmawiają oceny przed tą samą granicą i zwracają identyczny REPLAY
w jej chwili. Wszystkie cztery tabele są porównywane bez zmian, wraz
z hashami, payload i czasami. Cztery metryki sprawdzane są względem
dotychczasowego niezależnego oracle Fraction. Pliki źródłowe nie są zmieniane.

Lokalnie dwa testy źródeł/metryk przeszły; cztery integracje SQL zostały
jawnie pominięte przy braku serwera. Nowa integracja z dwoma scenariuszami
wymaga wykonania w istniejącym CI PostgreSQL 16. Poprzedni etap 3c45a56
zakończył się pełnym sukcesem: 617 testów OK (run 45237656595).

Nie zmieniono kodu adapterów ani polityki niezmienności archiwum. Brak
nowych pobrań live, nowych dni treningowych lub prognoz. Produkcja JWCD 90D,
FROZEN, Railway, istniejące archiwa i fixture, PR #2 oraz harmonogramy
pozostają bez zmian.


## Checkpoint 2026-11-23 — rzeczywisty PK5 dla dostawy 25.11 przed cutoff

Odczytano oryginalny JSON oficjalnego PSE pk5l-wp dla business_date=2026-11-25.
HTTP 200, brak zmiany URL, 24 okresy. Początek pobrania:
23.11 21:16:14.449130 Europe/Warsaw, zakończenie 21:16:22.749083.
Wszystkie wiersze mają publikację 23.11 21:03:47.599 Europe/Warsaw.
Publikacja i oba czasy pobrania poprzedzają własny cutoff dostawy:
24.11 09:50 Europe/Warsaw (08:50 UTC). Nie przypisano im wcześniejszych
czasów ani nie uzupełniono brakujących obserwacji.

Surowy JSON gzip mtime=0 i capture.json zapisano osobno w
tests/fixtures/pse_pk5_delivery_2026-11-25. Oryginał: 18645 bajtów, SHA-256
3b0386623f9984e6a5be31d538adbd27cf5521c360fd0a135435421cce7c78af.
Snapshot:
pk5-capture-sha256:319f72ac7c9d463b433577cd10982f146e72aef85b5896b2af569a0560bb3c4d.
H01 JWCD=12794.00000 MW, H24=14185.00000 MW. Zachowano cały oryginalny
payload, ale adapter i testy korzystają wyłącznie z JWCD
fcst_gen_unit_stor_prov oraz pól okresu/proweniencji.

Dodano tests/test_pk5_november25_sources.py. Niezależne przeliczenie końców
okresów PSE na początki UTC i etykiety 00-01…23-24 jest zgodne ze wszystkimi
24 wartościami wybranej obserwacji. Hash, rozmiar, identyfikator snapshotu,
publikacje i loader/audyt/CLI są zgodne. Osobny test na jawnie syntetycznych
kopiowaniach w pamięci przesuwa koniec pobrania lub jedną publikację
mikrosekundę po cutoff: oba warianty są odrzucane bez wybranego snapshotu.
Oryginalne pliki pozostają identyczne. Lokalnie 2/2 testy przeszły.

To jedna kompletna obserwacja PK5, bez Fix1 25.11, nowej pary treningowej
lub prognozy. Nie dodano jej do gotowych okien 30/60/90D. Wcześniejsze
obserwacje 20/21/22/24.11 oraz archiwa pozostają niezmienione.
Poprzedni commit e0f8ebb przeszedł pełne CI: 618 testów OK (run 45246661234).
Produkcja JWCD 90D, FROZEN, Railway, PR #2 i harmonogramy pozostają bez zmian.


## Checkpoint 2026-11-23 — druga rzeczywista publikacja PK5 25.11

Zachowano osobną paczkę tests/fixtures/pse_pk5_delivery_2026-11-25_second.
Oficjalne PSE zwróciło HTTP 200 / 24 okresy, URL bez przekierowania.
Pobranie 23.11 od 22:18:47.522200 do 22:18:55.444056 Europe/Warsaw.
Wszystkie okresy mają nowszą publikację 23.11 22:05:12.606 Europe/Warsaw.
Publikacja i oba czasy pobrania poprzedzają własny cutoff
24.11 09:50 Europe/Warsaw. Pierwszej obserwacji nie zmieniono.

Oryginalny JSON: 18645 bajtów, SHA-256
d79a3599e74f5802fc5ab3bb1805afa509b01aa4550d11bf93f0bc00b43867f7.
Snapshot:
pk5-capture-sha256:0cbbb9cbc0710615ea462198bb1f834023c2b8a0548eec64707260133577ad13.
H01 JWCD=12791.00000, H24=14185.00000 MW. Surowy gzip mtime=0 i capture.json
zawierają dowód tej obserwacji. Zachowano pełny payload, ale używane są
wyłącznie JWCD oraz pola okresu/proweniencji.

Nowy test porównuje wszystkie 24 wartości z niezależną mapą z oryginalnego
JSON (końce UTC minus godzina). Dokładnie siedem okresów różni się od
pierwszego odczytu. Raport wyboru i lista zmienionych okresów są zgodne;
wybrana jest cała druga obserwacja z jedną publikacją, a pierwsza ma
SUPERSEDED_JWCD_PUBLICATIONS. Obie kolejności wejścia dają identyczne
API/CLI, kod 0 z --require-selection i niezmienione bajty obu paczek.
Lokalnie wszystkie 3/3 testy źródeł 25.11 przeszły.

Brak Fix1 dla 25.11, nowej pary treningowej i oceny modeli. Nie dodano
obserwacji do okien 30/60/90D. Poprzedni etap 2470c96 przeszedł pełne CI:
620 testów OK (run 45258019879). Kod selekcji pozostał bez zmian.
Produkcja JWCD 90D, FROZEN, Railway, istniejące archiwa, PR #2
i harmonogramy pozostają bez zmian; nie wydano prognozy.


## Checkpoint 2026-11-23 — odtwarzalny audyt pięciu dób samego PK5

Zapisano docs/validation/pk5_history_audit_2026-11-25.json z source_commit
923a454e7d9ad4a875bf3edf6f8a2d97aedfac83 i jawnymi ścieżkami wszystkich
17 zachowanych obserwacji PK5 dla dostaw 20/21/22/24/25.11.
Raport zachowuje oryginalne hashe, czasy początku/końca pobrania, rozkłady
publikacji, powody odrzucenia starszych obserwacji i wybrane całe profile.
Każda doba jest oceniana względem własnego D-1 09:50 Europe/Warsaw.

Wybrano second 20.11, third 21.11, fourth 22.11, sixth 24.11 i second 25.11:
pięć dób / 120 okresów PK5. Zakres kalendarza 20–25.11 ma sześć dób / 144
okresy; brak 23.11 oznacza 24 niepokryte okresy. Nie dopisano brakującej
obserwacji. Dla 23/25h nie ma obserwowanych dób w tym zestawie; raport nie
stanowi dowodu kompletności DST. model_readiness_assessed=false:
sam wybór PK5 nie potwierdza Fix1, treningu lub oceny modelu.

Dodano tests/test_five_day_pk5_checkpoint.py. Wszystkie 120 kolejności pięciu
grup oraz odwrócenie kolejności kandydatów odtwarzają cały zapisany raport.
Wybrane obserwacje są dodatkowo sprawdzane względem hashy i obu czasów
oryginalnych metadanych, także starszych paczek bez opcjonalnego snapshot_id.
CLI w obu kolejnościach daje identyczny JSON i kod 0 z --require-selection.
Testy kontrolują niezmienność wszystkich 34 plików źródłowych i checkpointu.

Lokalnie 2/2 nowe testy przeszły.

Nie wykonano nowych pobrań live ani zapisów SQL; użyto wyłącznie wcześniej
zachowanych dowodów. Nie zmieniono starszych raportów lub adapterów.
Poprzedni commit 923a454 przeszedł CI: 621 testów OK (run 45268685950).
Brak nowej pary Fix1/PK5 i kompletnych okien 30/60/90D. Produkcja JWCD 90D,
FROZEN, Railway, istniejące archiwa, PR #2 i harmonogramy pozostają bez zmian.


## Checkpoint 2026-11-24 — trzecia rzeczywista publikacja PK5 25.11

Zachowano osobną paczkę tests/fixtures/pse_pk5_delivery_2026-11-25_third:
oryginalny JSON gzip mtime=0 i capture.json. Oficjalne PSE zwróciło
HTTP 200 / 24 okresy, bez zmiany URL. Pobranie 24.11 od
00:16:19.726697 do 00:16:28.652854 Europe/Warsaw; wszystkie okresy mają
publikację 24.11 00:14:26.244 Europe/Warsaw. Publikacja i oba czasy
pobrania poprzedzają własny cutoff 24.11 09:50 Europe/Warsaw.

Oryginał: 18646 bajtów, SHA-256
bf1d0ce19d44913440e949c374071ac5c5fc1d9fd32f6faf4e31c7cd146884e1.
Snapshot:
pk5-capture-sha256:55689b2cccb61e5667821a7a8317aa4eadc5aff88cfa80905d541007b5380e6b.
H01 JWCD=12765.00000 MW, H24=14232.00000 MW. Wszystkie 24 wartości
różnią się od każdej z dwóch wcześniejszych obserwacji.

Nowy test sprawdza hashe i wybór całej trzeciej publikacji względem
niezależnej mapy JWCD z oryginalnego JSON z przeliczeniem końców UTC
na początki okresów. Starsze obserwacje mają SUPERSEDED_JWCD_PUBLICATIONS;
obie listy 24 zmienionych okresów są zgodne z oryginałami. Wszystkie sześć
kolejności trzech paczek daje identyczny raport; CLI w obu kierunkach
również, z kodem 0 i --require-selection. Bajty wszystkich źródeł pozostają
niezmienione. Lokalnie pełny moduł źródeł 25.11: 4/4 testy OK.

Nie zmieniono pierwszych dwóch obserwacji ani checkpointu audytu pięciu dób:
ten raport nadal odtwarza swój jawny zbiór 17 obserwacji z source_commit
923a454. Nowa obserwacja nie dopisuje Fix1 ani dnia treningowego i nie
uzupełnia luki 23.11. Nie wykonano prognozy ani oceny okien 30/60/90D.
Poprzedni etap 3c6cb16 przeszedł CI: 623 testy OK (run 45278484636).
Produkcja JWCD 90D, FROZEN, Railway, istniejące archiwa, PR #2
i harmonogramy pozostają bez zmian; kod selekcji nie został zmieniony.


## Checkpoint 2026-11-24 — jedno parsowanie payloadu w audycie PK5

Dodano load_pk5_snapshot w shadow_source_history.py. Wspólny prywatny
odczyt zwraca oryginalną paczkę i przygotowany snapshot dopiero po pełnym
sprawdzeniu rozmiarów, gzip, hashy, metadanych HTTP/URL/doby, czasu
publikacji, obu czasów pobrania i opcjonalnego snapshot_id.
Dotychczasowe load_pk5_capture zachowuje swoje cztery pola i walidację;
nie wprowadzono cache między wywołaniami ani wnioskowania timestampów.

shadow_pk5_audit korzysta bezpośrednio ze zwalidowanego snapshotu zamiast
ponownie parsować oryginalny JSON po load_pk5_capture. Wybór między całymi
obserwacjami nadal wykonuje istniejący select_snapshot. Nie pominięto żadnej
kontroli proweniencji lub D-1 09:50 Europe/Warsaw.

Lokalne porównanie na czterech rzeczywistych obserwacjach 22.11:
starsza sekwencja load_pk5_capture + prepare_pk5_snapshot parsuje payloady
8 razy, nowa ścieżka 4 razy; pełne raporty są identyczne. To pomiar liczby
parsowań na tych plikach, nie deklaracja czasu wykonania lub pamięci RSS.
Nowy test wymaga jednego parsowania każdego oryginalnego payloadu, zgodności
snapshotów ze starszym API i niezmienności źródeł. Istniejące testy błędów
sprawdzają teraz oba API, także metadane bez opcjonalnego snapshot_id,
błędny hash/ID, złe ścieżki i przekroczenia cutoff. Lokalnie 4/4 testy OK.

Pełne odtworzenie wcześniej zapisanych raportów źródłowych pozostaje
częścią istniejącego CI. Poprzedni etap 47bb20d przeszedł 624 testy OK
(run 45287575219). Nie zmieniono fixture, archiwów, raportów historycznych,
modeli ani scoringu; brak pobrań live lub zapisów SQL w tym kroku.
Produkcja JWCD 90D, FROZEN, Railway, PR #2 i harmonogramy pozostają bez zmian.


## Checkpoint 2026-11-24 — czwarty PK5 25.11 z dwoma czasami publikacji

Zapisano osobną paczkę tests/fixtures/pse_pk5_delivery_2026-11-25_fourth.
HTTP 200, 24 okresy, oryginalny JSON gzip mtime=0 i capture.json.
Pobranie 24.11 od 02:16:30.285815 do 02:16:35.247501 Europe/Warsaw.
Oryginał ma dwa czasy publikacji: 02:03:42.650 oraz 02:12:57.179
Europe/Warsaw, po 12 okresów każdy. Oba czasy publikacji i oba czasy
pobrania poprzedzają własny cutoff 24.11 09:50 Europe/Warsaw.

Oryginał: 18643 bajty, SHA-256
9b1347e9eecfcf6cb35d0af391e71771b5620b6741a016537950c049a5aecb82.
Snapshot:
pk5-capture-sha256:26a2426a2757adc18edbffdbd5fa07f44a576cf9c45a5de6716f1cc9b0dd726c.
H01 JWCD=12828.00000 MW, H24=14385.00000 MW. Wszystkie 24 wartości
różnią się od każdej z trzech wcześniejszych obserwacji.

Nowy test porównuje dla każdego okresu zarówno JWCD, jak i jego własną
publikację z niezależną mapą oryginalnego JSON (koniec UTC minus godzina).
Wybierany jest cały czwarty odczyt; jego dwóch publikacji nie zastępuje się
jednym wspólnym timestampem. Każda starsza obserwacja ma
SUPERSEDED_JWCD_PUBLICATIONS; listy zmienionych okresów są zgodne.
Wszystkie 24 kolejności czterech paczek odtwarzają raport, a CLI w obu
kierunkach daje ten sam JSON i kod 0 z --require-selection.
Pliki wszystkich obserwacji pozostają identyczne. Lokalnie 5/5 testów OK.

Nie zmieniono kodu selekcji, starszych paczek lub raportu audytu pięciu dób.
Nadal brak Fix1 25.11, nowej pary treningowej i kompletnych okien 30/60/90D.
Poprzedni etap 73c4bf3 przeszedł pełne CI: 625 testów OK (run 45296180250).
Produkcja JWCD 90D, FROZEN, Railway, istniejące archiwa, PR #2 i harmonogramy
pozostają bez zmian; nie wydano prognozy.


## Checkpoint 2026-11-24 — odczyt gzip PK5 według deklarowanego rozmiaru

Wspólny loader PK5 sprawdza teraz pole bytes przed otwarciem gzip:
wymagana jest dodatnia liczba całkowita nie większa niż 8 MiB.
Dla poprawnej deklaracji wywołuje read(bytes + 1), po czym nadal wymaga
dokładnej długości i SHA-256. Dodatkowy bajt wykrywa nadmiarową zawartość;
krótsza odpowiedź również jest odrzucana. Poprzednio read() zawsze otrzymywało
limit 8 MiB + 1, nawet przy deklaracji kilkunastu KiB.

Zmiana jest wspólna dla load_pk5_capture i load_pk5_snapshot; pełna kontrola
JSON, identyfikatora, publikacji i obu czasów pobrania względem własnego
D-1 09:50 Europe/Warsaw pozostaje aktywna. Nie zmieniono formatu metadanych
ani wyniku poprawnych obserwacji.

Dwa nowe testy sprawdzają odrzucenie brakującej, błędnie typowanej,
niedodatniej i nadmiernej długości przed wywołaniem gzip.open dla obu API.
Na rzeczywistej paczce 22.11 rejestrują żądany limit odczytu dla deklaracji
o bajt za małej, poprawnej i o bajt za dużej; akceptowana jest wyłącznie
poprawna deklaracja z identycznym snapshotem. Oryginalny gzip pozostaje
niezmieniony. Jest to kontrola limitu żądania read(), nie pomiar całkowitej
pamięci dekompresora. Lokalnie wszystkie 6/6 testów loadera przeszły.

Poprzedni etap 9d95de5 przeszedł pełne CI: 626 testów OK (run 45304037500).
Brak nowych pobrań live, zmian fixture, archiwów, raportów historycznych,
modeli lub scoringu. Produkcja JWCD 90D, FROZEN, Railway, PR #2
i harmonogramy pozostają bez zmian.


## Checkpoint 2026-11-24 — piąta rzeczywista publikacja PK5 25.11

Zapisano tests/fixtures/pse_pk5_delivery_2026-11-25_fifth: oryginalny JSON
gzip mtime=0 oraz capture.json. HTTP 200 / 24 okresy, URL bez zmiany.
Pobranie 24.11 od 04:16:14.783582 do 04:16:20.337291 Europe/Warsaw.
Wszystkie okresy mają publikację 24.11 04:03:47.646 Europe/Warsaw.
Publikacja i oba czasy pobrania poprzedzają cutoff 24.11 09:50.

Oryginał: 18642 bajty, SHA-256
f3a0c170dc8dbd7ac2a2d154097d32c14d77d0e92813a88635e9c8ee5d2226d5.
Snapshot:
pk5-capture-sha256:11ef8931e59888236d1b09c8c9d93ef019a66f03c74a5b0dec8ccc3f3e6b6925.
H01 JWCD=12828.00000 MW, H24=14390.00000 MW. Względem czwartej obserwacji
zmienia się 15 wartości; względem pierwszej/drugiej/trzeciej: 23/23/24.

Dodano tests/test_pk5_november25_fifth.py. Test sprawdza cały wybrany profil
wartości i publikacji względem niezależnej mapy oryginalnego JSON, w tym
przeliczenie końców UTC na początki. Kontroluje cztery listy zmian,
zastąpienie wszystkich starszych publikacji, wszystkie 120 kolejności
pięciu paczek oraz zgodność CLI w obu kierunkach z --require-selection.
Lokalnie nowy test przeszedł; wszystkie źródłowe pliki zachowują identyczne
bajty. Dotychczasowych testów i raportów nie przepisano.

Nadal brak Fix1 25.11, nowej pary treningowej i kompletnego okna 30/60/90D.
Poprzedni etap 65c642e przeszedł pełne CI: 628 testów OK (run 45311356691).
Kod selekcji, produkcja JWCD 90D, FROZEN, Railway, istniejące archiwa,
PR #2 i harmonogramy pozostają bez zmian. Nie wydano prognozy.


## Checkpoint 2026-11-24 — spójny błąd walidacji uszkodzonego gzip PK5

Wspólny loader PK5 normalizuje błędy gzip/dekompresji do ValueError
z komunikatem Invalid gzip PK5 evidence, zachowując oryginalny wyjątek
jako przyczynę. Dotyczy load_pk5_capture i load_pk5_snapshot.
Sprawdzenie ścieżki pozostaje przed obsługą dekompresji; ograniczenie
read(bytes + 1), walidacja rozmiaru/hashu i pełne bramki publikacji
i obu czasów pobrania względem D-1 09:50 Europe/Warsaw pozostają aktywne.

Dwa nowe testy na tymczasowych kopiach rzeczywistej paczki 22.11 obejmują
uszkodzony nagłówek, ucięty trailer, błędny CRC oraz niepoprawny blok DEFLATE.
Oba API mają odrzucić wszystkie przypadki z jednoznacznym ValueError,
z zachowaniem BadGzipFile/EOFError/zlib.error jako przyczyny. CLI z poprawną
i uszkodzoną paczką w obu kolejnościach ma kod 2, pusty stdout, komunikat
walidacji i brak tracebacku. Nie zwraca częściowego raportu dla wcześniej
odczytanego poprawnego źródła. Bajty plików nie są zmieniane.
Lokalnie pełny moduł loadera: 8/8 testów OK.

Poprzedni etap d589883 przeszedł pełne CI: 629 testów OK (run 45318523382).
Nie wykonano pobrań live ani zapisów SQL; nie zmieniono rzeczywistych
fixture, archiwów lub raportów historycznych, modeli lub scoringu.
Produkcja JWCD 90D, FROZEN, Railway, PR #2 i harmonogramy pozostają bez zmian.


## Checkpoint 2026-11-24 — szósty rzeczywisty PK5 25.11 z dwiema publikacjami

Zapisano tests/fixtures/pse_pk5_delivery_2026-11-25_sixth: oryginalny JSON
gzip mtime=0 i capture.json, HTTP 200 / 24 okresy, URL bez zmiany.
Pobranie 24.11 od 06:16:10.611465 do 06:16:17.793439 Europe/Warsaw.
Publikacje: 06:04:07.697 i 06:13:17.249 Europe/Warsaw, po 12 okresów każda.
Publikacje i oba czasy pobrania poprzedzają własny cutoff 24.11 09:50.

Oryginał: 18641 bajtów, SHA-256
95cd2852bd810ed723dcfca17bc57d5125c58a26aca2b90acbed1511ad4398e7.
Snapshot:
pk5-capture-sha256:729a97def009adcb5d37fae268857cd97fa35df9b23ce100ba55b32d0066fd5a.
H01 JWCD=12796.00000 MW, H24=14418.00000 MW. Wszystkie 24 wartości
różnią się od każdej z pięciu wcześniejszych obserwacji.

Dodano tests/test_pk5_november25_sixth.py. Test porównuje cały profil
JWCD i publikację każdego okresu z niezależną mapą surowego JSON,
kontroluje hashe, loader, pięć list 24 zmian i zastąpienie starszych
obserwacji. Wszystkie 720 kolejności sześciu paczek dają identyczny raport;
CLI w obu kierunkach również, z --require-selection i kodem 0.
Dwa czasy publikacji pozostają przypisane do odpowiednich okresów
oryginalnego odczytu. Pliki wszystkich paczek pozostają identyczne.

Lokalnie nowy test przeszedł (1/1).

Dotychczasowych obserwacji, testów i raportu audytu pięciu dób nie zmieniono.
Nadal brak Fix1 25.11, nowej pary treningowej i kompletnego okna 30/60/90D.
Poprzedni etap 3cb877c przeszedł CI: 631 testów OK (run 45325401549).
Kod selekcji, produkcja JWCD 90D, FROZEN, Railway, istniejące archiwa,
PR #2 i harmonogramy pozostają bez zmian. Nie wydano prognozy.


## Checkpoint 2026-11-24 — wspólne pokrycie źródeł PK5 i Fix1

Dodano shadow_source_coverage.py z read-only API audit_source_coverage.
Łączy pełne raporty istniejących walidatorów PK5 i manifestów Fix1;
dopiero po walidacji wszystkich podanych źródeł klasyfikuje jawny zakres
kalendarza na obie strony / tylko wybrany PK5 / tylko Fix1 / brak obu.
Zachowuje pełną diagnostykę źródeł także spoza zakresu podsumowania,
osobne liczniki 23/24/25h i flagę konfliktów cen. Obecność obu źródeł
nie jest deklaracją dopuszczenia modelu: model_readiness_assessed=false.
Nie wykonuje SQL, sieci, zapisów, prognoz lub wnioskowania timestampów.

Nowy docs/validation/source_coverage_2026-11-25.json ma source_commit
00055ecee81723c6890fe7fdb0c04a0e9c44c0d1 i jawne ścieżki 21 obserwacji PK5
oraz siedmiu paczek Fix1 (pięć dób cen, dwa dodatkowe odczyty).
Zakres 20–25.11 obejmuje 144 okresy kalendarza:
- obie strony 20/21/22/24.11: 96 okresów;
- tylko Fix1 23.11: 24 okresy;
- tylko PK5 25.11: 24 okresy;
- brak obu: zero dób; konfliktów cen Fix1: zero.
Nie dopisano PK5 23.11 ani Fix1 25.11 i nie uzupełniono okien treningowych.
Wszystkie PK5 zachowują kontrolę publikacji i początku/końca pobrania
względem własnego D-1 09:50 Europe/Warsaw. Dowody Fix1 zawierają odrębne
czasy faktycznych odczytów; zakres nie jest symulacją ich wcześniejszej
dostępności. W tym zbiorze nie ma obserwowanych dób 23/25h.

Trzy nowe testy w tests/test_joint_source_coverage.py odtwarzają cały
checkpoint w obu kierunkach, zachowanie raportów poza węższym zakresem,
dwie doby bez obu źródeł w rozszerzonym zakresie oraz zgodność istniejących
CLI z zachowanymi raportami. Kontrolują niezmienność 63 plików źródłowych
i checkpointu. Lokalnie 3/3 nowe testy OK.

Starszych raportów i źródeł nie zmieniono; brak nowych pobrań live.
Poprzedni etap 00055ec przeszedł pełne CI: 632 testy OK (run 45332310037).
Produkcja JWCD 90D, FROZEN, Railway, istniejące archiwa, PR #2 i harmonogramy
pozostają bez zmian. Nie wydano prognozy.


## Checkpoint 2026-11-24 — siódmy PK5 25.11 z rozkładem publikacji 23+1

Zapisano tests/fixtures/pse_pk5_delivery_2026-11-25_seventh: oryginalny JSON
gzip mtime=0 i capture.json, HTTP 200 / 24 okresy, URL bez zmiany.
Pobranie 24.11 od 08:16:30.883246 do 08:16:39.727764 Europe/Warsaw.
Publikacje: 08:04:46.296 (23 okresy) oraz 08:13:52.330 (jeden okres).
Wszystkie czasy publikacji i oba czasy pobrania poprzedzają cutoff
24.11 09:50 Europe/Warsaw.

Oryginał: 18646 bajtów, SHA-256
f3ab78f8da2ab07349deacded0b0e3f8fb3f300f3e88c1ec928760ac84dec748.
Snapshot:
pk5-capture-sha256:716b000b37b3fc3294182ceffb2d2300ac0eb7587128ad1c360c5793eb4eb2fb.
H01 JWCD=12970.00000 MW, H24=15461.00000 MW. Względem szóstej obserwacji
zmieniają się 23 wartości, a względem każdej z pięciu starszych — 24.

Dodano tests/test_pk5_november25_seventh.py. Test porównuje cały profil
JWCD i publikację każdego okresu z niezależną mapą oryginalnego JSON,
kontroluje sześć list zmian i zastąpienie starszych obserwacji.
Nowa paczka jest sprawdzana na każdej z siedmiu pozycji wejścia przy obu
kierunkach kolejności starszych źródeł: 14 uporządkowań daje identyczny
raport. CLI w obu kierunkach również, z --require-selection i kodem 0.
Oryginalny rozkład publikacji 23+1 i bajty wszystkich źródeł są zachowane.
Lokalnie nowy test przeszedł (1/1).

Nie zmieniono starszych paczek, testów lub zapisanych raportów. Nadal brak
Fix1 25.11 i nowego dnia treningowego, brak kompletnego okna 30/60/90D.
Poprzedni etap a263a7a przeszedł CI: 635 testów OK (run 45339857542).
Kod selekcji, produkcja JWCD 90D, FROZEN, Railway, istniejące archiwa,
PR #2 i harmonogramy pozostają bez zmian. Nie wydano prognozy.


## Checkpoint 2026-11-24 — ósmy PK5 25.11 przed cutoff 09:50

Zapisano tests/fixtures/pse_pk5_delivery_2026-11-25_eighth: oryginalny JSON
gzip mtime=0 i capture.json, HTTP 200, 24 okresy, URL bez zmiany.
Pobranie 24.11 09:18:20.140222–09:18:28.158427 Europe/Warsaw.
Publikacja wszystkich okresów: 09:13:57.386 Europe/Warsaw.
Publikacje oraz początek i koniec pobrania poprzedzają własny cutoff
24.11 09:50 Europe/Warsaw; nie wnioskowano wcześniejszej dostępności.

Oryginał: 18652 bajty, SHA-256
34c8dbfbc916541e42dddef6da7a73be445fcad76cd50c1a2f6d850c8071a2de.
Snapshot:
pk5-capture-sha256:5a6a8f9d84c3f487924a0a2061e7ab28f92f047e2cb23148e9675fa958591e38.
H01 JWCD=12927.00000 MW, H24=15327.00000 MW. Zmiany względem obserwacji
1–7: odpowiednio 24, 24, 24, 24, 24, 23, 23 wartości.

Dodano tests/test_pk5_november25_eighth.py: niezależne odczytanie oryginalnego
JSON potwierdza JWCD i publication_ts każdego wybranego okresu, siedem list
zmian i zastąpienie wcześniejszych obserwacji. Każda z ośmiu pozycji nowej
paczki przy obu kierunkach starszych źródeł daje ten sam raport
(16 uporządkowań). Oba kierunki CLI z --require-selection dają kod 0
i identyczny raport. Bajty wszystkich 16 plików źródeł pozostają niezmienne.
Lokalnie 1/1 nowy test OK.

Przed zapisem ponownie sprawdzono head 7bb9e927 i brak aktywnego CI.
Poprzedni etap: 636 testów OK, CI 45346971543.
Nie zmieniono wcześniejszych paczek i checkpointów. Ten etap nie dostarcza
Fix1 25.11 ani nowej pary treningowej; okna 30/60/90D pozostają niekompletne.
Produkcja JWCD 90D, FROZEN, Railway, archiwa i harmonogramy bez zmian.
PR #2 nadal otwarty na swojej dotychczasowej gałęzi. Nie wydano prognozy.


## Checkpoint 2026-11-24 — CLI wspólnego audytu pokrycia PK5/Fix1

Dodano do shadow_source_coverage.py jawną ścieżkę CLI:
python shadow_source_coverage.py --start-day 2026-11-24 --end-day 2026-11-25
--source-day 2026-11-25
tests/fixtures/pse_pk5_delivery_2026-11-25_seventh/capture.json
tests/fixtures/pse_pk5_delivery_2026-11-25_eighth/capture.json
--fix1-manifest tests/fixtures/tge_delivery_2026-11-24/manifest.json
--require-selection
(powyższe argumenty jako jedno polecenie).

Wynik jest pełnym JSON istniejącego API audit_source_coverage, bez zmiany
jego formatu lub logiki. Zakres kalendarza jest obowiązkowy i jawny;
--source-day oraz --fix1-manifest można powtarzać. Wszystkie źródła przechodzą
dotychczasową walidację przed wypisaniem raportu. Niepoprawne źródła,
daty, grupy lub zakres kończą się kodem 2 i pustym stdout, bez częściowego JSON.
Domyślnie poprawne, lecz nierozstrzygnięte obserwacje PK5 pozostają diagnostyką
(kod 0); --require-selection zwraca kod 3 po pełnym raporcie, jeżeli dowolna
podana doba PK5 nie ma wyboru, również poza zakresem podsumowania.
Nie wymaga par PK5/Fix1 na każdą dobę i nie deklaruje gotowości modelu.
Konflikty Fix1 pozostają jawną diagnostyką w raporcie.

Trzy nowe testy tests/test_joint_coverage_cli.py sprawdzają rzeczywiste
dwie obserwacje PK5 25.11 i Fix1 24.11: zgodność API/CLI przy obu kolejnościach,
wybór ósmej obserwacji z cutoff 24.11 08:50 UTC oraz odrębne doby tylko PK5
i tylko Fix1. Rzeczywisty duplikat identyfikatora pozostaje bez wyboru;
oba tryby zwracają identyczny JSON z różnymi kodami 0/3. Dziewięć przypadków
błędnych źródeł/dat/grup sprawdza kod 2, pusty stdout i brak tracebacku.
Bajty siedmiu plików źródłowych nie zmieniają się. Lokalnie 3/3 testy OK.

Nie wykonano nowych pobrań, zapisów SQL ani zmian wcześniejszych fixture
i raportów. Kontrola publication_ts i początku/końca retrieved_at względem
D-1 09:50 Europe/Warsaw nadal pochodzi z istniejących walidatorów.
Poprzedni etap 1d868a4: pełne CI 637 testów OK (run 45355129074).
Okna 30/60/90D nadal niekompletne. Produkcja JWCD 90D, FROZEN, Railway,
archiwa i harmonogramy bez zmian; PR #2 pozostaje otwarty. Nie wydano prognozy.


## Checkpoint 2026-11-24 — rzeczywisty Fix1 25.11 i połączenie z PK5

Zapisano osobną paczkę tests/fixtures/tge_delivery_2026-11-25:
oryginalny HTML gzip mtime=0, referencyjny CSV z jawnymi początkami UTC
i manifest. Oficjalna sesja 24.11, dostawa 25.11, HTTP 200, 24 ceny Fixing I.
URL: https://tge.pl/energia-elektryczna-rdn?dateShow=24-11-2026.
Pobranie zakończone 24.11 o 11:15:51.127696 Europe/Warsaw
(10:15:51.127696 UTC). To czas zaobserwowanej dostępności, nie ustalony
czas publikacji TGE; nie cofano go do porannego cutoff.

HTML: 281984 bajty; SHA-256
54aa29b1c7fc331fa90fad975faacc4f9f08864705e621be61adcd821c527e11.
CSV SHA-256:
c955d5c1e260fb7687b62a737d27d48c47ffe56d9736b464f315f14ab653c9ca.
H01=944.60 PLN/MWh, H24=967.80 PLN/MWh.
Parser produkcyjnie niezmieniony: tge_parser_safe i niezależna ekstrakcja
XPath z tego samego HTML zgadzają się ze wszystkimi 24 cenami CSV.
Nie jest to niezależny oficjalny eksport.

Trzy nowe testy tests/test_tge_november25_sources.py potwierdzają hashe,
wszystkie ceny, jawną siatkę UTC oraz połączenie z ośmioma zapisanymi
obserwacjami PK5 25.11. W obu kolejnościach wybierany jest cały ósmy profil:
pk5-capture-sha256:5a6a8f9d84c3f487924a0a2061e7ab28f92f047e2cb23148e9675fa958591e38.
Siedem wcześniejszych obserwacji ma SUPERSEDED_JWCD_PUBLICATIONS.
JWCD H01=12927.00000 MW, H24=15327.00000 MW. Każdy okres zachowuje
publication_ts, start i koniec pobrania przed własnym D-1 09:50 Europe/Warsaw.
Actual_available_at pozostaje faktycznym odczytem TGE.

Nowa para dodaje 24 weryfikowalne okresy do dotychczasowych par 20/21/22/24.11
(łącznie pięć dób / 120 okresów w zachowanych źródłach).
Nie uzupełnia brakującego przed-cutoff PK5 23.11 ani okien 30/60/90D.
Test ewaluacji w chwili odczytu Fix1 i mikrosekundę wcześniej nadal daje
common_days=0, common_periods=0 i pusty ranking; para nie tworzy historii.
Lokalnie 3/3 nowe testy OK.

Starszych paczek i raportów nie zmieniono. Poprzedni etap bd7883a:
pełne CI 640 testów OK (run 45363890309).
Brak zapisów do SQL, prognoz, zmian modeli, produkcyjnego JWCD 90D,
FROZEN, Railway, archiwów i harmonogramów. PR #2 pozostaje otwarty.


## Checkpoint 2026-11-24 — kontrolny scoring Fix1 25.11 i idempotencja PostgreSQL

Dodano tests/test_tge_november25_scores.py na zachowanej paczce Fix1 25.11
i ósmym PK5 25.11. Nie pobierano nowych danych i nie zmieniono źródeł.
Kontrola używa jawnie syntetycznego profilu JWCD/20, status SHADOW,
osobny forecast_id/model_version. To nie jest wytrenowany model,
wydana prognoza ani wynik porannej prognozy.

Niezależny oracle Fraction łączy oryginalne etykiety PSE i CSV TGE;
nie korzysta z implementacji scoringu do ustalenia oczekiwanych wartości:
MAE=947.633750000000 PLN/MWh, bias=-947.633750000000 PLN/MWh,
MAPE=46.111672448270%, WAPE=53.170442154796%.
Wszystkie 24 ceny są niezerowe. Test jednostkowy porównuje cztery metryki
do 12 miejsc po przecinku z score_day.

Test integracyjny używa wyłącznie istniejącego connect_test_database
i FIX1_SHADOW_TEST_DSN: baza fix1_shadow_test na loopback, bez sekretów
lub połączeń produkcji. Po INSERT pełnej paczki dwa archiwalne REPLAY
mają zachować identyczne rekordy prices/batches/quarantine.
Scoring mikrosekundę przed batch.retrieved_at jest odrzucony bez wyniku.
W chwili faktycznej dostępności Fix1 powstaje dokładnie jeden wynik
z metrykami zgodnymi z oracle; powtórzenie z CSV i bez niego daje REPLAY.
Po zapisaniu wyniku cofnięta ewaluacja nadal musi być odrzucona, również
w obu wariantach reference_csv. Rekord wyniku i trzy tabele archiwalne
pozostają identyczne; ceny są zgodne ze wszystkimi 24 okresami paczki.

Lokalnie test jednostkowy OK; integracja PostgreSQL pominięta z powodu
braku lokalnego serwera/DSN. Pełna integracja uruchamiana jest w istniejącym
CI z izolowanym PostgreSQL. Nie deklaruje się lokalnego wykonania SQL.
Poprzedni etap 295581b: pełne CI 643 testy OK (run 45373386373).
Nie zmieniono implementacji scoringu/archiwizacji, modeli, raportów historii,
produkcji JWCD 90D, FROZEN, Railway, archiwów i harmonogramów.
PR #2 pozostaje otwarty; okna 30/60/90D nadal niekompletne.


## Checkpoint 2026-11-24 — odtwarzalny audyt pięciu par dób do 25.11

Dodano docs/validation/paired_source_audit_2026-11-25.json z source_commit
22a9e382b8b0ea6995c68c8ea3eb48bb8d0157d3 i jawnymi ścieżkami źródeł.
To osobny raport; wcześniejsze checkpointy nie są nadpisywane.
Kohorta: Fix1 20/21/22/24/25.11 oraz odpowiednio 1/1/4/6/8 obserwacji PK5.
Łącznie 20 obserwacji PK5, pięć paczek Fix1, 55 plików źródłowych.
Każda doba zachowuje cały wybrany profil oraz diagnostykę odrzuconych
publikacji. Audyt ma 120 unikalnych okresów i pięć kompletnych par dób;
najdłuższy ciąg kompletnych dób nadal wynosi trzy, bo brakuje PK5 23.11.

Ewaluacja: 24.11 11:15:51.127696 Europe/Warsaw, czyli faktyczny odczyt
Fix1 25.11. Jawny zakres celów 23–25.11: jedna doba nieobecna w parach,
dwie dopuszczone przez audyt CSV, lecz bez kompletnego treningu.
Cel 24.11 ma trzy wcześniejsze doby i braki 27/57/87 dla okien 30/60/90D;
cel 25.11 ma cztery wcześniejsze doby i braki 26/56/86.
Bieżącej doby 25.11 nie policzono jako jej własnej historii treningowej.
Brak wcześniejszych cen dostępnych dopiero po cutoff tych celów.
Common_days=0, common_periods=0, ranking=[].

Dodano tests/test_five_day_source_checkpoint.py: nowa doba na każdej
z pięciu pozycji przy obu kierunkach wcześniejszych dób daje identyczny
raport (10 uporządkowań). Testy kontrolują 120 okresów, każdą publikację
i początek/koniec pobrania względem własnego D-1 09:50 Europe/Warsaw,
a także rzeczywiste actual_available_at po własnym cutoff.
CLI w obu kierunkach zachowuje całą wcześniejszą historię mimo zakresu
celów 23–25.11 i zwraca identyczny JSON. Hashe 55 źródeł i nowego raportu
pozostają niezmienne. Lokalnie 2/2 nowe testy OK.

Nie pobierano danych live, nie zmieniono źródeł, dotychczasowych raportów,
logiki modeli lub scoringu. Poprzedni etap 22a9e38 przeszedł pełne CI:
645 testów OK (run 45382861427), w tym integracja scoringu 25.11 na PostgreSQL.
Produkcja JWCD 90D, FROZEN, Railway, archiwa i harmonogramy bez zmian.
PR #2 nadal otwarty. Nie wydano prognozy i nie utworzono rankingu modeli.


## Checkpoint 2026-11-24 — bramka konfliktów Fix1 we wspólnym CLI audytu

Dodano opcję --fail-on-conflict do shadow_source_coverage.py.
Domyślny raport i kod 0 dla poprawnych źródeł pozostają bez zmian.
Po pełnej walidacji wszystkich źródeł opcja daje kod 3, jeżeli którykolwiek
podany manifest zawiera konflikt cen Fix1. Dotyczy także dób poza jawnym
zakresem kalendarza podsumowania: ich dowody pozostają w fix1_audit.
To zachowanie jest analogiczne do --require-selection dla podanych PK5.
Obie flagi można łączyć. Błędne źródło nadal daje kod 2 i pusty stdout,
zanim zostanie wypisany jakikolwiek raport konfliktu.

Dodano tests/test_joint_coverage_conflict_cli.py. Poprawny zachowany Fix1
25.11 z ósmym PK5 zachowuje kod 0 i identyczny JSON przy obu flagach.
Drugi test tworzy wyłącznie tymczasową, jawnie syntetyczną kopię HTML/CSV
Fix1 25.11 z H01 zmienionym z 944.60 na 945.60 i spójnymi hashami.
Audyt wykrywa dokładnie konflikt 24.11 23:00 UTC, zachowując oba dowody.
W obu kolejnościach manifestów, z zakresem 25.11 oraz zakresem 26.11,
domyślny JSON pozostaje kompletny; --fail-on-conflict z --require-selection
i bez tej drugiej flagi zwraca ten sam JSON i kod 3.
Konflikt spoza zakresu nie trafia do listy konfliktów podsumowania,
ale nadal zatrzymuje tryb ścisły dzięki pełnemu fix1_audit.
Dodanie nieistniejącego manifestu na początku lub końcu wejścia daje kod 2,
pusty stdout i brak tracebacku, nawet po wcześniejszym wykryciu konfliktu.
Bajty źródeł i tymczasowej kopii nie są zmieniane przez audyt.
Lokalnie 2/2 nowe testy OK.

Nie zmieniono źródeł, wcześniejszych raportów, logiki wyboru PK5,
modeli, scoringu ani archiwizacji. Brak pobrań live, zapisów SQL i prognoz.
Poprzedni etap ffac205: pełne CI 647 testów OK (run 45392145831).
Produkcja JWCD 90D, FROZEN, Railway, archiwa, PR #2 i harmonogramy bez zmian.
Okna 30/60/90D nadal niekompletne.


## Checkpoint 2026-11-24 — jawna bramka wspólnej próby w eksporcie historii

Dodano --require-common-sample do shadow_source_collection.py.
Flaga wymaga --walk-forward-at (które nadal wymaga --format json).
Po walidacji źródeł i wykonaniu istniejącej ewaluacji brak wspólnych
ocenionych dób lub okresów daje kod 3. Pełny raport diagnostyczny pozostaje
dostępny na stdout lub w nowym pliku --output. Bez flagi zachowanie jest
dotychczasowe; brak próby nadal można odczytać diagnostycznie z kodem 0.
Kod 0 z flagą wymaga dodatnich common_days i common_periods istniejącego
walk-forward; nie zmienia kryteriów dopuszczenia, modeli ani rankingu.
Kod 2 nadal oznacza błąd wejścia/zapisu i ma pierwszeństwo przed kodem 3.

Trzy nowe testy tests/test_source_common_sample_gate.py wykorzystują
zachowany Fix1 25.11 i ósmy PK5. Cel 25.11 ma niekompletną historię;
cel 26.11 jest nieobecny w parach. W obu przypadkach JSON z flagą i bez
niej jest identyczny, common_days=common_periods=0, ranking=[],
a kod zmienia się z 0 na 3. Zachowane są 24 źródłowe okresy.
Test --output potwierdza pełny plik diagnostyczny przy kodzie 3,
pusty stdout oraz odmowę nadpisania przy kolejnym uruchomieniu
(kod 2, poprzednie bajty bez zmian, brak plików tymczasowych).
Brak ewaluacji, format CSV i nieistniejące źródło mają kod 2 bez
częściowego stdout lub pliku. Audyt nie zmienia bajtów pięciu źródeł.
Lokalnie 3/3 nowe testy OK.

Nie dodano historii, wyników modeli ani prognozy; nie wykonano pobrań live
lub zapisów SQL. Wcześniejsze checkpointy i źródła pozostają bez zmian.
Poprzedni etap 6c94a5b przeszedł CI: 649 testów OK (run 45401936866).
Produkcja JWCD 90D, FROZEN, Railway, archiwa, PR #2 i harmonogramy bez zmian.
Okna 30/60/90D nadal niekompletne.


## Checkpoint 2026-11-24 — dodatnia próba ścisłego eksportu i kontrola leakage 23/24/25h

Dodano tests/test_source_common_sample_positive.py: dwa testy używają
jawnie syntetycznych 90-dniowych historii z istniejącego generatora OLS.
To kontrola eksportera i silnika modeli, nie nowe rzeczywiste dane TGE/PSE.
Zastąpiony jest wyłącznie lokalny loader kolekcji: każde wywołanie otrzymuje
świeżą kopię danych w pamięci. Faktyczny evaluate_csv_rows, przygotowanie
okien, OLS, dni podobne, mediana oraz scoring działają bez mockowania.
Test nie sprawdza parsowania/pochodzenia plików; te bramki pozostają
przedmiotem dotychczasowych testów rzeczywistych źródeł.

Dodatnie przypadki: 29.03.2026 (23h), 25.11.2026 (24h), 25.10.2026 (25h).
Każdy ma 90 wcześniejszych dób plus cel, 91 dób dopuszczonych przez audyt
CSV, dokładnie jeden oceniony cel i 23/24/25 wspólnych okresów.
OLS30/60/90, similar_shape, similar_level i median4 mają identyczne
liczniki próby. Znana syntetyczna relacja cena=2*JWCD+10 daje MAE OLS
mniejsze niż 1e-24. JSON z --require-common-sample i bez flagi jest identyczny,
oba wywołania main zwracają sukces (kod 0).

Drugi test opóźnia wyłącznie actual_available_at poprzedniej doby do
mikrosekundy po cutoff celu 25.10.2026. Wszystkie 91 dób nadal przechodzi
audyt istnienia/proweniencji CSV, ale realny walk-forward odrzuca cel
w ols30 i wskazuje tę dobę w late_training_actual_days.
Diagnostyka 30/60/90D pokazuje jedną cenę dostępną po cutoff.
Common_days=common_periods=0, ranking=[]; tryb ścisły zwraca 3,
domyślny 0 przy identycznym pełnym JSON. Syntetyczne wejścia są zachowane.
Lokalnie 2/2 nowe testy OK.

Brak nowych pobrań, fixture, zapisów SQL, prognoz i rzeczywistego rankingu.
Nie zmieniono implementacji modeli, eksportera ani wcześniejszych raportów.
Poprzedni etap 54253fe: pełne CI 652 testy OK (run 45412401987).
Rzeczywiste okna 30/60/90D nadal niekompletne. Produkcja JWCD 90D, FROZEN,
Railway, archiwa, PR #2 i harmonogramy pozostają bez zmian.


## Checkpoint 2026-11-24 — pierwszy rzeczywisty PK5 dla dostawy 26.11

Zapisano tests/fixtures/pse_pk5_delivery_2026-11-26: oryginalny JSON
gzip mtime=0 i capture.json, HTTP 200, URL bez zmiany, 24 okresy.
Pobranie 24.11 17:16:03.557295–17:16:10.615456 Europe/Warsaw
(16:16:03.557295–16:16:10.615456 UTC).
Publikacja wszystkich okresów: 24.11 17:03:47.487 Europe/Warsaw.
Właściwy cutoff dostawy 26.11 to 25.11 09:50 Europe/Warsaw
(25.11 08:50 UTC); wszystkie czasy są wcześniejsze. Nie wnioskowano
porannego odczytu lub przyszłego stanu danych.

Oryginał: 18626 bajtów, SHA-256
e1478f352a662a5e7c79e54143a0c1b5cc688cbb3d547f900198923aab3b0c9a.
Snapshot:
pk5-capture-sha256:5f4e085ac37c4852d6207a8f391bacb3037eb1382ee5cb4e4b46a7aac7dba873.
H01 JWCD=14927.00000 MW, H24=15041.00000 MW.

Dodano tests/test_pk5_november26_sources.py. Pierwszy test weryfikuje
raw hash, metadane, komplet etykiet, wszystkie wartości JWCD i jawne UTC
z niezależnej mapy oryginalnego JSON (koniec okresu minus godzina),
24 publikacje i oba czasy pobrania. Istniejący adapter oraz audyt wybierają
ten sam cały snapshot; CLI --require-selection zwraca kod 0 i identyczny
raport. Bajty źródeł pozostają niezmienne.
Drugi test zmienia wyłącznie tymczasową kopię metadanych: ukończenie
dokładnie na cutoff jest dopuszczone, mikrosekunda później jest odrzucona
przez oba API loadera. CLI z poprawną i spóźnioną kopią zwraca kod 2,
pusty stdout i brak tracebacku. Oryginał nie jest przepisywany;
zmienione czasy nie są dowodem faktycznego pobrania.
Lokalnie 2/2 nowe testy OK.

Nowa obserwacja nie dostarcza Fix1 26.11 ani nowej pary treningowej.
Dotychczasowych źródeł i checkpointów nie zmieniono.
Poprzedni etap 2626bd3 przeszedł CI: 654 testy OK (run 45423876341).
Brak zapisów SQL, prognoz, zmian modeli, produkcji JWCD 90D, FROZEN,
Railway, archiwów, PR #2 i harmonogramów. Okna 30/60/90D niekompletne.


## Checkpoint 2026-11-24 — drugi PK5 26.11 z publikacjami 11+13

Zapisano osobną paczkę tests/fixtures/pse_pk5_delivery_2026-11-26_second:
oryginalny JSON gzip mtime=0 i capture.json, HTTP 200, 24 okresy,
URL bez zmiany. Pobranie 24.11 18:15:53.543207–18:16:01.875893
Europe/Warsaw (17:15:53.543207–17:16:01.875893 UTC).
Publikacje 18:03:32.118 (11 okresów) i 18:13:27.320 (13 okresów)
Europe/Warsaw. Obie publikacje i oba czasy pobrania są przed właściwym
cutoff dostawy: 25.11 09:50 Europe/Warsaw (08:50 UTC).

Oryginał: 18626 bajtów, SHA-256
2b2dd523d43a7b3f48e689c9b1f2bf714147397b1f387607d5b2b38ece83c8a3.
Snapshot:
pk5-capture-sha256:8934706605a66edc27caf6bd4a9e57628433d21313cd106802c1865c2be778e8.
JWCD H01=14931.00000 MW, H24=15038.00000 MW.
Względem pierwszej obserwacji zmieniają się 23 wartości.

Dodano tests/test_pk5_november26_second.py. Niezależna mapa oryginalnego
JSON potwierdza JWCD i publication_ts każdego wybranego okresu.
Loader weryfikuje obie paczki; publikacje i początek/koniec pobrania są
sprawdzane względem właściwego cutoff. Audyt w obu kolejnościach wybiera
cały drugi profil, z zachowaniem podziału publikacji 11+13.
Starsza paczka pozostaje w diagnostyce jako SUPERSEDED_JWCD_PUBLICATIONS.
Lista 23 zmienionych okresów zgadza się z oryginalnymi wartościami.
CLI --require-selection w obu kierunkach daje identyczny JSON i kod 0.
Cztery źródłowe pliki zachowują identyczne bajty. Lokalnie 1/1 test OK.

Nie zmieniono pierwszej paczki ani wcześniejszych raportów.
Nadal brak Fix1 26.11 i nowej pary treningowej; okna 30/60/90D niekompletne.
Poprzedni etap 0ec8855: pełne CI 656 testów OK (run 45435384071).
Produkcja JWCD 90D, FROZEN, Railway, archiwa, PR #2 i harmonogramy bez zmian.
Brak zapisów SQL i wydanej prognozy; ten etap nie zastępuje raportu 18:00.


## Checkpoint 2026-11-24 — ponowny rzeczywisty odczyt Fix1 25.11 i replay

Zapisano osobną paczkę tests/fixtures/tge_delivery_2026-11-25_recaptured:
oryginalny HTML gzip mtime=0, CSV z jawnymi UTC i manifest.
Sesja 24.11, dostawa 25.11; HTTP 200, 24 ceny Fixing I.
URL https://tge.pl/energia-elektryczna-rdn?dateShow=24-11-2026.
Pobranie zakończone 24.11 o 19:15:55.492126 Europe/Warsaw
(18:15:55.492126 UTC). Nie jest to dowód wcześniejszej publikacji;
pierwszy odczyt pozostał z 11:15:51.127696 Europe/Warsaw.

Nowy HTML: 426225 bajtów, SHA-256
c5d92ab18825e6f5afec5fda2b86ac2f544682aa94af4ade1c8a622bfc72434d.
CSV SHA-256 c955d5c1e260fb7687b62a737d27d48c47ffe56d9736b464f315f14ab653c9ca:
identyczny z pierwszym odczytem, wszystkie 24 ceny bez zmian.
Surowe HTML-e różnią się. H01=944.60 PLN/MWh, H24=967.80 PLN/MWh.

Dodano tests/test_tge_november25_recapture.py. Test źródeł potwierdza
odrębne hashe HTML, późniejszy timestamp, identyczne ceny/CSV/siatkę UTC
oraz zgodność parsera i niezależnej ekstrakcji XPath z tego samego HTML.
Sześć plików obu obserwacji zachowuje identyczne bajty po odczytach.

Integracja w istniejącym izolowanym PostgreSQL wstawia pierwszą paczkę,
następnie importuje ponowną/pierwszą/ponowną jako REPLAY. Ceny i ich
przyjęty batch/timestamp pozostają identyczne, inserted_periods=0,
scoring_blocked_by_quarantine=false. Nowy surowy odczyt zostaje
zachowany jako druga obserwacja batches; powtórzenia nie dodają kolejnych.
Sprawdzane są pełne raw_html/retrieved_at obu batchy, 24 ceny i brak
kwarantanny. To nie jest nadpisanie zaakceptowanego archiwum.
Lokalnie test źródeł OK; integracja pominięta bez lokalnego serwera/DSN,
do potwierdzenia w pełnym CI z bazą fix1_shadow_test na loopback.

Nie zmieniono pierwszej paczki, starszych checkpointów, implementacji
archiwizacji, modeli ani scoringu. Brak nowych par treningowych, prognoz,
zmian produkcji JWCD 90D, FROZEN, Railway, istniejących archiwów, PR #2
lub harmonogramów. Poprzedni etap b5e89c5: CI 657 testów OK
(run 45446868058). Okna 30/60/90D nadal niekompletne.


## Checkpoint 2026-11-24 — scoring 25.11 zachowuje przyjętą dostępność po recapture

Rozszerzono tests/test_tge_november25_recapture.py o test integracyjny
test_scoring_keeps_first_accepted_availability_in_both_capture_orders.
Używa dwóch rzeczywistych odczytów Fix1 25.11, identycznego CSV oraz
dotychczasowej syntetycznej kontroli JWCD/20 z ósmego PK5.
Nie jest to nowa prognoza ani ocena modelu produkcyjnego.

Dla obu kolejności zaakceptowania paczek (pierwszy→późniejszy oraz
późniejszy→pierwszy) test zapisuje jeden kontrolny wynik. MAE/MAPE/WAPE/bias
muszą odpowiadać istniejącemu niezależnemu oracle Fraction dla 25.11.
Wersja actual i zapisany actual_captured_at_utc pozostają związane
z paczką przyjętą jako pierwsza do izolowanej bazy, także gdy po niej
zaimportowano obserwację historycznie wcześniejszą.

Po imporcie drugiej paczki jako REPLAY pozostają dwa dowody raw i 24 ceny,
zero kwarantanny i jeden niezmieniony wynik scoringu. accepted_capture
w diagnostyce importu nadal wskazuje przyjęty hash/timestamp.
Scoring z CSV i bez CSV musi zwrócić REPLAY z identycznym wynikiem.
Ewaluacja mikrosekundę przed przyjętą dostępnością jest odrzucona zarówno
przed pierwszym scoringiem, jak i po recapture oraz zapisaniu wyniku.
Wszystkie cztery tabele pozostają niezmienne po odrzuconych żądaniach/replay.
Sześć źródłowych plików obu odczytów Fix1 pozostaje bez zmian.

Lokalnie test źródeł OK; dwa testy integracyjne modułu pominięto
z powodu braku lokalnego PostgreSQL/DSN. Nowy test wymaga potwierdzenia
w istniejącym CI z fix1_shadow_test na loopback; bez sekretów produkcji.
Poprzedni etap feff538 przeszedł CI: 659 testów OK (run 45457859803),
w tym realny recapture/replay 25.11 w izolowanej bazie.

Nie zmieniono implementacji scoringu/archiwizacji ani źródeł i checkpointów.
Brak pobrań live, prognoz, zmian produkcji JWCD 90D, FROZEN, Railway,
archiwów, PR #2 lub harmonogramów. Rzeczywiste okna 30/60/90D niekompletne.


## Checkpoint 2026-11-24 — trzeci rzeczywisty PK5 26.11

Zapisano tests/fixtures/pse_pk5_delivery_2026-11-26_third: oryginalny JSON
gzip mtime=0 i capture.json, HTTP 200, 24 okresy, URL bez zmiany.
Pobranie 24.11 21:15:51.986013–21:15:58.941358 Europe/Warsaw
(20:15:51.986013–20:15:58.941358 UTC).
Publikacja wszystkich okresów: 21:03:37.156 Europe/Warsaw.
Publikacje oraz początek i koniec pobrania są przed właściwym cutoff
25.11 09:50 Europe/Warsaw (08:50 UTC) dla dostawy 26.11.

Oryginał: 18616 bajtów, SHA-256
687565dbbd1838969e9a5a862cdf8e59c80166f90907bb0ca8cb86271bd7c138.
Snapshot:
pk5-capture-sha256:1e9e2024cf786c97227e9c4ae81cbb744f8d0c387ca00be30f618f45e24cc3ff.
JWCD H01=15092.00000 MW, H24=15273.00000 MW.
Wszystkie 24 wartości różnią się od każdej z dwóch wcześniejszych obserwacji.

Dodano tests/test_pk5_november26_third.py. Test porównuje JWCD i publikację
każdego okresu z niezależną mapą oryginalnego JSON oraz kontroluje hashe,
loader, właściwy cutoff i dwie listy zmian. Wszystkie sześć kolejności
trzech obserwacji daje identyczny raport i cały trzeci profil;
starsze paczki pozostają jako SUPERSEDED_JWCD_PUBLICATIONS.
CLI --require-selection w obu kierunkach daje identyczny JSON i kod 0.
Sześć źródłowych plików pozostaje niezmiennych. Lokalnie 1/1 test OK.

Nie zmieniono starszych paczek lub raportów. Brak Fix1 26.11 i nowej
pary treningowej; rzeczywiste okna 30/60/90D nadal niekompletne.
Poprzedni etap 537dfe2: CI 660 testów OK (run 45468495079), w tym scoring
25.11 zachowujący przyjęty czas dostępności w obu kolejnościach recapture.
Brak zapisów SQL, wydanej prognozy, zmian produkcji JWCD 90D, FROZEN,
Railway, istniejących archiwów, PR #2 lub harmonogramów.


## Checkpoint 2026-11-24 — granice dat celu przed odczytem źródeł

shadow_source_collection.py sprawdza teraz jawne --target-from/--target-to
pod kątem date.min/date.max przed wywołaniem load_history_collection.
Obie granice były już nieobsługiwane przez evaluate_csv_rows; wcześniej
eksporter mógł odczytać i przetworzyć kolekcję przed ich odrzuceniem.
Teraz zgłasza Supported target date bounds required z kodem 2,
bez odczytu plików, uruchomienia ewaluacji lub publikacji eksportu.
Pozostała logika zakresu i wyniki poprawnych wejść pozostają bez zmian.

Dodano tests/test_source_target_bounds.py: trzy testy obejmują oba
parametry i obie skrajne daty. Wywołanie main potwierdza, że loader,
ewaluacja i publisher nie zostały wywołane, stdout jest pusty.
Test subprocess używa nieistniejących źródeł i potwierdza pierwszeństwo
błędu daty: kod 2, brak tracebacku lub częściowego stdout, brak nowego
pliku albo identyczne bajty istniejącego pliku i brak plików tymczasowych.
Daty sąsiadujące 0001-01-02 / 9999-12-30 przechodzą tę kontrolę do
istniejącego loadera; nie deklaruje to gotowości modelu dla takich dat.
Lokalnie 3/3 testy OK.

Nie pobierano danych live, nie dodano fixture lub prognoz i nie wykonano SQL.
Źródła, wcześniejsze checkpointy, scoring i modele pozostają bez zmian.
Poprzedni etap 2910507: CI 661 testów OK (run 45479154421).
Produkcja JWCD 90D, FROZEN, Railway, archiwa, PR #2 i harmonogramy bez zmian.
Rzeczywiste okna 30/60/90D nadal niekompletne.


## Checkpoint 2026-11-24 — czwarty PK5 26.11 z publikacjami 10+14

Zapisano tests/fixtures/pse_pk5_delivery_2026-11-26_fourth: oryginalny JSON
gzip mtime=0 i capture.json. HTTP 200, URL bez zmiany, 24 okresy.
Pobranie 24.11 23:15:49.712318–23:15:56.748125 Europe/Warsaw
(22:15:49.712318–22:15:56.748125 UTC).
Publikacje: 23:04:18.486 dla 10 okresów i 23:13:32.407 dla 14 okresów,
Europe/Warsaw. Wszystkie publikacje i oba czasy pobrania poprzedzają
właściwy cutoff dostawy 26.11: 25.11 09:50 Europe/Warsaw (08:50 UTC).

Oryginał: 18615 bajtów, SHA-256
1aceca37a8417226986eda0a64227ee74901e5c3cc366d287dede1c5ad376670.
Snapshot:
pk5-capture-sha256:448d67d63ad28d7bfd0618f7f50dd20b04ad59ab813696d0d5c017dfc1aceff8.
JWCD H01=15108.00000 MW, H24=15288.00000 MW.
Wszystkie 24 wartości różnią się od każdej z trzech starszych obserwacji.

Dodano tests/test_pk5_november26_fourth.py. Niezależna mapa oryginalnego
JSON sprawdza JWCD i publication_ts każdego okresu. Zachowany jest podział
publikacji 10+14, w tym różne czasy H01 i H24. Loader kontroluje hashe,
publikacje, oba czasy pobrania i cutoff każdej paczki.
Wszystkie 24 kolejności czterech obserwacji dają identyczny raport
i cały czwarty profil; trzy starsze mają SUPERSEDED_JWCD_PUBLICATIONS.
Trzy listy 24 zmian są zgodne z oryginalnymi wartościami.
CLI --require-selection w obu kierunkach daje identyczny JSON i kod 0.
Osiem plików źródeł pozostaje niezmiennych. Lokalnie 1/1 test OK.

Nie zmieniono wcześniejszych źródeł i checkpointów. Brak Fix1 26.11,
nowej pary treningowej oraz kompletnych okien 30/60/90D.
Poprzedni etap 32e66fe: CI 664 testy OK (run 45489506646).
Brak zapisów SQL, wydanej prognozy, zmian modeli, produkcji JWCD 90D,
FROZEN, Railway, istniejących archiwów, PR #2 i harmonogramów.


## Checkpoint 2026-11-25 — wspólne pokrycie źródeł do dostawy 26.11

Dodano osobny docs/validation/source_coverage_2026-11-26.json,
source_commit 9bb4eb6941ce72363130c79c1055c45b1d1991a1.
Jawna kohorta obejmuje 27 obserwacji PK5 dla sześciu dób (20/21/22/24/25/26.11)
oraz dziewięć odczytów Fix1 dla sześciu dób (20–25.11).
To 81 zachowanych plików źródłowych; wcześniejszy raport pokrycia nie jest
nadpisywany. Nie wykonano nowych pobrań live.

Zakres 20–26.11 ma 168 okresów:
- obie strony 20/21/22/24/25.11: 120 okresów;
- tylko PK5 26.11: 24 okresy;
- tylko Fix1 23.11: 24 okresy;
- brak obu: zero dób; konfliktów cen Fix1: zero.
PK5 wybiera sześć pełnych profili / 144 okresy. Dla 26.11 wybrana jest
czwarta obserwacja z cutoff 25.11 08:50 UTC (09:50 Europe/Warsaw).
Każda obserwacja przechodzi istniejące bramki publication_ts i początku/
końca pobrania względem własnego cutoff. Dziewięć odczytów Fix1 zachowuje
odrębne hashe i faktyczne czasy dostępności; recapture nie tworzy nowej doby.
Wszystkie obserwowane doby są 24h; kubełki 23/25h mają zera, bez deklaracji
rzeczywistego pokrycia DST. model_readiness_assessed=false.

Dodano tests/test_source_coverage_november26.py: dwa testy odtwarzają
cały checkpoint przez API przy obu kierunkach dób, obserwacji i manifestów,
oraz przez CLI z --require-selection i --fail-on-conflict. Oba kierunki CLI
dają kod 0, pusty stderr i identyczny pełny JSON. Testy kontrolują
klasyfikację luk, liczniki obserwacji/okresów i wybrany snapshot 26.11.
Hashe wszystkich 81 źródeł i nowego checkpointu są identyczne po audycie.
Lokalnie 2/2 nowe testy OK.

Nowy raport nie uzupełnia PK5 23.11 lub Fix1 26.11 i nie tworzy rankingu.
Rzeczywiste okna 30/60/90D nadal niekompletne. Nie zmieniono implementacji
audytów, modeli, scoringu, archiwizacji, wcześniejszych raportów lub źródeł.
Poprzedni etap 9bb4eb6: CI 665 testów OK (run 45499432661).
Brak SQL, prognoz, zmian produkcji JWCD 90D, FROZEN, Railway, archiwów,
PR #2 lub harmonogramów.


## Checkpoint 2026-11-25 — piąty PK5 26.11 z publikacjami 11+13

Zapisano tests/fixtures/pse_pk5_delivery_2026-11-26_fifth: oryginalny JSON
gzip mtime=0 i capture.json, HTTP 200, URL bez zmiany, 24 okresy.
Pobranie 25.11 01:15:54.642393–01:16:00.813056 Europe/Warsaw
(00:15:54.642393–00:16:00.813056 UTC).
Publikacje: 01:04:02.558 (11 okresów) i 01:13:07.508 (13 okresów),
Europe/Warsaw. Publikacje i oba czasy pobrania są przed właściwym
cutoff dostawy 26.11: 25.11 09:50 Europe/Warsaw (08:50 UTC).

Oryginał: 18612 bajtów, SHA-256
c0c6c87d0b4a0c0ae270177d68e6e5cdb61fdb1d05461b675e8a098cbc7a04e5.
Snapshot:
pk5-capture-sha256:9d545a7db8e423d95b189e644128224ecca9eabf60adf07d8104b1212426abe4.
JWCD H01=15149.00000 MW, H24=15330.00000 MW.
Wszystkie 24 wartości różnią się od każdej z czterech starszych obserwacji.

Dodano tests/test_pk5_november26_fifth.py. Test porównuje JWCD i publication_ts
każdego okresu z niezależną mapą oryginalnego JSON, hashe, loader i cutoff.
Wszystkie 120 kolejności pięciu paczek daje identyczny raport i cały piąty
profil, z zachowanym rozkładem publikacji 11+13; starsze obserwacje mają
SUPERSEDED_JWCD_PUBLICATIONS. Cztery listy 24 zmian zgadzają się z oryginałami.
CLI --require-selection w obu kierunkach daje ten sam JSON i kod 0.
Dziesięć plików źródeł zachowuje identyczne bajty. Lokalnie 1/1 test OK.

Dotychczasowych paczek i raportów, w tym checkpointu pokrycia bazującego
na czterech obserwacjach 26.11, nie zmieniono. Nowa obserwacja nie dostarcza
Fix1 26.11 ani nowej pary treningowej; okna 30/60/90D nadal niekompletne.
Poprzedni etap 6866c68: CI 667 testów OK (run 45508699024).
Brak SQL, prognoz, zmian modeli, produkcji JWCD 90D, FROZEN, Railway,
istniejących archiwów, PR #2 i harmonogramów.


## Checkpoint 2026-11-25 — szósty rzeczywisty PK5 26.11

Zapisano tests/fixtures/pse_pk5_delivery_2026-11-26_sixth: oryginalny JSON
gzip mtime=0 i capture.json, HTTP 200, URL bez zmiany, 24 okresy.
Pobranie 25.11 02:16:05.973684–02:16:13.065497 Europe/Warsaw
(01:16:05.973684–01:16:13.065497 UTC).
Publikacje: 02:03:27.496 dla 11 okresów i 02:13:21.490 dla 13 okresów,
Europe/Warsaw. Publikacje oraz początek i koniec pobrania są przed
właściwym cutoff dostawy 26.11: 25.11 09:50 Europe/Warsaw (08:50 UTC).

Oryginał: 18616 bajtów, SHA-256
8e28cc5c81133aa1117548fe5874aa6622d7a29d542f2218955b3afacaf27908.
Snapshot:
pk5-capture-sha256:ff29c624959980cd1d866ed9b58c1fdfe0c2b0c4127a22e56eb9db5a98423825.
JWCD H01=15169.00000 MW, H24=15314.00000 MW.
Wszystkie 24 wartości różnią się od każdej z pięciu starszych obserwacji.

Dodano tests/test_pk5_november26_sixth.py. Test porównuje JWCD i publication_ts
każdego okresu z niezależną mapą oryginalnego JSON, kontroluje hashe, loader,
właściwy cutoff i pięć list 24 zmian. Wszystkie 720 kolejności sześciu
obserwacji daje identyczny raport i cały szósty profil; nie miesza okresów
między odczytami. Zachowany jest podział publikacji 11+13, starsze paczki
pozostają jako SUPERSEDED_JWCD_PUBLICATIONS. CLI --require-selection w obu
kierunkach daje identyczny JSON i kod 0. Dwanaście plików źródeł pozostaje
niezmiennych. Lokalnie 1/1 test OK.

Nie zmieniono wcześniejszych paczek ani checkpointów. Nadal brak Fix1 26.11,
nowej pary treningowej i kompletnych rzeczywistych okien 30/60/90D.
Poprzedni etap 5d2d9d5: CI 668 testów OK (run 45516863802).
Brak SQL, wydanej prognozy, zmian modeli, produkcji JWCD 90D, FROZEN,
Railway, istniejących archiwów, PR #2 i harmonogramów.


## Checkpoint 2026-11-25 — siódmy PK5 26.11 z publikacjami 9+15

Zapisano tests/fixtures/pse_pk5_delivery_2026-11-26_seventh: oryginalny JSON
gzip mtime=0 i capture.json, HTTP 200, URL bez zmiany, 24 okresy.
Pobranie 25.11 03:15:57.706188–03:16:05.807576 Europe/Warsaw
(02:15:57.706188–02:16:05.807576 UTC).
Publikacje: 03:03:57.130 (9 okresów) oraz 03:13:17.023 (15 okresów),
Europe/Warsaw. Wszystkie publikacje i oba czasy pobrania są przed
właściwym cutoff dostawy 26.11: 25.11 09:50 Europe/Warsaw (08:50 UTC).

Oryginał: 18612 bajtów, SHA-256
2851732b4c7d568ba84832ef86c1d80c3d081d430013c3da4c4b5bbc11cc1ba0.
Snapshot:
pk5-capture-sha256:37e87f0ee7dfa033979d980d110f47e9a1e3218d8f58dee24e5e90b26e00062d.
JWCD H01=15168.00000 MW, H24=15311.00000 MW.
Względem szóstej obserwacji zmienia się 16 wartości; względem każdej
z pięciu starszych — 24.

Dodano tests/test_pk5_november26_seventh.py. Test porównuje cały profil
JWCD i publication_ts każdego okresu z niezależną mapą oryginalnego JSON,
kontroluje hashe, loader, właściwy cutoff i sześć list zmian.
Nowa paczka na każdej z siedmiu pozycji przy obu kierunkach starszych
obserwacji daje ten sam raport (14 uporządkowań), z zachowaniem publikacji
9+15 i całego siódmego profilu. Nie jest to test wszystkich 5040 permutacji.
Starsze obserwacje mają SUPERSEDED_JWCD_PUBLICATIONS; CLI --require-selection
w obu kierunkach daje identyczny JSON i kod 0. Czternaście plików źródeł
pozostaje niezmiennych. Lokalnie 1/1 test OK.

Nie zmieniono wcześniejszych paczek ani checkpointów. Nadal brak Fix1 26.11,
nowej pary treningowej i kompletnych rzeczywistych okien 30/60/90D.
Poprzedni etap 3ffbb41: CI 669 testów OK (run 45524617846).
Brak SQL, wydanej prognozy, zmian modeli, produkcji JWCD 90D, FROZEN,
Railway, istniejących archiwów, PR #2 i harmonogramów.


## Checkpoint 2026-11-25 — ósmy rzeczywisty PK5 26.11

Zapisano tests/fixtures/pse_pk5_delivery_2026-11-26_eighth: oryginalny JSON
gzip mtime=0 i capture.json, HTTP 200, URL bez zmiany, 24 okresy.
Pobranie 25.11 04:15:56.052018–04:16:03.531061 Europe/Warsaw
(03:15:56.052018–03:16:03.531061 UTC).
Publikacja wszystkich okresów: 04:04:23.552 Europe/Warsaw.
Publikacje i oba czasy pobrania poprzedzają cutoff dostawy 26.11:
25.11 09:50 Europe/Warsaw (08:50 UTC).

Oryginał: 18612 bajtów, SHA-256
1043f7c480486a51a770f152334f1125dd51e63f08992471ae9b903176c9019f.
Snapshot:
pk5-capture-sha256:8cf52b0377b429b43def553f884b517b631d89172b49b661d951a819a78f3a3d.
JWCD H01=15168.00000 MW, H24=15311.00000 MW.
Zmiany względem obserwacji 1–7: 24, 24, 24, 24, 24, 17, 6 wartości.
Niezmienione H01/H24 nadal mają nową publikację z ósmego odczytu.

Dodano tests/test_pk5_november26_eighth.py. Niezależna mapa oryginalnego
JSON potwierdza JWCD i publication_ts każdego wybranego okresu, hashe,
loader, właściwy cutoff i siedem list zmian. Ósma paczka na każdej
z ośmiu pozycji przy obu kierunkach starszych obserwacji daje ten sam
raport (16 uporządkowań); wybierany jest cały ósmy profil. Starsze paczki
pozostają jako SUPERSEDED_JWCD_PUBLICATIONS. CLI --require-selection
w obu kierunkach daje identyczny JSON i kod 0. Szesnaście plików źródeł
pozostaje niezmiennych. Lokalnie 1/1 test OK.

Nie zmieniono wcześniejszych paczek i checkpointów. Nadal brak Fix1 26.11,
nowej pary treningowej i kompletnych rzeczywistych okien 30/60/90D.
Poprzedni etap bcd111b: CI 670 testów OK (run 45531849285).
Brak SQL, wydanej prognozy, zmian modeli, produkcji JWCD 90D, FROZEN,
Railway, istniejących archiwów, PR #2 i harmonogramów.


## Checkpoint 2026-11-25 — walidacja daty i czasów metadanych PK5 przed gzip

Wspólny loader shadow_source_history._load_pk5_evidence sprawdza teraz
delivery_date i parsuje retrieved_at_utc/retrieval_completed_at_utc
przed rozwiązaniem ścieżki i otwarciem skompresowanego payloadu.
Brakujący timestamp jest przekazywany jako None do istniejącego ścisłego
parse_capture_timestamp: daje ValueError z komunikatem walidacji zamiast
KeyError po dekompresji. Oba API load_pk5_capture/load_pk5_snapshot korzystają
z tej samej kolejności. Poprawne metadane zachowują dotychczasowy wynik.

Nie zmieniono reguł strefy, precyzji, hashy, limitów gzip ani cutoff.
Po odczycie nadal wykonywany jest pełny prepare_pk5_snapshot, który
sprawdza publikacje, kolejność pobrania oraz D-1 09:50 Europe/Warsaw.
To wcześniejsze odrzucanie błędnej daty/formatu czasów, nie pomijanie
weryfikacji oryginalnego JSON lub jego dostępności.

Dodano tests/test_pk5_capture_metadata_order.py: trzy testy na zachowanej
ósmej paczce PK5 26.11 i tymczasowych kopiach metadanych.
Niepoprawna data dostawy oraz brak/null/bool/liczba/lista/niepełna data/
czas bez strefy/nadmiarowa precyzja dla obu timestampów są odrzucane
z ValueError przed gzip.open przez oba API. Poprawny odczyt zachowuje
snapshot zgodny z bezpośrednim adapterem i identyczne oryginalne bajty.
CLI z poprawną i pozbawioną timestampu paczką w obu kolejnościach ma
kod 2, pusty stdout, komunikat walidacji i brak tracebacku.
Kopie nie są zmieniane przez loader. Lokalnie 3/3 testy OK.

Brak nowych pobrań live, zmian fixture, wcześniejszych checkpointów,
modeli, scoringu lub archiwizacji. Poprzedni etap b7dba10:
CI 671 testów OK (run 45538892970). Rzeczywiste okna 30/60/90D niekompletne.
Brak SQL, prognoz, zmian produkcji JWCD 90D, FROZEN, Railway, archiwów,
PR #2 lub harmonogramów.


## Checkpoint 2026-11-25 — dziewiąty rzeczywisty PK5 26.11

Zapisano tests/fixtures/pse_pk5_delivery_2026-11-26_ninth: oryginalny JSON
gzip mtime=0 i capture.json, HTTP 200, URL bez zmiany, 24 okresy.
Pobranie 25.11 06:17:11.110248–06:17:18.085849 Europe/Warsaw
(05:17:11.110248–05:17:18.085849 UTC).
Publikacja wszystkich okresów: 06:13:01.452 Europe/Warsaw.
Publikacje i oba czasy pobrania są przed właściwym cutoff dostawy 26.11:
25.11 09:50 Europe/Warsaw (08:50 UTC).

Oryginał: 18620 bajtów, SHA-256
90c5599c0737602a84407f836889b97b225bd9181381f265a28b1493e6d27c03.
Snapshot:
pk5-capture-sha256:1b6bb2595a5afe24461195c9d4692527ddd16386f3d6c2af4a0b8bc5546fe6e8.
JWCD H01=15167.00000 MW, H24=15302.00000 MW.
Wszystkie 24 wartości różnią się od każdej z ośmiu starszych obserwacji.

Dodano tests/test_pk5_november26_ninth.py. Test porównuje JWCD i publication_ts
każdego okresu z niezależną mapą oryginalnego JSON, kontroluje hashe, loader,
właściwy cutoff i osiem list zmian. Nowa paczka na każdej z dziewięciu
pozycji przy obu kierunkach starszych obserwacji daje ten sam pełny raport
(18 uporządkowań). Wybierany jest cały dziewiąty profil, starsze pozostają
jako SUPERSEDED_JWCD_PUBLICATIONS. CLI --require-selection w obu kierunkach
daje identyczny JSON i kod 0. Osiemnaście plików źródeł pozostaje
niezmiennych. Lokalnie 1/1 test OK.

Wcześniejsze paczki i checkpointy pozostają bez zmian. Brak Fix1 26.11,
nowej pary treningowej i kompletnych rzeczywistych okien 30/60/90D.
Poprzedni etap 559ddfa: CI 674 testy OK (run 45545332664), w tym wcześniejsze
odrzucanie niepoprawnych dat/czasów PK5 przed dekompresją.
Brak SQL, prognoz, zmian modeli, produkcji JWCD 90D, FROZEN, Railway,
istniejących archiwów, PR #2 i harmonogramów.


## Checkpoint 2026-11-25 — dziesiąty rzeczywisty PK5 26.11

Zapisano tests/fixtures/pse_pk5_delivery_2026-11-26_tenth: oryginalny JSON
gzip mtime=0 i capture.json, HTTP 200, URL bez zmiany, 24 okresy.
Pobranie 25.11 07:15:10.795033–07:15:18.130773 Europe/Warsaw
(06:15:10.795033–06:15:18.130773 UTC).
Publikacja wszystkich okresów: 07:12:31.241 Europe/Warsaw.
Publikacje i oba czasy pobrania są przed cutoff dostawy 26.11:
25.11 09:50 Europe/Warsaw (08:50 UTC).

Oryginał: 18626 bajtów, SHA-256
f412b5ea08cbca4076b0b2d8b3b3344152b727bc88da01d84f4482a3048ea43a.
Snapshot:
pk5-capture-sha256:39b7e03589491fecf75e1180679b43a602c83d643b8fa4c0a349d31ad41dd860.
JWCD H01=15259.00000 MW, H24=15413.00000 MW.
Wszystkie 24 wartości różnią się od każdej z dziewięciu starszych obserwacji.

Dodano tests/test_pk5_november26_tenth.py. Niezależna mapa oryginalnego
JSON potwierdza JWCD i publication_ts każdego okresu. Test kontroluje
hashe, loader, cutoff i dziewięć list 24 zmian. Nowa paczka na każdej
z dziesięciu pozycji przy obu kierunkach starszych obserwacji daje ten sam
pełny raport (20 uporządkowań); wybierany jest cały dziesiąty profil.
Starsze paczki mają SUPERSEDED_JWCD_PUBLICATIONS. CLI --require-selection
w obu kierunkach daje identyczny JSON i kod 0. Dwadzieścia plików źródeł
pozostaje niezmiennych. Lokalnie 1/1 test OK.

Nie zmieniono wcześniejszych paczek i raportów. Nadal brak Fix1 26.11,
nowej pary treningowej i kompletnych rzeczywistych okien 30/60/90D.
Poprzedni etap 346146a: CI 675 testów OK (run 45552643707).
Brak SQL, wydanej prognozy, zmian modeli, produkcji JWCD 90D, FROZEN,
Railway, istniejących archiwów, PR #2 i harmonogramów.


## Checkpoint 2026-11-25 — jedenasty rzeczywisty PK5 26.11

Zapisano tests/fixtures/pse_pk5_delivery_2026-11-26_eleventh: oryginalny JSON
gzip mtime=0 i capture.json, HTTP 200, URL bez zmiany, 24 okresy.
Pobranie 25.11 08:12:48.388265–08:12:55.917532 Europe/Warsaw
(07:12:48.388265–07:12:55.917532 UTC).
Publikacja wszystkich okresów: 08:03:57.326 Europe/Warsaw.
Publikacje i oba czasy pobrania są przed cutoff dostawy 26.11:
25.11 09:50 Europe/Warsaw (08:50 UTC).

Oryginał: 18628 bajtów, SHA-256
e7de15e01060e6858078c9d17e8d7d76bb6635b0d730084cd234943edd7ae2ea.
Snapshot:
pk5-capture-sha256:965f23ed3a0a49b140b73852b24a13bf3eb18e6e0c481c567cec95cfe59534d1.
JWCD H01=15279.00000 MW, H24=15433.00000 MW.
Wszystkie 24 wartości różnią się od każdej z dziesięciu starszych obserwacji.

Dodano tests/test_pk5_november26_eleventh.py. Niezależna mapa oryginalnego
JSON potwierdza JWCD i publication_ts każdego okresu. Test kontroluje
hashe, loader, cutoff i dziesięć list 24 zmian. Nowa paczka na każdej
z jedenastu pozycji przy obu kierunkach starszych obserwacji daje ten sam
pełny raport (22 uporządkowania); wybierany jest cały jedenasty profil.
Starsze paczki mają SUPERSEDED_JWCD_PUBLICATIONS. CLI --require-selection
w obu kierunkach daje identyczny JSON i kod 0. Dwadzieścia dwa pliki
źródłowe pozostają niezmienne. Lokalnie 1/1 test OK.

Nie zmieniono wcześniejszych paczek i raportów. Nadal brak Fix1 26.11,
nowej pary treningowej i kompletnych rzeczywistych okien 30/60/90D.
Poprzedni etap 35ef8b6: CI 676 testów OK (run 45559364914).
Brak SQL, wydanej prognozy, zmian modeli, produkcji JWCD 90D, FROZEN,
Railway, istniejących archiwów, PR #2 i harmonogramów.


## Checkpoint 2026-11-25 — dwunasty rzeczywisty PK5 26.11

Zapisano tests/fixtures/pse_pk5_delivery_2026-11-26_twelfth: oryginalny JSON
gzip mtime=0 i capture.json, HTTP 200, URL bez zmiany, 24 okresy.
Pobranie 25.11 09:18:38.059345–09:18:45.960798 Europe/Warsaw
(08:18:38.059345–08:18:45.960798 UTC).
Publikacja wszystkich okresów: 09:13:16.396 Europe/Warsaw.
Publikacje i oba czasy pobrania są przed cutoff dostawy 26.11:
25.11 09:50 Europe/Warsaw (08:50 UTC).

Oryginał: 18630 bajtów, SHA-256
949fa732b8a9450058747d952578f89280f7c9f399da0f3975689e60811050b2.
Snapshot:
pk5-capture-sha256:75a701bffe9f79b38839b75c6213c6ddba0783fd7331f253e046fb42627d5b0f.
JWCD H01=15311.00000 MW, H24=15356.00000 MW.
Względem jedenastej obserwacji zmieniły się 23 wartości JWCD; względem
każdej z dziesięciu wcześniejszych — 24. Publikacje są nowe dla wszystkich
okresów, również dla okresu o niezmienionej wartości.

Dodano tests/test_pk5_november26_twelfth.py. Niezależna mapa oryginalnego
JSON potwierdza JWCD i publication_ts każdego okresu. Test kontroluje
hashe, loader, cutoff i jedenaście dokładnych list zmian. Nowa paczka
na każdej z dwunastu pozycji przy obu kierunkach starszych obserwacji
daje ten sam pełny raport (24 uporządkowania); wybierany jest cały
dwunasty profil. Starsze paczki mają SUPERSEDED_JWCD_PUBLICATIONS.
CLI --require-selection w obu kierunkach daje identyczny JSON i kod 0.
Dwadzieścia cztery pliki źródłowe pozostają niezmienne.
Lokalnie 1/1 test OK.

Nie zmieniono wcześniejszych paczek i raportów. Nadal brak zachowanego
Fix1 26.11, nowej pary treningowej i kompletnych rzeczywistych okien
30/60/90D. Poprzedni etap 204a679: CI 677 testów OK (run 45566516199).
Brak SQL, wydanej prognozy, zmian modeli, produkcji JWCD 90D, FROZEN,
Railway, istniejących archiwów, PR #2 i harmonogramów.


## Checkpoint 2026-11-25 — bramka czasów pobrania przed odczytem PK5

Zweryfikowano head 79a275c i CI 45575696503: 678 testów OK.
PR #2 pozostaje otwarty, z osobnej gałęzi shadow/tge-parser-validation-20261029.

W shadow_source_history._load_pk5_evidence dodano przed odczytem gzip
sprawdzenie kolejności retrieval start/end oraz obu czasów względem
D-1 09:50 Europe/Warsaw. Dotyczy obu loaderów load_pk5_capture
i load_pk5_snapshot. Powody odrzucenia pozostają takie jak w adapterze:
INVALID_RETRIEVAL_ORDER, RETRIEVAL_STARTED_AFTER_CUTOFF,
RETRIEVAL_COMPLETED_AFTER_CUTOFF. Niepoprawne czasy nie otwierają payloadu,
nawet gdy wskazany plik nie istnieje. Dopuszczone metadane nadal przechodzą
pełną walidację gzip, rozmiaru, SHA-256, publikacji i kompletności okresów
w prepare_pk5_snapshot. Równość cutoff jest nadal dopuszczona.

Dodano tests/test_pk5_retrieval_metadata_gate.py: lokalnie 3/3 testy OK.
Na tymczasowych, wyraźnie syntetycznych kopiach metadanych dwunastej
rzeczywistej paczki 26.11 sprawdzono start i koniec o 1 mikrosekundę
po cutoff, odwróconą kolejność, brak otwarcia gzip przez oba loadery,
kod CLI 2 i pusty stdout dla obu kolejności poprawnej/błędnej paczki.
Dokładny cutoff zapisany jako 08:50 UTC i 09:50 +01:00 daje ten sam
snapshot i rzeczywiste 24 wiersze. Uszkodzony gzip nadal jest odrzucany.
Syntetycznych timestampów nie zapisano jako rzeczywistych obserwacji;
oryginalne pliki pozostają identyczne.

Brak nowych pobrań live, nowych par treningowych i kompletnych rzeczywistych
okien 30/60/90D. Brak zmian produkcji JWCD 90D, FROZEN, Railway, istniejących
archiwów, modeli, PR #2 i harmonogramów.


## Checkpoint 2026-11-25 — rzeczywisty Fix1 dla dostawy 26.11

Zweryfikowano head 31f3719 i CI 45583220217: 681 testów OK.
PR #2 pozostaje otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.

Zapisano tests/fixtures/tge_delivery_2026-11-26: oryginalny HTML gzip
mtime=0, referencję CSV z jawnymi UTC i manifest. Źródło:
https://tge.pl/energia-elektryczna-rdn?dateShow=25-11-2026
HTTP 200, 24 ceny, 282975 bajtów HTML. Faktyczny koniec pobrania:
25.11.2026 11:15:02.707749 Europe/Warsaw (10:15:02.707749 UTC).
To czas dostępności zachowanego dowodu, nie ustalony czas publikacji TGE.

SHA-256 HTML:
bcde630ab8ac4175e7cae26d44fee3eda443ef4dadaee6e2e8a08f278d78d9b9.
SHA-256 CSV:
b9cde57d7bc107edcfcd010e0f4aff06456001740f94b7a1139bf4e25ee373e0.
Fix1 H01=960.00 PLN/MWh, H24=930.00 PLN/MWh.
Referencja pochodzi z niezależnego od parsera odczytu lxml tej samej
oficjalnej tabeli; nie jest drugim niezależnym eksportem urzędowym.

Dodano tests/test_tge_november26_sources.py: lokalnie 3/3 testy OK.
Parser, XPath, CSV i manifest zgadzają się dla każdego z 24 okresów UTC.
Połączenie z dwunastoma zachowanymi obserwacjami PK5 wybiera w całości
dwunastą, z JWCD H01=15311.00000 i H24=15356.00000 MW.
Jedenaście starszych ma SUPERSEDED_JWCD_PUBLICATIONS. Na każdej z 12
pozycji najnowszej paczki przy obu kierunkach starszych danych wynik
jest identyczny (24 uporządkowania). Publikacja i oba czasy pobrania
PK5 są przed własnym cutoff 25.11 09:50 Europe/Warsaw.
actual_available_at pozostaje rzeczywistym końcem pobrania Fix1.

Powstała nowa kompletna para źródłowa dla 26.11, ale nie kompletny
zbiór treningowy 30/60/90D. Test pojedynczej pary przed dostępnością
Fix1 i dokładnie przy niej potwierdza brak wspólnego rankingu i zero
wspólnych okresów. Nie wydano prognozy ani wyników skuteczności modelu.
Wcześniejsze paczki i checkpointy pozostają bez zmian. Nowa paczka jest
materiałem testowym, nie zapisem do istniejących archiwów produkcji.
Brak zmian produkcji JWCD 90D, FROZEN, Railway, modeli, PR #2 i harmonogramów.


## Checkpoint 2026-11-25 — scoring kontrolny i kwarantanna dla 26.11

Zweryfikowano head 1e6c92e i CI 45593439960: 684 testy OK.
PR #2 pozostaje otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.

Dodano tests/test_tge_november26_scores.py na zachowanym rzeczywistym
HTML/CSV Fix1 26.11 oraz dwunastym PK5 sprzed cutoff. Kontrola syntetyczna
JWCD/20 nie jest modelem, wydaną prognozą ani pomiarem trafności modelu.
Niezależny rachunek Fraction łączy etykiety źródłowego PSE z CSV TGE:
MAE=466.859166666667, bias=-466.859166666667,
MAPE=33.596121569446%, WAPE=35.452699337624%.
Wszystkie 24 ceny rzeczywiste są niezerowe. Wartości porównano z score_day
z dokładnością 12 miejsc. Lokalnie test rachunku OK; 2 testy PostgreSQL
pominięte z powodu braku lokalnego FIX1_SHADOW_TEST_DSN. Istniejące CI
uruchamia je na izolowanym PostgreSQL 16, bez sekretów produkcji.

Test SQL wymaga INSERT całych 24 cen, dwóch niezmieniających REPLAY,
odrzucenia scoringu 1 mikrosekundę przed faktycznym pobraniem Fix1,
INSERT jednego wyniku dokładnie przy dostępności i niezmieniających
REPLAY z referencją i bez. Cofnięcie evaluated_at pozostaje blokowane
również po zapisaniu wyniku. Ceny, dowody i kwarantanna nie mogą się zmienić.

Drugi test SQL tworzy wyłącznie w pamięci jawnie syntetyczny konflikt H01
960.00→961.00 z pasującą zmienioną referencją i hashami; lokalna walidacja
potwierdza zmianę dokładnie jednego okresu. Po zaakceptowaniu oryginału
i zapisaniu wyniku konflikt musi otrzymać QUARANTINE, bez nadpisania cen
lub scoringu. Ponowienie konfliktu i oryginału utrzymuje blokadę dnia,
dwa dowody, jedną kwarantannę i jeden wcześniejszy wynik. Scoring starego
oraz nowego forecast_id, z referencją lub bez, jest blokowany. Syntetyczny
konflikt nie jest fixture ani oficjalną obserwacją.

Brak nowych pobrań, zmian istniejących danych i kompletnych rzeczywistych
okien 30/60/90D. Brak prognoz, zmian modeli, produkcji JWCD 90D, FROZEN,
Railway, istniejących archiwów, PR #2 i harmonogramów.


## Checkpoint 2026-11-25 — sześć rzeczywistych par i audyt walk-forward

Zweryfikowano head ab88347 i CI 45602658617: 687 testów OK, w tym
dwa testy SQL scoringu i kwarantanny dla 26.11. PR #2 pozostaje otwarty
z osobnej gałęzi shadow/tge-parser-validation-20261029.

Dodano nowy, odtwarzalny docs/validation/paired_source_audit_2026-11-26.json.
Nie zmieniono wcześniejszych checkpointów. Jawna kohorta zawiera pary
20, 21, 22, 24, 25 i 26.11: 144 okresy, 32 obserwacje PK5, 6 manifestów
Fix1 i 82 oryginalne pliki. Dla 26.11 uwzględniono wszystkie 12
zachowanych PK5 i wybrano cały dwunasty profil. Czas ewaluacji
25.11 10:15:02.707749 UTC to rzeczywisty koniec pobrania Fix1 26.11,
nie domniemany czas publikacji urzędowej.

Audyt źródeł: 6 kompletnych par dziennych, najdłuższy ciąg 3 dni.
Dla każdego z 144 wierszy publication_ts, retrieved_at i zakończenie
pobrania PK5 są nie później niż własny D-1 09:50 Europe/Warsaw,
a actual_available_at Fix1 jest po nim. Brak zachowanego dowodu PK5
dla 23.11 nie został uzupełniony ani pominięty w zakresie kalendarza.

Walk-forward obejmuje cele 23–26.11: 4 dni kalendarza, 1 nieobecny
w sparowanym CSV i 3 dopuszczone, ale bez wspólnego scoringu.
Dla celu 24.11 dostępne są 3 wcześniejsze dni (braki 27/57/87);
dla 25.11 — 4 dni (26/56/86); dla 26.11 — 5 dni (25/55/85).
Żaden dopuszczony wcześniejszy Fix1 nie jest po cutoff swojego celu.
Wspólne dni i okresy=0, ranking pusty. To diagnostyka niekompletnych
rzeczywistych okien, nie wynik porównania sześciu modeli.

Dodano tests/test_six_day_source_checkpoint.py: lokalnie 2/2 testy OK.
Nowy dzień w każdej z sześciu pozycji, przy obu kierunkach wcześniejszych
dni, daje identyczny pełny checkpoint (12 uporządkowań). Zweryfikowano
hashe 82 plików źródłowych i nowego raportu przed/po odczycie.
CLI w obu kierunkach daje identyczny pełny JSON: tryb diagnostyczny
kod 0, --require-common-sample kod 3, bez stderr i bez częściowego wyniku.
Pierwsze pięć dni pozostaje historią treningową przy ocenie późniejszych
celów; test sprawdza pokrycie każdego okna, nie tylko łączną liczbę dni.

Brak nowych pobrań, modeli, prognoz, zmian produkcji JWCD 90D, FROZEN,
Railway, istniejących archiwów, PR #2 i harmonogramów. Rzeczywiste dane
DST 23/25h nie zostały dopuszczone przez standardowy adapter 24h.


## Checkpoint 2026-11-25 — jawny przedział pobrania TGE

Zweryfikowano head e150aa6 i CI 45614665871: 689 testów OK.
PR #2 pozostaje otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.

tools/capture_tge_validation.capture zapisuje teraz
retrieval_started_at_utc bezpośrednio przed rozpoczęciem pobrania.
Dotychczasowe retrieved_at_utc nadal oznacza zakończenie pobrania
i pozostaje czasem actual_available_at. Przedział obejmuje również
ewentualne retry. Cofnięcie zegara między startem a końcem jest odrzucane
przed ekstrakcją tabeli i zapisem HTML/CSV.

shadow_ingest_manifest.load_batches sprawdza opcjonalny start: pełny
timestamp ze strefą i najwyżej sześcioma cyframi ułamka, start nie później
niż koniec. Walidacja jest przed rozwiązywaniem ścieżek i odczytem payloadu.
Starsze manifesty bez pola pozostają poprawne; nie zgadujemy ani nie
dopisujemy ich brakującego startu. Start może być przed cutoff, jeżeli
koniec jest po nim — nie wolno użyć początku żądania jako dostępności
wyniku. Reguła Fix1 completion > D-1 09:50 pozostaje bez zmian.
To dodatkowy dowód w manifestach, bez zmiany tożsamości batcha,
schematu bazy, cen, wyników scoringu lub wcześniejszych checkpointów.

Dodano tests/test_tge_retrieval_interval.py: lokalnie 3/3 testy OK.
Mock pobrania używa zachowanego rzeczywistego HTML 26.11; potwierdzono,
że start odczytano przed fetch, koniec po fetch, a oryginalne hashe
HTML/CSV oraz availability w batchu są zachowane. Cofnięcie o 1 mikrosekundę
daje błąd bez ekstrakcji i bez plików. Tymczasowe kopie manifestu sprawdzają
równoważne strefy UTC/+01:00, równość start=koniec i start przed cutoff,
oraz odrzucenie null/bool/liczby/listy/niepełnej daty/braku strefy/
nadmiarowej precyzji/startu o 1 mikrosekundę po końcu przed dostępem do
payloadu. Stary manifest daje identyczny batch, oryginalne pliki są niezmienne.
Syntetyczne czasy testowe nie zostały zapisane jako rzeczywiste obserwacje.

Brak nowych pobrań live, prognoz, modeli i zmian produkcji JWCD 90D,
FROZEN, Railway, istniejących archiwów, PR #2 i harmonogramów.
Rzeczywiste okna 30/60/90D pozostają niekompletne.


## Checkpoint 2026-11-25 — ponowny rzeczywisty Fix1 26.11 z przedziałem pobrania

Zweryfikowano head 65ec4ec i CI 45621453552: 692 testy OK.
PR #2 pozostaje otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.

Zapisano tests/fixtures/tge_delivery_2026-11-26_recaptured: oryginalny HTML
gzip mtime=0, CSV i manifest. Oficjalna sesja:
https://tge.pl/energia-elektryczna-rdn?dateShow=25-11-2026
HTTP 200, 24 ceny, 427203 bajty HTML. Faktyczny przedział pobrania:
25.11 15:16:13.417100–15:16:25.081374 Europe/Warsaw
(14:16:13.417100–14:16:25.081374 UTC).
To czasy pobrania, nie ustalony czas publikacji TGE.

SHA-256 HTML:
a629bcb09b4474501fdd41194fb66d5d118fdf0abb63d51b20889a2a9ebbc318.
SHA-256 CSV pozostaje
b9cde57d7bc107edcfcd010e0f4aff06456001740f94b7a1139bf4e25ee373e0.
Oryginalny HTML różni się od porannego (282975 bajtów), lecz wszystkie
24 ceny i jawne okresy UTC są takie same: H01=960.00, H24=930.00 PLN/MWh.
Starszy manifest nie otrzymał dopisanego początku pobrania.

Dodano tests/test_tge_november26_recapture.py: lokalny test parsera,
niezależnego XPath, hashy, równości CSV i walidacji nowego przedziału OK;
2 testy PostgreSQL pominięte lokalnie z powodu braku testowego DSN.
Istniejące CI wykonuje je na izolowanym PostgreSQL 16, bez sekretów produkcji.

Pierwszy test SQL wymaga INSERT oryginału i REPLAY ponownego pobrania,
zachowania 24 cen i pierwotnego accepted_capture, dwóch różnych surowych
HTML oraz braku kwarantanny. Powtarzane importy nie mogą zmieniać tabel.
Drugi test sprawdza obie kolejności przyjęcia dowodów i syntetyczny scoring
kontrolny z test_tge_november26_scores: dostępność wyniku pozostaje czasem
pierwszego zaakceptowanego dowodu, bez przesuwania jej przez REPLAY.
Ocena 1 mikrosekundę wcześniej jest blokowana, z referencją lub bez.
Zachowuje się jeden wynik, 24 ceny, dwa dowody i zero kwarantann;
wszystkie sześć plików obu paczek pozostaje niezmiennych.

Ponowne pobranie nie jest nowym dniem treningowym. Wcześniejsze kohorty,
checkpointy i źródła pozostają bez zmian. Brak prognoz, zmian modeli,
produkcji JWCD 90D, FROZEN, Railway, istniejących archiwów, PR #2
i harmonogramów. Rzeczywiste okna 30/60/90D pozostają niekompletne.


## Checkpoint 2026-11-25 — pierwszy rzeczywisty PK5 dla dostawy 27.11

Zweryfikowano head 39e914a i CI 45632495064: 695 testów OK, w tym
testy SQL ponownego importu i scoringu Fix1 26.11. PR #2 pozostaje
otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.

Zapisano tests/fixtures/pse_pk5_delivery_2026-11-27: oryginalny JSON
gzip mtime=0 i capture.json. Źródło:
https://api.raporty.pse.pl/api/pk5l-wp?%24filter=business_date+eq+%272026-11-27%27
HTTP 200, URL odpowiedzi zgodny, 24 okresy, 18629 bajtów JSON.
Faktyczny przedział pobrania 25.11 16:15:09.919466–16:15:18.185876
Europe/Warsaw (15:15:09.919466–15:15:18.185876 UTC).
Publikacja wszystkich 24 okresów: 25.11 16:04:02.447 Europe/Warsaw.
Publikacje i oba czasy pobrania są przed własnym cutoff dostawy 27.11:
26.11 09:50 Europe/Warsaw (08:50 UTC). Nie użyto cutoff dostawy 26.11.

SHA-256 oryginału:
3c4f81e6fbe54dfc0caa49a3ad7767f8b472a7a3e0e348b12f27fd1ecc665aa9.
Snapshot:
pk5-capture-sha256:93c655b4d6a0760309cd71695ba97fe93aec5d0269aaa78912f46313c783304b.
JWCD H01=14179.00000 MW, H24=14200.00000 MW.

Dodano tests/test_pk5_november27_sources.py: lokalnie 2/2 testy OK.
Test porównuje wszystkie JWCD z oryginalnym JSON, etykiety PSE,
datę dostawy i końce okresów UTC z kanonicznymi początkami,
hashe, publikacje, oba czasy pobrania, loader, selektor i pełny raport
CLI --require-selection. Oryginalne pliki pozostają identyczne.
Wyłącznie tymczasowe syntetyczne kopie metadanych sprawdzają dopuszczenie
dokładnego cutoff i odrzucenie końca pobrania o 1 mikrosekundę później;
CLI przy poprawnej i spóźnionej paczce daje kod 2 bez częściowego JSON.
Syntetyczne timestampy nie zostały zapisane jako rzeczywiste obserwacje.

Brak zachowanego Fix1 27.11; sam PK5 nie tworzy nowej pary treningowej.
Wcześniejsze kohorty i checkpointy pozostają bez zmian, rzeczywiste
okna 30/60/90D niekompletne. Brak wydanej prognozy, zmian modeli,
produkcji JWCD 90D, FROZEN, Railway, istniejących archiwów, PR #2
i harmonogramów.


## Checkpoint 2026-11-25 — drugi rzeczywisty PK5 dla dostawy 27.11

Zweryfikowano head d0c9c02 i CI 45643285704: 697 testów OK.
PR #2 pozostaje otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.

Zapisano tests/fixtures/pse_pk5_delivery_2026-11-27_second: oryginalny
JSON gzip mtime=0 i capture.json, HTTP 200, URL zgodny, 24 okresy,
18629 bajtów JSON. Faktyczny przedział pobrania:
25.11 17:13:15.988805–17:13:23.223141 Europe/Warsaw
(16:13:15.988805–16:13:23.223141 UTC).
Publikacje wszystkich 24 okresów: 25.11 17:03:52.439 Europe/Warsaw.
Publikacje i oba czasy pobrania są przed własnym cutoff dostawy 27.11:
26.11 09:50 Europe/Warsaw (08:50 UTC).

SHA-256 oryginału:
563c6f7e879b5ed0bc30124b8163fc781cc156cc1d2826420454573b763df79e.
Snapshot:
pk5-capture-sha256:68d33e010d8307bab7a31d4ab22446288b998fee87830e7f6f6b9cdefc580e08.
JWCD H01=14182.00000 MW, H24=14202.00000 MW.
Względem pierwszej obserwacji zmieniły się 23 wartości; wszystkie
24 publikacje są nowsze, także dla okresu o tej samej wartości.

Dodano tests/test_pk5_november27_second.py: lokalnie 1/1 test OK.
Niezależna mapa surowego JSON potwierdza JWCD i publication_ts każdego
okresu obu obserwacji, hashe, loader i cutoff. Audyt wybiera cały drugi
profil i odrzuca pierwszy jako SUPERSEDED_JWCD_PUBLICATIONS.
Dokładna lista 23 zmienionych okresów zgadza się z oryginalnymi danymi.
API i CLI --require-selection w obu kolejnościach dają identyczny pełny
JSON i kod 0. Cztery pliki źródłowe pozostają niezmienne.

Brak zachowanego Fix1 27.11, nowej pary treningowej i kompletnych
rzeczywistych okien 30/60/90D. Wcześniejsze kohorty i checkpointy
pozostają bez zmian. Brak wydanej prognozy, zmian modeli, produkcji
JWCD 90D, FROZEN, Railway, istniejących archiwów, PR #2 i harmonogramów.


## Checkpoint 2026-11-25 — atomowa publikacja nowych plików dowodowych

Zweryfikowano head d0e0977 i CI 45652025190: 698 testów OK.
PR #2 pozostaje otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.

Zmieniono tools/capture_tge_validation._write_new_evidence, używane także
przez tools.capture_pk5_validation. Zamiast pisać bezpośrednio do nazwy
docelowej, helper zapisuje plik tymczasowy w tym samym katalogu, wykonuje
flush i fsync, zamyka plik, a następnie publikuje go przez wyłączny hard link.
Docelowa nazwa staje się widoczna dopiero dla kompletnego pliku. Kolizja
istniejącej nazwy nadal daje FileExistsError bez nadpisania danych.
Blok finally usuwa plik tymczasowy również po błędzie zapisu/synchronizacji/
publikacji. Nie zmieniono formatu bajtów, timestampów, hashy ani reguł cutoff.
To atomowość pojedynczego nowego pliku, nie nowy mechanizm transakcji wielu
plików ani zmiana PostgreSQL. Nie zadeklarowano synchronizacji katalogu
lub pełnej odporności całej paczki na awarię systemu.

Dodano tests/test_atomic_capture_evidence.py: lokalnie 3/3 testy OK.
Sprawdzono fsync przed publikacją i kompletność 1 MiB payloadu, nieobecność
nazwy docelowej przed linkiem oraz odrzucenie powtórnego zapisu identycznych
i innych bajtów bez nadpisania. Wstrzyknięte błędy fsync/link nie pozostawiają
docelowego ani tymczasowego pliku, a ponowienie działa. Ośmiu testowych
konkurujących zapisujących w izolowanym katalogu daje dokładnie jednego
zwycięzcę i siedem FileExistsError; zachowana jest cała zawartość zwycięzcy
i brak plików staging. Testy nie korzystają z sieci, bazy ani sekretów.

Brak nowych pobrań i zmian zachowanych źródeł, prognoz, modeli,
produkcji JWCD 90D, FROZEN, Railway, istniejących archiwów, PR #2
i harmonogramów. Rzeczywiste okna 30/60/90D pozostają niekompletne.


## Checkpoint 2026-11-25 — trzeci rzeczywisty PK5 dla dostawy 27.11

Zweryfikowano head f1cf50e i CI 45663524864: 701 testów OK.
PR #2 pozostaje otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.

Zapisano tests/fixtures/pse_pk5_delivery_2026-11-27_third: oryginalny
JSON gzip mtime=0 i capture.json, HTTP 200, URL odpowiedzi zgodny,
24 okresy, 18631 bajtów JSON. Pliki utworzono helperem atomowej publikacji.
Faktyczne pobranie 25.11 19:12:41.927081–19:12:49.283269 Europe/Warsaw
(18:12:41.927081–18:12:49.283269 UTC).
Publikacja wszystkich okresów: 25.11 19:03:57.513 Europe/Warsaw.
Publikacje i oba czasy pobrania są przed własnym cutoff dostawy 27.11:
26.11 09:50 Europe/Warsaw (08:50 UTC).

SHA-256 oryginału:
48963f555cd5a90eab77747c078bc2482db75368ed5807776f3f69f18bbffd87.
Snapshot:
pk5-capture-sha256:98857900c7eb1f16add0f329ac4d8cbbde711e03bd226911ab268cb16c8d8102.
JWCD H01=14068.00000 MW, H24=14160.00000 MW.
Zmieniły się 23 wartości względem pierwszej obserwacji i 24 względem
drugiej. Publikacje wszystkich okresów są nowsze od obu poprzednich.

Dodano tests/test_pk5_november27_third.py: lokalnie 1/1 test OK.
Niezależna mapa oryginalnego JSON potwierdza wartości i publication_ts,
hashe, loader i właściwy cutoff trzech paczek. Test sprawdza dokładne
listy 23/24 zmian oraz pełny raport we wszystkich sześciu permutacjach.
Wybierany jest cały trzeci profil; oba starsze mają
SUPERSEDED_JWCD_PUBLICATIONS. CLI --require-selection w obu kierunkach
daje identyczny JSON i kod 0. Sześć plików źródłowych pozostaje niezmiennych.

Brak zachowanego Fix1 27.11, nowej pary treningowej i kompletnych
rzeczywistych okien 30/60/90D. Wcześniejsze kohorty i checkpointy
pozostają bez zmian. Brak wydanej prognozy, zmian modeli, produkcji
JWCD 90D, FROZEN, Railway, istniejących archiwów, PR #2 i harmonogramów.


## Checkpoint 2026-11-25 — synchronizowana publikacja manifestu TGE

Zweryfikowano head 56473e4 i CI 45672952837: 702 testy OK.
PR #2 pozostaje otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.

tools/capture_tge_validation.write_manifest korzysta teraz z tego samego
_write_new_evidence co pliki dowodów. Najpierw serializuje cały manifest
do UTF-8, potem zapisuje plik tymczasowy, flush/fsync, zamyka i publikuje
wyłącznym hard linkiem. Wcześniejszy zapis manifestu miał atomowy link,
ale bez fsync. Błąd serializacji występuje teraz przed tworzeniem pliku
tymczasowego. Istniejący manifest nadal nie może być nadpisany.
Format indent=2, domyślne escapowanie JSON i brak końcowego newline
pozostają zgodne z wcześniejszym write_manifest.

Dodano tests/test_atomic_capture_manifest.py: lokalnie 2/2 testy OK.
Na zachowanym rzeczywistym manifeście ponownego Fix1 26.11 sprawdzono
kompletne, zgodne bajty i fsync przed publikacją. Próba zastąpienia
istniejącego manifestu pozostawia oryginał. Wstrzyknięte błędy fsync/link
oraz nieserializowalny obiekt nie pozostawiają manifestu ani stagingu;
tymczasowe pliki kontrolne HTML/CSV pozostają identyczne. Po błędzie
poprawne ponowienie publikuje pełny manifest. Oryginalny manifest fixture
pozostaje bez zmian. Dotychczasowe testy współbieżnych publikacji
i błędów serializacji są nadal w pełnym CI.

Zakres to atomowość i synchronizacja zawartości pojedynczego manifestu.
Nie deklarujemy transakcji wielu plików, synchronizacji katalogu ani
pełnej odporności paczki na utratę zasilania. Brak nowych pobrań, zmian
danych, prognoz, modeli, produkcji JWCD 90D, FROZEN, Railway, istniejących
archiwów, PR #2 i harmonogramów. Okna 30/60/90D nadal niekompletne.


## Checkpoint 2026-11-25 — czwarty rzeczywisty PK5 dla dostawy 27.11

Zweryfikowano head 06a341e i CI 45684282683: 704 testy OK.
PR #2 pozostaje otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.

Zapisano tests/fixtures/pse_pk5_delivery_2026-11-27_fourth: oryginalny
JSON gzip mtime=0 i capture.json, HTTP 200, URL odpowiedzi zgodny,
24 okresy, 18620 bajtów JSON. Faktyczne pobranie:
25.11 21:13:02.336651–21:13:08.920533 Europe/Warsaw
(20:13:02.336651–20:13:08.920533 UTC).
Publikacja wszystkich okresów: 25.11 21:03:27.278 Europe/Warsaw.
Publikacje i oba czasy pobrania są przed własnym cutoff dostawy 27.11:
26.11 09:50 Europe/Warsaw (08:50 UTC).

SHA-256 oryginału:
1d76724a0935ec669b5385b5b994bae3d3b03968527dca5cbee7d2f4fb43e518.
Snapshot:
pk5-capture-sha256:22de18bb9b5158a9453f1e1989a39c1e61745de8630c38b4d22dbe76ffbed897.
JWCD H01=14015.00000 MW, H24=14154.00000 MW.
Zmiany względem kolejnych wcześniejszych obserwacji: 24, 24 i 23 okresy.
Publikacje wszystkich okresów są nowsze od trzech wcześniejszych paczek.

Dodano tests/test_pk5_november27_fourth.py: lokalnie 1/1 test OK.
Niezależne mapy oryginalnego JSON potwierdzają JWCD i publication_ts,
hashe, loader i właściwy cutoff. Test sprawdza dokładne listy zmian oraz
identyczny pełny raport we wszystkich 24 permutacjach czterech paczek.
Wybierany jest cały czwarty profil, starsze mają
SUPERSEDED_JWCD_PUBLICATIONS. CLI --require-selection w obu kierunkach
daje identyczny JSON i kod 0. Osiem plików źródłowych pozostaje niezmiennych.

Brak zachowanego Fix1 27.11, nowej pary treningowej i kompletnych
rzeczywistych okien 30/60/90D. Wcześniejsze kohorty i checkpointy
pozostają bez zmian. Brak wydanej prognozy, zmian modeli, produkcji
JWCD 90D, FROZEN, Railway, istniejących archiwów, PR #2 i harmonogramów.


## Checkpoint 2026-11-25 — pokrycie źródeł 20–27.11

Zweryfikowano head 9212c18 i CI 45692958178: 705 testów OK.
PR #2 pozostaje otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.

Dodano nowy docs/validation/source_coverage_2026-11-27.json, bez zmiany
wcześniejszych checkpointów. Jawna kohorta: 39 obserwacji PK5 w 7 dniach
(2/3/4/6/8/12/4 dla 20/21/22/24/25/26/27.11), 11 pobrań Fix1
w 7 dniach 20–26.11, razem 111 plików źródłowych. Obejmuje oba rzeczywiste
pobrania Fix1 26.11; identyczne ceny nie zwiększają liczby dni.

Zakres kalendarza 20–27.11 obejmuje 8 dni i 192 okresy:
- oba źródła: 20, 21, 22, 24, 25, 26.11 — 6 dni / 144 okresy;
- tylko PK5: 27.11 — 1 dzień / 24 okresy;
- tylko Fix1: 23.11 — 1 dzień / 24 okresy;
- bez obu źródeł: 0 dni; konfliktów cen Fix1: 0.

Audyt wybiera 7 całych profili PK5 (168 okresów), dla 26.11 dwunasty,
dla 27.11 czwarty. Wszystkie źródła są walidowane po publikacjach,
retrieved_at i zakończeniu pobrania względem ich własnego D-1 09:50.
Zakres zawiera wyłącznie dni 24h; liczniki rzeczywistych 23/25h są zerowe.
Raport jawnie ma model_readiness_assessed=false: obecność obu źródeł
nie jest gotowym oknem treningowym ani wynikiem rankingu.

Dodano tests/test_source_coverage_november27.py: lokalnie 2/2 testy OK.
API odtwarza cały zapisany raport przy obu kierunkach grup, paczek i
manifestów. CLI --require-selection --fail-on-conflict w obu kierunkach
zwraca kod 0, pusty stderr i identyczny pełny JSON. Testy sprawdzają liczby
dni, okresów i obserwacji, brak konfliktów, odrębne luki 23/27.11
i cutoff 27.11 równy 26.11 08:50 UTC. Hashe 111 źródeł i nowego raportu
są niezmienne po odczycie. Nie uzupełniono brakującej historii.

Brak nowych pobrań live, prognoz, modeli i zmian produkcji JWCD 90D,
FROZEN, Railway, istniejących archiwów, PR #2 i harmonogramów.
Rzeczywiste okna 30/60/90D pozostają niekompletne.


## Checkpoint 2026-11-25 — piąty rzeczywisty PK5 dla dostawy 27.11

Zweryfikowano head 1ff0b58 i CI 45703165573: 707 testów OK.
PR #2 pozostaje otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.

Zapisano tests/fixtures/pse_pk5_delivery_2026-11-27_fifth: oryginalny
JSON gzip mtime=0 i capture.json, HTTP 200, URL odpowiedzi zgodny,
24 okresy, 18632 bajty JSON. Faktyczne pobranie:
25.11 23:14:15.115804–23:14:23.824098 Europe/Warsaw
(22:14:15.115804–22:14:23.824098 UTC).
Publikacje są dwie: 25.11 23:04:03.575 Europe/Warsaw dla 10 okresów
i 23:13:27.097 dla 14. Nie zastąpiono ich zbiorczym maksimum.
Obie publikacje i oba czasy pobrania są przed własnym cutoff dostawy:
26.11 09:50 Europe/Warsaw (08:50 UTC).

SHA-256 oryginału:
0832891b74bd81e5a1e9b29cbf11ba030a0afab80e2288c1ad206495883c945a.
Snapshot:
pk5-capture-sha256:9818157290c826f1e1735431722f13651f9e7f0cfe6d6169a900f79f8ae7dfbf.
JWCD H01=14003.00000 MW, H24=14141.00000 MW.
Wszystkie 24 wartości różnią się od każdej z czterech starszych obserwacji.

Dodano tests/test_pk5_november27_fifth.py: lokalnie 1/1 test OK.
Niezależne mapy surowego JSON potwierdzają JWCD i publication_ts każdego
okresu wszystkich pięciu paczek, hashe, loader i właściwy cutoff.
Test sprawdza dokładne cztery listy po 24 zmiany. Najnowsza paczka na
każdej z pięciu pozycji przy obu kierunkach starszych danych daje ten sam
pełny raport (10 uporządkowań). Wybierany jest cały piąty profil,
starsze mają SUPERSEDED_JWCD_PUBLICATIONS. CLI --require-selection w obu
kierunkach daje identyczny JSON i kod 0. Dziesięć plików źródłowych
pozostaje niezmiennych.

Brak zachowanego Fix1 27.11, nowej pary treningowej i kompletnych
rzeczywistych okien 30/60/90D. Wcześniejsze kohorty i checkpointy
pozostają bez zmian. Brak wydanej prognozy, zmian modeli, produkcji
JWCD 90D, FROZEN, Railway, istniejących archiwów, PR #2 i harmonogramów.


## Checkpoint 2026-11-26 — jawna bramka pokrycia parami źródeł

Zweryfikowano head a920636 i CI 45711644380: 708 testów OK.
PR #2 pozostaje otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.

Dodano opcjonalne --require-paired-coverage w shadow_source_coverage.py.
Po pełnej walidacji i wydrukowaniu kompletnego JSON kod 3 sygnalizuje,
że co najmniej jeden dzień z jawnego zakresu start/end ma tylko PK5,
tylko Fix1, żadne źródło albo konflikt cen Fix1. Poprawne sparowane
pokrycie daje kod 0. Nie zmieniono API ani formatu raportu; bez flagi
dotychczasowy tryb diagnostyczny pozostaje bez zmian.

Zakres nowej flagi to wskazany kalendarz. Konflikt poza zakresem pozostaje
widoczny w pełnym audycie Fix1, ale nowa flaga sama nie blokuje poprawnego
pokrycia wewnątrz zakresu. Dotychczasowe --fail-on-conflict nadal blokuje
konflikty we wszystkich dostarczonych manifestach, także poza zakresem.
--require-selection nadal dotyczy wszystkich dostarczonych grup PK5.
Flagi można łączyć. Niepoprawne źródło lub daty nadal mają pierwszeństwo:
kod 2 bez częściowego JSON. model_readiness_assessed pozostaje false;
sukces pokrycia nie oznacza kompletnego okna 30/60/90D ani rankingu.

Dodano tests/test_joint_paired_coverage_cli.py: lokalnie 3/3 testy OK.
Testy używają zachowanych PK5 25/26.11 i Fix1 24/25/26.11.
W jawnie dobranym podzbiorze zakres 24–27.11 obejmuje wszystkie trzy
rodzaje luk, sprawdzone także osobno; 25.11 ma pełne pokrycie. Oba
kierunki wejścia dają identyczny pełny JSON w trybie domyślnym i nowej
bramce, z odpowiednim kodem 0/3. Tymczasowy syntetyczny konflikt H01
944.60→945.60 z pasującymi hashami blokuje sparowany zakres 25.11,
ale nie kompletny zakres 26.11; dodanie --fail-on-conflict blokuje oba.
Nieistniejący manifest w obu kolejnościach i odwrócone daty dają kod 2
bez stdout. Oryginalne pliki i tymczasowe dowody pozostają niezmienione.

Brak nowych pobrań, zmian zachowanych kohort, prognoz, modeli, produkcji
JWCD 90D, FROZEN, Railway, istniejących archiwów, PR #2 i harmonogramów.
Rzeczywiste okna 30/60/90D pozostają niekompletne.


## Checkpoint 2026-11-26 — szósty rzeczywisty PK5 dla dostawy 27.11

Zweryfikowano head bbaf965 i CI 45720869263: 711 testów OK.
PR #2 pozostaje otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.

Zapisano tests/fixtures/pse_pk5_delivery_2026-11-27_sixth: oryginalny
JSON gzip mtime=0 i capture.json, HTTP 200, URL odpowiedzi zgodny,
24 okresy, 18619 bajtów JSON. Faktyczne pobranie:
26.11 01:16:33.517238–01:16:40.318288 Europe/Warsaw
(00:16:33.517238–00:16:40.318288 UTC).
Publikacje: 26.11 01:04:19.022 Europe/Warsaw dla 10 okresów oraz
01:13:12.610 dla 14. Obie publikacje i oba czasy pobrania są przed
własnym cutoff dostawy 27.11: 26.11 09:50 Europe/Warsaw (08:50 UTC).

SHA-256 oryginału:
71f97e75831994dfb95bb82844f7eca27f86ae65662e3b87d3a267b2d1e6e07f.
Snapshot:
pk5-capture-sha256:e3a2a8b649f5940b94ef938f665e1f4df71f69fd0a2abc28d51ffb7b395f2a27.
JWCD H01=13968.00000 MW, H24=14080.00000 MW.
Wszystkie 24 wartości różnią się od każdej z pięciu starszych obserwacji.

Dodano tests/test_pk5_november27_sixth.py: lokalnie 1/1 test OK.
Niezależne mapy surowego JSON potwierdzają JWCD i publication_ts każdego
okresu wszystkich sześciu paczek, hashe, loader i cutoff. Zachowano
indywidualne publikacje, bez zastąpienia ich zbiorczym maksimum.
Test sprawdza pięć dokładnych list po 24 zmiany. Najnowsza paczka na
każdej z sześciu pozycji przy obu kierunkach starszych danych daje ten
sam pełny raport (12 uporządkowań). Wybierany jest cały szósty profil,
starsze mają SUPERSEDED_JWCD_PUBLICATIONS. CLI --require-selection w obu
kierunkach daje identyczny JSON i kod 0. Dwanaście plików źródłowych
pozostaje niezmiennych.

Brak zachowanego Fix1 27.11, nowej pary treningowej i kompletnych
rzeczywistych okien 30/60/90D. Wcześniejsze kohorty i checkpointy
pozostają bez zmian. Brak wydanej prognozy, zmian modeli, produkcji
JWCD 90D, FROZEN, Railway, istniejących archiwów, PR #2 i harmonogramów.


## Checkpoint 2026-11-26 — siódmy rzeczywisty PK5 dla dostawy 27.11

Zweryfikowano head 27f1ba4 i CI 45727692977: 712 testów OK.
PR #2 pozostaje otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.

Zapisano tests/fixtures/pse_pk5_delivery_2026-11-27_seventh: oryginalny
JSON gzip mtime=0 i capture.json, HTTP 200, URL odpowiedzi zgodny,
24 okresy, 18633 bajty JSON. Faktyczne pobranie:
26.11 02:15:26.345479–02:15:34.216920 Europe/Warsaw
(01:15:26.345479–01:15:34.216920 UTC).
Publikacje: 26.11 02:03:52.823 Europe/Warsaw dla 9 okresów oraz
02:12:47.190 dla 15. Obie publikacje i oba czasy pobrania są przed
własnym cutoff dostawy 27.11: 26.11 09:50 Europe/Warsaw (08:50 UTC).

SHA-256 oryginału:
b9b58ea12fdc45096739ac548900e487584ec991986f21da59aefe41541cf021.
Snapshot:
pk5-capture-sha256:e53332308f0c6385233d25efae394fdbe187b34cb2e598863533075682a647e3.
JWCD H01=13791.00000 MW, H24=14053.00000 MW.
Wszystkie 24 wartości różnią się od każdej z sześciu starszych obserwacji.

Dodano tests/test_pk5_november27_seventh.py: lokalnie 1/1 test OK.
Niezależne mapy surowego JSON potwierdzają JWCD i publication_ts każdego
okresu wszystkich siedmiu paczek, hashe, loader i cutoff. Zachowano
indywidualne publikacje, bez zastąpienia ich zbiorczym maksimum.
Test sprawdza sześć dokładnych list po 24 zmiany. Najnowsza paczka na
każdej z siedmiu pozycji przy obu kierunkach starszych danych daje ten
sam pełny raport (14 uporządkowań). Wybierany jest cały siódmy profil,
starsze mają SUPERSEDED_JWCD_PUBLICATIONS. CLI --require-selection w obu
kierunkach daje identyczny JSON i kod 0. Czternaście plików źródłowych
pozostaje niezmiennych.

Brak zachowanego Fix1 27.11, nowej pary treningowej i kompletnych
rzeczywistych okien 30/60/90D. Wcześniejsze kohorty i checkpointy
pozostają bez zmian. Brak wydanej prognozy, zmian modeli, produkcji
JWCD 90D, FROZEN, Railway, istniejących archiwów, PR #2 i harmonogramów.


## Checkpoint 2026-11-26 — ósmy rzeczywisty PK5 dla dostawy 27.11

Zweryfikowano head dc3b3c9 i CI 45734634968: 713 testów OK.
PR #2 pozostaje otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.

Zapisano tests/fixtures/pse_pk5_delivery_2026-11-27_eighth: oryginalny
JSON gzip mtime=0 i capture.json, HTTP 200, URL odpowiedzi zgodny,
24 okresy, 18633 bajty JSON. Faktyczne pobranie:
26.11 03:14:40.019804–03:14:47.606266 Europe/Warsaw
(02:14:40.019804–02:14:47.606266 UTC).
Publikacja wszystkich okresów: 26.11 03:03:52.476 Europe/Warsaw.
Publikacje i oba czasy pobrania są przed własnym cutoff dostawy:
26.11 09:50 Europe/Warsaw (08:50 UTC).

SHA-256 oryginału:
4cfa9eff74e5ea333d280abab9adaeb64beabc67fa4819c5673105ab4bbd583a.
Snapshot:
pk5-capture-sha256:24bb1e6aa155681afe91fd857528a8ab495412a022e11c440493844f3b162a90.
JWCD H01=13790.00000 MW, H24=14054.00000 MW.
Liczby zmienionych wartości względem kolejnych starszych obserwacji:
24/24/23/24/24/24/16. Wszystkie publikacje są nowsze, również dla
ośmiu okresów bez zmiany wartości względem siódmej paczki.

Dodano tests/test_pk5_november27_eighth.py: lokalnie 1/1 test OK.
Niezależne mapy surowego JSON potwierdzają JWCD i publication_ts każdego
okresu wszystkich ośmiu paczek, hashe, loader i cutoff. Test sprawdza
siedem dokładnych list zmian. Najnowsza paczka na każdej z ośmiu pozycji
przy obu kierunkach starszych danych daje ten sam pełny raport
(16 uporządkowań). Wybierany jest cały ósmy profil, starsze mają
SUPERSEDED_JWCD_PUBLICATIONS. CLI --require-selection w obu kierunkach
daje identyczny JSON i kod 0. Szesnaście plików źródłowych pozostaje
niezmiennych.

Brak zachowanego Fix1 27.11, nowej pary treningowej i kompletnych
rzeczywistych okien 30/60/90D. Wcześniejsze kohorty i checkpointy
pozostają bez zmian. Brak wydanej prognozy, zmian modeli, produkcji
JWCD 90D, FROZEN, Railway, istniejących archiwów, PR #2 i harmonogramów.


## Checkpoint 2026-11-26 — weryfikacja źródła PK5 przed odczytem gzip

Zweryfikowano head a6336ce i CI 45741238373: 714 testów OK.
PR #2 pozostaje otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.

W shadow_pk5_snapshot.py wydzielono validate_pk5_source_url, wspólny
dla prepare_pk5_snapshot oraz shadow_source_history._load_pk5_evidence.
Loader sprawdza teraz oficjalny host HTTPS, endpoint /api/pk5l-wp
i dokładny filtr daty dostawy przed _inside i odczytem gzip.
Równość request/response URL nadal jest sprawdzana osobno. Nie jest to
uwierzytelnienie historycznego HTTP, tylko walidacja deklarowanego źródła.

Dopuszczone adresy i reguły filtra pozostają takie jak w adapterze.
Niepoprawny typ URL oraz błędny zapis IPv6 dostają teraz spójny ValueError:
Unexpected PK5 source URL or delivery filter. Dla poprawnego źródła
nadal wykonywana jest pełna kontrola rozmiaru, SHA-256, JSON, etykiet,
JWCD, publikacji, kolejności pobrania i cutoff w adapterze.
Nie zmieniono tożsamości snapshotu ani poprawnych źródłowych wartości.

Dodano tests/test_pk5_url_preflight.py: lokalnie 3/3 testy OK.
Na tymczasowych kopiach metadanych ósmego rzeczywistego PK5 27.11
sprawdzono 16 błędnych źródeł: typy inne niż tekst, pusty URL, HTTP,
inny host/endpoint/dzień, fragment, dodatkowy lub powtórzony filtr,
brak filtra, błędny IPv6 i userinfo. Oba loadery odrzucają je przed
dostępem do ścieżki payloadu; adapter przed parsowaniem JSON.
Poprawny URL oraz równoważne kodowanie query +/%20 i %24filter/$filter
zachowują identyczne wartości, publikacje, hashe i snapshot_id.
CLI z poprawną i błędną paczką w obu kolejnościach daje kod 2,
pusty stdout i brak tracebacku, nawet bez pliku gzip błędnej paczki.
Oryginalne pliki pozostają niezmienne.

Brak nowych pobrań, zmian kohort, prognoz, modeli, produkcji JWCD 90D,
FROZEN, Railway, istniejących archiwów, PR #2 i harmonogramów.
Rzeczywiste okna 30/60/90D pozostają niekompletne.


## Checkpoint 2026-11-26 — dziewiąty rzeczywisty PK5 dla dostawy 27.11

Zweryfikowano head 420d95b i CI 45748038414: 717 testów OK.
PR #2 pozostaje otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.

Zapisano tests/fixtures/pse_pk5_delivery_2026-11-27_ninth: oryginalny
JSON gzip mtime=0 i capture.json, HTTP 200, URL odpowiedzi zgodny,
24 okresy, 18633 bajty JSON. Faktyczne pobranie:
26.11 05:22:49.559999–05:22:57.837823 Europe/Warsaw
(04:22:49.559999–04:22:57.837823 UTC).
Publikacja wszystkich okresów: 26.11 05:13:37.512 Europe/Warsaw.
Publikacje i oba czasy pobrania są przed własnym cutoff dostawy:
26.11 09:50 Europe/Warsaw (08:50 UTC).

SHA-256 oryginału:
d21352a10ebe79b171f10d707a41f32ebe7576279c049ab6ab23ee9cce6ec3e2.
Snapshot:
pk5-capture-sha256:fc6de196ccc8e369867982ea448719323aa533b3055b9fcab2307ba3098be264.
JWCD H01=13758.00000 MW, H24=14043.00000 MW.
Wszystkie 24 wartości różnią się od każdej z ośmiu starszych obserwacji.

Dodano tests/test_pk5_november27_ninth.py: lokalnie 1/1 test OK.
Niezależne mapy surowego JSON potwierdzają JWCD i publication_ts każdego
okresu wszystkich dziewięciu paczek, hashe, loader i cutoff. Test sprawdza
osiem dokładnych list po 24 zmiany. Najnowsza paczka na każdej z dziewięciu
pozycji przy obu kierunkach starszych danych daje ten sam pełny raport
(18 uporządkowań). Wybierany jest cały dziewiąty profil, starsze mają
SUPERSEDED_JWCD_PUBLICATIONS. CLI --require-selection w obu kierunkach
daje identyczny JSON i kod 0. Osiemnaście plików źródłowych pozostaje
niezmiennych.

Brak zachowanego Fix1 27.11, nowej pary treningowej i kompletnych
rzeczywistych okien 30/60/90D. Wcześniejsze kohorty i checkpointy
pozostają bez zmian. Brak wydanej prognozy, zmian modeli, produkcji
JWCD 90D, FROZEN, Railway, istniejących archiwów, PR #2 i harmonogramów.


## Checkpoint 2026-11-26 — dziesiąty rzeczywisty PK5 dla dostawy 27.11

Zweryfikowano head 14a951a i CI 45754970138: 718 testów OK.
PR #2 pozostaje otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.

Zapisano tests/fixtures/pse_pk5_delivery_2026-11-27_tenth: oryginalny
JSON gzip mtime=0 i capture.json, HTTP 200, URL odpowiedzi zgodny,
24 okresy, 18633 bajty JSON. Faktyczne pobranie:
26.11 06:12:37.973921–06:12:43.937133 Europe/Warsaw
(05:12:37.973921–05:12:43.937133 UTC).
Publikacja wszystkich okresów: 26.11 06:03:52.085 Europe/Warsaw.
Publikacje i oba czasy pobrania są przed własnym cutoff dostawy:
26.11 09:50 Europe/Warsaw (08:50 UTC).

SHA-256 oryginału:
f1495a25b13b3974fedb2a265d872d2a71e692df158a35f7a48af0c7207b6896.
Snapshot:
pk5-capture-sha256:bbb4fa8b4b7d220973cd20afc85c59406459eeb19544dad45f255bce71508db6.
JWCD H01=13740.00000 MW, H24=14044.00000 MW.
Wszystkie 24 wartości różnią się od każdej z dziewięciu starszych obserwacji.

Dodano tests/test_pk5_november27_tenth.py: lokalnie 1/1 test OK.
Niezależne mapy surowego JSON potwierdzają JWCD i publication_ts każdego
okresu wszystkich dziesięciu paczek, hashe, loader i cutoff. Test sprawdza
dziewięć dokładnych list po 24 zmiany. Najnowsza paczka na każdej z dziesięciu
pozycji przy obu kierunkach starszych danych daje ten sam pełny raport
(20 uporządkowań). Wybierany jest cały dziesiąty profil, starsze mają
SUPERSEDED_JWCD_PUBLICATIONS. CLI --require-selection w obu kierunkach
daje identyczny JSON i kod 0. Dwadzieścia plików źródłowych pozostaje
niezmiennych.

Brak zachowanego Fix1 27.11, nowej pary treningowej i kompletnych
rzeczywistych okien 30/60/90D. Wcześniejsze kohorty i checkpointy
pozostają bez zmian. Brak wydanej prognozy, zmian modeli, produkcji
JWCD 90D, FROZEN, Railway, istniejących archiwów, PR #2 i harmonogramów.


## Checkpoint 2026-11-26 — jedenasty rzeczywisty PK5 dla dostawy 27.11

Zweryfikowano head b90f355 i CI 45760206965: 719 testów OK.
PR #2 pozostaje otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.

Zapisano tests/fixtures/pse_pk5_delivery_2026-11-27_eleventh: oryginalny
JSON gzip mtime=0 i capture.json, HTTP 200, URL odpowiedzi zgodny,
24 okresy, 18633 bajty JSON. Faktyczne pobranie:
26.11 07:16:22.366000–07:16:29.703066 Europe/Warsaw
(06:16:22.366000–06:16:29.703066 UTC).
Publikacja wszystkich okresów: 26.11 07:13:11.465 Europe/Warsaw.
Publikacje i oba czasy pobrania są przed własnym cutoff dostawy:
26.11 09:50 Europe/Warsaw (08:50 UTC).

SHA-256 oryginału:
e29c8be31c7d449485239855d0d9901185c14ad3c853356fa46c258251c0258a.
Snapshot:
pk5-capture-sha256:801cb6c8d2f66afacc59964d28d0c0c25fe9fce2f2a895b69899374a8d62744d.
JWCD H01=13656.00000 MW, H24=13999.00000 MW.
Zmiany względem pierwszych dziewięciu obserwacji: po 24 wartości,
względem dziesiątej: 23. Wszystkie publikacje są nowsze, również dla
okresu bez zmiany wartości względem dziesiątej paczki.

Dodano tests/test_pk5_november27_eleventh.py: lokalnie 1/1 test OK.
Niezależne mapy surowego JSON potwierdzają JWCD i publication_ts każdego
okresu wszystkich jedenastu paczek, hashe, loader i cutoff. Test sprawdza
dziesięć dokładnych list zmian. Najnowsza paczka na każdej z jedenastu
pozycji przy obu kierunkach starszych danych daje ten sam pełny raport
(22 uporządkowania). Wybierany jest cały jedenasty profil, starsze mają
SUPERSEDED_JWCD_PUBLICATIONS. CLI --require-selection w obu kierunkach
daje identyczny JSON i kod 0. Dwadzieścia dwa pliki źródłowe pozostają
niezmienne.

Brak zachowanego Fix1 27.11, nowej pary treningowej i kompletnych
rzeczywistych okien 30/60/90D. Wcześniejsze kohorty i checkpointy
pozostają bez zmian. Brak wydanej prognozy, zmian modeli, produkcji
JWCD 90D, FROZEN, Railway, istniejących archiwów, PR #2 i harmonogramów.


## Checkpoint 2026-11-26 — dwunasty rzeczywisty PK5 dla dostawy 27.11

Zweryfikowano head d5ae8d3 i CI 45767192301: 720 testów OK.
PR #2 pozostaje otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.

Zapisano tests/fixtures/pse_pk5_delivery_2026-11-27_twelfth: oryginalny
JSON gzip mtime=0 i capture.json, HTTP 200, URL odpowiedzi zgodny,
24 okresy, 18634 bajty JSON. Faktyczne pobranie:
26.11 08:20:03.066619–08:20:10.646739 Europe/Warsaw
(07:20:03.066619–07:20:10.646739 UTC).
Publikacje: 26.11 08:03:47.346 Europe/Warsaw dla 4 okresów oraz
08:13:27.298 dla 20. Nie zastąpiono indywidualnych publikacji maksimum.
Obie publikacje i oba czasy pobrania są przed własnym cutoff dostawy:
26.11 09:50 Europe/Warsaw (08:50 UTC).

SHA-256 oryginału:
d4594cd64e6cff8aa0ac10188ef9ec9d60154574e527374c0a87fda7d08044f8.
Snapshot:
pk5-capture-sha256:dbb34e91037aa7bf8fe11705ef98e630d2123c19f390813d7a64740d654e924a.
JWCD H01=13684.00000 MW, H24=14001.00000 MW.
Wszystkie 24 wartości różnią się od każdej z jedenastu starszych obserwacji.

Dodano tests/test_pk5_november27_twelfth.py: lokalnie 1/1 test OK.
Niezależne mapy surowego JSON potwierdzają JWCD i publication_ts każdego
okresu wszystkich dwunastu paczek, hashe, loader i cutoff. Test sprawdza
jedenaście dokładnych list po 24 zmiany. Najnowsza paczka na każdej
z dwunastu pozycji przy obu kierunkach starszych danych daje ten sam pełny
raport (24 uporządkowania). Wybierany jest cały dwunasty profil, starsze
mają SUPERSEDED_JWCD_PUBLICATIONS. CLI --require-selection w obu kierunkach
daje identyczny JSON i kod 0. Dwadzieścia cztery pliki źródłowe pozostają
niezmienne.

Brak zachowanego Fix1 27.11, nowej pary treningowej i kompletnych
rzeczywistych okien 30/60/90D. Wcześniejsze kohorty i checkpointy
pozostają bez zmian. Brak wydanej prognozy, zmian modeli, produkcji
JWCD 90D, FROZEN, Railway, istniejących archiwów, PR #2 i harmonogramów.


## Checkpoint 2026-11-26 — trzynasty rzeczywisty PK5 dla dostawy 27.11

Zweryfikowano head 96e8eaf i CI 45774694414: 721 testów OK.
PR #2 pozostaje otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.

Zapisano tests/fixtures/pse_pk5_delivery_2026-11-27_thirteenth: oryginalny
JSON gzip mtime=0 i capture.json, HTTP 200, URL odpowiedzi zgodny,
24 okresy, 18646 bajtów JSON. Faktyczne pobranie:
26.11 09:21:04.543036–09:21:11.752957 Europe/Warsaw
(08:21:04.543036–08:21:11.752957 UTC).
Publikacja wszystkich okresów: 26.11 09:03:36.323 Europe/Warsaw.
Publikacje i oba czasy pobrania są przed własnym cutoff dostawy:
26.11 09:50 Europe/Warsaw (08:50 UTC).

SHA-256 oryginału:
428ae2db4f2146db18aee74e2e1f2d557a934e8ba25565b5962655c65b3ae177.
Snapshot:
pk5-capture-sha256:d0fb094ed1fa1e5291259f8ae7161738d4078134be5cd6d9d4c013875cbedba9.
JWCD H01=13684.00000 MW, H24=14001.00000 MW.
Liczby zmian względem kolejnych starszych obserwacji:
24/24/24/24/24/24/23/24/24/24/24/18.
Wszystkie publikacje są nowsze, również dla sześciu okresów bez zmiany
wartości względem dwunastej paczki.

Dodano tests/test_pk5_november27_thirteenth.py: lokalnie 1/1 test OK.
Niezależne mapy surowego JSON potwierdzają JWCD i publication_ts każdego
okresu wszystkich trzynastu paczek, hashe, loader i cutoff. Test sprawdza
dwanaście dokładnych list zmian. Najnowsza paczka na każdej z trzynastu
pozycji przy obu kierunkach starszych danych daje ten sam pełny raport
(26 uporządkowań). Wybierany jest cały trzynasty profil, starsze mają
SUPERSEDED_JWCD_PUBLICATIONS. CLI --require-selection w obu kierunkach
daje identyczny JSON i kod 0. Dwadzieścia sześć plików źródłowych pozostaje
niezmiennych.

Brak zachowanego Fix1 27.11, nowej pary treningowej i kompletnych
rzeczywistych okien 30/60/90D. Wcześniejsze kohorty i checkpointy
pozostają bez zmian. Brak wydanej prognozy, zmian modeli, produkcji
JWCD 90D, FROZEN, Railway, istniejących archiwów, PR #2 i harmonogramów.


## Checkpoint 2026-11-26 — wspólna bramka dni PK5 przed I/O

Zweryfikowano head 8e8cb42 i CI 45782606116: 722 testy OK.
PR #2 pozostaje otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.

W shadow_pk5_snapshot.py wydzielono pk5_standard_periods: sprawdza
obsługiwany typ/zakres daty i odrzuca 23/25h tym samym komunikatem
PK5 DST mapping requires separate verification. Adapter, loader
shadow_source_history oraz narzędzie capture_pk5_validation używają teraz
jednej reguły. Loader wykonuje ją przed otwarciem capture.json i gzip;
wcześniej DST był odrzucany dopiero przez adapter po odczycie źródła.
Narzędzie pobierania nadal odrzuca DST przed HTTP i zapisem.
Nie zmieniono mapowania godzin, cutoff, tożsamości snapshotów ani danych.

Dodano tests/test_pk5_day_preflight.py: lokalnie 3/3 testy OK.
Daty 29.03.2026 i 25.10.2026 mają odpowiednio 23/25 okresów Europe/Warsaw.
Oba loadery, adapter i narzędzie capture odrzucają je przed źródłowym I/O;
katalog z sentinelem pozostaje niezmieniony. CLI dla obu dni i obu
kolejności nieistniejącego/uszkodzonego manifestu daje kod 2, pusty
stdout i brak tracebacku z jawnym komunikatem o nieweryfikowanym DST.
Kontrola na oryginalnym trzynastym PK5 27.11 potwierdza 24 okresy,
niezmienny snapshot_id, SHA-256, H01/H24 i zgodność obu ścieżek loadera
z adapterem; oryginalne pliki pozostają niezmienne.

To test granicy dopuszczenia, nie walidacja rzeczywistego mapowania PK5
w dniach DST ani nowa historia modelowa. Brak pobrań live w tym cyklu,
zmian kohort, prognoz, modeli, produkcji JWCD 90D, FROZEN, Railway,
istniejących archiwów, PR #2 i harmonogramów.
Rzeczywiste okna 30/60/90D pozostają niekompletne.


## Checkpoint 2026-11-26 — rzeczywisty Fix1 dla dostawy 27.11

Zweryfikowano head 73c1999 i CI 45790161002: 725 testów OK.
PR #2 pozostaje otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.

Zapisano tests/fixtures/tge_delivery_2026-11-27: oryginalny HTML TGE,
CSV z jawnymi UTC i manifest. Oficjalna sesja:
https://tge.pl/energia-elektryczna-rdn?dateShow=26-11-2026
HTTP 200, 24 ceny, 282320 bajtów HTML. Faktyczne pobranie:
26.11 11:16:09.114367–11:16:20.196066 Europe/Warsaw
(10:16:09.114367–10:16:20.196066 UTC).
Dostępność actual to zakończenie pobrania, bez wnioskowania wcześniejszej
publikacji. Jest po własnym cutoff prognozy 09:50, zgodnie z rolą wyniku.

SHA-256 HTML:
3239ef47607f917b260c43d05bb76de50a6a8c74f5bf35ff1c33026130457a74.
SHA-256 CSV:
db24cca2ba520f406f6475208c31f05663fb6b17a678b639103a336b0d6808b8.
H01=997.99, H24=951.03 PLN/MWh.
Referencja pochodzi z niezależnej ekstrakcji lxml XPath z TEGO SAMEGO
oficjalnego HTML; nie jest niezależnym oficjalnym eksportem.

Dodano tests/test_tge_november27_sources.py: lokalnie 3/3 testy OK.
Parser, XPath, CSV i load_batches zgadzają się dla wszystkich 24 cen
oraz UTC. Test łączy Fix1 z trzynastoma zachowanymi obserwacjami PK5:
we wszystkich 26 pozycjach najnowszej paczki przy obu kierunkach
starszych wybierany jest cały trzynasty profil. Pozostałe 12 mają
SUPERSEDED_JWCD_PUBLICATIONS. Sprawdzono indywidualne publikacje,
retrieved_at i zakończenie pobrania względem D-1 09:50, hashe i
niezmienność 29 plików źródłowych. H01/H24 JWCD=13684/14001 MW.
Audyt pojedynczej pary wskazuje 1 dzień / 24 okresy; nie oznacza
kompletnej historii modelowej.

Walk-forward na tej pojedynczej parze przed dostępnością wyniku o 1 us
oraz dokładnie w chwili dostępności nadal daje 0 wspólnych dni/okresów
i pusty ranking. Brak kompletnych rzeczywistych okien 30/60/90D.
Wcześniejsze kohorty i checkpointy pozostają niezmienione.
Brak wydanej prognozy, zmian modeli, produkcji JWCD 90D, FROZEN,
Railway, istniejących archiwów, PR #2 i harmonogramów.


## Checkpoint 2026-11-26 — scoring i kwarantanna na źródłach 27.11

Zweryfikowano head 33faae0 i CI 45800022119: 728 testów OK.
PR #2 pozostaje otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.

Dodano tests/test_tge_november27_scores.py, korzystający z zachowanego
oryginalnego Fix1 27.11 oraz trzynastego PK5 sprzed D-1 09:50.
Stały przelicznik JWCD/20 to WYŁĄCZNIE syntetyczna kontrola scoringu,
nie wytrenowany model, wydana prognoza ani ocena jej trafności.

Niezależna wyrocznia Fraction łączy oryginalne etykiety PSE z CSV Fix1:
MAE=651.122500000000 PLN/MWh, bias=-651.122500000000 PLN/MWh,
MAPE=42.175178570589%, WAPE=45.083468350574%.
24 okresy, wszystkie actual niezerowe. Test kontroluje wszystkie cztery
metryki i niezmienność pięciu oryginalnych plików źródłowych.

Dwa testy integracyjne używają wyłącznie FIX1_SHADOW_TEST_DSN i
istniejącej izolowanej bazy fix1_shadow_test w CI:
- INSERT oraz dwa REPLAY archiwum pozostawiają identyczne rekordy.
  Scoring o 1 us przed faktyczną dostępnością Fix1 jest blokowany,
  dokładnie w chwili pobrania zapisuje jeden wynik; REPLAY z referencją
  i bez niej nie dodaje wyników ani nie omija blokady wcześniejszego czasu.
- Syntetyczny konflikt H01 997.99→998.99 z pasującymi hashami trafia
  do kwarantanny bez nadpisania 24 cen i istniejącego wyniku.
  Powtórny konflikt i powrót oryginału pozostają w kwarantannie.
  Stary i nowy forecast_id z referencją lub bez niej są blokowane.

Lokalnie test metryk: 1 OK; 2 integracje pominięte bez testowego DSN,
nie przedstawiono ich jako wykonanych lokalnie. Dodatkowo lokalnie
potwierdzono parsowanie syntetycznego konfliktu: zmienia wyłącznie H01.
Pełne wykonanie integracji zapewnia istniejący workflow izolowanego
PostgreSQL; nie użyto sekretów ani bazy produkcyjnej.

Brak nowych pobrań, zmian źródłowych archiwów, kohort, prognoz, modeli,
produkcji JWCD 90D, FROZEN, Railway, PR #2 i harmonogramów.
Rzeczywiste okna 30/60/90D i ranking pozostają niekompletne.


## Checkpoint 2026-11-26 — audyt siedmiu dni par PK5/Fix1

Zweryfikowano head 3fd362a i CI 45808795096: 731 testów OK.
PR #2 pozostaje otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.

Dodano nowy docs/validation/paired_source_audit_2026-11-27.json.
Jawna kohorta zachowuje sześć wcześniejszych grup i dodaje oryginalny
Fix1 27.11 oraz wszystkie trzynaście PK5 tego dnia. Razem 45 obserwacji
PK5 (1/1/4/6/8/12/13), 7 manifestów Fix1, 111 plików źródłowych.
source_commit=3fd362a793a5777ca5c11c06afee20ffeec86df6.
Czas ewaluacji to faktyczna dostępność nowego Fix1:
26.11 11:16:20.196066 Europe/Warsaw (10:16:20.196066 UTC).

Kompletne pary: 20/21/22/24/25/26/27.11, 7 dni i 168 okresów.
Najdłuższy ciąg to 4 dni (24–27.11). Dla każdego wiersza publikacja,
retrieved_at i zakończenie pobrania PK5 przechodzą własne D-1 09:50;
actual Fix1 ma faktyczny późniejszy retrieved_at. Kohorta zawiera
wyłącznie dni 24h. Nie dodano rzeczywistego mapowania DST ani brakującej
przedcutoffowej obserwacji PK5 23.11.

Walk-forward obejmuje cele 23–27.11: 5 dni kalendarza,
1 nieobecny w CSV (23.11), 4 dopuszczone bez możliwości porównania modeli.
Wspólne dni/okresy=0, ranking pusty. Dla celu 27.11 jest 6 wcześniejszych
par; brakujące dni w oknach 30/60/90D wynoszą odpowiednio 24/54/84.
Nie ma wcześniejszych actual dostępnych dopiero po cutoff celu.

Dodano tests/test_seven_day_source_checkpoint.py: lokalnie 2/2 testy OK.
Pełny raport jest odtwarzany przy każdej z siedmiu pozycji nowej grupy
i obu kierunkach starszych grup (14 uporządkowań). Sprawdzono 168
unikalnych okresów, wszystkie własne cutoff oraz jawne luki treningowe.
CLI w obu kierunkach zwraca identyczny pełny JSON: domyślnie kod 0,
z --require-common-sample kod 3, bez stderr. Hashe 111 źródeł i nowego
raportu pozostają niezmienne podczas audytu.

Wcześniejsze kohorty i checkpointy nie zostały zmienione. Brak pobrań
live, wydanej prognozy, zmian modeli, produkcji JWCD 90D, FROZEN,
Railway, istniejących archiwów, PR #2 i harmonogramów.


## Checkpoint 2026-11-26 — rzeczywiste ponowne pobranie Fix1 27.11

Zweryfikowano head 0411b74 i CI 45817848864: 733 testy OK.
PR #2 pozostaje otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.

Zapisano tests/fixtures/tge_delivery_2026-11-27_recaptured: oryginalne
bajty HTML w gzip mtime=0, CSV i manifest. Oficjalna sesja bez redirectu,
HTTP 200, 24 ceny, 426407 bajtów HTML. Faktyczne pobranie:
26.11 14:16:00.979385–14:16:11.610084 Europe/Warsaw
(13:16:00.979385–13:16:11.610084 UTC).
SHA-256 HTML:
61221455bd9a1960f72f7ddf5debafaee4598c9379d2e7403b9e83ba65a1892d.
CSV pozostaje identyczny z pierwszym pobraniem:
db24cca2ba520f406f6475208c31f05663fb6b17a678b639103a336b0d6808b8.
Referencja to niezależny XPath z tego samego HTML, nie drugi oficjalny eksport.

Dodano tests/test_tge_november27_recapture.py.
Lokalnie: 1 test OK, 2 integracje pominięte bez testowego DSN.
Parser, XPath, hashe, identyczne 24 ceny/UTC, oryginalny gzip i rzeczywiste
przedziały obu pobrań są sprawdzone bez zmiany plików.

Integracje na istniejącym izolowanym PostgreSQL w CI sprawdzają:
- nowe surowe pobranie jest zachowane jako drugi batch; REPLAY manifestów
  nie nadpisuje cen, pierwszego batcha ani zaakceptowanej dostępności;
  pozostają 24 ceny, 2 batche i brak kwarantanny;
- w obu kolejnościach importu scoring syntetycznej kontroli JWCD/20
  pozostaje przy pierwszym zaakceptowanym batchu i jego rzeczywistym czasie,
  także po REPLAY starszego lub nowszego HTML. Próba o 1 us przed tym
  czasem jest blokowana z referencją i bez niej; dokładnie w tym czasie
  wynik jest idempotentny. To kontrola mechanizmu, nie ocena prognozy.

Ponowne pobranie nie zwiększa liczby dni modelowych. Starszych kohort,
checkpointów i źródeł nie zmieniono. Brak wydanej prognozy, zmian modeli,
produkcji JWCD 90D, FROZEN, Railway, istniejących archiwów, PR #2
i harmonogramów. Rzeczywiste okna 30/60/90D nadal są niekompletne.


## Checkpoint 2026-11-26 — pierwszy rzeczywisty PK5 dla dostawy 28.11

Zweryfikowano head c744394 i CI 45827655006: 736 testów OK.
PR #2 pozostaje otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.

Zapisano tests/fixtures/pse_pk5_delivery_2026-11-28: oryginalny JSON
gzip mtime=0 i capture.json, HTTP 200, URL odpowiedzi zgodny,
24 okresy, 18575 bajtów JSON. Faktyczne pobranie:
26.11 15:17:59.642095–15:18:08.037847 Europe/Warsaw
(14:17:59.642095–14:18:08.037847 UTC).
Publikacja wszystkich okresów: 26.11 15:04:02.370 Europe/Warsaw.
Publikacje i oba czasy pobrania są przed własnym cutoff dostawy 28.11:
27.11 09:50 Europe/Warsaw (08:50 UTC).

SHA-256 oryginału:
2954401339b2d8525b157c3f4d6fd72789b3a942bf56288aa4777a12ebe17f2a.
Snapshot:
pk5-capture-sha256:eb9e2d653c08c041130f948d967b5f61a29955d6eb740bd9f40c1e0e93315e07.
JWCD H01=12043.00000 MW, H24=10026.00000 MW.
Kanoniczne początki okresów UTC: 27.11 23:00–28.11 22:00.

Dodano tests/test_pk5_november28_sources.py: lokalnie 2/2 testy OK.
Niezależna mapa surowego JSON potwierdza wszystkie etykiety PSE,
początki UTC, JWCD i publikacje, hashe, tożsamość snapshotu oraz
własny cutoff. API i CLI --require-selection dają ten sam pełny raport,
kod 0 i pusty stderr; oryginalne pliki pozostają niezmienne.
Osobny test wyłącznie na tymczasowych syntetycznych metadanych dopuszcza
zakończenie pobrania dokładnie o cutoff i odrzuca +1 us przez oba loadery.
CLI z poprawnym i spóźnionym źródłem daje kod 2 bez częściowego JSON.
Tych testowych czasów nie zapisano jako dowodu rzeczywistego pobrania.

Brak zachowanego Fix1 28.11 i nowej pary treningowej. Wcześniejsze
kohorty i checkpointy pozostają bez zmian; rzeczywiste okna 30/60/90D
nadal są niekompletne. Brak wydanej prognozy, zmian modeli, produkcji
JWCD 90D, FROZEN, Railway, istniejących archiwów, PR #2 i harmonogramów.


## Checkpoint 2026-11-26 — drugi rzeczywisty PK5 dla dostawy 28.11

Zweryfikowano head c4f6328 i CI 45837784768: 738 testów OK.
PR #2 pozostaje otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.

Zapisano tests/fixtures/pse_pk5_delivery_2026-11-28_second: oryginalny
JSON gzip mtime=0 i capture.json, HTTP 200, URL odpowiedzi zgodny,
24 okresy, 18575 bajtów JSON. Faktyczne pobranie:
26.11 16:12:28.581813–16:12:37.472420 Europe/Warsaw
(15:12:28.581813–15:12:37.472420 UTC).
Publikacja wszystkich okresów: 26.11 16:04:02.295 Europe/Warsaw.
Publikacje i oba czasy pobrania są przed własnym cutoff dostawy:
27.11 09:50 Europe/Warsaw (08:50 UTC).

SHA-256 oryginału:
03033987060f73b1b0ef8c07c7f24bf814ba0b41ed7f719ae450994593b1385f.
Snapshot:
pk5-capture-sha256:f69c8bc735b063d6eb2c00580193b4445165c290f665c353a913af76bae1af95.
JWCD H01=12043.00000 MW, H24=10026.00000 MW.
Zmieniły się 2 wartości, wszystkie 24 publikacje są nowsze,
również dla 22 okresów bez zmiany wartości.

Dodano tests/test_pk5_november28_second.py: lokalnie 1/1 test OK.
Niezależne mapy surowego JSON potwierdzają JWCD i publication_ts każdego
okresu obu paczek, hashe, loader, te same klucze UTC i właściwy cutoff.
Jawnie sprawdzono nowszą publikację wszystkich 24 okresów i dokładną
listę dwóch zmian. API i CLI --require-selection w obu kolejnościach
dają identyczny pełny raport i kod 0. Wybrany jest cały drugi profil,
pierwszy ma SUPERSEDED_JWCD_PUBLICATIONS. Cztery pliki źródłowe pozostają
niezmienne.

Brak zachowanego Fix1 28.11 i nowej pary treningowej. Wcześniejsze
kohorty i checkpointy pozostają bez zmian; rzeczywiste okna 30/60/90D
nadal są niekompletne. Brak wydanej prognozy, zmian modeli, produkcji
JWCD 90D, FROZEN, Railway, istniejących archiwów, PR #2 i harmonogramów.


## Checkpoint 2026-11-26 — trzeci rzeczywisty PK5 dla dostawy 28.11

Zweryfikowano head 4b621ca i CI 45846925296: 739 testów OK.
PR #2 pozostaje otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.

Zapisano tests/fixtures/pse_pk5_delivery_2026-11-28_third: oryginalny
JSON gzip mtime=0 i capture.json, HTTP 200, URL odpowiedzi zgodny,
24 okresy, 18575 bajtów JSON. Faktyczne pobranie:
26.11 17:16:29.582342–17:16:36.383713 Europe/Warsaw
(16:16:29.582342–16:16:36.383713 UTC).
Publikacja wszystkich okresów: 26.11 17:03:57.271 Europe/Warsaw.
Publikacje i oba czasy pobrania są przed własnym cutoff dostawy:
27.11 09:50 Europe/Warsaw (08:50 UTC).

SHA-256 oryginału:
88f465bd6b0c049b794d1700ff0f039a9bfdcdc5fd14c0fbf17c3c5c2e6d18f8.
Snapshot:
pk5-capture-sha256:a6869557766dd472d15dd090a4fe954ec1f226f53828ddbb4a9009d4bd76cea8.
JWCD H01=12024.00000 MW, H24=10065.00000 MW.
Wszystkie 24 wartości i publikacje różnią się od obu wcześniejszych
obserwacji; każda publikacja jest nowsza.

Dodano tests/test_pk5_november28_third.py: lokalnie 1/1 test OK.
Niezależne mapy surowego JSON potwierdzają JWCD i publication_ts każdego
okresu trzech paczek, hashe, loader, identyczne klucze UTC i cutoff.
Jawnie sprawdzono nowszą publikację wszystkich okresów i dokładne dwie
listy po 24 zmiany. Każda z sześciu permutacji daje ten sam pełny raport.
Wybierany jest cały trzeci profil, starsze mają
SUPERSEDED_JWCD_PUBLICATIONS. CLI --require-selection w obu kierunkach
daje identyczny JSON, kod 0 i pusty stderr. Sześć plików źródłowych
pozostaje niezmiennych.

Brak zachowanego Fix1 28.11 i nowej pary treningowej. Wcześniejsze
kohorty i checkpointy pozostają bez zmian; rzeczywiste okna 30/60/90D
nadal są niekompletne. Brak wydanej prognozy, zmian modeli, produkcji
JWCD 90D, FROZEN, Railway, istniejących archiwów, PR #2 i harmonogramów.


## Checkpoint 2026-11-26 — czwarty rzeczywisty PK5 dla dostawy 28.11

Zweryfikowano head 041c2ff i CI 45857384210: 740 testów OK.
PR #2 pozostaje otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.

Zapisano tests/fixtures/pse_pk5_delivery_2026-11-28_fourth: oryginalny
JSON gzip mtime=0 i capture.json, HTTP 200, URL odpowiedzi zgodny,
24 okresy, 18575 bajtów JSON. Faktyczne pobranie:
26.11 18:20:54.927598–18:21:02.476620 Europe/Warsaw
(17:20:54.927598–17:21:02.476620 UTC).
Publikacje: 26.11 18:03:12.433 Europe/Warsaw dla 10 okresów oraz
18:13:26.292 dla 14. Nie zastąpiono indywidualnych publikacji maksimum.
Obie publikacje i oba czasy pobrania są przed własnym cutoff dostawy:
27.11 09:50 Europe/Warsaw (08:50 UTC).

SHA-256 oryginału:
73055eddb91567307e392a6521b61537691a115d8fd2ddf2921a9a1aa4ec7823.
Snapshot:
pk5-capture-sha256:8eef3a9295bae040687e264201c74738447e8eef7baf482d6cc62515c651b219.
JWCD H01=12004.00000 MW, H24=10061.00000 MW.
Wszystkie 24 wartości różnią się od każdej z trzech wcześniejszych
obserwacji; każda publikacja jest nowsza.

Dodano tests/test_pk5_november28_fourth.py: lokalnie 1/1 test OK.
Niezależne mapy surowego JSON potwierdzają JWCD i publication_ts każdego
okresu czterech paczek, hashe, loader, identyczne klucze UTC i cutoff.
Sprawdzono nowszą publikację wszystkich okresów i dokładne trzy listy
po 24 zmiany. Każda z 24 permutacji daje ten sam pełny raport.
Wybierany jest cały czwarty profil, starsze mają
SUPERSEDED_JWCD_PUBLICATIONS. CLI --require-selection w obu kierunkach
daje identyczny JSON, kod 0 i pusty stderr. Osiem plików źródłowych
pozostaje niezmiennych.

Brak zachowanego Fix1 28.11 i nowej pary treningowej. Wcześniejsze
kohorty i checkpointy pozostają bez zmian; rzeczywiste okna 30/60/90D
nadal są niekompletne. Brak wydanej prognozy, zmian modeli, produkcji
JWCD 90D, FROZEN, Railway, istniejących archiwów, PR #2 i harmonogramów.


## Checkpoint 2026-11-26 — kontrola formatu SHA-256 PK5 przed gzip

Zweryfikowano head dcbf2b6 i CI 45867128802: 741 testów OK.
PR #2 pozostaje otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.

W shadow_source_history._load_pk5_evidence sprawdzany jest teraz
raw_sha256 jako tekst dokładnie 64 małych znaków szesnastkowych,
razem z rozmiarem w metadanych, przed _inside i odczytem gzip.
Wcześniej niepoprawny typ/format był odrzucany dopiero po odczycie źródła.
Komunikat pozostaje PK5 capture raw size or SHA-256 mismatch.
Nie normalizuje się deklarowanego hasha. Poprawnie zapisany hash nadal
wymaga bounded odczytu gzip i porównania z SHA-256 rzeczywistych bajtów,
przed parsowaniem payloadu. Nie zmieniono poprawnych tożsamości,
wartości, publikacji, cutoff ani formatu źródeł.

Dodano tests/test_pk5_hash_preflight.py: lokalnie 3/3 testy OK.
Na tymczasowych kopiach metadanych czwartego rzeczywistego PK5 28.11
sprawdzono 13 przypadków brakującego/błędnego hasha: brak pola, null,
bool, liczba, tablica, obiekt, pusty tekst, 63/65 znaków, litera g,
wielkie litery, końcowy newline i poprzedzająca spacja.
Oba loadery odrzucają je przed dostępem do ścieżki źródła.
Poprawny format z niezgodnym hashem nadal otwiera gzip i odrzuca
rzeczywiste bajty przed adapterem; poprawne metadane odtwarzają cały
oryginalny snapshot. CLI z poprawną i błędną paczką w obu kolejnościach,
także bez gzip błędnej paczki, daje kod 2 bez stdout i tracebacku.
Oryginalne źródła pozostają niezmienne.

Brak nowych pobrań, zmian kohort, prognoz, modeli, produkcji JWCD 90D,
FROZEN, Railway, istniejących archiwów, PR #2 i harmonogramów.
Rzeczywiste okna 30/60/90D i ranking pozostają niekompletne.


## Checkpoint 2026-11-26 — piąty rzeczywisty PK5 dla dostawy 28.11

Zweryfikowano head ef09222 i CI 45874286427: 744 testy OK.
PR #2 pozostaje otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.

Zapisano tests/fixtures/pse_pk5_delivery_2026-11-28_fifth: oryginalny
JSON gzip mtime=0 i capture.json, HTTP 200, URL odpowiedzi zgodny,
24 okresy, 18575 bajtów JSON. Faktyczne pobranie:
26.11 20:15:14.572086–20:15:22.486073 Europe/Warsaw
(19:15:14.572086–19:15:22.486073 UTC).
Publikacja wszystkich okresów: 26.11 20:13:31.248 Europe/Warsaw.
Publikacje i oba czasy pobrania są przed własnym cutoff dostawy:
27.11 09:50 Europe/Warsaw (08:50 UTC).

SHA-256 oryginału:
0ef28a71def11e80963b6056441377a71b866883f0d8907eeabdee50925ba1fc.
Snapshot:
pk5-capture-sha256:97cbb4377dae19c6ce1c00ce3ec664229d6d57bb8a13133ad154d35581e2c686.
JWCD H01=11942.00000 MW, H24=10098.00000 MW.
Liczby zmienionych wartości względem kolejnych starszych obserwacji:
24/24/23/24. Każda publikacja jest nowsza, także dla okresu bez zmiany
wartości względem trzeciej paczki.

Dodano tests/test_pk5_november28_fifth.py: lokalnie 1/1 test OK.
Niezależne mapy surowego JSON potwierdzają JWCD i publication_ts każdego
okresu pięciu paczek, hashe, loader, identyczne klucze UTC i cutoff.
Sprawdzono nowszą publikację wszystkich okresów i dokładne cztery listy
zmian. Najnowsza paczka na każdej z pięciu pozycji przy obu kierunkach
starszych danych daje ten sam pełny raport (10 uporządkowań).
Wybierany jest cały piąty profil, starsze mają
SUPERSEDED_JWCD_PUBLICATIONS. CLI --require-selection w obu kierunkach
daje identyczny JSON, kod 0 i pusty stderr. Dziesięć plików źródłowych
pozostaje niezmiennych.

Brak zachowanego Fix1 28.11 i nowej pary treningowej. Wcześniejsze
kohorty i checkpointy pozostają bez zmian; rzeczywiste okna 30/60/90D
nadal są niekompletne. Brak wydanej prognozy, zmian modeli, produkcji
JWCD 90D, FROZEN, Railway, istniejących archiwów, PR #2 i harmonogramów.


## Checkpoint 2026-11-26 — szósty rzeczywisty PK5 dla dostawy 28.11

Zweryfikowano head 9fe432f i CI 45882407265: 745 testów OK.
PR #2 pozostaje otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.

Zapisano tests/fixtures/pse_pk5_delivery_2026-11-28_sixth: oryginalny
JSON gzip mtime=0 i capture.json, HTTP 200, URL odpowiedzi zgodny,
24 okresy, 18574 bajty JSON. Faktyczne pobranie:
26.11 21:18:05.077258–21:18:12.771230 Europe/Warsaw
(20:18:05.077258–20:18:12.771230 UTC).
Publikacje: 26.11 21:03:42.280 Europe/Warsaw dla 12 okresów oraz
21:13:22.513 dla pozostałych 12. Nie zastąpiono ich zbiorczym maksimum.
Obie publikacje i oba czasy pobrania są przed własnym cutoff dostawy:
27.11 09:50 Europe/Warsaw (08:50 UTC).

SHA-256 oryginału:
a7a1c5c01b8a9633908ab01c1a98d32dd6806af121072d4a8a81888c063bcf05.
Snapshot:
pk5-capture-sha256:995b658b9f324f934accd7a5ed717f7ce8ed2ff1987d407cfc5765f0ed9fd346.
JWCD H01=11946.00000 MW, H24=10067.00000 MW.
Wszystkie 24 wartości różnią się od każdej z pięciu wcześniejszych
obserwacji; każda publikacja jest nowsza.

Dodano tests/test_pk5_november28_sixth.py: lokalnie 1/1 test OK.
Niezależne mapy surowego JSON potwierdzają JWCD i publication_ts każdego
okresu sześciu paczek, hashe, loader, identyczne klucze UTC i cutoff.
Sprawdzono nowszą publikację wszystkich okresów i dokładne pięć list
po 24 zmiany. Najnowsza paczka na każdej z sześciu pozycji przy obu
kierunkach starszych danych daje ten sam pełny raport (12 uporządkowań).
Wybierany jest cały szósty profil, starsze mają
SUPERSEDED_JWCD_PUBLICATIONS. CLI --require-selection w obu kierunkach
daje identyczny JSON, kod 0 i pusty stderr. Dwanaście plików źródłowych
pozostaje niezmiennych.

Brak zachowanego Fix1 28.11 i nowej pary treningowej. Wcześniejsze
kohorty i checkpointy pozostają bez zmian; rzeczywiste okna 30/60/90D
nadal są niekompletne. Brak wydanej prognozy, zmian modeli, produkcji
JWCD 90D, FROZEN, Railway, istniejących archiwów, PR #2 i harmonogramów.


## Checkpoint 2026-11-26 — siódmy rzeczywisty PK5 dla dostawy 28.11

Zweryfikowano head 4915b36 i CI 45890173274: 746 testów OK.
PR #2 pozostaje otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.

Zapisano tests/fixtures/pse_pk5_delivery_2026-11-28_seventh: oryginalny
JSON gzip mtime=0 i capture.json, HTTP 200, URL odpowiedzi zgodny,
24 okresy, 18574 bajty JSON. Faktyczne pobranie:
26.11 22:15:15.187373–22:15:24.840037 Europe/Warsaw
(21:15:15.187373–21:15:24.840037 UTC).
Publikacja wszystkich okresów: 26.11 22:04:47.799 Europe/Warsaw.
Publikacje i oba czasy pobrania są przed własnym cutoff dostawy:
27.11 09:50 Europe/Warsaw (08:50 UTC).

SHA-256 oryginału:
ffcdf33e410e76c5b75cbffa96065981791a6af8edd5f1ffc2cf85e5355f48b7.
Snapshot:
pk5-capture-sha256:ab3534aef4eda6df6d8f7d5dd2e3a5923b9ad8267e22c4367516762e43422335.
JWCD H01=11945.00000 MW, H24=10068.00000 MW.
Liczby zmian względem kolejnych starszych obserwacji: 24/24/24/24/24/5.
Każda publikacja jest nowsza, także dla 19 okresów bez zmiany wartości
względem szóstej paczki.

Dodano tests/test_pk5_november28_seventh.py: lokalnie 1/1 test OK.
Niezależne mapy surowego JSON potwierdzają JWCD i publication_ts każdego
okresu siedmiu paczek, hashe, loader, identyczne klucze UTC i cutoff.
Sprawdzono nowszą publikację wszystkich okresów i dokładne sześć list
zmian. Najnowsza paczka na każdej z siedmiu pozycji przy obu kierunkach
starszych danych daje ten sam pełny raport (14 uporządkowań).
Wybierany jest cały siódmy profil, starsze mają
SUPERSEDED_JWCD_PUBLICATIONS. CLI --require-selection w obu kierunkach
daje identyczny JSON, kod 0 i pusty stderr. Czternaście plików źródłowych
pozostaje niezmiennych.

Brak zachowanego Fix1 28.11 i nowej pary treningowej. Wcześniejsze
kohorty i checkpointy pozostają bez zmian; rzeczywiste okna 30/60/90D
nadal są niekompletne. Brak wydanej prognozy, zmian modeli, produkcji
JWCD 90D, FROZEN, Railway, istniejących archiwów, PR #2 i harmonogramów.


## Checkpoint 2026-11-26 — odrzucanie cichej normalizacji URL PK5

Zweryfikowano head d1051a7 i CI 45897001104: 747 testów OK.
PR #2 pozostaje otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.

Odtworzono problem testem CLI: adres z newline wewnątrz hosta
api.raporty był normalizowany przez urlsplit i przechodził kontrolę
źródła aż do dostępu do ścieżki payloadu. Test przed poprawką nie przeszedł.

W validate_pk5_source_url dodano kontrolę wejściowego tekstu przed
urlsplit: odrzucenie znaków C0/DEL oraz zewnętrznych białych znaków.
Adres nie jest przepisywany ani przycinany. Komunikat pozostaje
Unexpected PK5 source URL or delivery filter.
Wspólna walidacja obejmuje adapter i oba loadery; nadal sprawdza HTTPS,
oficjalny host, endpoint i filtr dostawy. To kontrola deklarowanego
źródła, nie uwierzytelnienie historycznego HTTP.

Dodano tests/test_pk5_url_controls.py: po poprawce lokalnie 3/3 testy OK.
Na metadanych rzeczywistego siódmego PK5 28.11 sprawdzono 49 adresów:
prefiksy C0/spacja, końcowe białe/sterujące znaki oraz CR/LF/TAB wewnątrz
hosta, ścieżki i query. Oba loadery odrzucają je przed _inside,
adapter przed parsowaniem JSON. CLI z newline wewnątrz hosta i poprawną
paczką w obu kolejnościach zwraca kod 2 bez stdout i tracebacku,
nawet bez gzip niepoprawnej paczki.
Poprawny URL oraz równoważne kodowanie +/%20 i %24filter/$filter
zachowują cały snapshot, identyfikator, wartości, publikacje i hashe.
Oryginalne pliki pozostają niezmienne.

Brak nowych pobrań, zmian kohort, prognoz, modeli, produkcji JWCD 90D,
FROZEN, Railway, istniejących archiwów, PR #2 i harmonogramów.
Rzeczywiste okna 30/60/90D i ranking pozostają niekompletne.


## Checkpoint 2026-11-27 — ósmy rzeczywisty PK5 dla dostawy 28.11

Zweryfikowano head 7e8dd31 i CI 45903805184: 750 testów OK.
PR #2 pozostaje otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.

Zapisano tests/fixtures/pse_pk5_delivery_2026-11-28_eighth: oryginalny
JSON gzip mtime=0 i capture.json, HTTP 200, URL odpowiedzi zgodny,
24 okresy, 18581 bajtów JSON. Faktyczne pobranie:
27.11 00:21:09.166891–00:21:16.645223 Europe/Warsaw
(26.11 23:21:09.166891–23:21:16.645223 UTC).
Publikacja wszystkich okresów: 27.11 00:13:06.563 Europe/Warsaw
(26.11 23:13:06.563 UTC).
Publikacje i oba czasy pobrania są przed własnym cutoff dostawy:
27.11 09:50 Europe/Warsaw (08:50 UTC).

SHA-256 oryginału:
f7df3decd73410291d39658ef952726b7193cef4b03acc08072262c9e3a7cdef.
Snapshot:
pk5-capture-sha256:885fc0de1054500cf04c92bd0fd3a2a7b8e7d610681bd3b2dabfca97e963f633.
JWCD H01=11990.00000 MW, H24=10122.00000 MW.
Wszystkie 24 wartości różnią się od każdej z siedmiu wcześniejszych
obserwacji; każda publikacja jest nowsza.

Dodano tests/test_pk5_november28_eighth.py: lokalnie 1/1 test OK.
Niezależne mapy surowego JSON potwierdzają JWCD i publication_ts każdego
okresu ośmiu paczek, hashe, loader, identyczne klucze UTC i cutoff.
Sprawdzono nowszą publikację wszystkich okresów i dokładne siedem list
po 24 zmiany. Najnowsza paczka na każdej z ośmiu pozycji przy obu
kierunkach starszych danych daje ten sam pełny raport (16 uporządkowań).
Wybierany jest cały ósmy profil, starsze mają
SUPERSEDED_JWCD_PUBLICATIONS. CLI --require-selection w obu kierunkach
daje identyczny JSON, kod 0 i pusty stderr. Szesnaście plików źródłowych
pozostaje niezmiennych.

Brak zachowanego Fix1 28.11 i nowej pary treningowej. Wcześniejsze
kohorty i checkpointy pozostają bez zmian; rzeczywiste okna 30/60/90D
nadal są niekompletne. Brak wydanej prognozy, zmian modeli, produkcji
JWCD 90D, FROZEN, Railway, istniejących archiwów, PR #2 i harmonogramów.


## Checkpoint 2026-11-27 — dziewiąty rzeczywisty PK5 dla dostawy 28.11

Zweryfikowano head cbf0257 i CI 45910536108: 751 testów OK.
PR #2 pozostaje otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.

Zapisano tests/fixtures/pse_pk5_delivery_2026-11-28_ninth: oryginalny
JSON gzip mtime=0 i capture.json, HTTP 200, URL odpowiedzi zgodny,
24 okresy, 18581 bajtów JSON. Faktyczne pobranie:
27.11 01:18:17.804593–01:18:24.110361 Europe/Warsaw
(00:18:17.804593–00:18:24.110361 UTC).
Publikacje: 27.11 01:03:57.462 Europe/Warsaw dla 7 okresów oraz
01:13:46.403 dla 17. Nie zastąpiono ich zbiorczym maksimum.
Obie publikacje i oba czasy pobrania są przed własnym cutoff dostawy:
27.11 09:50 Europe/Warsaw (08:50 UTC).

SHA-256 oryginału:
a16782bea200643a2cd8e687b061a9f600036007a26f29bd8652e613bf69acda.
Snapshot:
pk5-capture-sha256:e03cda126c263661a8b614fd913a540d88bb3e3ce797ca1bb8e52bf82f9c7f0d.
JWCD H01=12002.00000 MW, H24=10172.00000 MW.
Wszystkie 24 wartości różnią się od każdej z ośmiu wcześniejszych
obserwacji; każda publikacja jest nowsza.

Dodano tests/test_pk5_november28_ninth.py: lokalnie 1/1 test OK.
Niezależne mapy surowego JSON potwierdzają JWCD i publication_ts każdego
okresu dziewięciu paczek, hashe, loader, identyczne klucze UTC i cutoff.
Sprawdzono nowszą publikację wszystkich okresów i dokładne osiem list
po 24 zmiany. Najnowsza paczka na każdej z dziewięciu pozycji przy obu
kierunkach starszych danych daje ten sam pełny raport (18 uporządkowań).
Wybierany jest cały dziewiąty profil, starsze mają
SUPERSEDED_JWCD_PUBLICATIONS. CLI --require-selection w obu kierunkach
daje identyczny JSON, kod 0 i pusty stderr. Osiemnaście plików źródłowych
pozostaje niezmiennych.

Brak zachowanego Fix1 28.11 i nowej pary treningowej. Wcześniejsze
kohorty i checkpointy pozostają bez zmian; rzeczywiste okna 30/60/90D
nadal są niekompletne. Brak wydanej prognozy, zmian modeli, produkcji
JWCD 90D, FROZEN, Railway, istniejących archiwów, PR #2 i harmonogramów.


## Checkpoint 2026-11-29 — rzeczywisty Fix1 28.11 i spóźniona dostępność

Zweryfikowano head a0b135c i CI 45916043951: 752 testy OK.
PR #2 pozostaje otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.
Nie założono wykonania kolejnych cykli: na zdalnej gałęzi nadal jest
ostatni zapisany checkpoint z 27.11.

Zapisano tests/fixtures/tge_delivery_2026-11-28: oryginalne bajty HTML
w gzip mtime=0, CSV z UTC i manifest. Oficjalna sesja:
https://tge.pl/energia-elektryczna-rdn?dateShow=27-11-2026
HTTP 200, 24 ceny, 425289 bajtów HTML. Faktyczne pobranie:
29.11 22:14:55.836339–22:15:07.301535 Europe/Warsaw
(21:14:55.836339–21:15:07.301535 UTC).
Nie cofnięto czasu do dnia publikacji ani do wcześniejszego cutoff.

SHA-256 HTML:
375cc1586a72dcead155b9acc2171247a41b0736a8218a90ab2a3f6f30b7291c.
SHA-256 CSV:
f6f5dae884eef9d5595ba217d8c3853cd9e2bc0aea10d970c5fdb1e2c4cc2e12.
H01=1003.85, H24=702.32 PLN/MWh.
Referencja to niezależna ekstrakcja XPath z TEGO SAMEGO oficjalnego HTML,
nie drugi niezależny oficjalny eksport.

Dodano tests/test_tge_november28_sources.py: lokalnie 4/4 testy OK.
Parser, XPath, CSV i load_batches zgadzają się dla wszystkich 24 cen
oraz UTC. Nowy Fix1 jest łączony z dziewięcioma zachowanymi obserwacjami
PK5 z 26/27.11, przed własnym cutoff 27.11 09:50. We wszystkich
18 uporządkowaniach wybierany jest cały dziewiąty profil; starsze mają
SUPERSEDED_JWCD_PUBLICATIONS. Sprawdzono publikacje, retrieved_at,
zakończenie pobrania i niezmienność 21 plików źródłowych.

Audyt pojedynczej pary ma 24 kompletne okresy, ale faktyczna dostępność
actual jest dopiero 29.11 22:15. To po cutoff celów 29.11 i 30.11.
Test bramki prepare_training izoluje ten warunek syntetycznym kompletnym
kalendarzem pozostałych dni i syntetycznym wyborem target JWCD:
dla obu celów, okien 30/60/90D i obu kolejności historii odrzucany jest
dokładnie rzeczywisty dzień 28.11 jako LateTrainingActuals, przed
odczytem historycznych JWCD i dopasowaniem modelu.
Syntetyczny kalendarz jest wyłącznie kontrolą testową; nie eksportowano
go jako historii. Pojedyncza rzeczywista para nadal daje 0 wspólnych
dni/okresów i pusty ranking walk-forward.

Wcześniejsze kohorty, checkpointy i źródła pozostają bez zmian.
Brak wydanej prognozy, zmian modeli, produkcji JWCD 90D, FROZEN,
Railway, istniejących archiwów, PR #2 i harmonogramów.
Rzeczywiste okna 30/60/90D nadal są niekompletne.


## Checkpoint 2026-11-29 — scoring i kwarantanna na źródłach 28.11

Zweryfikowano head ad0b72e i CI 46311267632: 756 testów OK.
PR #2 pozostaje otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.

Dodano tests/test_tge_november28_scores.py na zachowanym Fix1 28.11
oraz dziewiątym PK5 sprzed własnego D-1 09:50.
JWCD/20 to WYŁĄCZNIE stała syntetyczna kontrola scoringu;
nie jest wytrenowanym modelem, wydaną prognozą ani oceną jej trafności.

Niezależna wyrocznia Fraction, łącząca źródłowe etykiety PSE i CSV Fix1,
potwierdza: MAE=358.875000000000 PLN/MWh,
bias=-358.875000000000 PLN/MWh, MAPE=36.536183811409%,
WAPE=36.846664741554%. 24 okresy, brak zerowych actual.
Test sprawdza wszystkie cztery metryki i niezmienność pięciu źródeł.

Dwie integracje na istniejącym izolowanym PostgreSQL w CI sprawdzają:
- INSERT i powtórne REPLAY archiwum bez nadpisania rekordów.
  Scoring 1 us przed faktyczną dostępnością Fix1 z 29.11 22:15:07.301535
  Europe/Warsaw jest blokowany; dokładnie w tej chwili zapisuje jeden
  wynik. REPLAY z referencją i bez niej nie dodaje wyników i nadal
  odrzuca wcześniejszy evaluated_at.
- Syntetyczny konflikt H01 1003.85→1004.85 z pasującymi hashami trafia
  do kwarantanny bez nadpisania cen i scoringu. Sprawdzony jest zapis
  liczby w HTML z separatorem tysięcy: 1 003,85→1 004,85.
  Powtórny konflikt i powrót oryginału pozostają w kwarantannie.
  Stary i nowy forecast_id z referencją lub bez niej są blokowane.

Lokalnie: 1 test metryk OK, 2 integracje pominięte bez testowego DSN.
Dodatkowa lokalna kontrola parsera potwierdziła zmianę wyłącznie H01.
Nie przedstawiono pominiętych integracji jako wykonanych lokalnie;
pełne wykonanie zapewnia istniejący workflow izolowanej bazy
fix1_shadow_test. Nie użyto sekretów ani bazy produkcyjnej.

Brak nowych pobrań, zmian kohort i wcześniejszych źródeł, prognoz,
modeli, produkcji JWCD 90D, FROZEN, Railway, istniejących archiwów,
PR #2 i harmonogramów. Nie cofnięto czasu dostępności actual.
Rzeczywiste okna 30/60/90D i ranking pozostają niekompletne.


## Checkpoint 2026-11-30 — wspólny audyt ośmiu zachowanych par

Zweryfikowano head b78f09e i CI 46316807416: 759 testów OK.
PR #2 pozostaje otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.

Zapisano nowy docs/validation/paired_source_audit_2026-11-28.json,
wyłącznie z niezmiennych źródeł commitu b78f09e. Poprzedni checkpoint
siedmiu dni pozostaje niezmieniony. Kohorta obejmuje dostawy
20/21/22/24/25/26/27/28.11: 54 obserwacje PK5 (1/1/4/6/8/12/13/9),
osiem Fix1, 132 pliki źródłowe, 192 okresy, najdłuższy ciąg pięciu dni.
Ewaluacja ma faktyczny czas dostępności ostatniego Fix1:
29.11 22:15:07.301535 Europe/Warsaw. Nie cofnięto czasu pobrania.

Osiem dni przechodzi audyt kompletności wierszy; to nie oznacza
osiem dni dostępnych treningowo na każdym wcześniejszym cutoff.
Nowa jawna tabela actual_availability_by_target potwierdza:
na D-1 09:50 dla celów 29 i 30.11 tylko siedem z ośmiu wcześniejszych
actual było dostępnych; spóźniony jest dokładnie Fix1 28.11.
Dla kalendarzowego cutoff celu 01.12 wszystkie osiem jest już dostępnych.
To wyliczenie czasu granicznego, nie prognoza ani nowa obserwacja.

Dla zakresu celów 23–30.11 są trzy brakujące dni (23,29,30),
pięć dopuszczonych, lecz niescorowanych celów (24–28), zero wspólnych
dni i okresów, pusty ranking. Dla celu 28.11 zachowano siedem dni
wcześniejszej historii, brakuje odpowiednio 23/53/83 dni do okien
30/60/90D. Nie utworzono sztucznych targetów 29/30 ani historii.

Dodano tests/test_eight_day_source_checkpoint.py: dwa testy reprodukcji
całego raportu, 16 pozycji wstawienia nowej pary przy obu kierunkach
starszych grup, własne cutoff publication_ts/retrieved_at/zakończenia
pobrania oraz niezmienność 132 źródeł i obu checkpointów (134 pliki).
CLI w obu kolejnościach daje identyczny pełny JSON: kod 0 diagnostycznie,
kod 3 z --require-common-sample; pusty stderr.
Wynik lokalny: 2/2 testy OK; pełny zestaw sprawdza istniejący workflow CI.

Brak nowych pobrań, dopasowania modeli, wydanej prognozy, zmian
produkcji JWCD 90D, FROZEN, Railway, istniejących archiwów, PR #2
lub harmonogramów. Rzeczywiste okna 30/60/90D oraz rzeczywiste pary
23/25h pozostają niekompletne.


## Checkpoint 2026-11-30 — pierwszy rzeczywisty PK5 dla dostawy 01.12

Zweryfikowano head 8366305 i CI 46323022373: 761 testów OK.
PR #2 pozostaje otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.

Zapisano tests/fixtures/pse_pk5_delivery_2026-12-01: oryginalny JSON
w gzip mtime=0 i capture.json, HTTP 200, zgodny URL odpowiedzi,
24 okresy, 18672 bajty JSON. Faktyczne pobranie:
30.11 01:11:01.801710–01:11:10.718527 Europe/Warsaw
(00:11:01.801710–00:11:10.718527 UTC).
Publikacja wszystkich 24 okresów: 30.11 01:03:57.129 Europe/Warsaw
(00:03:57.129 UTC). Publication_ts każdego okresu i oba czasy pobrania
są przed własnym cutoff dostawy: 30.11 09:50 Europe/Warsaw (08:50 UTC).

Oficjalny URL:
https://api.raporty.pse.pl/api/pk5l-wp?%24filter=business_date+eq+%272026-12-01%27
SHA-256 oryginału:
6caafa72a41ec34737a2a76b7ad1c6ef1701a432b0648dad556ace113c15e247.
Snapshot:
pk5-capture-sha256:27ec2e9a2be61f194a18620ccd7fb3b65e906dbf295cc2a550b400cfa97cee41.
JWCD H01=11877.00000 MW, H24=12435.00000 MW.

Dodano tests/test_pk5_december1_sources.py: lokalnie 1/1 test OK.
Niezależna mapa źródłowego JSON porównuje JWCD i publication_ts każdego
okresu z loaderem oraz audytem. Test sprawdza hash, rozmiar, dokładne
czasy pobrania, metadane HTTP/URL, datę dostawy, 24 unikalne klucze UTC
od 30.11 23:00 do 01.12 22:00, własny cutoff i publikacje przed pobraniem.
CLI --require-selection zwraca identyczny pełny JSON, kod 0 i pusty stderr.
Oba pliki źródłowe pozostają niezmienne. Pełny zestaw uruchamia istniejące CI.

Nie dodano Fix1 01.12 ani nowej pary treningowej. Oryginalny JSON zachowano
w całości, ale do audytu użyto wyłącznie JWCD, okresów i czasów publikacji;
nie użyto pozostałych zmiennych jako cech modeli. Wcześniejsze kohorty,
checkpointy i źródła pozostają niezmienione. Brak wydanej prognozy,
zmian modeli, produkcji JWCD 90D, FROZEN, Railway, istniejących archiwów,
PR #2 i harmonogramów. Okna 30/60/90D oraz ranking nadal są niekompletne.


## Checkpoint 2026-11-30 — drugi rzeczywisty PK5 dla dostawy 01.12

Zweryfikowano head 8a6aa4c i CI 46327520210: 762 testy OK.
PR #2 pozostaje otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.

Zapisano tests/fixtures/pse_pk5_delivery_2026-12-01_second: oryginalny
JSON gzip mtime=0 i capture.json, HTTP 200, zgodny URL odpowiedzi,
24 okresy, 18670 bajtów JSON. Faktyczne pobranie:
30.11 02:16:48.328745–02:16:55.648750 Europe/Warsaw
(01:16:48.328745–01:16:55.648750 UTC).
Publikacje: 30.11 02:04:16.186 Europe/Warsaw dla 10 okresów oraz
02:13:27.279 dla 14 okresów. Zachowano publication_ts każdego okresu,
nie zastąpiono ich zbiorczym maksimum. Obie publikacje i oba czasy
pobrania są przed własnym cutoff: 30.11 09:50 Europe/Warsaw (08:50 UTC).

SHA-256 oryginału:
5abe677526d4441ed0be77c0468ea3e788d0d368cf9a4d561868c54b14f567ce.
Snapshot:
pk5-capture-sha256:fb9013c5c70cb3e3d4094402d5f5710be04ad895e59ba5364178278524ef54fe.
JWCD H01=11837.00000 MW, H24=12448.00000 MW.
Wszystkie 24 wartości zmieniły się względem pierwszej obserwacji;
publication_ts każdego okresu jest nowszy.

Dodano tests/test_pk5_december1_second.py: lokalnie 1/1 test OK.
Niezależne mapy źródłowych JSON obu paczek potwierdzają JWCD,
publication_ts, rozmiary, hashe, daty dostawy i 24 klucze UTC.
Test sprawdza własny cutoff, publikacje przed pobraniem, dokładną listę
24 zmian i wybór całego drugiego profilu w obu kolejnościach.
Pierwszy profil pozostaje widoczny jako SUPERSEDED_JWCD_PUBLICATIONS.
CLI --require-selection w obu kierunkach daje identyczny pełny JSON,
kod 0 i pusty stderr; cztery pliki źródłowe pozostają niezmienne.
Pełny zestaw sprawdza istniejące CI izolowanego PostgreSQL.

Brak Fix1 01.12 i nowej pary treningowej. Pozostałych zmiennych
oryginalnego JSON nie użyto jako cech modeli. Wcześniejsze kohorty,
checkpointy, źródła, modele i prognozy pozostają bez zmian.
Nie zmieniono produkcji JWCD 90D, FROZEN, Railway, istniejących archiwów,
PR #2 ani harmonogramów. Okna 30/60/90D i ranking są nadal niekompletne.


## Checkpoint 2026-11-30 — trzeci rzeczywisty PK5 dla dostawy 01.12

Zweryfikowano head 33ddcb9 i CI 46334087968: 763 testy OK.
PR #2 pozostaje otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.

Zapisano tests/fixtures/pse_pk5_delivery_2026-12-01_third: oryginalny
JSON gzip mtime=0 i capture.json, HTTP 200, zgodny URL odpowiedzi,
24 okresy, 18670 bajtów JSON. Faktyczne pobranie:
30.11 03:15:47.666204–03:15:55.943612 Europe/Warsaw
(02:15:47.666204–02:15:55.943612 UTC).
Publikacje: 30.11 03:04:17.416 Europe/Warsaw dla 10 okresów oraz
03:13:47.186 dla 14 okresów. Zachowano publication_ts każdego okresu.
Obie publikacje i oba czasy pobrania są przed własnym cutoff:
30.11 09:50 Europe/Warsaw (08:50 UTC).

SHA-256 oryginału:
721de6f0377ba5cf2340de1682fa8c259a9493f8e48759712618c2c487a7b170.
Snapshot:
pk5-capture-sha256:c4fd90d017270a04dddb9e89a29fba8313d564d97b9cc99975872f3760f46f91.
JWCD H01=11839.00000 MW, H24=12445.00000 MW.
Liczba zmian wobec pierwszej i drugiej obserwacji: 23 i 20.
Publication_ts wszystkich 24 okresów jest nowszy wobec obu obserwacji,
także czterech okresów bez zmiany wartości wobec drugiej paczki.

Dodano tests/test_pk5_december1_third.py: lokalnie 1/1 test OK.
Niezależne mapy trzech źródłowych JSON potwierdzają JWCD, publikacje,
hashe, rozmiary, daty dostawy, 24 klucze UTC i własny cutoff.
Test sprawdza dokładne listy 23/20 zmian oraz wybór całego trzeciego
profilu na każdej z trzech pozycji przy obu kierunkach starszych danych
(sześć uporządkowań). Starsze paczki pozostają widoczne jako
SUPERSEDED_JWCD_PUBLICATIONS. CLI --require-selection w obu kierunkach
daje identyczny pełny JSON, kod 0 i pusty stderr; sześć oryginalnych
plików pozostaje niezmiennych. Pełny zestaw sprawdza istniejące CI.

Brak Fix1 01.12 i nowej pary treningowej. Nie użyto pozostałych zmiennych
oryginalnego JSON jako cech modeli. Wcześniejsze kohorty i checkpointy
pozostają niezmienione. Brak wydanej prognozy i zmian modeli,
produkcji JWCD 90D, FROZEN, Railway, istniejących archiwów, PR #2
lub harmonogramów. Okna 30/60/90D i ranking nadal są niekompletne.


## Checkpoint 2026-11-30 — URL TGE bez cichej normalizacji znaków

Zweryfikowano head 1adcc47 i CI 46339956317: 764 testy OK.
PR #2 pozostaje otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.

Odtworzono błąd validate_source_url: URL zawierający newline wewnątrz
hosta tge.pl był akceptowany, ponieważ urlsplit usuwa CR/LF/TAB oraz
początkowe znaki C0/spacje. Nowy test przed poprawką nie przeszedł.

W shadow_archive_batch.validate_source_url dodano kontrolę oryginalnego
tekstu przed urlsplit: wymagany string bez C0/DEL i bez skrajnych białych
znaków. Nie przycina się ani nie przepisuje URL. Błędy parsowania URL
mają kontrolowany ValueError('Unexpected source URL'). Dotychczasowa
kontrola HTTPS, hosta TGE, endpointu i sesji dla daty dostawy pozostaje.
To kontrola deklarowanego źródła, nie uwierzytelnienie historycznego HTTP.

Dodano tests/test_tge_source_url_controls.py, na rzeczywistym zachowanym
Fix1 28.11. Lokalnie 3/3 testy OK po poprawce:
- 49 adresów z prefiksem C0/spacja, końcowymi białymi/sterującymi znakami
  oraz CR/LF/TAB wewnątrz hosta, ścieżki i query jest odrzucanych.
  Loader odrzuca przed _inside; prepare_batch i revalidate_batch przed
  parserem HTML. Manifesty testowe pozostają niezmienne.
- Poprawny URL i równoważne kodowanie %64ateShow zachowują oryginalny
  tekst source_url, wszystkie ceny, raw, hashe i identity paczki.
  Niepoprawne typy wejścia i wadliwy adres IPv6 dają kontrolowany błąd;
  dotychczasowy endpoint bieżący nadal jest dozwolony w API paczki.
- CLI shadow_source_collection z newline w hoście odrzuca manifest
  przed brakującymi plikami HTML/PK5, kod 2, bez stdout i tracebacku.
  Nie zmieniono obsługi błędów innych CLI.

Trzy oryginalne pliki Fix1 pozostają niezmienione. Pełny zestaw testów
sprawdza istniejący workflow izolowanego PostgreSQL. Brak nowych pobrań,
zmian kohort, prognoz, modeli, produkcji JWCD 90D, FROZEN, Railway,
istniejących archiwów, PR #2 i harmonogramów. Nie zmieniono czasu
dostępności danych; okna 30/60/90D i ranking nadal są niekompletne.


## Checkpoint 2026-11-30 — czwarty rzeczywisty PK5 dla dostawy 01.12

Zweryfikowano head ab221cc i CI 46346527298: 767 testów OK.
PR #2 pozostaje otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.

Zapisano tests/fixtures/pse_pk5_delivery_2026-12-01_fourth: oryginalny
JSON gzip mtime=0 i capture.json, HTTP 200, zgodny URL odpowiedzi,
24 okresy, 18669 bajtów JSON. Faktyczne pobranie:
30.11 05:13:29.434672–05:13:37.157326 Europe/Warsaw
(04:13:29.434672–04:13:37.157326 UTC).
Publikacja wszystkich okresów: 30.11 05:05:21.428 Europe/Warsaw
(04:05:21.428 UTC). Publication_ts każdego okresu i oba czasy pobrania
są przed własnym cutoff: 30.11 09:50 Europe/Warsaw (08:50 UTC).

SHA-256 oryginału:
675511d7683647a0f3350f313d6c1c634ee76a4bcd6d9ac141527a2e3affebbc.
Snapshot:
pk5-capture-sha256:544224f89b250ef895deea3bb3d055896217cdcc554c0379c4a983cb1699c6db.
JWCD H01=11839.00000 MW, H24=12444.00000 MW.
Zmiany wobec pierwszej/drugiej/trzeciej obserwacji: 24/23/21.
Każda publikacja jest nowsza, także trzech okresów bez zmiany JWCD
względem trzeciej paczki.

Dodano tests/test_pk5_december1_fourth.py: nowy test lokalnie OK;
razem ze sprawdzeniem regresji trzeciej paczki 2/2 testy OK.
Niezależne mapy czterech oryginalnych JSON potwierdzają JWCD i czasy
publikacji każdego okresu, hashe, rozmiary, daty dostawy, klucze UTC
i własny cutoff. Test sprawdza dokładne listy 24/23/21 zmian i wybór
całego czwartego profilu na czterech pozycjach przy obu kierunkach
starszych paczek (osiem uporządkowań). Starsze obserwacje mają
SUPERSEDED_JWCD_PUBLICATIONS. CLI --require-selection w obu kierunkach
daje identyczny pełny JSON, kod 0 i pusty stderr. Osiem plików źródłowych
pozostaje niezmiennych. Pełny zestaw sprawdza istniejący workflow CI.

Brak Fix1 01.12 i nowej pary treningowej. Nie użyto pozostałych zmiennych
oryginalnego JSON jako cech modeli. Nie zmieniono wcześniejszych kohort,
checkpointów, modeli, prognoz, produkcji JWCD 90D, FROZEN, Railway,
istniejących archiwów, PR #2 ani harmonogramów. Okna 30/60/90D oraz
ranking nadal są niekompletne.


## Checkpoint 2026-11-30 — granica PostgreSQL dla źródłowego URL TGE

Zweryfikowano head eee6f01 i CI 46352021356: 768 testów OK.
PR #2 pozostaje otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.

Dodano tests/test_tge_url_postgres_boundary.py: trzy integracje wyłącznie
na istniejącym izolowanym PostgreSQL fix1_shadow_test w CI.
Wykorzystują zachowany rzeczywisty Fix1 28.11 i istniejącą syntetyczną
kontrolę JWCD/20 (nie model ani wydaną prognozę). Nie użyto sekretów
produkcji ani DATABASE_URL. W tym kroku brak lokalnego wykonawcy;
wyniku integracji nie założono przed odczytem końcowych logów CI.

Zakres nowych testów:
- Wejściowe paczki z prefiksem NUL, newline w hoście, TAB w ścieżce lub
  końcową NBSP są odrzucane przez archive_batch. Pełne rekordy batches,
  prices, quarantine i scores pozostają identyczne zarówno przy pustym
  archiwum, jak i po poprawnym INSERT i scoringu. Poprawna paczka nadal
  przechodzi INSERT/REPLAY.
- Celowe uszkodzenie source_url wyłącznie w jednorazowej bazie testowej
  blokuje scoring z CSV i bez CSV, dla istniejącego i nowego forecast_id.
  Istniejący wynik nie omija kontroli źródła. Powrót poprawnej paczki
  kieruje wadliwy zapis do kwarantanny z dokładną przyczyną
  Existing price batch has invalid Fix1 source URL, bez naprawy lub
  nadpisania cen, źródła i scoringu. Dalszy REPLAY pozostaje w kwarantannie;
  oba warianty referencji i forecast_id są nadal blokowane.
- Równoważne kodowanie %64ateShow w obu kolejnościach pierwszego importu
  przechodzi REPLAY archiwum i scoringu. Zachowuje cały stan i tekst URL
  pierwszego importu; nie przepisuje dowodów ani wyniku.

Nie zmieniono implementacji modeli ani archiwów zewnętrznych. Celowy
UPDATE należy wyłącznie do testu uszkodzenia izolowanej bazy; oryginalne
pliki źródłowe i wcześniejsze checkpointy są tylko odczytywane.
Brak nowych pobrań, prognoz, zmian produkcji JWCD 90D, FROZEN, Railway,
PR #2 i harmonogramów. Dla 01.12 nadal brak zachowanego Fix1;
rzeczywiste okna 30/60/90D oraz ranking pozostają niekompletne.


### Korekta testu NUL po pierwszym wykonaniu CI

CI 46358294860 na 5b9265e wykonało 771 testów: jeden błąd nowego testu,
pozostałe bez błędów. Dwa nowe testy granicy wejściowej i równoważnego URL
przeszły. Trzeci zatrzymał się przy celowym UPDATE z NUL:
psycopg.DataError: PostgreSQL text fields cannot contain NUL (0x00) bytes.
To błędne założenie testu o możliwości zapisania NUL, nie błąd walidacji
archiwum. Nie przedstawiono tego przebiegu jako sukcesu.

Test skorygowano: dla NUL osobno oczekuje DataError i zachowania pełnego
stanu bazy. Dalsze przypadki newline w hoście, TAB w ścieżce oraz końcowa
NBSP, które dają się przechować w PostgreSQL, sprawdzają blokadę scoringu
i trwałą kwarantannę. Wszystkie cztery warianty nadal obejmuje odrzucenie
wejściowej paczki. Ponowne pełne CI musi potwierdzić wynik tej korekty.


## Checkpoint 2026-11-30 — piąty rzeczywisty PK5 dla dostawy 01.12

Zweryfikowano head 585ce1d i CI 46358869242: 771 testów OK, w tym
wszystkie trzy integracje URL TGE po korekcie testu NUL.
PR #2 pozostaje otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.

Zapisano tests/fixtures/pse_pk5_delivery_2026-12-01_fifth: oryginalny
JSON gzip mtime=0 i capture.json, HTTP 200, zgodny URL odpowiedzi,
24 okresy, 18666 bajtów JSON. Faktyczne pobranie:
30.11 07:16:12.311905–07:16:22.142616 Europe/Warsaw
(06:16:12.311905–06:16:22.142616 UTC).
Publikacja wszystkich okresów: 30.11 07:14:17.511 Europe/Warsaw
(06:14:17.511 UTC). Publication_ts każdego okresu i oba czasy pobrania
są przed własnym cutoff: 30.11 09:50 Europe/Warsaw (08:50 UTC).

SHA-256 oryginału:
5cae92fbe14c0d08a4afa337e3a19cc9e9253f572116c917ab064b02af5708b5.
Snapshot:
pk5-capture-sha256:6ea36e9ed79dda75d144d6c8c5fa3b6626112027bfc7450ab37cfc42d1081bcb.
JWCD H01=12158.00000 MW, H24=12708.00000 MW.
Wobec każdej z czterech starszych obserwacji zmieniły się wszystkie
24 wartości; każda publikacja jest nowsza.

Dodano tests/test_pk5_december1_fifth.py: nowy test lokalnie OK;
razem z regresją czwartej paczki 2/2 testy OK. Niezależne mapy pięciu
oryginalnych JSON potwierdzają JWCD i publication_ts każdego okresu,
hashe, rozmiary, daty dostawy, klucze UTC i własny cutoff.
Sprawdzono dokładne cztery listy po 24 zmiany oraz wybór całego piątego
profilu na każdej z pięciu pozycji przy obu kierunkach starszych danych
(dziesięć uporządkowań). Starsze mają SUPERSEDED_JWCD_PUBLICATIONS.
CLI --require-selection w obu kierunkach daje identyczny pełny JSON,
kod 0 i pusty stderr. Dziesięć plików źródłowych pozostaje niezmiennych.
Pełny zestaw sprawdza istniejący workflow izolowanego PostgreSQL.

Brak Fix1 01.12 i nowej pary treningowej. Nie użyto pozostałych zmiennych
oryginalnego JSON jako cech modeli. Wcześniejsze kohorty, checkpointy,
modele i prognozy pozostają bez zmian. Nie zmieniono produkcji JWCD 90D,
FROZEN, Railway, istniejących archiwów, PR #2 ani harmonogramów.
Rzeczywiste okna 30/60/90D i ranking nadal są niekompletne.


## Checkpoint 2026-11-30 — szósty rzeczywisty PK5 dla dostawy 01.12

Zweryfikowano head 3d13b2f i CI 46365299155: 772 testy OK.
PR #2 pozostaje otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.

Zapisano tests/fixtures/pse_pk5_delivery_2026-12-01_sixth: oryginalny
JSON gzip mtime=0 i capture.json, HTTP 200, zgodny URL odpowiedzi,
24 okresy, 18666 bajtów JSON. Faktyczne pobranie:
30.11 08:18:09.270552–08:18:17.117875 Europe/Warsaw
(07:18:09.270552–07:18:17.117875 UTC).
Publikacja wszystkich okresów: 30.11 08:13:51.636 Europe/Warsaw
(07:13:51.636 UTC). Publication_ts każdego okresu i oba czasy pobrania
są przed własnym cutoff: 30.11 09:50 Europe/Warsaw (08:50 UTC).

SHA-256 oryginału:
dd3d9d21540578ab88f74a204f6ec3b7bd89d203791760b96d5e81eb1109630c.
Snapshot:
pk5-capture-sha256:4d65ff6a3bb55817343e4726491dc379276affdb9eef1a27378e4635ed056fa2.
JWCD H01=12145.00000 MW, H24=12713.00000 MW.
Wobec każdej z pięciu starszych obserwacji zmieniły się wszystkie
24 wartości; publication_ts każdego okresu jest nowszy.

Dodano tests/test_pk5_december1_sixth.py: nowy test lokalnie OK;
razem z regresją piątej paczki 2/2 testy OK. Niezależne mapy sześciu
oryginalnych JSON potwierdzają JWCD i publication_ts każdego okresu,
hashe, rozmiary, daty dostawy, klucze UTC i własny cutoff.
Sprawdzono dokładne pięć list po 24 zmiany oraz wybór całego szóstego
profilu na każdej z sześciu pozycji przy obu kierunkach starszych danych
(dwanaście uporządkowań). Starsze mają SUPERSEDED_JWCD_PUBLICATIONS.
CLI --require-selection w obu kierunkach daje identyczny pełny JSON,
kod 0 i pusty stderr. Dwanaście plików źródłowych pozostaje niezmiennych.
Pełny zestaw sprawdza istniejący workflow izolowanego PostgreSQL.

Brak Fix1 01.12 i nowej pary treningowej. Nie użyto pozostałych zmiennych
oryginalnego JSON jako cech modeli. Wcześniejsze kohorty, checkpointy,
modele i prognozy pozostają bez zmian. Nie zmieniono produkcji JWCD 90D,
FROZEN, Railway, istniejących archiwów, PR #2 ani harmonogramów.
Rzeczywiste okna 30/60/90D i ranking nadal są niekompletne.


## Checkpoint 2026-11-30 — siódmy rzeczywisty PK5 dla dostawy 01.12

Zweryfikowano head 83efee4 i CI 46372848124: 773 testy OK.
PR #2 pozostaje otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.

Zapisano tests/fixtures/pse_pk5_delivery_2026-12-01_seventh: oryginalny
JSON gzip mtime=0 i capture.json, HTTP 200, zgodny URL odpowiedzi,
24 okresy, 18662 bajty JSON. Faktyczne pobranie:
30.11 09:15:57.363301–09:16:05.698257 Europe/Warsaw
(08:15:57.363301–08:16:05.698257 UTC).
Publikacja wszystkich okresów: 30.11 09:14:01.383 Europe/Warsaw
(08:14:01.383 UTC). Publication_ts każdego okresu i oba czasy pobrania
są przed własnym cutoff: 30.11 09:50 Europe/Warsaw (08:50 UTC).

SHA-256 oryginału:
2ecffb6c5ecec8157a68bd83e94256a955875f1355ac163f1a8d49a48bc7a6fc.
Snapshot:
pk5-capture-sha256:4303e3ef556e0c31dafe13debe458ebc8de911f729f7649dffa87bdb144dcbdd.
JWCD H01=12067.00000 MW, H24=12628.00000 MW.
Wobec każdej z sześciu starszych obserwacji zmieniły się wszystkie
24 wartości; publication_ts każdego okresu jest nowszy.

Dodano tests/test_pk5_december1_seventh.py: nowy test lokalnie OK;
razem z regresją szóstej paczki 2/2 testy OK. Niezależne mapy siedmiu
oryginalnych JSON potwierdzają JWCD i publication_ts każdego okresu,
hashe, rozmiary, daty dostawy, klucze UTC i własny cutoff.
Sprawdzono dokładne sześć list po 24 zmiany oraz wybór całego siódmego
profilu na każdej z siedmiu pozycji przy obu kierunkach starszych danych
(czternaście uporządkowań). Starsze mają SUPERSEDED_JWCD_PUBLICATIONS.
CLI --require-selection w obu kierunkach daje identyczny pełny JSON,
kod 0 i pusty stderr. Czternaście plików źródłowych pozostaje niezmiennych.
Pełny zestaw sprawdza istniejący workflow izolowanego PostgreSQL.

Brak Fix1 01.12 i nowej pary treningowej. Nie użyto pozostałych zmiennych
oryginalnego JSON jako cech modeli. Wcześniejsze kohorty, checkpointy,
modele i prognozy pozostają bez zmian. Nie zmieniono produkcji JWCD 90D,
FROZEN, Railway, istniejących archiwów, PR #2 ani harmonogramów.
Ten krok nie zastępuje prognozy 09:50 ani raportu 18:00.
Rzeczywiste okna 30/60/90D i ranking nadal są niekompletne.


## Checkpoint 2026-11-30 — rzeczywisty Fix1 29.11 bez dopisywania historii PK5

Zweryfikowano head cd813ff i CI 46380435450: 774 testy OK.
PR #2 pozostaje otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.

Zapisano tests/fixtures/tge_delivery_2026-11-29: oryginalne bajty HTML
w gzip mtime=0, CSV z UTC oraz manifest. Oficjalna sesja:
https://tge.pl/energia-elektryczna-rdn?dateShow=28-11-2026
HTTP 200, 24 ceny, 423079 bajtów HTML (gzip 26462 bajty).
Faktyczne pobranie: 30.11 10:15:19.448273–10:15:30.469824 Europe/Warsaw
(09:15:19.448273–09:15:30.469824 UTC).
SHA-256 HTML:
f0c03d8543b58cec785f838be79aa1dd43b0dc87f39ff4fb3f2e65c8378da207.
SHA-256 CSV:
d2a5671735e38ed09ab3688818565c029d247341e16ee833afe210ea2f189eca.
H01=516.59, H24=624.20 PLN/MWh.
Referencja to niezależny XPath z TEGO SAMEGO oficjalnego HTML,
nie drugi niezależny oficjalny eksport.

Dodano tests/test_tge_november29_sources.py:
- Lokalnie test źródła OK: parser, XPath, CSV i load_batches zgadzają się
  dla wszystkich 24 cen i kluczy UTC. Sprawdzono hashe, rozmiar, sesję,
  oba dokładne czasy pobrania i niezmienność trzech plików.
- Integracja istniejącego izolowanego PostgreSQL sprawdza INSERT i dwa
  REPLAY: jedna paczka, 24 ceny, zero kwarantanny, identyczne pełne rekordy
  po powtórzeniach oraz zachowane raw_html, URL i rzeczywisty retrieved_at.
  Lokalnie pominięta bez testowego DSN; wykonanie potwierdza pełne CI.

To spóźnione pobranie. Fix1 29.11 jest dostępny dopiero po cutoff
celów 30.11 i 01.12. Test potwierdza te granice. Nie cofnięto czasu do
publikacji ani wcześniejszej daty. Nie ma zachowanego PK5 29.11 sprzed
własnego cutoff, więc load_history_day bez paczki PK5 jest odrzucany.
Nie dopisano pary treningowej, sztucznej historii ani wyniku rankingu.

Wcześniejsze kohorty, checkpointy i źródła pozostają niezmienione.
Brak wydanej prognozy, zmian modeli, produkcji JWCD 90D, FROZEN,
Railway, istniejących archiwów, PR #2 i harmonogramów. Ten krok
nie zastępuje prognozy 09:50 ani raportu 18:00. Rzeczywiste okna
30/60/90D i ranking nadal są niekompletne.


## Checkpoint 2026-11-30 — rzeczywisty Fix1 01.12 i siedem terminowych PK5

Zweryfikowano head 46b9936 i CI 46389097940: 776 testów OK.
PR #2 pozostaje otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.

Zapisano tests/fixtures/tge_delivery_2026-12-01: oryginalne bajty HTML
w gzip mtime=0, CSV z UTC i manifest. Oficjalna sesja:
https://tge.pl/energia-elektryczna-rdn?dateShow=30-11-2026
HTTP 200, 24 ceny, 282423 bajty HTML (gzip 16185 bajtów).
Faktyczne pobranie: 30.11 11:13:02.440916–11:13:13.695121 Europe/Warsaw
(10:13:02.440916–10:13:13.695121 UTC).
SHA-256 HTML:
d17f59950c10025c3d0d5fac990ec975a193d6726d4fc81ffae91c95f61505af.
SHA-256 CSV:
2de41b94138c12450045caf3901847d19974c81428e85e7642fc2b0f50f82889.
H01=853.80, H24=789.36 PLN/MWh.
Referencja to niezależny XPath z TEGO SAMEGO oficjalnego HTML,
nie drugi niezależny oficjalny eksport. Zachowano rzeczywiste czasy
pobrania; actual nie jest dostępny przed własnym cutoff 30.11 09:50.

Dodano tests/test_tge_december1_sources.py: lokalnie 3/3 testy OK.
Parser, XPath, CSV i load_batches zgadzają się dla wszystkich 24 cen
oraz kluczy UTC. Sprawdzono oba hashe, rozmiar, URL, HTTP i dokładne
czasy początku oraz zakończenia pobrania.

Nowy Fix1 połączono wyłącznie z siedmioma zachowanymi PK5 01.12,
których publication_ts, retrieved_at i zakończenie pobrania są przed
własnym D-1 09:50. Na wszystkich siedmiu pozycjach przy obu kierunkach
starszych danych (14 uporządkowań) wybierany jest cały siódmy profil:
JWCD H01=12067.00000, H24=12628.00000 MW. Sześć starszych obserwacji
ma SUPERSEDED_JWCD_PUBLICATIONS. Wszystkie 17 plików źródłowych
pozostaje niezmiennych. Pojedyncza para ma 24 kompletne okresy,
ale nadal zero wspólnych dni/okresów i pusty ranking walk-forward,
zarówno 1 us przed, jak i dokładnie w chwili dostępności actual.
Nie dorobiono brakujących dni treningowych ani wydanej prognozy.

Wcześniejsze kohorty i checkpointy pozostają niezmienione; nowego dnia
nie dopisano do historycznych, zamkniętych raportów. Pełny zestaw testów
sprawdza istniejący workflow izolowanego PostgreSQL.
Brak zmian produkcji JWCD 90D, FROZEN, Railway, istniejących archiwów,
PR #2 i harmonogramów. Ten krok nie zastępuje prognozy 09:50 ani raportu
18:00. Rzeczywiste okna 30/60/90D i ranking nadal są niekompletne.


## Checkpoint 2026-11-30 — scoring i kwarantanna na źródłach 01.12

Zweryfikowano head 3fab207 i CI 46398163162: 779 testów OK.
PR #2 pozostaje otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.

Dodano tests/test_tge_december1_scores.py na zachowanym rzeczywistym
Fix1 01.12 i siódmym PK5 sprzed własnego D-1 09:50.
JWCD/20 jest WYŁĄCZNIE syntetyczną kontrolą scoringu, nie wytrenowanym
modelem, wydaną prognozą ani oceną jej trafności. Nie użyto innych cech.
Niezależna wyrocznia Fraction łączy etykiety źródłowego JSON PSE i CSV
Fix1, bez zależności od implementacji metryk. Potwierdza 24 okresy,
24 niezerowe actual i po zaokrągleniu do 12 miejsc:
MAE=392.637916666667 PLN/MWh, bias=-392.637916666667 PLN/MWh,
MAPE=34.104197032920%, WAPE=35.485395470461%.
Test sprawdza wszystkie cztery metryki i niezmienność pięciu źródeł.

Dwie integracje na istniejącym izolowanym PostgreSQL w CI sprawdzają:
- INSERT i dwa REPLAY archiwum bez nadpisania danych. Scoring 1 us przed
  faktyczną dostępnością Fix1 (30.11 11:13:13.695121 Europe/Warsaw)
  jest blokowany, a dokładnie w tej chwili zapisuje jeden wynik.
  REPLAY z referencją i bez niej nie dodaje wyników i nie omija
  wcześniejszego evaluated_at, nawet po zapisaniu wyniku.
- Syntetyczny konflikt H01 853.80→854.80 z odpowiednimi hashami trafia
  do kwarantanny bez zmiany cen i scoringu. Powtórny konflikt i powrót
  oryginału pozostają w kwarantannie. Stary i nowy forecast_id
  z referencją oraz bez niej są blokowane. Nie jest to obserwacja TGE.

Lokalnie: test metryk OK, dwie integracje pominięte bez testowego DSN.
Oddzielna lokalna kontrola parsera potwierdziła zmianę wyłącznie H01
w testowym HTML (853,80→854,80). Nie przedstawiono pominiętych integracji
jako wykonanych; pełne wykonanie potwierdza istniejące CI fix1_shadow_test.
Nie użyto sekretów produkcji ani bazy produkcyjnej.

Brak nowych pobrań, zmian wcześniejszych kohort, źródeł i checkpointów,
modeli, prognoz, produkcji JWCD 90D, FROZEN, Railway, istniejących archiwów,
PR #2 i harmonogramów. Nie cofnięto czasu dostępności danych.
Rzeczywiste okna 30/60/90D i ranking nadal są niekompletne.


## Checkpoint 2026-11-30 — wspólny audyt dziewięciu zachowanych par

Zweryfikowano head e1bc1b1 i CI 46407290306: 782 testy OK.
PR #2 pozostaje otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.

Zapisano nowy docs/validation/paired_source_audit_2026-12-01.json,
wyłącznie z niezmiennych źródeł e1bc1b1. Poprzednie checkpointy pozostają
niezmienione. Kohorta obejmuje dostawy 20/21/22/24/25/26/27/28.11 oraz
01.12: 61 obserwacji PK5 (1/1/4/6/8/12/13/9/7), dziewięć Fix1,
149 plików źródłowych, 216 okresów, najdłuższy ciąg pięciu dni.
Ewaluacja ma rzeczywisty czas dostępności ostatniego Fix1:
30.11 11:13:13.695121 Europe/Warsaw. Nie cofnięto pobrania.

Jawna tabela actual_availability_by_target zachowuje późny Fix1 28.11:
na cutoff celów 29 i 30.11 tylko siedem z ośmiu wcześniejszych actual
jest dostępnych. Na cutoff celu 01.12 jest osiem wcześniejszych par,
wszystkie actual dostępne; dla kalendarzowego cutoff celu 02.12 dziewięć.
Ostatnie wyliczenie to kalendarzowa granica, nie prognoza ani obserwacja
PK5 dla 02.12. Gotowość wierszy nie jest dowodem dostępności na każdym
wcześniejszym cutoff.

W zakresie celów 23.11–02.12 są cztery brakujące dni: 23,29,30.11 i 02.12;
sześć dopuszczonych, lecz niescorowanych celów: 24–28.11 i 01.12.
Zero wspólnych dni/okresów i pusty ranking. Dla celu 01.12 zachowano
osiem dni wcześniejszej historii, brakuje odpowiednio 22/52/82 dni
do pełnych okien kalendarzowych 30/60/90D. Nie dopisano sztucznych
wierszy ani targetów. Sam zachowany Fix1 29.11 bez PK5 sprzed własnego
cutoff nie jest dołączony do tej kohorty par.

Dodano tests/test_nine_day_source_checkpoint.py: lokalnie 2/2 testy OK.
Testy reprodukują pełny raport w 18 uporządkowaniach nowej pary,
weryfikują własne cutoff publication_ts/retrieved_at/zakończenia pobrania,
rzeczywistą dostępność actual, brak wspólnego rankingu i niezmienność
149 źródeł oraz obu checkpointów (151 plików). CLI w obu kolejnościach
daje identyczny pełny JSON, kod 0 diagnostycznie i kod 3 z
--require-common-sample, pusty stderr. Pełny zestaw sprawdza istniejące CI.

Brak nowych pobrań, dopasowania modeli, wydanej prognozy, zmian produkcji
JWCD 90D, FROZEN, Railway, istniejących archiwów, PR #2 lub harmonogramów.
Rzeczywiste okna 30/60/90D i pary 23/25h nadal są niekompletne.


## Checkpoint 2026-11-30 — pierwszy rzeczywisty PK5 dla dostawy 02.12

Zweryfikowano head 3dbe7a2 i CI 46416660312: 784 testy OK.
PR #2 pozostaje otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.

Zapisano tests/fixtures/pse_pk5_delivery_2026-12-02: oryginalny JSON
w gzip mtime=0 i capture.json, HTTP 200, zgodny URL odpowiedzi,
24 okresy, 18681 bajtów JSON. Faktyczne pobranie:
30.11 14:13:21.448038–14:13:32.848758 Europe/Warsaw
(13:13:21.448038–13:13:32.848758 UTC).
Publikacja wszystkich okresów: 30.11 14:04:57.418 Europe/Warsaw
(13:04:57.418 UTC). Publication_ts każdego okresu i oba czasy pobrania
są przed WŁASNYM cutoff dostawy: 01.12 09:50 Europe/Warsaw (08:50 UTC).
Nie oceniono tej dostawy względem cutoff innego dnia.

Oficjalny URL:
https://api.raporty.pse.pl/api/pk5l-wp?%24filter=business_date+eq+%272026-12-02%27
SHA-256 oryginału:
ce1ea56fd8d738e25dea775b64c52571254473b4f35ed0cea06e863b56d0260c.
Snapshot:
pk5-capture-sha256:75387d590929faee778e03727790565d6ea93cd48fbb51f2c44db1c66e7e5247.
JWCD H01=11238.00000 MW, H24=11330.00000 MW.

Dodano tests/test_pk5_december2_sources.py: lokalnie 1/1 test OK.
Niezależna mapa oryginalnego JSON porównuje JWCD i publication_ts każdego
okresu z loaderem oraz audytem. Test sprawdza hash, rozmiar, dokładne
czasy pobrania, HTTP/URL, datę dostawy i wszystkie 24 klucze UTC
od 01.12 23:00 do 02.12 22:00, publikacje przed pobraniem oraz własny cutoff.
CLI --require-selection daje identyczny pełny JSON, kod 0 i pusty stderr.
Oba pliki źródłowe pozostają niezmienne. Pełny zestaw sprawdza istniejące CI.

Brak Fix1 02.12 i nowej pary treningowej. Zachowano cały oryginalny JSON,
ale do audytu użyto wyłącznie JWCD, okresów i czasów publikacji; inne
zmienne nie są cechami modeli. Nie zmieniono zamkniętego audytu dziewięciu
par, wcześniejszych kohort, checkpointów i źródeł, modeli ani prognoz.
Brak zmian produkcji JWCD 90D, FROZEN, Railway, istniejących archiwów,
PR #2 i harmonogramów. Rzeczywiste okna 30/60/90D oraz ranking są nadal
niekompletne.


## Checkpoint 2026-11-30 — drugi rzeczywisty PK5 dla dostawy 02.12

Zweryfikowano head 45f1f21 i CI 46426470006: 785 testów OK.
PR #2 pozostaje otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.

Zapisano tests/fixtures/pse_pk5_delivery_2026-12-02_second: oryginalny
JSON gzip mtime=0 i capture.json, HTTP 200, zgodny URL odpowiedzi,
24 okresy, 18691 bajtów JSON. Faktyczne pobranie:
30.11 15:13:47.869621–15:13:56.732318 Europe/Warsaw
(14:13:47.869621–14:13:56.732318 UTC).
Publikacja wszystkich okresów: 30.11 15:04:46.191 Europe/Warsaw
(14:04:46.191 UTC). Publication_ts każdego okresu i oba czasy pobrania
są przed własnym cutoff dostawy: 01.12 09:50 Europe/Warsaw (08:50 UTC).

SHA-256 oryginału:
7909a62fc6856e9bd6132cd8bacda67c2e267a46b1b2b5d749e3a1080fe2fcd2.
Snapshot:
pk5-capture-sha256:2eeabd28dbc14a257ee74435d22557b8b4e6458d8c351f8bcd8ebfc7b394c0b5.
JWCD H01=11254.00000 MW, H24=11354.00000 MW.
Wszystkie 24 wartości zmieniły się względem pierwszej obserwacji;
publication_ts każdego okresu jest nowszy.

Dodano tests/test_pk5_december2_second.py: lokalnie 1/1 test OK.
Niezależne mapy obu źródłowych JSON potwierdzają JWCD i publication_ts
każdego okresu, rozmiary, hashe, daty dostawy, 24 klucze UTC i własny
cutoff. Test sprawdza dokładną listę 24 zmian oraz wybór całego drugiego
profilu w obu kolejnościach, bez mieszania okresów. Pierwszy profil
pozostaje widoczny jako SUPERSEDED_JWCD_PUBLICATIONS.
CLI --require-selection w obu kierunkach daje identyczny pełny JSON,
kod 0 i pusty stderr. Cztery pliki źródłowe pozostają niezmienne.
Pełny zestaw sprawdza istniejący workflow izolowanego PostgreSQL.

Brak Fix1 02.12 i nowej pary treningowej. Nie użyto pozostałych zmiennych
JSON jako cech modeli. Nie zmieniono audytu dziewięciu par, wcześniejszych
kohort, checkpointów i źródeł, modeli ani prognoz. Brak zmian produkcji
JWCD 90D, FROZEN, Railway, istniejących archiwów, PR #2 i harmonogramów.
Rzeczywiste okna 30/60/90D oraz ranking nadal są niekompletne.


## Checkpoint 2026-11-30 — trzeci rzeczywisty PK5 dla dostawy 02.12

Zweryfikowano head ba816f8 i CI 46436901349: 786 testów OK.
PR #2 pozostaje otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.

Zapisano tests/fixtures/pse_pk5_delivery_2026-12-02_third: oryginalny
JSON gzip mtime=0 i capture.json, HTTP 200, zgodny URL odpowiedzi,
24 okresy, 18691 bajtów JSON. Faktyczne pobranie:
30.11 16:16:48.417341–16:16:56.830114 Europe/Warsaw
(15:16:48.417341–15:16:56.830114 UTC).
Publikacje: 30.11 16:05:07.576 Europe/Warsaw dla 12 okresów oraz
16:13:51.746 dla pozostałych 12. Zachowano publication_ts każdego
okresu, nie zastąpiono ich zbiorczym maksimum. Obie publikacje i oba
czasy pobrania są przed własnym cutoff: 01.12 09:50 Europe/Warsaw
(08:50 UTC).

SHA-256 oryginału:
d4b369dc25d113b3b702c28368b09c4679c9b1030da19a75dadcc3236092f2b4.
Snapshot:
pk5-capture-sha256:53d4333502fcbf87eddc53b7e106362683fa5df718a912b342d4fc1352a8432c.
JWCD H01=11254.00000 MW, H24=11356.00000 MW.
Wobec każdej z obu starszych paczek zmieniły się 23 wartości.
Publication_ts wszystkich 24 okresów jest nowszy, także dla wartości
bez zmiany.

Dodano tests/test_pk5_december2_third.py: lokalnie 1/1 test OK.
Niezależne mapy trzech oryginalnych JSON potwierdzają JWCD i publikacje
każdego okresu, hashe, rozmiary, daty dostawy, 24 klucze UTC i własny
cutoff. Sprawdzono dokładne dwie listy po 23 zmiany i wybór całego
trzeciego profilu na trzech pozycjach przy obu kierunkach starszych
obserwacji (sześć uporządkowań). Starsze mają SUPERSEDED_JWCD_PUBLICATIONS.
CLI --require-selection w obu kierunkach daje identyczny pełny JSON,
kod 0 i pusty stderr. Sześć plików źródłowych pozostaje niezmiennych.
Pełny zestaw sprawdza istniejący workflow izolowanego PostgreSQL.

Brak Fix1 02.12 i nowej pary treningowej. Nie użyto pozostałych zmiennych
JSON jako cech modeli. Nie zmieniono zamkniętego audytu dziewięciu par,
wcześniejszych kohort, checkpointów i źródeł, modeli ani prognoz.
Brak zmian produkcji JWCD 90D, FROZEN, Railway, istniejących archiwów,
PR #2 i harmonogramów. Okna 30/60/90D i ranking nadal są niekompletne.


## Checkpoint 2026-11-30 — czwarty rzeczywisty PK5 dla dostawy 02.12

Zweryfikowano head 8e0871a i CI 46448776041: 787 testów OK.
PR #2 pozostaje otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.

Zapisano tests/fixtures/pse_pk5_delivery_2026-12-02_fourth: oryginalny
JSON gzip mtime=0 i capture.json, HTTP 200, zgodny URL odpowiedzi,
24 okresy, 18691 bajtów JSON. Faktyczne pobranie:
30.11 17:18:38.731586–17:18:47.472836 Europe/Warsaw
(16:18:38.731586–16:18:47.472836 UTC).
Publikacja wszystkich okresów: 30.11 17:04:32.632 Europe/Warsaw
(16:04:32.632 UTC). Publication_ts każdego okresu i oba czasy pobrania
są przed własnym cutoff: 01.12 09:50 Europe/Warsaw (08:50 UTC).

SHA-256 oryginału:
68bb74cafa9eee411aa186eef2a936d774cb5ff307ae687a62d8d4b91c722abf.
Snapshot:
pk5-capture-sha256:23a49cf94e4f34088b03c52708565d79387c1f1c072f84b997b684f05f340bf0.
JWCD H01=11263.00000 MW, H24=11365.00000 MW.
Wobec każdej z trzech starszych obserwacji zmieniły się wszystkie
24 wartości; publication_ts każdego okresu jest nowszy.

Dodano tests/test_pk5_december2_fourth.py: lokalnie 1/1 test OK.
Niezależne mapy czterech oryginalnych JSON potwierdzają JWCD i publikacje
każdego okresu, hashe, rozmiary, daty dostawy, klucze UTC i własny cutoff.
Sprawdzono dokładne trzy listy po 24 zmiany i wybór całego czwartego
profilu na czterech pozycjach przy obu kierunkach starszych danych
(osiem uporządkowań). Starsze mają SUPERSEDED_JWCD_PUBLICATIONS.
CLI --require-selection w obu kierunkach daje identyczny pełny JSON,
kod 0 i pusty stderr. Osiem plików źródłowych pozostaje niezmiennych.
Pełny zestaw sprawdza istniejący workflow izolowanego PostgreSQL.

Brak Fix1 02.12 i nowej pary treningowej. Nie użyto innych zmiennych
JSON jako cech modeli. Wcześniejsze kohorty, checkpointy i źródła,
modele i prognozy pozostają niezmienione. Brak zmian produkcji JWCD 90D,
FROZEN, Railway, istniejących archiwów, PR #2 i harmonogramów.
Ten krok nie zastępuje raportu 18:00 ani prognozy 09:50.
Rzeczywiste okna 30/60/90D i ranking nadal są niekompletne.


## Checkpoint 2026-11-30 — rzeczywisty Fix1 30.11 bez dorabiania PK5

Zweryfikowano head 78e5c53 i CI 46460696327: 788 testów OK.
PR #2 pozostaje otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.

Zapisano tests/fixtures/tge_delivery_2026-11-30: oryginalne bajty HTML
w gzip mtime=0, CSV z UTC oraz manifest. Oficjalna sesja:
https://tge.pl/energia-elektryczna-rdn?dateShow=29-11-2026
HTTP 200, 24 ceny, 426255 bajtów HTML (gzip 26725 bajtów).
Faktyczne pobranie: 30.11 18:12:02.821843–18:12:13.764079 Europe/Warsaw
(17:12:02.821843–17:12:13.764079 UTC).
SHA-256 HTML:
f2d6c953c3a9d7c53d91fa0c7a6d575a857243bf6748a308eb2a08106a0e1f78.
SHA-256 CSV:
a3fd4e72d8a9bad06e104f2dea1052f5956f6404c0801be7b7798c49c5a51a0f.
H01=706.93, H24=889.00 PLN/MWh.
Referencja to niezależny XPath z TEGO SAMEGO oficjalnego HTML,
nie drugi niezależny oficjalny eksport.

Dodano tests/test_tge_november30_sources.py:
- Lokalnie test źródła OK: parser, XPath, CSV i load_batches zgadzają się
  dla wszystkich 24 cen i kluczy UTC. Sprawdzono hashe, rozmiar, sesję,
  oba dokładne czasy pobrania i niezmienność trzech plików.
- Integracja istniejącego izolowanego PostgreSQL sprawdza INSERT i dwa
  REPLAY: jedna paczka, 24 ceny, zero kwarantanny, identyczne pełne rekordy
  po powtórzeniach oraz zachowane raw_html, URL i rzeczywisty retrieved_at.
  Lokalnie pominięta bez testowego DSN; wykonanie potwierdza pełne CI.

To późne pobranie actual. Test potwierdza dostępność po cutoff własnej
dostawy oraz celu 01.12, a przed kalendarzowym cutoff celu 02.12.
Nie cofnięto czasu do publikacji. Brak zachowanego PK5 30.11 sprzed
własnego cutoff, więc load_history_day bez PK5 jest odrzucany.
Nie dodano pary treningowej ani zmiany zamkniętej kohorty dziewięciu par,
nie wygenerowano fikcyjnych wierszy ani rankingu.

Wcześniejsze źródła, checkpointy, modele i prognozy pozostają niezmienione.
Brak zmian produkcji JWCD 90D, FROZEN, Railway, istniejących archiwów,
PR #2 i harmonogramów. Ten krok nie zastępuje raportu 18:00 ani prognozy
09:50. Rzeczywiste okna 30/60/90D i ranking nadal są niekompletne.


## Checkpoint 2026-11-30 — pokrycie źródeł 20.11–02.12 bez pozornych par

Zweryfikowano head 33fcb89 i CI 46470934600: 790 testów OK.
PR #2 pozostaje otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.

Zapisano nowy docs/validation/source_coverage_2026-11-30.json.
Raport jest read-only i oparty wyłącznie na jawnie wymienionych ścieżkach
źródeł z 33fcb89: dziewięć grup wcześniejszego audytu par, dodatkowe
Fix1 23/29/30.11 oraz cztery zachowane PK5 dla 02.12. Nie zakłada pełnego
wykazu wszystkich obserwacji poza tą kohortą. Nie zmieniono starszych
raportów, zwłaszcza zamkniętego audytu dziewięciu par.

Zakres 20.11–02.12: 13 dni, 312 okresów po 24h.
- Oba źródła: 20/21/22/24/25/26/27/28.11 i 01.12, 9 dni/216 okresów.
- Sam Fix1: 23/29/30.11, 3 dni/72 okresy. Później pobrany HTML nie
  uzupełnia dowodu PK5 sprzed własnego cutoff.
- Sam PK5: 02.12, 1 dzień/24 okresy; brak zachowanego Fix1 tej dostawy.
- Żaden z obu: zero dni w tej jawnej kohorcie; brak konfliktów cen Fix1.
65 obserwacji PK5 dla 10 dostaw daje 10 całych wybranych profili/240
okresów. Zachowano 12 manifestów Fix1 dla 12 dostaw bez konfliktów cen.
166 oryginalnych plików źródłowych. Koszyki 23h/25h mają zero obserwacji
w tym zakresie; nie jest to dowód kompletności ani mapowania DST.

Dodano tests/test_source_coverage_november30.py: lokalnie 2/2 testy OK.
Pełny raport jest reprodukowany w obu kierunkach grup, obserwacji PK5
i manifestów Fix1. Test sprawdza publikacje i oba czasy pobrania każdego
PK5 względem własnego D-1 09:50, kompletność i klasyfikację źródeł,
read_only=true oraz model_readiness_assessed=false. Potwierdzono
niezmienność 166 źródeł i obu checkpointów (168 plików).
CLI z --require-selection --fail-on-conflict daje kod 0, pełny identyczny
JSON i pusty stderr w obu kolejnościach. Dodanie --require-paired-coverage
daje kod 3 po tym samym pełnym JSON, bo w czterech dniach brakuje jednego
źródła. Nie emituje pozornego sukcesu kompletnych par ani nowych wierszy.

To audyt obecności źródeł, nie dopuszczenie do treningu lub nowy ranking.
Nie wnioskowano brakujących czasów publikacji/pobrania, nie zmieniono
wcześniejszej dostępności actual. Pełny zestaw sprawdza istniejące CI.
Brak nowych pobrań, dopasowania modeli, wydanej prognozy, zmian produkcji
JWCD 90D, FROZEN, Railway, istniejących archiwów, PR #2 lub harmonogramów.
Rzeczywiste okna 30/60/90D i ranking nadal są niekompletne.


## Checkpoint 2026-11-30 — piąty rzeczywisty PK5 dla dostawy 02.12

Zweryfikowano head 07887ef i CI 46483208108: 792 testy OK.
PR #2 pozostaje otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.

Zapisano tests/fixtures/pse_pk5_delivery_2026-12-02_fifth: oryginalny
JSON gzip mtime=0 i capture.json, HTTP 200, zgodny URL odpowiedzi,
24 okresy, 18689 bajtów JSON. Faktyczne pobranie:
30.11 20:11:36.817525–20:11:44.891784 Europe/Warsaw
(19:11:36.817525–19:11:44.891784 UTC).
Publikacja wszystkich okresów: 30.11 20:04:31.679 Europe/Warsaw
(19:04:31.679 UTC). Publication_ts każdego okresu i oba czasy pobrania
są przed własnym cutoff: 01.12 09:50 Europe/Warsaw (08:50 UTC).

SHA-256 oryginału:
a6c6d8473340ad4948a73142aeb3dc38f89b178355ed849dd063004cc353e96a.
Snapshot:
pk5-capture-sha256:14542b8876946b9d203ac94e2a77cf93735c89970098db4557fd8cf8dbcfe18d.
JWCD H01=11370.00000 MW, H24=11472.00000 MW.
Wobec każdej z czterech starszych obserwacji zmieniły się wszystkie
24 wartości; publication_ts każdego okresu jest nowszy.

Dodano tests/test_pk5_december2_fifth.py: lokalnie 1/1 test OK.
Niezależne mapy pięciu źródłowych JSON potwierdzają JWCD i publikacje
każdego okresu, hashe, rozmiary, daty dostawy, klucze UTC i własny cutoff.
Sprawdzono dokładne cztery listy po 24 zmiany i wybór całego piątego
profilu na pięciu pozycjach przy obu kierunkach starszych danych
(dziesięć uporządkowań). Starsze mają SUPERSEDED_JWCD_PUBLICATIONS.
CLI --require-selection w obu kierunkach daje identyczny pełny JSON,
kod 0 i pusty stderr. Dziesięć plików źródłowych pozostaje niezmiennych.
Pełny zestaw sprawdza istniejący workflow izolowanego PostgreSQL.

Brak Fix1 02.12 i nowej pary treningowej. Inne zmienne JSON nie są cechami
modeli. Nie zmieniono wcześniejszych audytów, kohort, checkpointów
ani źródeł, modeli i prognoz. Brak zmian produkcji JWCD 90D, FROZEN,
Railway, istniejących archiwów, PR #2 i harmonogramów.
Rzeczywiste okna 30/60/90D i ranking nadal są niekompletne.


## Checkpoint 2026-11-30 — szósty rzeczywisty PK5 dla dostawy 02.12

Zweryfikowano head 9b0d7cb i CI 46492785512: 793 testy OK.
PR #2 pozostaje otwarty z osobnej gałęzi shadow/tge-parser-validation-20261029.

Zapisano tests/fixtures/pse_pk5_delivery_2026-12-02_sixth: oryginalny
JSON gzip mtime=0 i capture.json, HTTP 200, zgodny URL odpowiedzi,
24 okresy, 18689 bajtów JSON. Faktyczne pobranie:
30.11 21:16:25.112750–21:16:31.952605 Europe/Warsaw
(20:16:25.112750–20:16:31.952605 UTC).
Publikacje: 30.11 20:54:02.105 Europe/Warsaw dla 2 okresów oraz
21:14:37.515 dla 22 okresów. Zachowano publication_ts każdego okresu,
nie zastąpiono ich zbiorczym maksimum. Obie publikacje i oba czasy
pobrania są przed własnym cutoff: 01.12 09:50 Europe/Warsaw (08:50 UTC).

SHA-256 oryginału:
0c8c811bb0c270be020db713634808c67489088d03201ca05f97159d561a68d9.
Snapshot:
pk5-capture-sha256:d56ec281c27946c28643026fa62ccb01bf2d8bc898985a0bf8de7a872e9f0133.
JWCD H01=11447.00000 MW, H24=11549.00000 MW.
Liczba zmian względem pierwszej/drugiej/trzeciej/czwartej/piątej paczki:
24/24/24/24/23. Publication_ts wszystkich 24 okresów jest nowszy wobec
każdej starszej obserwacji, także okresu bez zmiany JWCD wobec piątej.

Dodano tests/test_pk5_december2_sixth.py: lokalnie 1/1 test OK.
Niezależne mapy sześciu oryginalnych JSON potwierdzają JWCD i publikacje
każdego okresu, hashe, rozmiary, daty dostawy, klucze UTC i własny cutoff.
Sprawdzono dokładne listy 24/24/24/24/23 zmian oraz wybór całego szóstego
profilu na sześciu pozycjach przy obu kierunkach starszych danych
(dwanaście uporządkowań). Starsze mają SUPERSEDED_JWCD_PUBLICATIONS.
CLI --require-selection w obu kierunkach daje identyczny pełny JSON,
kod 0 i pusty stderr. Dwanaście plików źródłowych pozostaje niezmiennych.
Pełny zestaw sprawdza istniejący workflow izolowanego PostgreSQL.

Brak Fix1 02.12 i nowej pary treningowej. Inne zmienne JSON nie są cechami
modeli. Nie zmieniono wcześniejszych audytów, kohort, checkpointów
ani źródeł, modeli i prognoz. Brak zmian produkcji JWCD 90D, FROZEN,
Railway, istniejących archiwów, PR #2 i harmonogramów.
Rzeczywiste okna 30/60/90D i ranking nadal są niekompletne.


### 2026-11-30 — siódmy rzeczywisty odczyt PK5 dla dostawy 2026-12-02

Zweryfikowano aktualny head fbdce9ec03d48f9d7293ce85e09019c79727af2f oraz CI 46504585016: 794 testy OK; PR #2 pozostaje otwarty na oddzielnej gałęzi. Bezpośrednio przed zapisem head nie zmienił się i nie było aktywnego CI.

Dodano nową, niezmienną parę plików w tests/fixtures/pse_pk5_delivery_2026-12-02_seventh: oryginalną odpowiedź PSE w gzip (mtime=0) i capture.json. HTTP 200, dokładny URL filtra business_date=2026-12-02, 24 wiersze, 18689 bajtów po rozpakowaniu. Rzeczywisty początek pobrania 2026-11-30T21:14:44.258667+00:00, zakończenie 21:14:52.054499+00:00 (22:14 Europe/Warsaw). SHA-256 surowych danych bffaa9750b8f8c9815c3baeab56c4c9db03c2fcbb41a94ff3a9690998e5108ca; identyfikator pk5-capture-sha256:2a102bf7a7d3e5924cc7b75f4c14667e746c1657b864a84f342ffc571acae147.

Każdy z 24 wierszy ma publication_ts_utc=2026-11-30T21:04:47.438000+00:00. Indywidualne publikacje, początek i zakończenie pobrania spełniają cutoff D-1 2026-12-01 09:50 Europe/Warsaw (08:50 UTC). Kanoniczne początki okresów: 2026-12-01 23:00 UTC–2026-12-02 22:00 UTC; H01=11448.00000 MW, H24=11550.00000 MW. Względem pierwszego–szóstego odczytu zmieniły się odpowiednio 24/24/24/24/23/8 wartości JWCD, przy nowszej publikacji we wszystkich 24 okresach.

Nowy test tests/test_pk5_december2_seventh.py niezależnie od adaptera odtwarza mapowanie oryginalnych etykiet końca okresu PSE na początki UTC, wartości Decimal i indywidualne publikacje. Sprawdza metadane, hash i rozmiar, pełne listy zmienionych okresów, wybór całego siódmego profilu we wszystkich siedmiu pozycjach przy dwóch kolejnościach wcześniejszych odczytów (14 przypadków), identyczny JSON CLI w obu kierunkach (exit 0, pusty stderr) oraz niezmienność wszystkich 14 plików źródłowych. Lokalnie: 1 test OK (0.264 s). Pełny CI po publikacji: oczekuje; wynik zostanie zachowany w GitHub Actions.

Brak nowego Fix1 dla 2 grudnia, nowego sparowanego dnia treningowego i kompletnego rzeczywistego okna 30/60/90D; ranking nadal nie został wyliczony na niekompletnych danych. Oryginalna odpowiedź PSE pozostaje pełna, natomiast walidacja korzysta wyłącznie z JWCD. Nie zmieniano wcześniejszych fixture ani raportów, produkcji JWCD 90D/FROZEN, konfiguracji, wdrożeń, PR #2 ani automatyzacji.


### 2026-11-30 — ósmy rzeczywisty PK5 dla 2026-12-02, dwa czasy publikacji

Punkt wyjścia zweryfikowany ponownie: head 14615970bfad98e8d226b8ab336e5561067a6254, CI 46515502239 success (795 testów OK), PR #2 otwarty na shadow/tge-parser-validation-20261029. Bezpośrednio przed zapisem head niezmieniony; brak aktywnego CI i równoległych modyfikacji w tym cyklu.

Nowa para dowodów tests/fixtures/pse_pk5_delivery_2026-12-02_eighth zawiera niezmienioną oryginalną odpowiedź PSE w gzip z mtime=0 oraz capture.json. HTTP 200, dokładny URL filtra business_date=2026-12-02, 24 wiersze, 18689 bajtów surowego JSON. Rzeczywiste pobranie: 2026-11-30T22:15:37.416618+00:00–22:15:44.561168+00:00 (23:15 Europe/Warsaw). SHA-256 120c70eb2433578ba43ef492a23b381eaf22c854ded0cd3f6f47554059364ce1; snapshot_id pk5-capture-sha256:c53df257ae32e3cc92fec83bc7ff7c7ae39e14bd68c99d0423761ccb1eaa4d89.

Indywidualne publication_ts_utc: 2026-11-30T22:04:03.195000+00:00 dla 11 okresów oraz 22:13:52.546000+00:00 dla 13 okresów. Każda publikacja oraz początek i zakończenie pobrania poprzedzają cutoff D-1: 2026-12-01 09:50 Europe/Warsaw (08:50 UTC). UTC początków okresów: 2026-12-01 23:00–2026-12-02 22:00. JWCD H01=11451.00000 MW, H24=11553.00000 MW. Każda z 24 wartości różni się od każdego z siedmiu wcześniejszych odczytów, a indywidualne publikacje są nowsze.

Dodano tests/test_pk5_december2_eighth.py: niezależne mapy ośmiu oryginalnych JSON weryfikują konwersję końców okresów PSE na początki UTC, Decimal JWCD, indywidualne publikacje, hash, rozmiar, HTTP/URL, daty i cutoff. Test porównuje dokładne listy zmienionych okresów, wybór całego ósmego profilu na ośmiu pozycjach przy obu kierunkach wcześniejszych odczytów (16 uporządkowań), identyczny JSON CLI --require-selection w obu kierunkach (exit 0, pusty stderr) oraz niezmienność 16 plików źródłowych. Lokalnie 1 test OK w 0.297 s; pełny CI po publikacji oczekuje, wynik będzie dostępny w GitHub Actions.

Brak nowego Fix1 dla 02.12 i nowej pary treningowej. Rzeczywiste okna 30/60/90D i wspólny ranking pozostają niekompletne. Oryginalny JSON zachowano w całości; wykorzystywane są tylko pola JWCD i dowody czasowe. Nie zmieniano wcześniejszych źródeł i audytów, produkcyjnego JWCD 90D/FROZEN, archiwów, Railway, konfiguracji, wdrożeń, PR #2 ani harmonogramów.


### 2026-12-01 — dziewiąty rzeczywisty PK5 dla dostawy 2026-12-02

Zweryfikowano head ac5037693a7ec1889335f4204f07181223965154, pełny CI 46525473155 success (796 testów OK) i otwarty PR #2 na oddzielnej gałęzi shadow/tge-parser-validation-20261029. Bezpośrednio przed zapisem head niezmieniony; brak aktywnego CI i równoległych modyfikacji w tym cyklu.

Dodano wyłącznie nową parę plików źródłowych tests/fixtures/pse_pk5_delivery_2026-12-02_ninth: oryginalną odpowiedź PSE w gzip z mtime=0 oraz capture.json. HTTP 200, dokładny URL filtra business_date=2026-12-02, 24 wiersze, 18687 bajtów oryginalnego JSON. Rzeczywiste pobranie: 2026-11-30T23:17:58.322077+00:00–23:18:04.994724+00:00, czyli 2026-12-01 00:17:58–00:18:04 Europe/Warsaw. SHA-256 70927163da534465b908e96f45de3f60581fbbeb9dc12047ba82bbb22c7f5e50; snapshot_id pk5-capture-sha256:9ea73292e2045251ec6ffeb10c4cbeeeb6f0b1123b79f93057e6faab5f3e3185.

Każdy z 24 okresów ma publication_ts_utc=2026-11-30T23:14:32.298000+00:00. Indywidualne publikacje oraz początek i zakończenie pobrania poprzedzają cutoff D-1: 2026-12-01 09:50 Europe/Warsaw (08:50 UTC). Kanoniczne początki UTC obejmują 2026-12-01 23:00–2026-12-02 22:00. JWCD H01=11489.00000 MW, H24=11591.00000 MW. W porównaniu z każdym z ośmiu wcześniejszych odczytów zmieniły się wszystkie 24 wartości; publikacje wszystkich okresów są nowsze.

Nowy tests/test_pk5_december2_ninth.py niezależnie od adaptera odtwarza mapy oryginalnych JSON (koniec okresu PSE minus godzina, Decimal JWCD, indywidualne publikacje), sprawdza metadane HTTP/URL, hashe, rozmiary, daty i cutoff. Weryfikuje dokładne listy zmienionych okresów, wybór całego dziewiątego profilu we wszystkich dziewięciu pozycjach przy obu kierunkach wcześniejszych odczytów (18 uporządkowań), identyczny JSON CLI --require-selection w obu kierunkach (exit 0, pusty stderr) oraz niezmienność wszystkich 18 plików źródłowych. Lokalnie 1 test OK w 0.321 s; pełny CI po publikacji oczekuje, wynik zostanie zachowany w GitHub Actions.

Brak nowego Fix1 dla 02.12 i nowej pary treningowej. Rzeczywiste okna 30/60/90D i wspólny ranking nadal niekompletne. Zachowano pełny oryginalny JSON, ale testy korzystają tylko z JWCD i dowodów czasowych. Nie zmieniano wcześniejszych źródeł i audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 ani harmonogramów.


### 2026-12-01 — dziesiąty rzeczywisty PK5 dla dostawy 2026-12-02

Zweryfikowano head 66ec8ec7d3d84c4ef99cbb2d21f4a3154fb0f733, pełny CI 46535535278 success (797 testów OK) i otwarty PR #2 na oddzielnej gałęzi shadow/tge-parser-validation-20261029. Bezpośrednio przed zapisem head niezmieniony; brak aktywnego CI i równoległych modyfikacji w tym cyklu.

Dodano nową parę plików tests/fixtures/pse_pk5_delivery_2026-12-02_tenth: oryginalną odpowiedź PSE w gzip z mtime=0 oraz capture.json. HTTP 200, dokładny URL filtra business_date=2026-12-02, 24 wiersze, 18686 bajtów oryginalnego JSON. Rzeczywiste pobranie: 2026-12-01T00:16:35.821741+00:00–00:16:42.212771+00:00 (01:16 Europe/Warsaw). SHA-256 1efa9779f1c833c89f18641eacb3e7b03b69622596dbf28b0807b342ee66d600; snapshot_id pk5-capture-sha256:4c8e9ff08cd8865583e0e1d75fba9fed3940606bfc3a4159da34a0e5e0bfa5fb.

Każdy z 24 okresów ma publication_ts_utc=2026-12-01T00:14:42.194000+00:00. Indywidualne publikacje oraz początek i zakończenie pobrania poprzedzają cutoff D-1: 2026-12-01 09:50 Europe/Warsaw (08:50 UTC). Kanoniczne początki UTC obejmują 2026-12-01 23:00–2026-12-02 22:00. JWCD H01=11490.00000 MW, H24=11592.00000 MW. W porównaniu z pierwszym–dziewiątym odczytem zmieniły się odpowiednio 24/24/24/24/24/24/24/24/22 wartości; publikacje wszystkich 24 okresów są nowsze również przy niezmienionych wartościach.

Nowy tests/test_pk5_december2_tenth.py niezależnie od adaptera odtwarza mapy oryginalnych JSON (koniec okresu PSE minus godzina, Decimal JWCD, indywidualne publikacje), sprawdza metadane HTTP/URL, hashe, rozmiary, daty i cutoff. Weryfikuje dokładne listy zmienionych okresów, wybór całego dziesiątego profilu we wszystkich dziesięciu pozycjach przy obu kierunkach wcześniejszych odczytów (20 uporządkowań), identyczny JSON CLI --require-selection w obu kierunkach (exit 0, pusty stderr) oraz niezmienność wszystkich 20 plików źródłowych. Lokalnie 1 test OK w 0.345 s; pełny CI po publikacji oczekuje, wynik zostanie zachowany w GitHub Actions.

Brak nowego Fix1 dla 02.12 i nowej pary treningowej. Rzeczywiste okna 30/60/90D i wspólny ranking nadal niekompletne. Zachowano pełny oryginalny JSON, ale testy korzystają tylko z JWCD i dowodów czasowych. Nie zmieniano wcześniejszych źródeł i audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 ani harmonogramów.


### 2026-12-01 — jedenasty rzeczywisty PK5 dla 2026-12-02, indywidualne publikacje

Zweryfikowano head b7a6480efd6873b1102e894b5a7b481a2a90ec43, pełny CI 46544009994 success (798 testów OK) i otwarty PR #2 na oddzielnej gałęzi shadow/tge-parser-validation-20261029. Bezpośrednio przed zapisem head niezmieniony; brak aktywnego CI i równoległych modyfikacji w tym cyklu.

Dodano nową parę plików tests/fixtures/pse_pk5_delivery_2026-12-02_eleventh: oryginalną odpowiedź PSE w gzip z mtime=0 oraz capture.json. HTTP 200, dokładny URL filtra business_date=2026-12-02, 24 wiersze, 18686 bajtów oryginalnego JSON. Rzeczywiste pobranie: 2026-12-01T01:17:21.403070+00:00–01:17:28.213702+00:00 (02:17 Europe/Warsaw). SHA-256 db64a4061a29901747b146150a1b3ddfcbcb45e2c63a1afdbeeb9dc84ef2a1e8; snapshot_id pk5-capture-sha256:9059e7a22a34cb95a0aa6996bd96e0791a2d9895cf6433dd1eaab0ef32e255b6.

Indywidualne publication_ts_utc: 2026-12-01T01:04:12.459000+00:00 dla 12 okresów oraz 01:14:26.473000+00:00 dla 12 okresów. Każda publikacja oraz początek i zakończenie pobrania poprzedzają cutoff D-1: 2026-12-01 09:50 Europe/Warsaw (08:50 UTC). Kanoniczne początki UTC obejmują 2026-12-01 23:00–2026-12-02 22:00. JWCD H01=11542.00000 MW, H24=11644.00000 MW. W porównaniu z każdym z dziesięciu wcześniejszych odczytów zmieniły się wszystkie 24 wartości; publikacje wszystkich okresów są nowsze.

Nowy tests/test_pk5_december2_eleventh.py niezależnie od adaptera odtwarza mapy oryginalnych JSON (koniec okresu PSE minus godzina, Decimal JWCD, indywidualne publikacje), sprawdza metadane HTTP/URL, hashe, rozmiary, daty i cutoff. Weryfikuje dokładne listy zmienionych okresów, wybór całego jedenastego profilu we wszystkich jedenastu pozycjach przy obu kierunkach wcześniejszych odczytów (22 uporządkowania), identyczny JSON CLI --require-selection w obu kierunkach (exit 0, pusty stderr) oraz niezmienność wszystkich 22 plików źródłowych. Lokalnie 1 test OK w 0.383 s; pełny CI po publikacji oczekuje, wynik zostanie zachowany w GitHub Actions.

Brak nowego Fix1 dla 02.12 i nowej pary treningowej. Rzeczywiste okna 30/60/90D i wspólny ranking nadal niekompletne. Zachowano pełny oryginalny JSON, ale testy korzystają tylko z JWCD i dowodów czasowych. Nie zmieniano wcześniejszych źródeł i audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 ani harmonogramów.


### 2026-12-01 — dwunasty rzeczywisty PK5 dla dostawy 2026-12-02

Zweryfikowano head c2d2d74d233f762ff5a7839699caa76cd276c3c3, pełny CI 46552298839 success (799 testów OK) i otwarty PR #2 na oddzielnej gałęzi shadow/tge-parser-validation-20261029. Bezpośrednio przed zapisem head niezmieniony; brak aktywnego CI i równoległych modyfikacji w tym cyklu.

Dodano nową parę plików tests/fixtures/pse_pk5_delivery_2026-12-02_twelfth: oryginalną odpowiedź PSE w gzip z mtime=0 oraz capture.json. HTTP 200, dokładny URL filtra business_date=2026-12-02, 24 wiersze, 18686 bajtów oryginalnego JSON. Rzeczywiste pobranie: 2026-12-01T02:20:13.782064+00:00–02:20:20.628595+00:00 (03:20 Europe/Warsaw). SHA-256 63eaa9ccf9ee3e0699b7b39838ae1d11cdb479d50db7edb58b5b4f485b13b486; snapshot_id pk5-capture-sha256:a95432f99cfccd3243dcfdea528cbe8f0cc1bd1286f73a294f5bc2fcfec5a140.

Każdy z 24 okresów ma publication_ts_utc=2026-12-01T02:03:52.585000+00:00. Indywidualne publikacje oraz początek i zakończenie pobrania poprzedzają cutoff D-1: 2026-12-01 09:50 Europe/Warsaw (08:50 UTC). Kanoniczne początki UTC obejmują 2026-12-01 23:00–2026-12-02 22:00. JWCD H01=11545.00000 MW, H24=11647.00000 MW. W porównaniu z pierwszym–jedenastym odczytem zmieniły się odpowiednio 24/24/24/24/24/24/24/24/24/24/17 wartości; publikacje wszystkich 24 okresów są nowsze również przy niezmienionych wartościach.

Nowy tests/test_pk5_december2_twelfth.py niezależnie od adaptera odtwarza mapy oryginalnych JSON (koniec okresu PSE minus godzina, Decimal JWCD, indywidualne publikacje), sprawdza metadane HTTP/URL, hashe, rozmiary, daty i cutoff. Weryfikuje dokładne listy zmienionych okresów, wybór całego dwunastego profilu we wszystkich dwunastu pozycjach przy obu kierunkach wcześniejszych odczytów (24 uporządkowania), identyczny JSON CLI --require-selection w obu kierunkach (exit 0, pusty stderr) oraz niezmienność wszystkich 24 plików źródłowych. Lokalnie 1 test OK w 0.502 s; pełny CI po publikacji oczekuje, wynik zostanie zachowany w GitHub Actions.

Brak nowego Fix1 dla 02.12 i nowej pary treningowej. Rzeczywiste okna 30/60/90D i wspólny ranking nadal niekompletne. Zachowano pełny oryginalny JSON, ale testy korzystają tylko z JWCD i dowodów czasowych. Nie zmieniano wcześniejszych źródeł i audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 ani harmonogramów.


### 2026-12-01 — trzynasty rzeczywisty PK5 dla dostawy 2026-12-02

Zweryfikowano head 2979d94d8250dcfdf8367548f418c7ed5dfa0c9a, pełny CI 46561214725 success (800 testów OK) i otwarty PR #2 na oddzielnej gałęzi shadow/tge-parser-validation-20261029. Bezpośrednio przed zapisem head niezmieniony; brak aktywnego CI i równoległych modyfikacji w tym cyklu.

Dodano nową parę plików tests/fixtures/pse_pk5_delivery_2026-12-02_thirteenth: oryginalną odpowiedź PSE w gzip z mtime=0 oraz capture.json. HTTP 200, dokładny URL filtra business_date=2026-12-02, 24 wiersze, 18686 bajtów oryginalnego JSON. Rzeczywiste pobranie: 2026-12-01T03:12:50.161860+00:00–03:12:56.957912+00:00 (04:12 Europe/Warsaw). SHA-256 b32ddfd8c78517bd125f380c1e1cec829e78d403db16a49d1f578d7ada3ed894; snapshot_id pk5-capture-sha256:91d885151ab3ea60197e50bda26fadf00a8b23361290a0052e5eda78a4a6d4f6.

Każdy z 24 okresów ma publication_ts_utc=2026-12-01T03:03:57.432000+00:00. Indywidualne publikacje oraz początek i zakończenie pobrania poprzedzają cutoff D-1: 2026-12-01 09:50 Europe/Warsaw (08:50 UTC). Kanoniczne początki UTC obejmują 2026-12-01 23:00–2026-12-02 22:00. JWCD H01=11545.00000 MW, H24=11647.00000 MW pozostają takie jak w dwunastym odczycie, ale zmieniło się 14 innych wartości. W porównaniu z pierwszym–dwunastym odczytem zmieniły się odpowiednio 24/24/24/24/24/24/24/24/24/24/19/14 wartości; publikacje wszystkich 24 okresów są nowsze również przy niezmienionych wartościach.

Nowy tests/test_pk5_december2_thirteenth.py niezależnie od adaptera odtwarza mapy oryginalnych JSON (koniec okresu PSE minus godzina, Decimal JWCD, indywidualne publikacje), sprawdza metadane HTTP/URL, hashe, rozmiary, daty i cutoff. Weryfikuje dokładne listy zmienionych okresów, wybór całego trzynastego profilu we wszystkich trzynastu pozycjach przy obu kierunkach wcześniejszych odczytów (26 uporządkowań), identyczny JSON CLI --require-selection w obu kierunkach (exit 0, pusty stderr) oraz niezmienność wszystkich 26 plików źródłowych. Lokalnie 1 test OK w 0.522 s; pełny CI po publikacji oczekuje, wynik zostanie zachowany w GitHub Actions.

Brak nowego Fix1 dla 02.12 i nowej pary treningowej. Rzeczywiste okna 30/60/90D i wspólny ranking nadal niekompletne. Zachowano pełny oryginalny JSON, ale testy korzystają tylko z JWCD i dowodów czasowych. Nie zmieniano wcześniejszych źródeł i audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 ani harmonogramów.


### 2026-12-01 — czternasty rzeczywisty PK5 dla dostawy 2026-12-02

Zweryfikowano head a6ecb89cc15aa32f103481f2dc3f646af286ef18, pełny CI 46566990594 success (801 testów OK) i otwarty PR #2 na oddzielnej gałęzi shadow/tge-parser-validation-20261029. Bezpośrednio przed zapisem head niezmieniony; brak aktywnego CI i równoległych modyfikacji w tym cyklu.

Dodano nową parę plików tests/fixtures/pse_pk5_delivery_2026-12-02_fourteenth: oryginalną odpowiedź PSE w gzip z mtime=0 oraz capture.json. HTTP 200, dokładny URL filtra business_date=2026-12-02, 24 wiersze, 18686 bajtów oryginalnego JSON. Rzeczywiste pobranie: 2026-12-01T04:17:11.379509+00:00–04:17:17.812901+00:00 (05:17 Europe/Warsaw). SHA-256 5094b09a9ef9714fd661a4e27579cbbcf665100b053d1ebb7d4443fd7c7505c3; snapshot_id pk5-capture-sha256:c502c6cd925a5f44e7553982f981476f3e41d6481a19f9db73bad5ec9d75fdce.

Każdy z 24 okresów ma publication_ts_utc=2026-12-01T04:14:42.146000+00:00. Indywidualne publikacje oraz początek i zakończenie pobrania poprzedzają cutoff D-1: 2026-12-01 09:50 Europe/Warsaw (08:50 UTC). Kanoniczne początki UTC obejmują 2026-12-01 23:00–2026-12-02 22:00. JWCD H01=11555.00000 MW, H24=11657.00000 MW. W porównaniu z pierwszym–trzynastym odczytem zmieniły się odpowiednio 24/24/24/24/24/24/24/24/24/24/23/22/22 wartości; publikacje wszystkich 24 okresów są nowsze również przy niezmienionych wartościach.

Nowy tests/test_pk5_december2_fourteenth.py niezależnie od adaptera odtwarza mapy oryginalnych JSON (koniec okresu PSE minus godzina, Decimal JWCD, indywidualne publikacje), sprawdza metadane HTTP/URL, hashe, rozmiary, daty i cutoff. Weryfikuje dokładne listy zmienionych okresów, wybór całego czternastego profilu we wszystkich czternastu pozycjach przy obu kierunkach wcześniejszych odczytów (28 uporządkowań), identyczny JSON CLI --require-selection w obu kierunkach (exit 0, pusty stderr) oraz niezmienność wszystkich 28 plików źródłowych. Lokalnie 1 test OK w 0.530 s; pełny CI po publikacji oczekuje, wynik zostanie zachowany w GitHub Actions.

Brak nowego Fix1 dla 02.12 i nowej pary treningowej. Rzeczywiste okna 30/60/90D i wspólny ranking nadal niekompletne. Zachowano pełny oryginalny JSON, ale testy korzystają tylko z JWCD i dowodów czasowych. Nie zmieniano wcześniejszych źródeł i audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 ani harmonogramów.


### 2026-12-01 — piętnasty rzeczywisty PK5 dla dostawy 2026-12-02

Zweryfikowano head acdfb756f36671bf67ad2cc5d60b0e78475076ff, pełny CI 46574777344 success (802 testy OK) i otwarty PR #2 na oddzielnej gałęzi shadow/tge-parser-validation-20261029. Bezpośrednio przed zapisem head niezmieniony; brak aktywnego CI i równoległych modyfikacji w tym cyklu.

Dodano nową parę plików tests/fixtures/pse_pk5_delivery_2026-12-02_fifteenth: oryginalną odpowiedź PSE w gzip z mtime=0 oraz capture.json. HTTP 200, dokładny URL filtra business_date=2026-12-02, 24 wiersze, 18686 bajtów oryginalnego JSON. Rzeczywiste pobranie: 2026-12-01T05:12:20.758446+00:00–05:12:29.911235+00:00 (06:12 Europe/Warsaw). SHA-256 3266fc442c9bf17eca11807c55e9c1b76d36d9a3be3f5df5d22aa372c0aaa69a; snapshot_id pk5-capture-sha256:e77bc22c8ea00c342864d33472b6a21725ef960014c4858282bc0e94ab049d90.

Każdy z 24 okresów ma publication_ts_utc=2026-12-01T05:03:37.273000+00:00. Indywidualne publikacje oraz początek i zakończenie pobrania poprzedzają cutoff D-1: 2026-12-01 09:50 Europe/Warsaw (08:50 UTC). Kanoniczne początki UTC obejmują 2026-12-01 23:00–2026-12-02 22:00. JWCD H01=11555.00000 MW, H24=11653.00000 MW. W porównaniu z pierwszym–czternastym odczytem zmieniły się odpowiednio 24/24/24/24/24/24/24/24/24/24/24/24/24/23 wartości; publikacje wszystkich 24 okresów są nowsze również przy niezmienionej wartości.

Nowy tests/test_pk5_december2_fifteenth.py niezależnie od adaptera odtwarza mapy oryginalnych JSON (koniec okresu PSE minus godzina, Decimal JWCD, indywidualne publikacje), sprawdza metadane HTTP/URL, hashe, rozmiary, daty i cutoff. Weryfikuje dokładne listy zmienionych okresów, wybór całego piętnastego profilu we wszystkich piętnastu pozycjach przy obu kierunkach wcześniejszych odczytów (30 uporządkowań), identyczny JSON CLI --require-selection w obu kierunkach (exit 0, pusty stderr) oraz niezmienność wszystkich 30 plików źródłowych. Lokalnie 1 test OK w 0.619 s; pełny CI po publikacji oczekuje, wynik zostanie zachowany w GitHub Actions.

Brak nowego Fix1 dla 02.12 i nowej pary treningowej. Rzeczywiste okna 30/60/90D i wspólny ranking nadal niekompletne. Zachowano pełny oryginalny JSON, ale testy korzystają tylko z JWCD i dowodów czasowych. Nie zmieniano wcześniejszych źródeł i audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 ani harmonogramów.


### 2026-12-01 — szesnasty rzeczywisty PK5 dla dostawy 2026-12-02

Zweryfikowano head 4102d9c42adf6776af15a1b1f015b7c46db8271c, pełny CI 46581399173 success (803 testy OK) i otwarty PR #2 na oddzielnej gałęzi shadow/tge-parser-validation-20261029. Bezpośrednio przed zapisem head niezmieniony; brak aktywnego CI i równoległych modyfikacji w tym cyklu.

Dodano nową parę plików tests/fixtures/pse_pk5_delivery_2026-12-02_sixteenth: oryginalną odpowiedź PSE w gzip z mtime=0 oraz capture.json. HTTP 200, dokładny URL filtra business_date=2026-12-02, 24 wiersze, 18679 bajtów oryginalnego JSON. Rzeczywiste pobranie: 2026-12-01T06:15:03.151006+00:00–06:15:11.835398+00:00 (07:15 Europe/Warsaw). SHA-256 5208111992fdf13cd8e77b744d6fea438c6aae7d78dcea78af462f2155f93202; snapshot_id pk5-capture-sha256:7811d62f24afc96c30286e924dd4b6223ad3c8caf69d78a326fe182d0eace3c3.

Każdy z 24 okresów ma publication_ts_utc=2026-12-01T06:13:56.285000+00:00. Indywidualne publikacje oraz początek i zakończenie pobrania poprzedzają cutoff D-1: 2026-12-01 09:50 Europe/Warsaw (08:50 UTC). Kanoniczne początki UTC obejmują 2026-12-01 23:00–2026-12-02 22:00. JWCD H01=11634.00000 MW, H24=11661.00000 MW. W porównaniu z pierwszym–piętnastym odczytem zmieniły się odpowiednio 24/24/24/24/24/24/24/24/24/24/24/24/24/23/24 wartości; publikacje wszystkich 24 okresów są nowsze również przy niezmienionej wartości.

Nowy tests/test_pk5_december2_sixteenth.py niezależnie od adaptera odtwarza mapy oryginalnych JSON (koniec okresu PSE minus godzina, Decimal JWCD, indywidualne publikacje), sprawdza metadane HTTP/URL, hashe, rozmiary, daty i cutoff. Weryfikuje dokładne listy zmienionych okresów, wybór całego szesnastego profilu we wszystkich szesnastu pozycjach przy obu kierunkach wcześniejszych odczytów (32 uporządkowania), identyczny JSON CLI --require-selection w obu kierunkach (exit 0, pusty stderr) oraz niezmienność wszystkich 32 plików źródłowych. Lokalnie 1 test OK w 0.675 s; pełny CI po publikacji oczekuje, wynik zostanie zachowany w GitHub Actions.

Brak nowego Fix1 dla 02.12 i nowej pary treningowej. Rzeczywiste okna 30/60/90D i wspólny ranking nadal niekompletne. Zachowano pełny oryginalny JSON, ale testy korzystają tylko z JWCD i dowodów czasowych. Nie zmieniano wcześniejszych źródeł i audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 ani harmonogramów.


### 2026-12-01 — siedemnasty rzeczywisty PK5 dla dostawy 2026-12-02

Zweryfikowano head 5e271a36a0c4010718c19fc02ed06f84336776fa, pełny CI 46589167607 success (804 testy OK) i otwarty PR #2 na oddzielnej gałęzi shadow/tge-parser-validation-20261029. Bezpośrednio przed zapisem head niezmieniony; brak aktywnego CI i równoległych modyfikacji w tym cyklu. Przejściowy błąd odczytu pliku z GitHub ustąpił po ponowieniu, przed jakimkolwiek zapisem.

Dodano nową parę plików tests/fixtures/pse_pk5_delivery_2026-12-02_seventeenth: oryginalną odpowiedź PSE w gzip z mtime=0 oraz capture.json. HTTP 200, dokładny URL filtra business_date=2026-12-02, 24 wiersze, 18676 bajtów oryginalnego JSON. Rzeczywiste pobranie: 2026-12-01T07:20:24.938733+00:00–07:20:31.392968+00:00 (08:20 Europe/Warsaw). SHA-256 a68d7342bc969b0a51cb0d42a7a119e101f47ab61591d2b8e5796169c6b8ba3f; snapshot_id pk5-capture-sha256:ffac6099295efc568194923bd4f9a0087b7f4e3bc35b3bd156eb9553b54e87be.

Każdy z 24 okresów ma publication_ts_utc=2026-12-01T07:13:16.246000+00:00. Indywidualne publikacje oraz początek i zakończenie pobrania poprzedzają cutoff D-1: 2026-12-01 09:50 Europe/Warsaw (08:50 UTC). Kanoniczne początki UTC obejmują 2026-12-01 23:00–2026-12-02 22:00. JWCD H01=11599.00000 MW, H24=11573.00000 MW. W porównaniu z pierwszym–szesnastym odczytem zmieniły się odpowiednio 24/24/24/24/24/24/24/24/24/24/24/24/24/24/24/23 wartości; publikacje wszystkich 24 okresów są nowsze również przy niezmienionej wartości.

Nowy tests/test_pk5_december2_seventeenth.py niezależnie od adaptera odtwarza mapy oryginalnych JSON (koniec okresu PSE minus godzina, Decimal JWCD, indywidualne publikacje), sprawdza metadane HTTP/URL, hashe, rozmiary, daty i cutoff. Weryfikuje dokładne listy zmienionych okresów, wybór całego siedemnastego profilu we wszystkich siedemnastu pozycjach przy obu kierunkach wcześniejszych odczytów (34 uporządkowania), identyczny JSON CLI --require-selection w obu kierunkach (exit 0, pusty stderr) oraz niezmienność wszystkich 34 plików źródłowych. Lokalnie 1 test OK w 0.734 s; pełny CI po publikacji oczekuje, wynik zostanie zachowany w GitHub Actions.

Brak nowego Fix1 dla 02.12 i nowej pary treningowej. Rzeczywiste okna 30/60/90D i wspólny ranking nadal niekompletne. Zachowano pełny oryginalny JSON, ale testy korzystają tylko z JWCD i dowodów czasowych. Nie zmieniano wcześniejszych źródeł i audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 ani harmonogramów.


### 2026-12-01 — osiemnasty rzeczywisty PK5 dla dostawy 2026-12-02

Zweryfikowano head 13a1f84ba523711f6c7ae217a0d33e938e6dbf2c, pełny CI 46597717143 success (805 testów OK) i otwarty PR #2 na oddzielnej gałęzi shadow/tge-parser-validation-20261029. Bezpośrednio przed zapisem head niezmieniony; brak aktywnego CI i równoległych modyfikacji w tym cyklu.

Dodano nową parę plików tests/fixtures/pse_pk5_delivery_2026-12-02_eighteenth: oryginalną odpowiedź PSE w gzip z mtime=0 oraz capture.json. HTTP 200, dokładny URL filtra business_date=2026-12-02, 24 wiersze, 18675 bajtów oryginalnego JSON. Rzeczywiste pobranie: 2026-12-01T08:19:20.890883+00:00–08:19:29.913645+00:00 (09:19 Europe/Warsaw). SHA-256 022221ef6680e9c10a071103a14df81d9a066c82cbebfe49fbdd07b06b1ac38f; snapshot_id pk5-capture-sha256:e7c8d26bb6c986324a69fa82033d63641e472a8d7965cb9dff53eb3b19ce69ee.

Każdy z 24 okresów ma publication_ts_utc=2026-12-01T08:13:07.116000+00:00. Indywidualne publikacje oraz początek i zakończenie pobrania poprzedzają cutoff D-1: 2026-12-01 09:50 Europe/Warsaw (08:50 UTC). Kanoniczne początki UTC obejmują 2026-12-01 23:00–2026-12-02 22:00. JWCD H01=11546.00000 MW, H24=11474.00000 MW. W porównaniu z pierwszym–siedemnastym odczytem zmieniły się odpowiednio 24/24/24/24/23/24/24/24/24/24/24/24/24/24/24/24/24 wartości; publikacje wszystkich 24 okresów są nowsze również przy niezmienionej wartości.

Nowy tests/test_pk5_december2_eighteenth.py niezależnie od adaptera odtwarza mapy oryginalnych JSON (koniec okresu PSE minus godzina, Decimal JWCD, indywidualne publikacje), sprawdza metadane HTTP/URL, hashe, rozmiary, daty i cutoff. Weryfikuje dokładne listy zmienionych okresów, wybór całego osiemnastego profilu we wszystkich osiemnastu pozycjach przy obu kierunkach wcześniejszych odczytów (36 uporządkowań), identyczny JSON CLI --require-selection w obu kierunkach (exit 0, pusty stderr) oraz niezmienność wszystkich 36 plików źródłowych. Lokalnie 1 test OK w 0.790 s; pełny CI po publikacji oczekuje, wynik zostanie zachowany w GitHub Actions.

Brak nowego Fix1 dla 02.12 i nowej pary treningowej. Rzeczywiste okna 30/60/90D i wspólny ranking nadal niekompletne. Zachowano pełny oryginalny JSON, ale testy korzystają tylko z JWCD i dowodów czasowych. Nie zmieniano wcześniejszych źródeł i audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 ani harmonogramów.


### 2026-12-01 — pierwszy rzeczywisty PK5 dla dostawy 2026-12-03

Zweryfikowano head 026f22a367de4c1111a1b3d26bab8702a0145d3d, pełny CI 46606100815 success (806 testów OK) i otwarty PR #2 na oddzielnej gałęzi shadow/tge-parser-validation-20261029. Bezpośrednio przed zapisem head niezmieniony; brak aktywnego CI i równoległych modyfikacji w tym cyklu.

Cutoff dla dostawy 02.12 już minął. Nie dopisano do jej historii żadnego pozornego odczytu sprzed 09:50. Zamiast tego zachowano rzeczywisty odczyt dla kolejnej dostawy 03.12, z własnym cutoffem 2026-12-02 09:50 Europe/Warsaw (08:50 UTC). Nowa para plików tests/fixtures/pse_pk5_delivery_2026-12-03 zawiera oryginalną odpowiedź PSE w gzip z mtime=0 i capture.json. HTTP 200, dokładny URL filtra business_date=2026-12-03, 24 wiersze, 18696 bajtów oryginalnego JSON. Rzeczywiste pobranie: 2026-12-01T09:19:00.151031+00:00–09:19:05.965116+00:00 (10:19 Europe/Warsaw). SHA-256 41b7cbd86a776e7e510519bdb62246cebe6e56a76d3ad6ba32e6a4b6349859c6; snapshot_id pk5-capture-sha256:0332cde0d21d0441da50ec5e8d0459d0d9567e59f0e0ac794926685260513195.

Każdy z 24 okresów ma publication_ts_utc=2026-12-01T09:04:11.556000+00:00. Indywidualne publikacje oraz początek i zakończenie pobrania poprzedzają własny cutoff D-1 dostawy 03.12. Kanoniczne początki UTC obejmują 2026-12-02 23:00–2026-12-03 22:00. JWCD H01=11913.00000 MW, H24=13851.00000 MW.

Nowy tests/test_pk5_december3_sources.py niezależnie od adaptera odtwarza mapę oryginalnego JSON (koniec okresu PSE minus godzina, Decimal JWCD, indywidualne publikacje), sprawdza metadane HTTP/URL, hash, rozmiar, datę, wszystkie klucze UTC oraz publikacje i pobranie względem własnego cutoffu. Weryfikuje pełną zgodność loadera i audytu, pustą listę odrzuconych odczytów, zerową rewizję wobec siebie, identyczny JSON CLI --require-selection (exit 0, pusty stderr) oraz niezmienność obu plików źródłowych. Lokalnie 1 test OK w 0.074 s; pełny CI po publikacji oczekuje, wynik zostanie zachowany w GitHub Actions.

Brak nowego Fix1 dla 02.12/03.12 i nowej pary treningowej. Rzeczywiste okna 30/60/90D i wspólny ranking nadal niekompletne. Zachowano pełny oryginalny JSON, ale testy korzystają tylko z JWCD i dowodów czasowych. Nie zmieniano wcześniejszych źródeł i audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 ani harmonogramów.


### 2026-12-01 — rzeczywisty Fix1 dla dostawy 2026-12-02 i połączenie z 18 PK5

Zweryfikowano head 5d383c9b75ec86aabaa0058ab812d3c7886e1a64, pełny CI 46615442753 success (807 testów OK) i otwarty PR #2 na oddzielnej gałęzi shadow/tge-parser-validation-20261029. Bezpośrednio przed zapisem head niezmieniony; brak aktywnego CI i równoległych modyfikacji w tym cyklu.

Nowe tests/fixtures/tge_delivery_2026-12-02 zawiera oryginalny HTML oficjalnej sesji https://tge.pl/energia-elektryczna-rdn?dateShow=01-12-2026 w gzip z mtime=0, referencyjny CSV oraz manifest. HTTP 200, 24 okresy, 281923 bajty surowego HTML. Rzeczywisty początek pobrania 2026-12-01T10:15:00.095452+00:00, zakończenie 10:15:07.885070+00:00 (11:15 Europe/Warsaw). SHA-256 HTML 2043aeb6e4b2602c335cdfc9ceefa30d47ce775b42b61c8075530f08d5a62399; SHA-256 CSV be8285a79f4e3ce68b2b665637835b6c87803520e45943a1aebf1d02ef54c2fa. Referencja pochodzi z niezależnej ekstrakcji lxml XPath z TEGO SAMEGO oficjalnego HTML, nie z odrębnego oficjalnego eksportu. Fix1 H01=854.14 PLN/MWh, H24=835.67 PLN/MWh.

Nowy tests/test_tge_december2_sources.py: 3 testy OK lokalnie (2.237 s). Parser Fixing I, XPath, CSV i batch są zgodne we wszystkich 24 cenach; niezależna lista początków UTC obejmuje 2026-12-01 23:00–2026-12-02 22:00. Sprawdzono URL sesji, HTTP, hashe, rozmiar i oba rzeczywiste czasy pobrania. Połączono Fix1 z wszystkimi 18 zachowanymi PK5 dla tej dostawy; cały osiemnasty profil wygrywa na każdej z 18 pozycji w obu kierunkach starszych odczytów (36 uporządkowań). Siedemnaście wcześniejszych profili ma SUPERSEDED_JWCD_PUBLICATIONS. JWCD H01=11546.00000 MW, H24=11474.00000 MW. Każda publikacja oraz początek i zakończenie pobrania PK5 poprzedzają cutoff 2026-12-01 09:50 Europe/Warsaw. Wszystkie 39 plików źródłowych pozostaje niezmiennych podczas audytu.

Wszystkie wiersze mają actual_available_at równe rzeczywistemu zakończeniu pobrania Fix1: 2026-12-01T10:15:07.885070+00:00. Nie przypisano cenom wcześniejszej dostępności przy ich własnym cutoffie. Test pojedynczej nowej pary przed i na granicy dostępności actuals potwierdza brak kompletnego treningu, zero wspólnych dni/okresów i pusty ranking. Dzień 02.12 jest nową parą źródłową, ale nie stanowi kompletnego rzeczywistego okna 30/60/90D. Wcześniejsze kohorty i raporty pozostają niezmienione; pełne przeliczenie kohorty nie było zakresem tego kroku.

Pełny CI po publikacji oczekuje; wynik zostanie zachowany w GitHub Actions. Nie zmieniano produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 ani harmonogramów. Nie używano Ridge, PV, wiatru ani P1/P2.


### 2026-12-01 — scoring i kwarantanna na rzeczywistej parze dla 2026-12-02

Zweryfikowano head 8b47a204f03eafaa6362811d0144b854dad8c219, CI 46624933078 success (810 testów OK), otwarty PR #2 na oddzielnej gałęzi shadow/tge-parser-validation-20261029. Bezpośrednio przed zapisem head niezmieniony; brak aktywnego CI i równoległych modyfikacji w tym cyklu.

Dodano tests/test_tge_december2_scores.py na zachowanych rzeczywistych Fix1 dla 02.12 i osiemnastym PK5 z 01.12 09:19 Europe/Warsaw. Kontrola forecast=JWCD/20 jest jawnie syntetyczna, nie jest prognozą wytrenowanego modelu ani oceną jego trafności. Niezależny oracle Fraction łączy oryginalne etykiety PSE z CSV Fix1; MAE=451.547083333333 PLN/MWh, bias=-448.264583333333 PLN/MWh, MAPE=35.477898120656%, WAPE=39.983803009172%. Wszystkie 24 actuals są niezerowe; wartości metryk porównano po zaokrągleniu do 12 miejsc. Pięć oryginalnych plików źródłowych pozostaje niezmienionych.

Nowe testy PostgreSQL korzystają wyłącznie z jawnego FIX1_SHADOW_TEST_DSN i istniejącego workflow izolowanego PostgreSQL. Pierwszy test sprawdza INSERT i dwa REPLAY archiwum bez zmian cen/batchy/kwarantanny, brak score na mikrosekundę przed rzeczywistym actual_available_at=2026-12-01T10:15:07.885070+00:00 oraz INSERT dokładnie na tej granicy. Ponowienia z referencją CSV i bez niej zwracają ten sam pojedynczy wynik. Istniejący score nie omija granicy dostępności przy wcześniejszym evaluated_at.

Drugi test wytwarza wyłącznie w pamięci celowy konflikt H01 Fix1 854.14→855.14 PLN/MWh ze zgodnym hashem i referencją; sprawdza atomową kwarantannę bez nadpisania zaakceptowanych cen i wyniku scoringu. Ponowienie konfliktu i poprawnego oryginału pozostaje w kwarantannie; scoring dla istniejącego i nowego forecast_id, z CSV i bez, pozostaje zablokowany bez dalszych zmian czterech tabel. Lokalnie zweryfikowano, że mutacja zmienia wyłącznie H01 i przechodzi przygotowanie batcha, bez modyfikacji źródeł.

Lokalny unittest: 1 test metryk OK, 2 testy PostgreSQL pominięte z powodu braku jawnego testowego DSN; pełny CI po publikacji oczekuje. Nie używano sekretów produkcji. Nie zmieniano wcześniejszych źródeł/raportów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 ani harmonogramów. Rzeczywiste okna 30/60/90D i wspólny ranking nadal niekompletne; syntetyczne metryki nie uzupełniają tych braków.


### 2026-12-01 — odtwarzalny audyt dziesięciu par źródłowych i braków walk-forward

Zweryfikowano head 1998829b6519aa0913394b1cfc7b259d0c7b4f89, pełny CI 46635476617 success (813 testów OK, w tym oba nowe testy PostgreSQL), PR #2 otwarty na oddzielnej gałęzi shadow/tge-parser-validation-20261029. Bezpośrednio przed zapisem head niezmieniony; brak aktywnego CI i równoległych modyfikacji w tym cyklu.

Dodano nowy, odrębny docs/validation/paired_source_audit_2026-12-02.json (130518 bajtów), związany z powyższym source_commit i evaluated_at_utc=2026-12-01T10:15:07.885070+00:00 (rzeczywisty koniec pobrania Fix1 dla 02.12). Nie nadpisano wcześniejszych checkpointów. Kohorta jawnie obejmuje pary dla 20/21/22/24/25/26/27/28 listopada i 1/2 grudnia: 79 zachowanych odczytów PK5, odpowiednio 1/1/4/6/8/12/13/9/7/18, oraz 10 manifestów Fix1. Razem 188 oryginalnych plików źródłowych i 240 unikalnych okresów UTC. Dziesięć dni spełnia kontrolę par źródłowych, najdłuższy ciąg wynosi 5. Wszystkie dni są standardowe 24h; ten checkpoint nie rozszerza dowodów dla dni 23/25h.

Nowy tests/test_ten_day_source_checkpoint.py: 2 testy lokalnie OK w 20.474 s. Odtwarza dokładny raport i dostępność actuals dla dziesiątej grupy w każdej z 10 pozycji przy obu kierunkach wcześniejszych grup (20 uporządkowań). Każdy wiersz PK5 ma publication_ts, retrieved_at i retrieval_completed_at nie późniejsze od własnego D-1 09:50 Europe/Warsaw. Test potwierdza niezmienność 190 plików: 188 źródeł, nowego i wcześniejszego dziewięcioparowego checkpointu.

Dostępność wcześniejszych actuals przy cutoffie celu: 29/30 listopada 7 z 8 (Fix1 dla 28.11 pobrano dopiero 29.11T21:15:07.301535Z); dla 01.12 dostępne 8 z 8, dla 02.12 9 z 9, dla 03.12 10 z 10. Wiersz 03.12 jest kalkulacją kalendarzowego cutoffu, nie wystawioną prognozą ani dowodem jej wykonania. Gotowość wiersza źródłowego nie oznacza dostępności actuals przy wcześniejszym celu.

Zakres celów 23.11–03.12 obejmuje 11 dni: brak par 23.11, 29–30.11 i 03.12 (4 dni); 7 obecnych dni pozostaje bez scoringu na wspólnej próbce, zero wspólnych dni/okresów i pusty ranking. Dla celu 02.12 w CSV jest 9 wcześniejszych dni, a nadal brakuje 21/51/81 w oknach 30/60/90D; żaden z tych dziewięciu actuals nie jest późniejszy od cutoffu. Nie skrócono okien ani nie dopisano historii. CLI w obu kierunkach grup zwraca identyczny pełny JSON: diagnostycznie exit 0, z --require-common-sample exit 3 po tym samym raporcie, pusty stderr.

Pełny CI po publikacji oczekuje; wynik zostanie zachowany w GitHub Actions. Nie zmieniano wcześniejszych źródeł/raportów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 ani harmonogramów. Nie używano Ridge, PV, wiatru ani P1/P2.


### 2026-12-01 — drugi rzeczywisty PK5 dla dostawy 2026-12-03

Zweryfikowano head c64533ea50ede04cb122a476eb9df27e741dd69b, pełny CI 46644838204 success (815 testów OK) i otwarty PR #2 na oddzielnej gałęzi shadow/tge-parser-validation-20261029. Bezpośrednio przed zapisem head niezmieniony; brak aktywnego CI i równoległych modyfikacji w tym cyklu.

Dodano nową parę plików tests/fixtures/pse_pk5_delivery_2026-12-03_second: oryginalną odpowiedź PSE w gzip z mtime=0 oraz capture.json. HTTP 200, dokładny URL filtra business_date=2026-12-03, 24 wiersze, 18701 bajtów oryginalnego JSON. Rzeczywiste pobranie: 2026-12-01T13:15:13.015010+00:00–13:15:20.508015+00:00 (14:15 Europe/Warsaw). SHA-256 38a995a1b2d8cd5eac0ffc5aa3df8b2dd9cbcb6da44a4804f8cb4cf045c27336; snapshot_id pk5-capture-sha256:607e21df3ab9b3a51c09e1c23d186d952795075ae7be4bf1421261393b405010.

Indywidualne publication_ts_utc: 2026-12-01T13:04:36.706000+00:00 dla 11 okresów oraz 13:14:07.604000+00:00 dla 13 okresów. Każda publikacja oraz początek i zakończenie pobrania poprzedzają własny cutoff D-1: 2026-12-02 09:50 Europe/Warsaw (08:50 UTC). Kanoniczne początki UTC obejmują 2026-12-02 23:00–2026-12-03 22:00. JWCD H01=11983.00000 MW, H24=13596.00000 MW. W porównaniu z pierwszym odczytem zmieniły się wszystkie 24 wartości i wszystkie indywidualne publikacje są nowsze. Nie odtworzono pozornych odczytów z pominiętych godzin.

Nowy tests/test_pk5_december3_second.py niezależnie od adaptera odtwarza mapy obu oryginalnych JSON (koniec okresu PSE minus godzina, Decimal JWCD, indywidualne publikacje), sprawdza metadane HTTP/URL, hashe, rozmiary, daty i cutoff. Weryfikuje pełną listę 24 zmienionych okresów, wybór całego drugiego profilu w obu kolejnościach, odrzucenie pierwszego jako SUPERSEDED_JWCD_PUBLICATIONS, identyczny JSON CLI --require-selection w obu kierunkach (exit 0, pusty stderr) oraz niezmienność wszystkich czterech plików źródłowych. Lokalnie 1 test OK w 0.160 s; pełny CI po publikacji oczekuje, wynik zostanie zachowany w GitHub Actions.

Brak nowego Fix1 dla 03.12 i nowej pary treningowej. Rzeczywiste okna 30/60/90D i wspólny ranking nadal niekompletne. Zachowano pełny oryginalny JSON, ale testy korzystają tylko z JWCD i dowodów czasowych. Nie zmieniano wcześniejszych źródeł i audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 ani harmonogramów.


### 2026-12-01 — trzeci rzeczywisty PK5 dla dostawy 2026-12-03

Zweryfikowano head 9cb619f473d0a79985622ef453e1793c5c0af6c8, pełny CI 46654601367 success (816 testów OK) i otwarty PR #2 na oddzielnej gałęzi shadow/tge-parser-validation-20261029. Bezpośrednio przed zapisem head niezmieniony; brak aktywnego CI i równoległych modyfikacji w tym cyklu.

Dodano nową parę plików tests/fixtures/pse_pk5_delivery_2026-12-03_third: oryginalną odpowiedź PSE w gzip z mtime=0 oraz capture.json. HTTP 200, dokładny URL filtra business_date=2026-12-03, 24 wiersze, 18704 bajty oryginalnego JSON. Rzeczywiste pobranie: 2026-12-01T14:15:09.353049+00:00–14:15:16.614934+00:00 (15:15 Europe/Warsaw). SHA-256 94bdf293ad3ca381e08b4d8f10a0439751dc39322c5ef02550323442a72c9bde; snapshot_id pk5-capture-sha256:e77445cb6ff105d37fe42c1b684016151565ffcc6b3900b0adf6b65a01a511de.

Każdy z 24 okresów ma publication_ts_utc=2026-12-01T14:03:31.483000+00:00. Indywidualne publikacje oraz początek i zakończenie pobrania poprzedzają własny cutoff D-1: 2026-12-02 09:50 Europe/Warsaw (08:50 UTC). Kanoniczne początki UTC obejmują 2026-12-02 23:00–2026-12-03 22:00. JWCD H01=12034.00000 MW, H24=14107.00000 MW. W porównaniu z każdym z dwóch wcześniejszych odczytów zmieniły się wszystkie 24 wartości i wszystkie indywidualne publikacje są nowsze.

Nowy tests/test_pk5_december3_third.py niezależnie od adaptera odtwarza mapy trzech oryginalnych JSON (koniec okresu PSE minus godzina, Decimal JWCD, indywidualne publikacje), sprawdza metadane HTTP/URL, hashe, rozmiary, daty i cutoff. Weryfikuje pełne listy zmienionych okresów, wybór całego trzeciego profilu w każdej z trzech pozycji przy obu kierunkach wcześniejszych odczytów (6 uporządkowań), odrzucenie starszych jako SUPERSEDED_JWCD_PUBLICATIONS, identyczny JSON CLI --require-selection w obu kierunkach (exit 0, pusty stderr) oraz niezmienność wszystkich sześciu plików źródłowych. Lokalnie 1 test OK w 0.164 s; pełny CI po publikacji oczekuje, wynik zostanie zachowany w GitHub Actions.

Brak nowego Fix1 dla 03.12 i nowej pary treningowej. Rzeczywiste okna 30/60/90D i wspólny ranking nadal niekompletne. Zachowano pełny oryginalny JSON, ale testy korzystają tylko z JWCD i dowodów czasowych. Nie zmieniano wcześniejszych źródeł i audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 ani harmonogramów.


### 2026-12-01 — czwarty rzeczywisty PK5 dla dostawy 2026-12-03

Zweryfikowano head 62a875809813e0d65d750d04c4a8881887f9c84d, pełny CI 46665492733 success (817 testów OK) i otwarty PR #2 na oddzielnej gałęzi shadow/tge-parser-validation-20261029. Bezpośrednio przed zapisem head niezmieniony; brak aktywnego CI i równoległych modyfikacji w tym cyklu.

Dodano nową parę plików tests/fixtures/pse_pk5_delivery_2026-12-03_fourth: oryginalną odpowiedź PSE w gzip z mtime=0 oraz capture.json. HTTP 200, dokładny URL filtra business_date=2026-12-03, 24 wiersze, 18704 bajty oryginalnego JSON. Rzeczywiste pobranie: 2026-12-01T15:17:06.521376+00:00–15:17:13.451362+00:00 (16:17 Europe/Warsaw). SHA-256 26f6b700ae81e7c7236e642317951fd1069508f5f44b4df0e85d76d16a1d3028; snapshot_id pk5-capture-sha256:464438e1af38f44e3856d1760fd96a8c12a21ec41f337128e104b59385d932fb.

Indywidualne publication_ts_utc: 2026-12-01T15:05:36.541000+00:00 dla 10 okresów oraz 15:15:51.439000+00:00 dla 14 okresów. Każda publikacja oraz początek i zakończenie pobrania poprzedzają własny cutoff D-1: 2026-12-02 09:50 Europe/Warsaw (08:50 UTC). Kanoniczne początki UTC obejmują 2026-12-02 23:00–2026-12-03 22:00. JWCD H01=12062.00000 MW, H24=14120.00000 MW. W porównaniu z każdym z trzech wcześniejszych odczytów zmieniły się wszystkie 24 wartości i wszystkie indywidualne publikacje są nowsze.

Nowy tests/test_pk5_december3_fourth.py niezależnie od adaptera odtwarza mapy czterech oryginalnych JSON (koniec okresu PSE minus godzina, Decimal JWCD, indywidualne publikacje), sprawdza metadane HTTP/URL, hashe, rozmiary, daty i cutoff. Weryfikuje pełne listy zmienionych okresów, wybór całego czwartego profilu w każdej z czterech pozycji przy obu kierunkach wcześniejszych odczytów (8 uporządkowań), odrzucenie starszych jako SUPERSEDED_JWCD_PUBLICATIONS, identyczny JSON CLI --require-selection w obu kierunkach (exit 0, pusty stderr) oraz niezmienność wszystkich ośmiu plików źródłowych. Lokalnie 1 test OK w 0.205 s; pełny CI po publikacji oczekuje, wynik zostanie zachowany w GitHub Actions.

Brak nowego Fix1 dla 03.12 i nowej pary treningowej. Rzeczywiste okna 30/60/90D i wspólny ranking nadal niekompletne. Zachowano pełny oryginalny JSON, ale testy korzystają tylko z JWCD i dowodów czasowych. Nie zmieniano wcześniejszych źródeł i audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 ani harmonogramów.


### 2026-12-01 — piąty rzeczywisty PK5 dla dostawy 2026-12-03

Zweryfikowano head 367b3b04bf00ff2ccea4c59426b983eb481b33d3, pełny CI 46677493553 success (818 testów OK) i otwarty PR #2 na oddzielnej gałęzi shadow/tge-parser-validation-20261029. Bezpośrednio przed zapisem head niezmieniony; brak aktywnego CI i równoległych modyfikacji w tym cyklu.

Dodano nową parę plików tests/fixtures/pse_pk5_delivery_2026-12-03_fifth: oryginalną odpowiedź PSE w gzip z mtime=0 oraz capture.json. HTTP 200, dokładny URL filtra business_date=2026-12-03, 24 wiersze, 18704 bajty oryginalnego JSON. Rzeczywiste pobranie: 2026-12-01T16:16:04.260653+00:00–16:16:11.339097+00:00 (17:16 Europe/Warsaw). SHA-256 32024c0cc89248b4b76d3d8df103e60e7b505f1924780ae353ec6feb253b56dd; snapshot_id pk5-capture-sha256:c60fdd6da806844f9e2e304f65afc05c7814903eea807a08647185b5e1c54978.

Każdy z 24 okresów ma publication_ts_utc=2026-12-01T16:15:17.528000+00:00. Indywidualne publikacje oraz początek i zakończenie pobrania poprzedzają własny cutoff D-1: 2026-12-02 09:50 Europe/Warsaw (08:50 UTC). Kanoniczne początki UTC obejmują 2026-12-02 23:00–2026-12-03 22:00. JWCD H01=12040.00000 MW, H24=14114.00000 MW. W porównaniu z pierwszym–czwartym odczytem zmieniły się odpowiednio 24/24/24/23 wartości; publikacje wszystkich 24 okresów są nowsze również przy niezmienionej wartości.

Nowy tests/test_pk5_december3_fifth.py niezależnie od adaptera odtwarza mapy pięciu oryginalnych JSON (koniec okresu PSE minus godzina, Decimal JWCD, indywidualne publikacje), sprawdza metadane HTTP/URL, hashe, rozmiary, daty i cutoff. Weryfikuje pełne listy zmienionych okresów, wybór całego piątego profilu w każdej z pięciu pozycji przy obu kierunkach wcześniejszych odczytów (10 uporządkowań), odrzucenie starszych jako SUPERSEDED_JWCD_PUBLICATIONS, identyczny JSON CLI --require-selection w obu kierunkach (exit 0, pusty stderr) oraz niezmienność wszystkich dziesięciu plików źródłowych. Lokalnie 1 test OK w 0.221 s; pełny CI po publikacji oczekuje, wynik zostanie zachowany w GitHub Actions.

Brak nowego Fix1 dla 03.12 i nowej pary treningowej. Rzeczywiste okna 30/60/90D i wspólny ranking nadal niekompletne. Zachowano pełny oryginalny JSON, ale testy korzystają tylko z JWCD i dowodów czasowych. Nie zmieniano wcześniejszych źródeł i audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 ani harmonogramów.


### 2026-12-01 — rzeczywisty ponowny HTML TGE dla 02.12: te same ceny, nowe dowody

Zweryfikowano head d26e830152fbdb1b8acb996528849dc7e0f09021, pełny CI 46689334315 success (819 testów OK) i otwarty PR #2 na oddzielnej gałęzi shadow/tge-parser-validation-20261029. Bezpośrednio przed zapisem head niezmieniony; brak aktywnego CI i równoległych modyfikacji w tym cyklu.

Dodano odrębne tests/fixtures/tge_delivery_2026-12-02_recaptured: oryginalny HTML oficjalnej sesji https://tge.pl/energia-elektryczna-rdn?dateShow=01-12-2026 w gzip z mtime=0 (26707 bajtów), referencyjny CSV oraz manifest. HTTP 200, 24 okresy, 425576 bajtów surowego HTML. Rzeczywisty początek pobrania 2026-12-01T17:12:56.350531+00:00, zakończenie 17:13:05.861700+00:00 (18:13 Europe/Warsaw). SHA-256 HTML 4fb0d7de2e8c8dea49fea8a555b8017954217eef36f577829eefa21f9584aa8c różni się od pierwszego 2043aeb6e4b2602c335cdfc9ceefa30d47ce775b42b61c8075530f08d5a62399. Referencyjny CSV pozostaje bajtowo identyczny: SHA-256 be8285a79f4e3ce68b2b665637835b6c87803520e45943a1aebf1d02ef54c2fa. Referencję uzyskano niezależnym XPath z TEGO SAMEGO oficjalnego HTML, nie z odrębnego eksportu. Nie pobierano innych produktów do modelowania.

Dodano tests/test_tge_december2_recapture.py. Pierwszy test potwierdza różne surowe HTML, te same 24 ceny i mapowanie UTC, zgodność parsera Fixing I oraz XPath, oryginalne czasy obu pobrań i niezmienność sześciu plików źródłowych. Lokalnie 1 test OK w 0.100 s; 2 testy PostgreSQL pominięte bez jawnego testowego DSN.

Pierwszy test PostgreSQL sprawdza INSERT pierwszego capture i rzeczywiste ponowienia przez ingest_manifest: nowe surowe dowody mają własny batch, ale 24 zaakceptowane ceny, oryginalny batch i accepted_capture nie są zastępowane; dalsze REPLAY pozostawiają dokładnie 2 batche i 0 kwarantanny. Drugi test używa obu kolejności pierwszej akceptacji: scoring zachowuje wersję i rzeczywistą dostępność pierwszego zaakceptowanego batcha, również po imporcie drugiego. Mikrosekunda przed akceptowanym czasem nadal blokuje score, dokładnie na granicy jest INSERT, a kolejne wywołania z CSV i bez niego zwracają ten sam REPLAY bez zmian czterech tabel. Syntetyczna kontrola JWCD/20 pochodzi z istniejącego testu dla 02.12 i nie jest prognozą modelu.

Pełny CI z izolowanym PostgreSQL po publikacji oczekuje; wynik zostanie zachowany w GitHub Actions. Nie zmieniano wcześniejszych źródeł i audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 ani harmonogramów. Nie zastępuje to raportu wieczornego. Brak nowej pary treningowej i kompletnych rzeczywistych okien 30/60/90D; ranking nadal niekompletny.


### 2026-12-01 — szósty rzeczywisty PK5 dla dostawy 2026-12-03

Zweryfikowano head 908ef8588711db8fd8e41f1d3f7035e7333330ae, pełny CI 46700778204 success (822 testy OK, w tym testy PostgreSQL ponownego HTML TGE) i otwarty PR #2 na oddzielnej gałęzi shadow/tge-parser-validation-20261029. Bezpośrednio przed zapisem head niezmieniony; brak aktywnego CI i równoległych modyfikacji w tym cyklu.

Dodano nową parę plików tests/fixtures/pse_pk5_delivery_2026-12-03_sixth: oryginalną odpowiedź PSE w gzip z mtime=0 oraz capture.json. HTTP 200, dokładny URL filtra business_date=2026-12-03, 24 wiersze, 18704 bajty oryginalnego JSON. Rzeczywiste pobranie: 2026-12-01T18:14:53.200321+00:00–18:15:07.509998+00:00 (19:14–19:15 Europe/Warsaw). SHA-256 9ee00e074ef6550574a5e0a1fb36754e64a971256c4beb3c3dc0521636a47bf1; snapshot_id pk5-capture-sha256:7c6979878084d7602800e28e2a1e2b3d4a33a634ffbc5d99742707d7d76c0868.

Każdy z 24 okresów ma publication_ts_utc=2026-12-01T18:05:47.533000+00:00. Indywidualne publikacje oraz początek i zakończenie pobrania poprzedzają własny cutoff D-1: 2026-12-02 09:50 Europe/Warsaw (08:50 UTC). Kanoniczne początki UTC obejmują 2026-12-02 23:00–2026-12-03 22:00. JWCD H01=11922.00000 MW, H24=14134.00000 MW. W porównaniu z każdym z pięciu wcześniejszych odczytów zmieniły się wszystkie 24 wartości i wszystkie indywidualne publikacje są nowsze. Nie odtworzono pozornego odczytu z pominiętej godziny.

Nowy tests/test_pk5_december3_sixth.py niezależnie od adaptera odtwarza mapy sześciu oryginalnych JSON (koniec okresu PSE minus godzina, Decimal JWCD, indywidualne publikacje), sprawdza metadane HTTP/URL, hashe, rozmiary, daty i cutoff. Weryfikuje pełne listy zmienionych okresów, wybór całego szóstego profilu w każdej z sześciu pozycji przy obu kierunkach wcześniejszych odczytów (12 uporządkowań), odrzucenie starszych jako SUPERSEDED_JWCD_PUBLICATIONS, identyczny JSON CLI --require-selection w obu kierunkach (exit 0, pusty stderr) oraz niezmienność wszystkich dwunastu plików źródłowych. Lokalnie 1 test OK w 0.259 s; pełny CI po publikacji oczekuje, wynik zostanie zachowany w GitHub Actions.

Brak nowego Fix1 dla 03.12 i nowej pary treningowej. Rzeczywiste okna 30/60/90D i wspólny ranking nadal niekompletne. Zachowano pełny oryginalny JSON, ale testy korzystają tylko z JWCD i dowodów czasowych. Nie zmieniano wcześniejszych źródeł i audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 ani harmonogramów.


### 2026-12-01 — siódmy rzeczywisty PK5 dla dostawy 2026-12-03

Zweryfikowano head 6970747599165a08a47049570b9e871e2c1a1719, pełny CI 46712762756 success (823 testy OK) i otwarty PR #2 na oddzielnej gałęzi shadow/tge-parser-validation-20261029. Bezpośrednio przed zapisem head niezmieniony; brak aktywnego CI i równoległych modyfikacji w tym cyklu.

Dodano nową parę plików tests/fixtures/pse_pk5_delivery_2026-12-03_seventh: oryginalną odpowiedź PSE w gzip z mtime=0 oraz capture.json. HTTP 200, dokładny URL filtra business_date=2026-12-03, 24 wiersze, 18704 bajty oryginalnego JSON. Rzeczywiste pobranie: 2026-12-01T19:16:55.528585+00:00–19:17:02.212726+00:00 (20:16–20:17 Europe/Warsaw). SHA-256 690931de3e6552f285a720b75df5153d34736d613e0f1c9014b9b72209e4bc6c; snapshot_id pk5-capture-sha256:6cd508d403788ca9153e7a11d81a4b5013243b0eea7f4f6ac066c1006b088868.

Każdy z 24 okresów ma publication_ts_utc=2026-12-01T19:06:29.108000+00:00. Indywidualne publikacje oraz początek i zakończenie pobrania poprzedzają własny cutoff D-1: 2026-12-02 09:50 Europe/Warsaw (08:50 UTC). Kanoniczne początki UTC obejmują 2026-12-02 23:00–2026-12-03 22:00. JWCD H01=11855.00000 MW, H24=14178.00000 MW. W porównaniu z każdym z sześciu wcześniejszych odczytów zmieniły się wszystkie 24 wartości i wszystkie indywidualne publikacje są nowsze.

Nowy tests/test_pk5_december3_seventh.py niezależnie od adaptera odtwarza mapy siedmiu oryginalnych JSON (koniec okresu PSE minus godzina, Decimal JWCD, indywidualne publikacje), sprawdza metadane HTTP/URL, hashe, rozmiary, daty i cutoff. Weryfikuje pełne listy zmienionych okresów, wybór całego siódmego profilu w każdej z siedmiu pozycji przy obu kierunkach wcześniejszych odczytów (14 uporządkowań), odrzucenie starszych jako SUPERSEDED_JWCD_PUBLICATIONS, identyczny JSON CLI --require-selection w obu kierunkach (exit 0, pusty stderr) oraz niezmienność wszystkich czternastu plików źródłowych. Lokalnie 1 test OK w 0.263 s; pełny CI po publikacji oczekuje, wynik zostanie zachowany w GitHub Actions.

Brak nowego Fix1 dla 03.12 i nowej pary treningowej. Rzeczywiste okna 30/60/90D i wspólny ranking nadal niekompletne. Zachowano pełny oryginalny JSON, ale testy korzystają tylko z JWCD i dowodów czasowych. Nie zmieniano wcześniejszych źródeł i audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 ani harmonogramów.


## 2026-12-01 — ósmy rzeczywisty zapis PK5 dla 2026-12-03

Zweryfikowano head e24c53a428c7fa52b55d379195ec56c70cfef267, checkpoint, PR #2 (otwarty, osobny head) oraz zakończone CI 46724748897: 824 testy OK. Przed zapisem ponownie sprawdzono head i brak aktywnego CI; nie nadpisano cudzych commitów.

Nowy capture: tests/fixtures/pse_pk5_delivery_2026-12-03_eighth/capture.json oraz oryginalny JSON.gz (mtime=0). HTTP 200, dokładny URL PSE z business_date 2026-12-03, 18704 bajty, 24 rekordy. Pobranie 2026-12-01T20:22:34.158877+00:00–20:22:44.794454+00:00 (21:22:34–21:22:44 Europe/Warsaw). SHA-256 surowego JSON: 9636dd02de18f32c59fb64f9a58c1dc1ddc2b5f124843954550ca8fbefe087af. Snapshot: pk5-capture-sha256:b4280877462556f3269272fb2abd99763c3d3d6cb6e06bba06f62ca81383dbdf.

Indywidualne publication_ts_utc: 2026-12-01T20:05:02.236000+00:00 (11 rekordów) i 20:15:11.446000+00:00 (13). Publikacje, początek i koniec pobrania są przed właściwym cutoffem D-1: 2026-12-02 09:50 Europe/Warsaw = 08:50 UTC. H01/H24 JWCD: 11859.00000 / 14125.00000 MW. Wobec kolejnych siedmiu wcześniejszych profili zmieniło się 24/24/24/23/24/24/21 wartości; wszystkie publikacje są nowsze.

Nowy test tests/test_pk5_december3_eighth.py porównuje niezależne mapowanie oryginalnego JSON (koniec okresu PSE minus godzina) z UTC start, Decimal, hash, metadanymi i audytem. Sprawdza wybór całego ósmego profilu we wszystkich 8 pozycjach przy obu kolejnościach wcześniejszych zapisów (16 wariantów), obie kolejności CLI z --require-selection, powody odrzucenia wcześniejszych publikacji i niezmienność 16 plików źródłowych. Lokalnie: 1 test, 0.318 s, OK. Pełne CI zostanie zweryfikowane po publikacji commita.

Brak Fix1 dla 2026-12-03: ten zapis nie dodaje sparowanego dnia treningowego. Raport dziesięciu par i istniejące archiwa pozostają bez zmian; nadal brak pełnych rzeczywistych okien 30/60/90D i wspólnego rankingu. Bez zmian produkcji, JWCD 90D, FROZEN, konfiguracji, wdrożeń, PR #2 i automatyzacji. Nie dopisano fikcyjnych pobrań ani historycznych timestampów.


## 2026-12-01 — dziewiąty rzeczywisty zapis PK5 dla 2026-12-03

Zweryfikowano aktualny head 52f12491d6d2d28b95696afbdcd74a92f97f4349, checkpoint, PR #2 (otwarty, osobny head) oraz zakończone CI 46737298045: 825 testów OK w 196.750 s. Przed zapisem ponownie sprawdzono head i brak aktywnego CI; brak cudzych nowych commitów. Nowy zakres to jedna rzeczywista obserwacja i jeden test regresyjny.

Nowe źródła: tests/fixtures/pse_pk5_delivery_2026-12-03_ninth/capture.json oraz oryginalny JSON.gz (mtime=0). HTTP 200, dokładny URL PSE dla business_date 2026-12-03, 18704 bajty, 24 rekordy. Pobranie 2026-12-01T21:19:08.405660+00:00–21:19:16.273568+00:00, czyli 22:19:08–22:19:16 Europe/Warsaw. SHA-256 oryginalnego JSON: e84f94f8e578b42aaafeeda4634495a1553960ebf1eecd728743c8111a1e1983. Snapshot: pk5-capture-sha256:543f53810bfa13ddb682f6a91fa86f6f13a7524c53510e350b788a98766a1aa4.

Indywidualne publikacje: 2026-12-01T21:07:45.529000+00:00 (23 rekordy) i 21:16:12.786000+00:00 (1 rekord). Wszystkie publication_ts oraz początek i koniec pobrania są przed cutoffem D-1 2026-12-02 09:50 Europe/Warsaw = 08:50 UTC. H01/H24 JWCD nadal 11859.00000 / 14125.00000 MW. Wobec kolejnych ośmiu wcześniejszych profili zmieniło się 24/24/24/23/24/24/21/3 wartości. Niezmienione wartości krańcowe nie oznaczają identycznego profilu: test porównuje pełne listy zmienionych okresów i nowsze publikacje wszystkich 24 rekordów.

Nowy tests/test_pk5_december3_ninth.py niezależnie od adaptera odtwarza mapy oryginalnych JSON (koniec okresu PSE minus godzina, Decimal JWCD, publication_ts), sprawdza metadane, hash, rozmiar, 24 UTC start i cutoff. Weryfikuje wybór całego dziewiątego profilu w każdej z 9 pozycji przy obu kierunkach wcześniejszych zapisów (18 uporządkowań), odrzucenie starszych jako SUPERSEDED_JWCD_PUBLICATIONS, obie kolejności CLI --require-selection (exit 0, identyczny JSON, pusty stderr) oraz niezmienność wszystkich 18 plików źródłowych. Lokalnie 1 test OK w 0.346 s; pełne CI oczekuje po publikacji commita, wynik zostanie zachowany w GitHub Actions.

Brak nowego Fix1 dla 03.12 i nowej pary treningowej. Rzeczywiste okna 30/60/90D i wspólny ranking nadal niekompletne. Oryginalny JSON zachowano, analizy używają tylko JWCD i dowodów czasowych. Nie zmieniano wcześniejszych źródeł i audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 ani harmonogramów. Bez dopisywania fikcyjnych pobrań lub historycznych timestampów.


## 2026-12-01 — dziesiąty rzeczywisty zapis PK5 dla 2026-12-03

Zweryfikowano aktualny head cfc1016b83989800901b86e3d92f7e8cf8dac39a, checkpoint, PR #2 (otwarty, osobny head) oraz zakończone CI 46747743784: 826 testów OK w 182.119 s. Przed zapisem ponownie sprawdzono head i brak aktywnego CI; brak cudzych nowych commitów. Zakres: jedna nowa rzeczywista obserwacja i jeden test regresyjny.

Nowe źródła: tests/fixtures/pse_pk5_delivery_2026-12-03_tenth/capture.json oraz oryginalny JSON.gz (mtime=0). HTTP 200, dokładny URL PSE dla business_date 2026-12-03, 18704 bajty, 24 rekordy. Pobranie 2026-12-01T22:21:00.256403+00:00–22:21:07.547417+00:00, czyli 23:21:00–23:21:07 Europe/Warsaw. SHA-256 oryginalnego JSON: 1d4e234155c99ced07e9291c1d3b49085fcec929de86b80a05ca83969005516c. Snapshot: pk5-capture-sha256:f1fe315119939115ae85b1d1133a841cf44671d27717658b384d884e2d672ca6.

Indywidualne publikacje wszystkich 24 rekordów: 2026-12-01T22:05:42.928000+00:00. Publication_ts oraz początek i koniec pobrania są przed cutoffem D-1 2026-12-02 09:50 Europe/Warsaw = 08:50 UTC. H01/H24 JWCD nadal 11859.00000 / 14125.00000 MW. Wobec kolejnych dziewięciu wcześniejszych profili zmieniło się 24/24/24/23/24/24/23/6/5 wartości. Test porównuje pełne listy zmienionych okresów; same niezmienione krańce nie wystarczają do oceny rewizji. Wszystkie indywidualne publikacje są nowsze.

Nowy tests/test_pk5_december3_tenth.py niezależnie od adaptera odtwarza mapy dziesięciu oryginalnych JSON (koniec okresu PSE minus godzina, Decimal JWCD, publication_ts), sprawdza metadane, hash, rozmiar, 24 UTC start i cutoff. Weryfikuje wybór całego dziesiątego profilu w każdej z 10 pozycji przy obu kierunkach wcześniejszych zapisów (20 uporządkowań), odrzucenie starszych jako SUPERSEDED_JWCD_PUBLICATIONS, obie kolejności CLI --require-selection (exit 0, identyczny JSON, pusty stderr) oraz niezmienność wszystkich 20 plików źródłowych. Lokalnie 1 test OK w 0.343 s; pełne CI oczekuje po publikacji commita, wynik zostanie zachowany w GitHub Actions.

Brak nowego Fix1 dla 03.12 i nowej pary treningowej. Rzeczywiste okna 30/60/90D i wspólny ranking nadal niekompletne. Zachowano oryginalny JSON, analizy używają tylko JWCD i dowodów czasowych. Nie zmieniano wcześniejszych źródeł i audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 ani harmonogramów. Bez dopisywania fikcyjnych pobrań lub historycznych timestampów.


## 2026-12-02 — jedenasty rzeczywisty zapis PK5 dla 2026-12-03

Zweryfikowano aktualny head 174b8e0ddb38e401cd2b54444f5b4fdb6a88e812, checkpoint, PR #2 (otwarty, osobny head) oraz zakończone CI 46758990185: 827 testów OK w 379.439 s. Przed zapisem ponownie sprawdzono head i brak aktywnego CI; brak cudzych nowych commitów. Zakres: jedna nowa rzeczywista obserwacja i jeden test regresyjny.

Nowe źródła: tests/fixtures/pse_pk5_delivery_2026-12-03_eleventh/capture.json oraz oryginalny JSON.gz (mtime=0). HTTP 200, dokładny URL PSE dla business_date 2026-12-03, 18701 bajtów, 24 rekordy. Pobranie 2026-12-01T23:18:23.105405+00:00–23:18:29.623077+00:00, czyli 2026-12-02 00:18:23–00:18:29 Europe/Warsaw. SHA-256 oryginalnego JSON: e5dbccac61fb2d9aa3fbf0702c1864d788dee4b7c4b2d1002915088beae37237. Snapshot: pk5-capture-sha256:5af2b40a652419e1bac80953d60367f66af3ef533c26c8d275dec47f72289364.

Indywidualne publikacje wszystkich 24 rekordów: 2026-12-01T23:15:31.245000+00:00 (2026-12-02 00:15:31 Europe/Warsaw). Publication_ts oraz początek i koniec pobrania są przed cutoffem D-1 2026-12-02 09:50 Europe/Warsaw = 08:50 UTC. H01/H24 JWCD: 11901.00000 / 14127.00000 MW. Wobec każdego z dziesięciu wcześniejszych profili zmieniły się wszystkie 24 wartości; wszystkie indywidualne publikacje są nowsze.

Nowy tests/test_pk5_december3_eleventh.py niezależnie od adaptera odtwarza mapy jedenastu oryginalnych JSON (koniec okresu PSE minus godzina, Decimal JWCD, publication_ts), sprawdza metadane, hash, rozmiar, 24 UTC start i cutoff. Weryfikuje pełne listy zmienionych okresów, wybór całego jedenastego profilu w każdej z 11 pozycji przy obu kierunkach wcześniejszych zapisów (22 uporządkowania), odrzucenie starszych jako SUPERSEDED_JWCD_PUBLICATIONS, obie kolejności CLI --require-selection (exit 0, identyczny JSON, pusty stderr) oraz niezmienność wszystkich 22 plików źródłowych. Lokalnie 1 test OK w 0.395 s; pełne CI oczekuje po publikacji commita, wynik zostanie zachowany w GitHub Actions.

Brak nowego Fix1 dla 03.12 i nowej pary treningowej. Rzeczywiste okna 30/60/90D i wspólny ranking nadal niekompletne. Zachowano oryginalny JSON, analizy używają tylko JWCD i dowodów czasowych. Nie zmieniano wcześniejszych źródeł i audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 ani harmonogramów. Bez dopisywania fikcyjnych pobrań lub historycznych timestampów.


## 2026-12-02 — dwunasty rzeczywisty zapis PK5 dla 2026-12-03

Zweryfikowano aktualny head e610e7aaa85c099e2dd8b63c03725b0010e0feff, checkpoint, PR #2 (otwarty, osobny head) oraz zakończone CI 46768662881: 828 testów OK w 209.658 s. Przed zapisem ponownie sprawdzono head i brak aktywnego CI; brak cudzych nowych commitów. Zakres: jedna nowa rzeczywista obserwacja i jeden test regresyjny.

Nowe źródła: tests/fixtures/pse_pk5_delivery_2026-12-03_twelfth/capture.json oraz oryginalny JSON.gz (mtime=0). HTTP 200, dokładny URL PSE dla business_date 2026-12-03, 18701 bajtów, 24 rekordy. Pobranie 2026-12-02T00:12:18.186510+00:00–00:12:25.263880+00:00, czyli 01:12:18–01:12:25 Europe/Warsaw. SHA-256 oryginalnego JSON: 6d21a89ca67ffa08d3e8d21f450383aa9ae554485ba08abd16aacdf6ee0911e0. Snapshot: pk5-capture-sha256:e6159f2dbf3853da1af26ca7ad8ec28d175d2090499e6e6f7b4624fcac3016fa.

Indywidualne publikacje wszystkich 24 rekordów: 2026-12-02T00:06:57.135000+00:00 (01:06:57 Europe/Warsaw). Publication_ts oraz początek i koniec pobrania są przed cutoffem D-1 2026-12-02 09:50 Europe/Warsaw = 08:50 UTC. H01/H24 JWCD: 11923.00000 / 14136.00000 MW. Wobec każdego z jedenastu wcześniejszych profili zmieniły się wszystkie 24 wartości; wszystkie indywidualne publikacje są nowsze.

Nowy tests/test_pk5_december3_twelfth.py niezależnie od adaptera odtwarza mapy dwunastu oryginalnych JSON (koniec okresu PSE minus godzina, Decimal JWCD, publication_ts), sprawdza metadane, hash, rozmiar, 24 UTC start i cutoff. Weryfikuje pełne listy zmienionych okresów, wybór całego dwunastego profilu w każdej z 12 pozycji przy obu kierunkach wcześniejszych zapisów (24 uporządkowania), odrzucenie starszych jako SUPERSEDED_JWCD_PUBLICATIONS, obie kolejności CLI --require-selection (exit 0, identyczny JSON, pusty stderr) oraz niezmienność wszystkich 24 plików źródłowych. Lokalnie 1 test OK w 0.452 s; pełne CI oczekuje po publikacji commita, wynik zostanie zachowany w GitHub Actions.

Brak nowego Fix1 dla 03.12 i nowej pary treningowej. Rzeczywiste okna 30/60/90D i wspólny ranking nadal niekompletne. Zachowano oryginalny JSON, analizy używają tylko JWCD i dowodów czasowych. Nie zmieniano wcześniejszych źródeł i audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 ani harmonogramów. Bez dopisywania fikcyjnych pobrań lub historycznych timestampów.


## 2026-12-02 — trzynasty rzeczywisty zapis PK5 dla 2026-12-03

Zweryfikowano aktualny head fa4f4e3da0982bc1e706853ea145812e457e8c88, checkpoint, PR #2 (otwarty, osobny head) oraz zakończone CI 46776990366: 829 testów OK w 362.331 s. Przed zapisem ponownie sprawdzono head i brak aktywnego CI; brak cudzych nowych commitów. Zakres: jedna nowa rzeczywista obserwacja i jeden test regresyjny.

Nowe źródła: tests/fixtures/pse_pk5_delivery_2026-12-03_thirteenth/capture.json oraz oryginalny JSON.gz (mtime=0). HTTP 200, dokładny URL PSE dla business_date 2026-12-03, 18701 bajtów, 24 rekordy. Pobranie 2026-12-02T01:17:08.486691+00:00–01:17:15.602298+00:00, czyli 02:17:08–02:17:15 Europe/Warsaw. SHA-256 oryginalnego JSON: def67aba5db652be6636e054ce10fc1883ad57288db35414bfb915e08e4e514b. Snapshot: pk5-capture-sha256:8ba794b3d867abc1ab4c1bfd24a70fe31afe771a43c976a7090daceed364df55.

Indywidualne publikacje: 2026-12-02T01:05:47.294000+00:00 (10 rekordów) i 01:15:03.247000+00:00 (14 rekordów). Publication_ts oraz początek i koniec pobrania są przed cutoffem D-1 2026-12-02 09:50 Europe/Warsaw = 08:50 UTC. H01/H24 JWCD: 11878.00000 / 14019.00000 MW. Wobec każdego z dwunastu wcześniejszych profili zmieniły się wszystkie 24 wartości; wszystkie indywidualne publikacje są nowsze.

Nowy tests/test_pk5_december3_thirteenth.py niezależnie od adaptera odtwarza mapy trzynastu oryginalnych JSON (koniec okresu PSE minus godzina, Decimal JWCD, publication_ts), sprawdza metadane, hash, rozmiar, 24 UTC start i cutoff. Weryfikuje pełne listy zmienionych okresów, wybór całego trzynastego profilu w każdej z 13 pozycji przy obu kierunkach wcześniejszych zapisów (26 uporządkowań), odrzucenie starszych jako SUPERSEDED_JWCD_PUBLICATIONS, obie kolejności CLI --require-selection (exit 0, identyczny JSON, pusty stderr) oraz niezmienność wszystkich 26 plików źródłowych. Lokalnie 1 test OK w 0.542 s; pełne CI oczekuje po publikacji commita, wynik zostanie zachowany w GitHub Actions.

Brak nowego Fix1 dla 03.12 i nowej pary treningowej. Rzeczywiste okna 30/60/90D i wspólny ranking nadal niekompletne. Zachowano oryginalny JSON, analizy używają tylko JWCD i dowodów czasowych. Nie zmieniano wcześniejszych źródeł i audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 ani harmonogramów. Bez dopisywania fikcyjnych pobrań lub historycznych timestampów.


## 2026-12-02 — czternasty rzeczywisty zapis PK5 dla 2026-12-03

Zweryfikowano aktualny head d7fc795ab2502c29ad1b1e7b9e73f0c230f396fc, checkpoint, PR #2 (otwarty, osobny head) oraz zakończone CI 46786146310: 830 testów OK w 266.744 s. Przed zapisem ponownie sprawdzono head i brak aktywnego CI; brak cudzych nowych commitów. Zakres: jedna nowa rzeczywista obserwacja i jeden test regresyjny.

Nowe źródła: tests/fixtures/pse_pk5_delivery_2026-12-03_fourteenth/capture.json oraz oryginalny JSON.gz (mtime=0). HTTP 200, dokładny URL PSE dla business_date 2026-12-03, 18701 bajtów, 24 rekordy. Pobranie 2026-12-02T02:18:23.589105+00:00–02:18:29.147124+00:00, czyli 03:18:23–03:18:29 Europe/Warsaw. SHA-256 oryginalnego JSON: b91670f16836509ee4e5aaeefbd770637108f0c0fc9981948b17aed1cd6a38c5. Snapshot: pk5-capture-sha256:0fa554f791e444f087f87f36c1c39b1bbccf9e6c4ced30be819840a0b0cae778.

Indywidualne publikacje: 2026-12-02T02:06:32.641000+00:00 (10 rekordów) i 02:15:27.021000+00:00 (14 rekordów). Publication_ts oraz początek i koniec pobrania są przed cutoffem D-1 2026-12-02 09:50 Europe/Warsaw = 08:50 UTC. H01/H24 JWCD: 11876.00000 / 14010.00000 MW. Wobec każdego z pierwszych dwunastu profili zmieniły się wszystkie 24 wartości, wobec trzynastego 11 wartości; wszystkie indywidualne publikacje są nowsze.

Nowy tests/test_pk5_december3_fourteenth.py niezależnie od adaptera odtwarza mapy czternastu oryginalnych JSON (koniec okresu PSE minus godzina, Decimal JWCD, publication_ts), sprawdza metadane, hash, rozmiar, 24 UTC start i cutoff. Weryfikuje pełne listy zmienionych okresów, wybór całego czternastego profilu w każdej z 14 pozycji przy obu kierunkach wcześniejszych zapisów (28 uporządkowań), odrzucenie starszych jako SUPERSEDED_JWCD_PUBLICATIONS, obie kolejności CLI --require-selection (exit 0, identyczny JSON, pusty stderr) oraz niezmienność wszystkich 28 plików źródłowych. Lokalnie 1 test OK w 0.607 s; pełne CI oczekuje po publikacji commita, wynik zostanie zachowany w GitHub Actions.

Brak nowego Fix1 dla 03.12 i nowej pary treningowej. Rzeczywiste okna 30/60/90D i wspólny ranking nadal niekompletne. Zachowano oryginalny JSON, analizy używają tylko JWCD i dowodów czasowych. Nie zmieniano wcześniejszych źródeł i audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 ani harmonogramów. Bez dopisywania fikcyjnych pobrań lub historycznych timestampów.


## 2026-12-02 — piętnasty rzeczywisty zapis PK5 dla 2026-12-03

Zweryfikowano aktualny head 9d3349df7e5d463469665d44792b19bbe914331b, checkpoint, PR #2 (otwarty, osobny head) oraz zakończone CI 46794179360: 831 testów OK w 268.918 s. Przed zapisem ponownie sprawdzono head i brak aktywnego CI; brak cudzych nowych commitów. Zakres: jedna nowa rzeczywista obserwacja i jeden test regresyjny.

Nowe źródła: tests/fixtures/pse_pk5_delivery_2026-12-03_fifteenth/capture.json oraz oryginalny JSON.gz (mtime=0). HTTP 200, dokładny URL PSE dla business_date 2026-12-03, 18701 bajtów, 24 rekordy. Pobranie 2026-12-02T03:19:21.276385+00:00–03:19:27.598845+00:00, czyli 04:19:21–04:19:27 Europe/Warsaw. SHA-256 oryginalnego JSON: 8ead95f1cb9ae5e206ef9cc119c58ce0b2f80aa80b6c5f2d1342cffda46f5dc5. Snapshot: pk5-capture-sha256:bd218976ca113e8c36c29ce5e77f4a49176bcdf6f47364614741ce11ead99470.

Indywidualne publikacje wszystkich 24 rekordów: 2026-12-02T03:05:47.338000+00:00. Publication_ts oraz początek i koniec pobrania są przed cutoffem D-1 2026-12-02 09:50 Europe/Warsaw = 08:50 UTC. H01/H24 JWCD: 11837.00000 / 14010.00000 MW. Wobec każdego z pierwszych dwunastu profili zmieniły się wszystkie 24 wartości, wobec trzynastego 22, wobec czternastego 20 wartości; wszystkie indywidualne publikacje są nowsze.

Nowy tests/test_pk5_december3_fifteenth.py niezależnie od adaptera odtwarza mapy piętnastu oryginalnych JSON (koniec okresu PSE minus godzina, Decimal JWCD, publication_ts), sprawdza metadane, hash, rozmiar, 24 UTC start i cutoff. Weryfikuje pełne listy zmienionych okresów, wybór całego piętnastego profilu w każdej z 15 pozycji przy obu kierunkach wcześniejszych zapisów (30 uporządkowań), odrzucenie starszych jako SUPERSEDED_JWCD_PUBLICATIONS, obie kolejności CLI --require-selection (exit 0, identyczny JSON, pusty stderr) oraz niezmienność wszystkich 30 plików źródłowych. Lokalnie 1 test OK w 0.668 s; pełne CI oczekuje po publikacji commita, wynik zostanie zachowany w GitHub Actions.

Brak nowego Fix1 dla 03.12 i nowej pary treningowej. Rzeczywiste okna 30/60/90D i wspólny ranking nadal niekompletne. Zachowano oryginalny JSON, analizy używają tylko JWCD i dowodów czasowych. Nie zmieniano wcześniejszych źródeł i audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 ani harmonogramów. Bez dopisywania fikcyjnych pobrań lub historycznych timestampów.


## 2026-12-02 — szesnasty rzeczywisty zapis PK5 dla 2026-12-03

Zweryfikowano aktualny head e89ba5c5df7a602078914871d7df1f263244d59b, checkpoint, PR #2 (otwarty, osobny head) oraz zakończone CI 46801866906: 832 testy OK w 202.956 s. Przed zapisem ponownie sprawdzono head i brak aktywnego CI; brak cudzych nowych commitów. Zakres: jedna nowa rzeczywista obserwacja i jeden test regresyjny.

Nowe źródła: tests/fixtures/pse_pk5_delivery_2026-12-03_sixteenth/capture.json oraz oryginalny JSON.gz (mtime=0). HTTP 200, dokładny URL PSE dla business_date 2026-12-03, 18701 bajtów, 24 rekordy. Pobranie 2026-12-02T04:19:25.930415+00:00–04:19:32.584562+00:00, czyli 05:19:25–05:19:32 Europe/Warsaw. SHA-256 oryginalnego JSON: b9f9fae13db7b43f32f27799bf31eb4cbdd87b189ba928212179f32634a7adb6. Snapshot: pk5-capture-sha256:a9d778d31b364d5f687b83421e527de72d8147834b1dee4d2934cc8119a351ba.

Indywidualne publikacje wszystkich 24 rekordów: 2026-12-02T04:05:57.396000+00:00. Publication_ts oraz początek i koniec pobrania są przed cutoffem D-1 2026-12-02 09:50 Europe/Warsaw = 08:50 UTC. H01/H24 JWCD: 11838.00000 / 14011.00000 MW. Wobec każdego z pierwszych trzynastu profili zmieniły się wszystkie 24 wartości, wobec czternastego 23, wobec piętnastego 18 wartości; wszystkie indywidualne publikacje są nowsze.

Nowy tests/test_pk5_december3_sixteenth.py niezależnie od adaptera odtwarza mapy szesnastu oryginalnych JSON (koniec okresu PSE minus godzina, Decimal JWCD, publication_ts), sprawdza metadane, hash, rozmiar, 24 UTC start i cutoff. Weryfikuje pełne listy zmienionych okresów, wybór całego szesnastego profilu w każdej z 16 pozycji przy obu kierunkach wcześniejszych zapisów (32 uporządkowania), odrzucenie starszych jako SUPERSEDED_JWCD_PUBLICATIONS, obie kolejności CLI --require-selection (exit 0, identyczny JSON, pusty stderr) oraz niezmienność wszystkich 32 plików źródłowych. Lokalnie 1 test OK w 0.644 s; pełne CI oczekuje po publikacji commita, wynik zostanie zachowany w GitHub Actions.

Brak nowego Fix1 dla 03.12 i nowej pary treningowej. Rzeczywiste okna 30/60/90D i wspólny ranking nadal niekompletne. Zachowano oryginalny JSON, analizy używają tylko JWCD i dowodów czasowych. Nie zmieniano wcześniejszych źródeł i audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 ani harmonogramów. Bez dopisywania fikcyjnych pobrań lub historycznych timestampów.


## 2026-12-02 — siedemnasty rzeczywisty zapis PK5 dla 2026-12-03

Zweryfikowano aktualny head 2ca5ce9996ec088bb5b85793855e2593a0af4d77, checkpoint, PR #2 (otwarty, osobny head) oraz zakończone CI 46809177882: 833 testy OK w 347.351 s. Przed zapisem ponownie sprawdzono head i brak aktywnego CI; brak cudzych nowych commitów. Zakres: jedna nowa rzeczywista obserwacja i jeden test regresyjny.

Nowe źródła: tests/fixtures/pse_pk5_delivery_2026-12-03_seventeenth/capture.json oraz oryginalny JSON.gz (mtime=0). HTTP 200, dokładny URL PSE dla business_date 2026-12-03, 18701 bajtów, 24 rekordy. Pobranie 2026-12-02T05:19:27.279657+00:00–05:19:33.747681+00:00, czyli 06:19:27–06:19:33 Europe/Warsaw. SHA-256 oryginalnego JSON: 6a7ff562ce117899e9dfbb5b5a3ef4b87b068f8968e7cc1673e1002170a0cda8. Snapshot: pk5-capture-sha256:4f4e8f9b572bffad0c41550c94efbda10d71ed45918ec1d413bfe95eac4afc35.

Indywidualne publikacje wszystkich 24 rekordów: 2026-12-02T05:15:41.477000+00:00. Publication_ts oraz początek i koniec pobrania są przed cutoffem D-1 2026-12-02 09:50 Europe/Warsaw = 08:50 UTC. H01/H24 JWCD: 11838.00000 / 14029.00000 MW. Wobec każdego z pierwszych piętnastu profili zmieniły się wszystkie 24 wartości, wobec szesnastego 23 wartości; wszystkie indywidualne publikacje są nowsze.

Nowy tests/test_pk5_december3_seventeenth.py niezależnie od adaptera odtwarza mapy siedemnastu oryginalnych JSON (koniec okresu PSE minus godzina, Decimal JWCD, publication_ts), sprawdza metadane, hash, rozmiar, 24 UTC start i cutoff. Weryfikuje pełne listy zmienionych okresów, wybór całego siedemnastego profilu w każdej z 17 pozycji przy obu kierunkach wcześniejszych zapisów (34 uporządkowania), odrzucenie starszych jako SUPERSEDED_JWCD_PUBLICATIONS, obie kolejności CLI --require-selection (exit 0, identyczny JSON, pusty stderr) oraz niezmienność wszystkich 34 plików źródłowych. Lokalnie 1 test OK w 0.782 s; pełne CI oczekuje po publikacji commita, wynik zostanie zachowany w GitHub Actions.

Brak nowego Fix1 dla 03.12 i nowej pary treningowej. Rzeczywiste okna 30/60/90D i wspólny ranking nadal niekompletne. Zachowano oryginalny JSON, analizy używają tylko JWCD i dowodów czasowych. Nie zmieniano wcześniejszych źródeł i audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 ani harmonogramów. Bez dopisywania fikcyjnych pobrań lub historycznych timestampów.


## 2026-12-02 — osiemnasty rzeczywisty zapis PK5 dla 2026-12-03

Zweryfikowano aktualny head 840f520dbbe8a975431b49d00796c3b6e8cfd40e, checkpoint, PR #2 (otwarty, osobny head) oraz zakończone CI 46816427003: 834 testy OK w 300.579 s. Przed zapisem ponownie sprawdzono head i brak aktywnego CI; brak cudzych nowych commitów. Zakres: jedna nowa rzeczywista obserwacja i jeden test regresyjny.

Nowe źródła: tests/fixtures/pse_pk5_delivery_2026-12-03_eighteenth/capture.json oraz oryginalny JSON.gz (mtime=0). HTTP 200, dokładny URL PSE dla business_date 2026-12-03, 18703 bajty, 24 rekordy. Pobranie 2026-12-02T06:17:35.993707+00:00–06:17:42.626221+00:00, czyli 07:17:35–07:17:42 Europe/Warsaw. SHA-256 oryginalnego JSON: 20591fd9503f6a91f312dfbf550c1995c8097693b2a59cc2cbdd1acf3482062b. Snapshot: pk5-capture-sha256:78a598ccf8e2ccc602e169eba2f758cb1e15fbf8af99fa76ee2323acd2546c09.

Indywidualne publikacje wszystkich 24 rekordów: 2026-12-02T06:16:32.531000+00:00. Publication_ts oraz początek i koniec pobrania są przed cutoffem D-1 2026-12-02 09:50 Europe/Warsaw = 08:50 UTC. H01/H24 JWCD: 11837.00000 / 14216.00000 MW. Wobec kolejnych siedemnastu wcześniejszych profili zmieniło się 24/24/24/23/24/24/24/24/24/24/24/24/24/24/23/24/24 wartości; wszystkie indywidualne publikacje są nowsze.

Nowy tests/test_pk5_december3_eighteenth.py niezależnie od adaptera odtwarza mapy osiemnastu oryginalnych JSON (koniec okresu PSE minus godzina, Decimal JWCD, publication_ts), sprawdza metadane, hash, rozmiar, 24 UTC start i cutoff. Weryfikuje pełne listy zmienionych okresów, wybór całego osiemnastego profilu w każdej z 18 pozycji przy obu kierunkach wcześniejszych zapisów (36 uporządkowań), odrzucenie starszych jako SUPERSEDED_JWCD_PUBLICATIONS, obie kolejności CLI --require-selection (exit 0, identyczny JSON, pusty stderr) oraz niezmienność wszystkich 36 plików źródłowych. Lokalnie 1 test OK w 0.828 s; pełne CI oczekuje po publikacji commita, wynik zostanie zachowany w GitHub Actions.

Brak nowego Fix1 dla 03.12 i nowej pary treningowej. Rzeczywiste okna 30/60/90D i wspólny ranking nadal niekompletne. Zachowano oryginalny JSON, analizy używają tylko JWCD i dowodów czasowych. Nie zmieniano wcześniejszych źródeł i audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 ani harmonogramów. Bez dopisywania fikcyjnych pobrań lub historycznych timestampów.


## 2026-12-02 — dziewiętnasty rzeczywisty zapis PK5 dla 2026-12-03

Zweryfikowano aktualny head f1fa5808d8792d2e4e208fbae3d4060006537648, checkpoint, PR #2 (otwarty, osobny head) oraz zakończone CI 46823688102: 835 testów OK w 298.279 s. Przed zapisem ponownie sprawdzono head i brak aktywnego CI; brak cudzych nowych commitów. Zakres: jedna nowa rzeczywista obserwacja i jeden test regresyjny.

Nowe źródła: tests/fixtures/pse_pk5_delivery_2026-12-03_nineteenth/capture.json oraz oryginalny JSON.gz (mtime=0). HTTP 200, dokładny URL PSE dla business_date 2026-12-03, 18703 bajty, 24 rekordy. Pobranie 2026-12-02T07:14:03.458529+00:00–07:14:11.098489+00:00, czyli 08:14:03–08:14:11 Europe/Warsaw. SHA-256 oryginalnego JSON: 247190056c02f98a40f2c2e14e22ce748507834a66f9e7536868ca0ceb53a847. Snapshot: pk5-capture-sha256:c379bcb71ca5ca1c7aefb0d1cbf8ae0b72638aeaabe1cf67aded3d8cbcf43b0f.

Indywidualne publikacje wszystkich 24 rekordów: 2026-12-02T07:06:28.217000+00:00. Publication_ts oraz początek i koniec pobrania są przed cutoffem D-1 2026-12-02 09:50 Europe/Warsaw = 08:50 UTC. H01/H24 JWCD: 11837.00000 / 14319.00000 MW. Wobec kolejnych osiemnastu wcześniejszych profili zmieniło się 24/24/24/24/24/24/24/24/24/24/24/23/24/24/23/24/24/23 wartości; wszystkie indywidualne publikacje są nowsze.

Nowy tests/test_pk5_december3_nineteenth.py niezależnie od adaptera odtwarza mapy dziewiętnastu oryginalnych JSON (koniec okresu PSE minus godzina, Decimal JWCD, publication_ts), sprawdza metadane, hash, rozmiar, 24 UTC start i cutoff. Weryfikuje pełne listy zmienionych okresów, wybór całego dziewiętnastego profilu w każdej z 19 pozycji przy obu kierunkach wcześniejszych zapisów (38 uporządkowań), odrzucenie starszych jako SUPERSEDED_JWCD_PUBLICATIONS, obie kolejności CLI --require-selection (exit 0, identyczny JSON, pusty stderr) oraz niezmienność wszystkich 38 plików źródłowych. Lokalnie 1 test OK w 0.916 s; pełne CI oczekuje po publikacji commita, wynik zostanie zachowany w GitHub Actions.

Brak nowego Fix1 dla 03.12 i nowej pary treningowej. Rzeczywiste okna 30/60/90D i wspólny ranking nadal niekompletne. Zachowano oryginalny JSON, analizy używają tylko JWCD i dowodów czasowych. Nie zmieniano wcześniejszych źródeł i audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 ani harmonogramów. Bez dopisywania fikcyjnych pobrań lub historycznych timestampów.


## 2026-12-02 — dwudziesty rzeczywisty zapis PK5 dla 2026-12-03

Zweryfikowano aktualny head d36ca20a00d5096e877096b65449663e65b42105, checkpoint, PR #2 (otwarty, osobny head) oraz zakończone CI 46831151156: 836 testów OK w 210.042 s. Przed zapisem ponownie sprawdzono head i brak aktywnego CI; brak cudzych nowych commitów. Zakres: jedna nowa rzeczywista obserwacja i jeden test regresyjny.

Nowe źródła: tests/fixtures/pse_pk5_delivery_2026-12-03_twentieth/capture.json oraz oryginalny JSON.gz (mtime=0). HTTP 200, dokładny URL PSE dla business_date 2026-12-03, 18705 bajtów, 24 rekordy. Pobranie 2026-12-02T08:21:14.426545+00:00–08:21:20.030450+00:00, czyli 09:21:14–09:21:20 Europe/Warsaw. SHA-256 oryginalnego JSON: 30f0832b5a7efbb766045b7e779f39192697174c8db0564ed8c99eac285705d6. Snapshot: pk5-capture-sha256:05a9c755afacf14f7e9ddc1622ad2c1c828cd946e934b0ab56af93823fff79bb.

Indywidualne publikacje wszystkich 24 rekordów: 2026-12-02T08:05:41.216000+00:00. Publication_ts oraz początek i koniec pobrania są przed cutoffem D-1 2026-12-02 09:50 Europe/Warsaw = 08:50 UTC. H01/H24 JWCD: 11684.00000 / 14437.00000 MW. Wobec każdego z dziewiętnastu wcześniejszych profili zmieniły się wszystkie 24 wartości; wszystkie indywidualne publikacje są nowsze.

Nowy tests/test_pk5_december3_twentieth.py niezależnie od adaptera odtwarza mapy dwudziestu oryginalnych JSON (koniec okresu PSE minus godzina, Decimal JWCD, publication_ts), sprawdza metadane, hash, rozmiar, 24 UTC start i cutoff. Weryfikuje pełne listy zmienionych okresów, wybór całego dwudziestego profilu w każdej z 20 pozycji przy obu kierunkach wcześniejszych zapisów (40 uporządkowań), odrzucenie starszych jako SUPERSEDED_JWCD_PUBLICATIONS, obie kolejności CLI --require-selection (exit 0, identyczny JSON, pusty stderr) oraz niezmienność wszystkich 40 plików źródłowych. Lokalnie 1 test OK w 0.989 s; pełne CI oczekuje po publikacji commita, wynik zostanie zachowany w GitHub Actions.

Brak nowego Fix1 dla 03.12 i nowej pary treningowej. Rzeczywiste okna 30/60/90D i wspólny ranking nadal niekompletne. Zachowano oryginalny JSON, analizy używają tylko JWCD i dowodów czasowych. Nie zmieniano wcześniejszych źródeł i audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 ani harmonogramów. Bez dopisywania fikcyjnych pobrań lub historycznych timestampów.


## 2026-12-02 — pierwszy rzeczywisty zapis PK5 dla 2026-12-04

Zweryfikowano aktualny head fe826bb53a35e4911fb74447e41fecbb6e0ac95e, checkpoint, PR #2 (otwarty, osobny head) oraz zakończone CI 46840689685: 837 testów OK w 282.477 s. Przed zapisem ponownie sprawdzono head i brak aktywnego CI; brak cudzych nowych commitów. Zakres: jedna nowa rzeczywista obserwacja dla następnego dnia dostawy i jeden test regresyjny.

Nowe źródła: tests/fixtures/pse_pk5_delivery_2026-12-04/capture.json oraz oryginalny JSON.gz (mtime=0). HTTP 200, dokładny URL PSE dla business_date 2026-12-04, 18696 bajtów, 24 rekordy. Pobranie 2026-12-02T09:19:21.983590+00:00–09:19:28.824160+00:00, czyli 10:19:21–10:19:28 Europe/Warsaw. SHA-256 oryginalnego JSON: 29aa2faf74674827a3f9457a74975a39658e3881f54b8cd4bfd1518a2384172a. Snapshot: pk5-capture-sha256:59f6b03672a32637dcd07962c1dc62f746a70bad8e5c0fded1f46b10ac79113b.

Indywidualne publikacje wszystkich 24 rekordów: 2026-12-02T09:15:17.445000+00:00. Publication_ts oraz początek i koniec pobrania są przed WŁAŚCIWYM cutoffem D-1 dla dostawy 04.12: 2026-12-03 09:50 Europe/Warsaw = 08:50 UTC. Nie są dostępne przed cutoffem dostawy 03.12 i nie zostały tak oznaczone ani przypisane do wcześniejszego dnia. H01/H24 JWCD: 14265.00000 / 14569.00000 MW. UTC start obejmuje 2026-12-03 23:00–2026-12-04 22:00.

Nowy tests/test_pk5_december4_sources.py niezależnie od adaptera odtwarza mapę oryginalnego JSON (koniec okresu PSE minus godzina, Decimal JWCD, publication_ts), sprawdza metadane HTTP/URL, hash, rozmiar, 24 UTC start, datę dostawy i cutoff. Weryfikuje tożsamość wybranego profilu, brak odrzuconych odczytów, różnice rewizji równe zero, CLI --require-selection (exit 0, identyczny JSON, pusty stderr) oraz niezmienność obu plików źródłowych. Lokalnie 1 test OK w 0.073 s; pełne CI oczekuje po publikacji commita, wynik zostanie zachowany w GitHub Actions.

Brak nowego Fix1 dla 03.12/04.12 i nowej pary treningowej. Rzeczywiste okna 30/60/90D i wspólny ranking nadal niekompletne. Zachowano oryginalny JSON, analizy używają tylko JWCD i dowodów czasowych. Nie zmieniano wcześniejszych źródeł i audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 ani harmonogramów. Bez dopisywania fikcyjnych pobrań lub historycznych timestampów.


## 2026-12-02 — rzeczywiste Fix1 dla dostawy 2026-12-03 i połączenie z 20 PK5

Zweryfikowano aktualny head 88371a969f2d77e723fa9c512a0ecdabf1127d6d, checkpoint, PR #2 (otwarty, osobny head) oraz zakończone CI 46850042773: 838 testów OK w 211.472 s. Przed zapisem ponownie sprawdzono head i brak aktywnego CI; brak cudzych nowych commitów. Ograniczony zakres: jeden nowy rzeczywisty dzień Fix1, trzy testy parsera/połączenia/walk-forward.

Nowy pakiet tests/fixtures/tge_delivery_2026-12-03/: manifest.json, oryginalny HTML.gz (gzip mtime=0) i CSV z niezależnego lxml XPath z TEGO SAMEGO oficjalnego HTML, nie niezależny eksport urzędowy. Sesja 2026-12-02, URL https://tge.pl/energia-elektryczna-rdn?dateShow=02-12-2026, HTTP 200, 24 godziny. Pobranie 2026-12-02T10:12:54.320580+00:00–10:13:02.800727+00:00, czyli 11:12:54–11:13:02 Europe/Warsaw. Surowy HTML 282829 bajtów, SHA-256 b3fae8618d936e185fa713fba6f9decff9c727478c7239b93229935cce02b716. CSV SHA-256 0f271789f6dddeb39187c58197ff62d53dd377be5f4665ab66d51041dd2993f1. H01/H24 Fix1: 921.01 / 1131.46 PLN/MWh.

Nowy tests/test_tge_december3_sources.py (3 testy) sprawdza dokładny URL sesji, HTTP, hashe, rozmiar, rzeczywiste czasy, zgodność parsera z XPath i CSV, 24 UTC start od 2026-12-02 23:00 do 2026-12-03 22:00. Połączenie z DWUDZIESTOMA wcześniejszymi rzeczywistymi profilami PK5 wybiera cały profil twentieth, H01/H24 JWCD 11684.00000 / 14437.00000 MW. Weryfikuje pełną odwrotną kolejność i 40 pozycji najnowszego profilu (20 pozycji przy obu kierunkach wcześniejszych odczytów), odrzucenie 19 starszych jako SUPERSEDED_JWCD_PUBLICATIONS, niezmienność wszystkich 43 plików źródłowych i publication_ts <= retrieved_at <= retrieval_completed_at <= cutoff 2026-12-02 09:50 Europe/Warsaw dla KAŻDEGO okresu PK5.

actual_available_at nowego Fix1 odpowiada rzeczywistemu końcowi pobrania 10:13:02.800727 UTC, po cutoffie własnego dnia dostawy. Nie przypisano wcześniejszej publikacji ani dostępności. Test pojedynczej nowej pary (przy evaluated_at koniec pobrania minus 1 mikrosekunda i dokładnie na granicy) potwierdza brak pełnej historii treningowej, zero wspólnych dni/okresów i pusty ranking. Lokalnie 3 testy OK w 2.557 s; pełne CI oczekuje po publikacji commita, wynik zostanie zachowany w GitHub Actions.

Dostawa 03.12 ma teraz rzeczywiste źródła Fix1 i PK5. Wcześniejszy raport dziesięciu par pozostaje niezmieniony; aktualizacja zbiorczego audytu i scoring tej nowej pary są kolejnymi ograniczonymi krokami. Nadal brak pełnych rzeczywistych okien 30/60/90D i wspólnego rankingu. Bez zmian wcześniejszych źródeł i audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 i harmonogramów. Bez dopisywania fikcyjnych pobrań lub historycznych timestampów.


## 2026-12-02 — kontrola scoringu i kwarantanny rzeczywistej pary 2026-12-03

Zweryfikowano aktualny head b10f99a27b4e7cdcee880e0a963ff50cfb7fa666, checkpoint, PR #2 (otwarty, osobny head) oraz zakończone CI 46859128092: 841 testów OK w 283.530 s. Przed zapisem ponownie sprawdzono head i brak aktywnego CI; brak cudzych nowych commitów. Ograniczony zakres: jeden nowy plik tests/test_tge_december3_scores.py z trzema testami.

Kontrola korzysta z zachowanych rzeczywistych Fix1 dla dostawy 03.12 i najnowszego dopuszczonego profilu PK5 twentieth, bez modyfikacji źródeł. Forecast w teście to STAŁA SYNTETYCZNA kontrola JWCD/20, nie wytrenowana ani wydana prognoza i nie ocena jakości modelu. Niezależny oracle Fraction łączy etykiety oryginalnego PSE z CSV Fix1; MAE 1188.857083333333 PLN/MWh, bias -1188.857083333333 PLN/MWh, MAPE 55.005582285004%, WAPE 60.070440089502%, 24 okresy, 24 niezerowe ceny rzeczywiste. Test porównuje każdą metrykę po kwantyzacji 1e-12 i niezmienność pięciu plików źródłowych.

Pierwszy test PostgreSQL (wyłącznie FIX1_SHADOW_TEST_DSN, istniejące zabezpieczenie lokalnego hosta i nazwy bazy fix1_shadow_test) wymaga INSERT archiwum, dwóch REPLAY bez zmian cen/partii/kwarantanny, odrzucenia scoringu na rzeczywistym actual_available_at minus 1 mikrosekunda, INSERT dokładnie na granicy dostępności oraz jednego identycznego wyniku po REPLAY z reference_csv i bez niego. Istniejący wynik nie może ominąć wcześniejszej niedostępności rzeczywistych cen.

Drugi test PostgreSQL tworzy lokalnie jawny konflikt tylko H01: 921.01 -> 922.01 PLN/MWh (HTML 921,01 -> 922,01) z pasującym CSV i hashem. To sztuczne uszkodzenie testowe, nie nowa obserwacja TGE. Wymaga QUARANTINE bez nadpisania cen i scoringu, dwóch partii i jednego wpisu kwarantanny, trwałej blokady dalszego importu/scoringu dnia również dla starego i nowego forecast_id, z CSV lub bez niego, oraz niezmienności czterech tabel przy ponownych żądaniach.

Lokalnie unittest: 3 testy w 0.026 s, 1 OK i 2 pominięte z powodu braku FIX1_SHADOW_TEST_DSN. Osobno potwierdzono poprawne prepare_batch syntetycznego konfliktu i zmianę dokładnie jednego okresu H01. Integracje PostgreSQL będą zweryfikowane przez istniejące CI z izolowanym PostgreSQL 16; pełne CI oczekuje po publikacji commita, wynik zostanie zachowany w GitHub Actions. Nie używano sekretów produkcyjnych.

Nie zwiększono zbioru danych źródłowych ani liczby par w starym raporcie. Zbiorczy audyt nowej pary pozostaje kolejnym ograniczonym krokiem; nadal brak pełnych rzeczywistych okien 30/60/90D i wspólnego rankingu. Bez zmian wcześniejszych źródeł i audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 i harmonogramów.


## 2026-12-02 — zbiorczy checkpoint jedenastu rzeczywistych par

Zweryfikowano aktualny head c6a20adf8e558f0aaa122816a24494ed0fa79a4f, checkpoint, PR #2 (otwarty, osobny head) oraz zakończone CI 46869323361: 844 testy OK w 213.697 s, w tym trzy nowe kontrole scoringu/kwarantanny dla 03.12 na izolowanym PostgreSQL. Przed zapisem ponownie sprawdzono head i brak aktywnego CI; brak cudzych nowych commitów.

Nowy, odrębny docs/validation/paired_source_audit_2026-12-03.json (154433 bajty) odtwarza źródła z tego headu. Obejmuje 11 par: 20/21/22/24/25/26/27/28 listopada oraz 1/2/3 grudnia, 99 obserwacji PK5 (1/1/4/6/8/12/13/9/7/18/20), 11 manifestów Fix1, 231 plików źródłowych i 264 unikalne okresy. Stary raport dziesięciu par i wszystkie wcześniejsze źródła pozostają niezmienione. evaluated_at = 2026-12-02T10:13:02.800727+00:00 odpowiada rzeczywistemu końcowi pobrania nowego Fix1.

Audyt: 11 complete_pair_days, 11 model_ready_days, najdłuższy ciąg nadal 5 dni. To wyłącznie standardowe doby 24h; nie rozszerzono dowodów dla 23/25h. Dla każdego okresu PK5 potwierdzono indywidualne publication_ts, początek i koniec pobrania <= własny cutoff D-1 09:50 Europe/Warsaw. Gotowość wierszy nie oznacza dostępności cen przed wcześniejszymi cutoffami: dla celów 29/30.11 dostępnych jest 7 z 8 wcześniejszych dni (Fix1 28.11 pobrano za późno), dla 01.12 8/8, 02.12 9/9, 03.12 10/10, a dla 04.12 11/11. Ostatni zapis to obliczenie cutoffu dla przyszłego celu, nie wydana prognoza.

Walk-forward dla zakresu celów 23.11–04.12: 12 dni kalendarzowych, brak par 23/29/30.11 i 04.12, 8 dopuszczonych lecz niescorowanych dni, zero wspólnych dni/okresów, ranking pusty. Dla celu 03.12 dostępne 10 poprzednich dni w CSV, brakuje 20/50/80 dni do okien 30/60/90D; żaden z tych dziesięciu nie ma Fix1 dostępnego dopiero po cutoffie celu. Nie uzupełniano luk, nie traktowano samodzielnego PK5 dla 04.12 jako pary z Fix1 i nie tworzono prognoz z niepełnych okien.

Nowy tests/test_eleven_day_source_checkpoint.py zawiera dwa testy: odtworzenie raportu przy 11 pozycjach nowej grupy i obu kierunkach wcześniejszych grup (22 uporządkowania), sprawdzenie dostępności, 264 unikalnych okresów i przyczyn niepełnych okien, niezmienność SHA-256 233 plików (231 źródeł, nowy raport i wcześniejszy raport dziesięciu par). CLI w obu kierunkach daje ten sam pełny JSON: domyślnie exit 0, z --require-common-sample exit 3 i pusty stderr. Lokalnie 2 testy OK w 24.401 s; pełne CI oczekuje po publikacji commita, wynik zostanie zachowany w GitHub Actions.

Bez zmian produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 i harmonogramów. Bez sekretów produkcyjnych, Ridge, PV, wiatru i P1/P2.


## 2026-12-02 — drugi rzeczywisty zapis PK5 dla 2026-12-04

Zweryfikowano aktualny head 92ac0a022bb521e6ac6270e0650d1d605b2ba804, checkpoint, PR #2 (otwarty, osobny head) oraz zakończone CI 46879259043: 846 testów OK w 247.007 s. Przed zapisem ponownie sprawdzono head i brak aktywnego CI; brak cudzych nowych commitów. Zakres: jedna nowa rzeczywista obserwacja i jeden test regresyjny.

Nowe źródła: tests/fixtures/pse_pk5_delivery_2026-12-04_second/capture.json oraz oryginalny JSON.gz (mtime=0). HTTP 200, dokładny URL PSE dla business_date 2026-12-04, 18705 bajtów, 24 rekordy. Pobranie 2026-12-02T13:20:15.575022+00:00–13:20:26.072499+00:00, czyli 14:20:15–14:20:26 Europe/Warsaw. SHA-256 oryginalnego JSON: 7cf816ff20fadd8e335c39d973eb015fe9855a3b82fc3502ec2da70ca03f6911. Snapshot: pk5-capture-sha256:8564151a456a1314d745596de7242337750830d19c3927d8ed1e4b437ccd00ac.

Indywidualne publikacje: 2026-12-02T13:07:52.209000+00:00 (11 rekordów) i 13:16:51.476000+00:00 (13 rekordów). Publication_ts oraz początek i koniec pobrania są przed WŁAŚCIWYM cutoffem D-1 dla dostawy 04.12: 2026-12-03 09:50 Europe/Warsaw = 08:50 UTC. Nie oznaczono ich jako dostępnych przed cutoffem dostawy 03.12. H01/H24 JWCD: 14582.00000 / 15090.00000 MW. Wobec pierwszego profilu zmieniły się wszystkie 24 wartości i wszystkie indywidualne publikacje są nowsze. Nie dopisano fikcyjnych pobrań z przerwy między zapisami.

Nowy tests/test_pk5_december4_second.py niezależnie od adaptera odtwarza mapy obu oryginalnych JSON (koniec okresu PSE minus godzina, Decimal JWCD, publication_ts), sprawdza metadane HTTP/URL, hash, rozmiar, 24 UTC start, datę dostawy i cutoff. Weryfikuje pełną listę zmienionych okresów, wybór całego drugiego profilu w obu kolejnościach, odrzucenie pierwszego jako SUPERSEDED_JWCD_PUBLICATIONS, obie kolejności CLI --require-selection (exit 0, identyczny JSON, pusty stderr) oraz niezmienność wszystkich czterech plików źródłowych. Lokalnie 1 test OK w 0.174 s; pełne CI oczekuje po publikacji commita, wynik zostanie zachowany w GitHub Actions.

Brak nowego Fix1 dla 04.12 i nowej pary treningowej. Zbiorczy raport jedenastu par pozostaje niezmieniony; rzeczywiste okna 30/60/90D i wspólny ranking nadal niekompletne. Zachowano oryginalny JSON, analizy używają tylko JWCD i dowodów czasowych. Nie zmieniano wcześniejszych źródeł i audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 ani harmonogramów. Bez dopisywania historycznych timestampów.


## 2026-12-02 — trzeci rzeczywisty zapis PK5 dla 2026-12-04

Zweryfikowano aktualny head 81bae59a2a825924172550b67bdbb087651df53e, checkpoint, PR #2 (otwarty, osobny head) oraz zakończone CI 46890662390: 847 testów OK w 424.268 s. Przed zapisem ponownie sprawdzono head i brak aktywnego CI; brak cudzych nowych commitów. Zakres: jedna nowa rzeczywista obserwacja i jeden test regresyjny.

Nowe źródła: tests/fixtures/pse_pk5_delivery_2026-12-04_third/capture.json oraz oryginalny JSON.gz (mtime=0). HTTP 200, dokładny URL PSE dla business_date 2026-12-04, 18690 bajtów, 24 rekordy. Pobranie 2026-12-02T14:19:13.257558+00:00–14:19:21.680989+00:00, czyli 15:19:13–15:19:21 Europe/Warsaw. SHA-256 oryginalnego JSON: dafbba94be67933df7322c96fdae3fe053a8d5e6022d897078a5f179b782883a. Snapshot: pk5-capture-sha256:7017480941c8a701d0f93fe042970157f3fba2b01e6e3d6b803e3b328537151e.

Indywidualne publikacje wszystkich 24 rekordów: 2026-12-02T14:06:07.919000+00:00. Publication_ts oraz początek i koniec pobrania są przed WŁAŚCIWYM cutoffem D-1 dla dostawy 04.12: 2026-12-03 09:50 Europe/Warsaw = 08:50 UTC. Nie oznaczono ich jako dostępnych przed cutoffem dostawy 03.12. H01/H24 JWCD: 14580.00000 / 15112.00000 MW. Wobec pierwszego profilu zmieniły się wszystkie 24 wartości, wobec drugiego 21; wszystkie indywidualne publikacje są nowsze.

Nowy tests/test_pk5_december4_third.py niezależnie od adaptera odtwarza mapy trzech oryginalnych JSON (koniec okresu PSE minus godzina, Decimal JWCD, publication_ts), sprawdza metadane HTTP/URL, hash, rozmiar, 24 UTC start, datę dostawy i cutoff. Weryfikuje pełne listy zmienionych okresów, wybór całego trzeciego profilu w każdej z trzech pozycji przy obu kierunkach wcześniejszych odczytów (sześć uporządkowań), odrzucenie wcześniejszych jako SUPERSEDED_JWCD_PUBLICATIONS, obie kolejności CLI --require-selection (exit 0, identyczny JSON, pusty stderr) oraz niezmienność wszystkich sześciu plików źródłowych. Lokalnie 1 test OK w 0.187 s; pełne CI oczekuje po publikacji commita, wynik zostanie zachowany w GitHub Actions.

Brak nowego Fix1 dla 04.12 i nowej pary treningowej. Zbiorczy raport jedenastu par pozostaje niezmieniony; rzeczywiste okna 30/60/90D i wspólny ranking nadal niekompletne. Zachowano oryginalny JSON, analizy używają tylko JWCD i dowodów czasowych. Nie zmieniano wcześniejszych źródeł i audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 ani harmonogramów. Bez dopisywania fikcyjnych pobrań lub historycznych timestampów.


## 2026-12-02 — czwarty rzeczywisty zapis PK5 dla 2026-12-04

Zweryfikowano aktualny head 6d3edbc210b67e872c5cec51ec38b0c2f7c6d575, checkpoint, PR #2 (otwarty, osobny head) oraz zakończone CI 46901471200: 848 testów OK w 330.293 s. Przed zapisem ponownie sprawdzono head i brak aktywnego CI; brak cudzych nowych commitów. Zakres: jedna nowa rzeczywista obserwacja i jeden test regresyjny.

Nowe źródła: tests/fixtures/pse_pk5_delivery_2026-12-04_fourth/capture.json oraz oryginalny JSON.gz (mtime=0). HTTP 200, dokładny URL PSE dla business_date 2026-12-04, 18690 bajtów, 24 rekordy. Pobranie 2026-12-02T15:12:36.914895+00:00–15:12:45.062406+00:00, czyli 16:12:36–16:12:45 Europe/Warsaw. SHA-256 oryginalnego JSON: d20b429950ba5bdac87c4a0ad9b248b1230990920aa435d48967b3faa121116c. Snapshot: pk5-capture-sha256:32f5463853d176f8725c6cdf6081ab5099f980fad5dcb64796ad95877378ba85.

Indywidualne publikacje wszystkich 24 rekordów: 2026-12-02T15:06:46.450000+00:00. Publication_ts oraz początek i koniec pobrania są przed WŁAŚCIWYM cutoffem D-1 dla dostawy 04.12: 2026-12-03 09:50 Europe/Warsaw = 08:50 UTC. Nie oznaczono ich jako dostępnych przed cutoffem dostawy 03.12. H01/H24 JWCD nadal 14580.00000 / 15112.00000 MW. Wobec pierwszego/drugiego/trzeciego profilu zmieniło się 23/21/9 wartości; niezmienione krańce nie oznaczają identycznego profilu. Wszystkie indywidualne publikacje są nowsze.

Nowy tests/test_pk5_december4_fourth.py niezależnie od adaptera odtwarza mapy czterech oryginalnych JSON (koniec okresu PSE minus godzina, Decimal JWCD, publication_ts), sprawdza metadane HTTP/URL, hash, rozmiar, 24 UTC start, datę dostawy i cutoff. Weryfikuje pełne listy zmienionych okresów, wybór całego czwartego profilu w każdej z czterech pozycji przy obu kierunkach wcześniejszych odczytów (osiem uporządkowań), odrzucenie wcześniejszych jako SUPERSEDED_JWCD_PUBLICATIONS, obie kolejności CLI --require-selection (exit 0, identyczny JSON, pusty stderr) oraz niezmienność wszystkich ośmiu plików źródłowych. Lokalnie 1 test OK w 0.196 s; pełne CI oczekuje po publikacji commita, wynik zostanie zachowany w GitHub Actions.

Brak nowego Fix1 dla 04.12 i nowej pary treningowej. Zbiorczy raport jedenastu par pozostaje niezmieniony; rzeczywiste okna 30/60/90D i wspólny ranking nadal niekompletne. Zachowano oryginalny JSON, analizy używają tylko JWCD i dowodów czasowych. Nie zmieniano wcześniejszych źródeł i audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 ani harmonogramów. Bez dopisywania fikcyjnych pobrań lub historycznych timestampów.


## 2026-12-02 — piąty rzeczywisty zapis PK5 dla 2026-12-04

Zweryfikowano aktualny head ee6956677deeefe43986fb5b95df6a2c2ea5061f, checkpoint, PR #2 (otwarty, osobny head) oraz zakończone CI 46912056302: 849 testów OK w 430.357 s. Przed zapisem ponownie sprawdzono head i brak aktywnego CI; brak cudzych nowych commitów. Zakres: jedna nowa rzeczywista obserwacja i jeden test regresyjny.

Nowe źródła: tests/fixtures/pse_pk5_delivery_2026-12-04_fifth/capture.json oraz oryginalny JSON.gz (mtime=0). HTTP 200, dokładny URL PSE dla business_date 2026-12-04, 18689 bajtów, 24 rekordy. Pobranie 2026-12-02T16:15:19.505784+00:00–16:15:26.754732+00:00, czyli 17:15:19–17:15:26 Europe/Warsaw. SHA-256 oryginalnego JSON: 7545c973b512af08365c174ff2a8d63a5a6459f5897ad2ea8cd8f6f56dd6daf4. Snapshot: pk5-capture-sha256:5da009af660990c7accfb61737e482e8ed5b7487ba762c9985b7a043063b9cf0.

Indywidualne publikacje wszystkich 24 rekordów: 2026-12-02T16:05:13.674000+00:00. Publication_ts oraz początek i koniec pobrania są przed WŁAŚCIWYM cutoffem D-1 dla dostawy 04.12: 2026-12-03 09:50 Europe/Warsaw = 08:50 UTC. Nie oznaczono ich jako dostępnych przed cutoffem dostawy 03.12. H01/H24 JWCD: 14587.00000 / 15109.00000 MW. Wobec kolejnych czterech wcześniejszych profili zmieniło się 24/24/23/23 wartości; wszystkie indywidualne publikacje są nowsze.

Nowy tests/test_pk5_december4_fifth.py niezależnie od adaptera odtwarza mapy pięciu oryginalnych JSON (koniec okresu PSE minus godzina, Decimal JWCD, publication_ts), sprawdza metadane HTTP/URL, hash, rozmiar, 24 UTC start, datę dostawy i cutoff. Weryfikuje pełne listy zmienionych okresów, wybór całego piątego profilu w każdej z pięciu pozycji przy obu kierunkach wcześniejszych odczytów (dziesięć uporządkowań), odrzucenie wcześniejszych jako SUPERSEDED_JWCD_PUBLICATIONS, obie kolejności CLI --require-selection (exit 0, identyczny JSON, pusty stderr) oraz niezmienność wszystkich dziesięciu plików źródłowych. Lokalnie 1 test OK w 0.214 s; pełne CI oczekuje po publikacji commita, wynik zostanie zachowany w GitHub Actions.

Brak nowego Fix1 dla 04.12 i nowej pary treningowej. Zbiorczy raport jedenastu par pozostaje niezmieniony; rzeczywiste okna 30/60/90D i wspólny ranking nadal niekompletne. Zachowano oryginalny JSON, analizy używają tylko JWCD i dowodów czasowych. Nie zmieniano wcześniejszych źródeł i audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 ani harmonogramów. Bez dopisywania fikcyjnych pobrań lub historycznych timestampów.


## 2026-12-02 — rzeczywiste ponowne pobranie Fix1 03.12 i zachowanie zaakceptowanej dostępności

Zweryfikowano aktualny head b56312b063c3562af1d61b4e8a0a1afb9dc37b25, checkpoint, PR #2 (otwarty, osobny head) oraz zakończone CI 46924051661: 850 testów OK w 427.697 s. Przed zapisem ponownie sprawdzono head i brak aktywnego CI; brak cudzych nowych commitów. Ograniczony zakres: jeden nowy rzeczywisty pakiet recapture i trzy testy.

Nowy pakiet tests/fixtures/tge_delivery_2026-12-03_recaptured/: manifest.json, oryginalny HTML.gz (gzip mtime=0) i CSV z niezależnego lxml XPath z TEGO SAMEGO oficjalnego HTML, nie niezależny eksport urzędowy. Sesja 2026-12-02, URL https://tge.pl/energia-elektryczna-rdn?dateShow=02-12-2026, HTTP 200, 24 godziny. Pobranie 2026-12-02T17:20:17.256501+00:00–17:20:26.726269+00:00, czyli 18:20:17–18:20:26 Europe/Warsaw. Surowy HTML 426981 bajtów, SHA-256 4677a5868703967444b89f56888dabf22141dba28cd07bb33605323b1a0d5af9. CSV SHA-256 0f271789f6dddeb39187c58197ff62d53dd377be5f4665ab66d51041dd2993f1 jest identyczny jak przy pierwszym pobraniu. Wszystkie 24 ceny i UTC start są identyczne; HTML i jego hash są inne.

Nowy tests/test_tge_december3_recapture.py:
- źródłowy test weryfikuje rzeczywiste czasy pierwszego i późniejszego pobrania, hash/rozmiar HTTP, gzip, identyczne wiersze cen/CSV i zgodność parsera z XPath oraz niezmienność sześciu plików;
- test PostgreSQL wymaga INSERT pierwszego odczytu i REPLAY przy recapture/original/recapture, zachowania pierwszego zaakceptowanego hasha i actual_available_at, zatrzymania obu oryginalnych HTML jako dwóch partii, zerowej kwarantanny i niezmienności 24 cen;
- test PostgreSQL scoringu obejmuje obie kolejności pierwszej akceptacji: pierwszy odczyt -> późniejszy oraz późniejszy -> pierwszy. W każdym przypadku wynik jest związany z pierwszą zaakceptowaną partią, a nie automatycznie z najwcześniejszym czasem pobrania. Granica -1 mikrosekunda jest odrzucana, dokładny czas daje INSERT; ponowny import identycznych cen i scoring z CSV lub bez niego dają REPLAY tego samego wyniku, bez cofania lub przyspieszania dostępności i bez zmian czterech tabel. Metryki to istniejąca syntetyczna kontrola JWCD/20 dla 03.12, nie prognoza modelu.

Lokalnie 3 testy w 0.116 s: źródłowy OK, 2 integracyjne pominięte z powodu braku FIX1_SHADOW_TEST_DSN. Pełne CI z istniejącym izolowanym PostgreSQL 16 zostanie zweryfikowane po publikacji; nie używano sekretów produkcyjnych.

Nie zwiększono liczby sparowanych dni ani nie zmieniono zbiorczego raportu jedenastu par. Nadal brak pełnych rzeczywistych okien 30/60/90D i wspólnego rankingu. Bez zmian wcześniejszych źródeł i audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 i harmonogramów. Nowy odczyt zachowuje rzeczywisty czas, bez przypisywania go przed cutoffem D-1 09:50.


## 2026-12-02 — szósty rzeczywisty zapis PK5 dla 2026-12-04

Zweryfikowano aktualny head 0871a5c45e79abf6c46578bf81fb2cfecebf05bc, checkpoint, PR #2 (otwarty, osobny head) oraz zakończone CI 46932988632: 853 testy OK w 243.809 s, w tym recapture/scoring na izolowanym PostgreSQL. Stan CI potwierdzono także bezpośrednio przez check-runs commita (lista runs dla gałęzi zwracała starsze przebiegi). Przed zapisem ponownie sprawdzono head i brak aktywnej kontroli; brak cudzych nowych commitów. Zakres: jedna nowa rzeczywista obserwacja i jeden test regresyjny.

Nowe źródła: tests/fixtures/pse_pk5_delivery_2026-12-04_sixth/capture.json oraz oryginalny JSON.gz (mtime=0). HTTP 200, dokładny URL PSE dla business_date 2026-12-04, 18690 bajtów, 24 rekordy. Pobranie 2026-12-02T18:17:23.752720+00:00–18:17:32.306416+00:00, czyli 19:17:23–19:17:32 Europe/Warsaw. SHA-256 oryginalnego JSON: f3e2971575edb6ca3f0cb2b9b00b5eae389d1f60e9ec1d8d90189e6f9d8e99bc. Snapshot: pk5-capture-sha256:4b7c0918d4870d06a0e09097d4780c262b64b2d88425a81a5fca58b8da563560.

Indywidualne publikacje wszystkich 24 rekordów: 2026-12-02T18:05:21.692000+00:00. Publication_ts oraz początek i koniec pobrania są przed WŁAŚCIWYM cutoffem D-1 dla dostawy 04.12: 2026-12-03 09:50 Europe/Warsaw = 08:50 UTC. Nie oznaczono ich jako dostępnych przed cutoffem dostawy 03.12. H01/H24 JWCD: 14735.00000 / 15184.00000 MW. Wobec każdego z pięciu wcześniejszych profili zmieniły się wszystkie 24 wartości; wszystkie indywidualne publikacje są nowsze. Nie dopisano fikcyjnego pobrania z przerwy między zapisami.

Nowy tests/test_pk5_december4_sixth.py niezależnie od adaptera odtwarza mapy sześciu oryginalnych JSON (koniec okresu PSE minus godzina, Decimal JWCD, publication_ts), sprawdza metadane HTTP/URL, hash, rozmiar, 24 UTC start, datę dostawy i cutoff. Weryfikuje pełne listy zmienionych okresów, wybór całego szóstego profilu w każdej z sześciu pozycji przy obu kierunkach wcześniejszych odczytów (dwanaście uporządkowań), odrzucenie wcześniejszych jako SUPERSEDED_JWCD_PUBLICATIONS, obie kolejności CLI --require-selection (exit 0, identyczny JSON, pusty stderr) oraz niezmienność wszystkich dwunastu plików źródłowych. Lokalnie 1 test OK w 0.249 s; pełne CI oczekuje po publikacji commita, wynik zostanie zachowany w GitHub Actions.

Brak nowego Fix1 dla 04.12 i nowej pary treningowej. Zbiorczy raport jedenastu par pozostaje niezmieniony; rzeczywiste okna 30/60/90D i wspólny ranking nadal niekompletne. Zachowano oryginalny JSON, analizy używają tylko JWCD i dowodów czasowych. Nie zmieniano wcześniejszych źródeł i audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 ani harmonogramów. Bez dopisywania historycznych timestampów.


## 2026-12-02 — siódmy rzeczywisty zapis PK5 dla 2026-12-04

Zweryfikowano aktualny head 2acba8c7f7b120d44d5f769f5e973da8cb8b84f8, checkpoint, PR #2 (otwarty, osobny head) oraz zakończone CI 46938724304: 854 testy OK w 431.820 s. Przed zapisem ponownie sprawdzono head i brak aktywnej kontroli commita; brak cudzych nowych commitów. Zakres: jedna nowa rzeczywista obserwacja i jeden test regresyjny.

Nowe źródła: tests/fixtures/pse_pk5_delivery_2026-12-04_seventh/capture.json oraz oryginalny JSON.gz (mtime=0). HTTP 200, dokładny URL PSE dla business_date 2026-12-04, 18690 bajtów, 24 rekordy. Pobranie 2026-12-02T19:18:57.735646+00:00–19:19:05.816025+00:00, czyli 20:18:57–20:19:05 Europe/Warsaw. SHA-256 oryginalnego JSON: 1699ecb8a1b29fa0e3772387a2a51cdb6d448ddb791fcbdf283392b39330ff24. Snapshot: pk5-capture-sha256:a8728471d67627d27a1e31ee331b04308dc86bb285b3e048915e6a3175ce1125.

Indywidualne publikacje wszystkich 24 rekordów: 2026-12-02T19:14:57.563000+00:00. Publication_ts oraz początek i koniec pobrania są przed WŁAŚCIWYM cutoffem D-1 dla dostawy 04.12: 2026-12-03 09:50 Europe/Warsaw = 08:50 UTC. Nie oznaczono ich jako dostępnych przed cutoffem dostawy 03.12. H01/H24 JWCD: 14814.00000 / 15200.00000 MW. Wobec każdego z sześciu wcześniejszych profili zmieniły się wszystkie 24 wartości; wszystkie indywidualne publikacje są nowsze.

Nowy tests/test_pk5_december4_seventh.py niezależnie od adaptera odtwarza mapy siedmiu oryginalnych JSON (koniec okresu PSE minus godzina, Decimal JWCD, publication_ts), sprawdza metadane HTTP/URL, hash, rozmiar, 24 UTC start, datę dostawy i cutoff. Weryfikuje pełne listy zmienionych okresów, wybór całego siódmego profilu w każdej z siedmiu pozycji przy obu kierunkach wcześniejszych odczytów (czternaście uporządkowań), odrzucenie wcześniejszych jako SUPERSEDED_JWCD_PUBLICATIONS, obie kolejności CLI --require-selection (exit 0, identyczny JSON, pusty stderr) oraz niezmienność wszystkich czternastu plików źródłowych. Lokalnie 1 test OK w 0.345 s; pełne CI oczekuje po publikacji commita, wynik zostanie zachowany w GitHub Actions.

Brak nowego Fix1 dla 04.12 i nowej pary treningowej. Zbiorczy raport jedenastu par pozostaje niezmieniony; rzeczywiste okna 30/60/90D i wspólny ranking nadal niekompletne. Zachowano oryginalny JSON, analizy używają tylko JWCD i dowodów czasowych. Nie zmieniano wcześniejszych źródeł i audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 ani harmonogramów. Bez dopisywania fikcyjnych pobrań lub historycznych timestampów.


### 2026-12-02 — ósmy rzeczywisty PK5 dla dostawy 2026-12-04

Zweryfikowano head `fc4cadfc3ef459bdfc1033948a8efc0fc0664deb`, checkpoint i otwarty PR #2 (osobny head); poprzedni CI 46950637062: **855 testów OK, 340.455 s**. Przed zapisem ponownie potwierdzono niezmieniony head i zakończony pomyślnie check; brak równoległego cyklu modyfikacji.

Dodano wyłącznie nowy fixture `tests/fixtures/pse_pk5_delivery_2026-12-04_eighth/` oraz `tests/test_pk5_december4_eighth.py`. Oficjalny endpoint PK5, HTTP 200, odpowiedź bez przekierowania: 24 wiersze, 18690 bajtów. Rzeczywiste pobranie **2026-12-02 21:16:49.463543–21:16:58.133773 Europe/Warsaw** (20:16:49.463543–20:16:58.133773 UTC). Raw SHA-256 `7fc7f5dc8c54d20564758ac1236e021f656519f6ade995ce08a319c8aec29961`; snapshot `pk5-capture-sha256:b38695eae72c44d128c963659cfe2799681a5601300f74ddcb343a646a9e7c70`.

Indywidualne publikacje: **20:06:36.158 UTC × 23**, **20:15:42.387 UTC × 1**. Publikacja każdego wiersza, początek i koniec pobrania mieszczą się przed własnym cutoff **2026-12-03 09:50 Europe/Warsaw / 08:50 UTC**. Okresy UTC: 3 grudnia 23:00–4 grudnia 22:00; H01 **14814.00000 MW**, H24 **15208.00000 MW**. Liczba zmienionych wartości względem siedmiu wcześniejszych profili: **24/24/24/24/24/24/22**; wszystkie 24 publikacje są nowsze, także przy niezmienionych wartościach.

Test porównuje pełne mapy wartości Decimal i publikacji z oryginalnym JSON, wybór całego ósmego profilu we wszystkich 16 pozycjach/kolejnościach, powody odrzucenia poprzednich profili, CLI w obu kierunkach (exit 0, zgodny JSON, pusty stderr) oraz identyczność bajtów wszystkich 16 plików źródłowych. Lokalnie: **1 test OK, 0.280 s**. Pełny CI PostgreSQL zostanie sprawdzony po publikacji commita; ten checkpoint nie deklaruje jego wyniku z góry.

Brak Fix1 dla 4 grudnia i nowego sparowanego dnia; dotychczasowy raport 11 par pozostaje niezmieniony. Brak pełnych rzeczywistych okien 30/60/90D i wspólnej próbki do rankingu. Bez zmian produkcji, JWCD 90D, FROZEN, istniejących archiwów, wdrożeń, konfiguracji i PR #2; bez nowych automatyzacji i sekretów produkcyjnych.


## 2026-12-02 — dziewiąty rzeczywisty odczyt PK5 dla 2026-12-04

Zweryfikowano aktualny head 3060c60ba9be2a68e657c19f4dc13d72c69d7857, checkpoint, PR #2 (otwarty, osobny head shadow/tge-parser-validation-20261029), drzewo plików i zakończony CI 46962630202: **856 testów OK w 306.957 s**. Przed zapisem ponownie sprawdzono head i zakończenie kontroli; brak nowego commita i aktywnego cyklu modyfikacji.

Dodano nowy fixture tests/fixtures/pse_pk5_delivery_2026-12-04_ninth/ (oryginalny JSON.gz z mtime=0 i capture.json). Oficjalny endpoint PK5, HTTP 200, zgodny response_url bez przekierowania, 18690 bajtów, 24 rekordy. Rzeczywiste pobranie **2026-12-02T21:18:11.239971+00:00–21:18:19.237577+00:00**, czyli **22:18:11–22:18:19 Europe/Warsaw**. Raw SHA-256: ec643797a5be0793ac5ea276056259d9ea8c457167d4a2000ee7b9edbb71ee00. Snapshot: pk5-capture-sha256:fc5e8befa87270da745eb52f6a2b8ffcc873992c4f7d87d0a3abda09b20ecc80.

Każdy z 24 rekordów ma publication_ts_utc **2026-12-02T21:07:46.405000+00:00**. Indywidualna publikacja, początek i koniec pobrania są przed właściwym cutoffem dostawy 04.12: **2026-12-03 09:50 Europe/Warsaw = 08:50 UTC**. Okresy UTC obejmują 03.12 23:00–04.12 22:00. H01/H24: **14814.00000 / 15209.00000 MW**. Względem ośmiu wcześniejszych profili liczba zmienionych wartości wynosi **24/24/24/24/24/24/22/5**; wszystkie indywidualne publikacje są nowsze, także przy niezmienionych wartościach.

Nowy tests/test_pk5_december4_ninth.py niezależnie od adaptera odtwarza mapy oryginalnego JSON (koniec okresu PSE minus godzina, Decimal JWCD, publication_ts), sprawdza metadane, rozmiary, hashe, identyfikatory, 24 okresy UTC i dostępność czasową. Weryfikuje pełne listy zmienionych okresów, wybór całego dziewiątego profilu we wszystkich **18 uporządkowaniach**, odrzucenie ośmiu poprzednich jako SUPERSEDED_JWCD_PUBLICATIONS, obie kolejności CLI --require-selection (exit 0, zgodny JSON, pusty stderr) i niezmienność bajtów wszystkich **18 plików źródłowych**. Lokalnie: **1 test OK w 0.320 s**. Pełny CI z izolowanym PostgreSQL zostanie sprawdzony po publikacji; nie deklarujemy jego wyniku z góry.

Brak Fix1 dla 04.12 i nowej pary treningowej. Raport jedenastu par pozostaje niezmieniony; pełne rzeczywiste okna 30/60/90D i wspólna próbka rankingu nadal niekompletne. Zachowano oryginalne źródło, analiza używa wyłącznie JWCD i dowodów czasowych. Bez zmian wcześniejszych źródeł/audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 i harmonogramów; bez sekretów produkcyjnych, nowych automatyzacji i fikcyjnych historycznych pobrań.


## 2026-12-02 — dziesiąty rzeczywisty odczyt PK5 dla 2026-12-04

Zweryfikowano aktualny head 062b2bfa6c8f27addb626ceee9de44becd42512c, checkpoint, PR #2 (otwarty, osobny head shadow/tge-parser-validation-20261029), drzewo plików i zakończony CI 46973084729: **857 testów OK w 400.574 s**. Przed zapisem ponownie sprawdzono head i zakończenie kontroli; brak nowego commita i aktywnego cyklu modyfikacji.

Dodano nowy fixture tests/fixtures/pse_pk5_delivery_2026-12-04_tenth/ (oryginalny JSON.gz z mtime=0 i capture.json). Oficjalny endpoint PK5, HTTP 200, zgodny response_url bez przekierowania, **18674 bajty, 24 rekordy**. Rzeczywiste pobranie **2026-12-02T22:12:20.220502+00:00–22:12:27.747958+00:00**, czyli **23:12:20–23:12:27 Europe/Warsaw**. Raw SHA-256: 63e984f9a367103bfb48aae08f55bc61ca988ece5a53c24d0bccb70c45c4065f. Snapshot: pk5-capture-sha256:8d0a4ca68726428ee60edddee2bc71d5be43da67b7db710039df181056f89d38.

Każdy z 24 rekordów ma publication_ts_utc **2026-12-02T22:06:02.690000+00:00**. Indywidualna publikacja, początek i koniec pobrania są przed właściwym cutoffem dostawy 04.12: **2026-12-03 09:50 Europe/Warsaw = 08:50 UTC**. Okresy UTC obejmują 03.12 23:00–04.12 22:00. H01/H24: **14814.00000 / 15209.00000 MW**. Względem dziewięciu wcześniejszych profili liczba zmienionych wartości wynosi **24/24/24/24/24/24/22/11/6**. Wszystkie indywidualne publikacje są nowsze; jednakowe końce profilu względem dziewiątego odczytu nie oznaczają braku rewizji pozostałych okresów.

Nowy tests/test_pk5_december4_tenth.py niezależnie od adaptera odtwarza mapy oryginalnego JSON (koniec okresu PSE minus godzina, Decimal JWCD, publication_ts), sprawdza metadane, rozmiary, hashe, identyfikatory, 24 okresy UTC i dostępność czasową. Weryfikuje pełne listy zmienionych okresów, wybór całego dziesiątego profilu we wszystkich **20 uporządkowaniach**, odrzucenie dziewięciu poprzednich jako SUPERSEDED_JWCD_PUBLICATIONS, obie kolejności CLI --require-selection (exit 0, zgodny JSON, pusty stderr) i niezmienność bajtów wszystkich **20 plików źródłowych**. Lokalnie: **1 test OK w 0.350 s**. Pełny CI z izolowanym PostgreSQL zostanie sprawdzony po publikacji; nie deklarujemy jego wyniku z góry.

Brak Fix1 dla 04.12 i nowej pary treningowej. Raport jedenastu par pozostaje niezmieniony; pełne rzeczywiste okna 30/60/90D i wspólna próbka rankingu nadal niekompletne. Zachowano oryginalne źródło, analiza używa wyłącznie JWCD i dowodów czasowych. Bez zmian wcześniejszych źródeł/audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 i harmonogramów; bez sekretów produkcyjnych, nowych automatyzacji i fikcyjnych historycznych pobrań.


## 2026-12-03 — jedenasty rzeczywisty odczyt PK5 dla 2026-12-04

Zweryfikowano aktualny head ade15530543d577403e3458e0842103a59b866de, checkpoint, PR #2 (otwarty, osobny head shadow/tge-parser-validation-20261029), drzewo plików i zakończony CI 46982759456: **858 testów OK w 214.082 s**. Przed zapisem ponownie sprawdzono head i zakończenie kontroli; brak nowego commita i aktywnego cyklu modyfikacji.

Dodano nowy fixture tests/fixtures/pse_pk5_delivery_2026-12-04_eleventh/ (oryginalny JSON.gz z mtime=0 i capture.json). Oficjalny endpoint PK5, HTTP 200, zgodny response_url bez przekierowania, **18671 bajtów, 24 rekordy**. Rzeczywiste pobranie **2026-12-02T23:15:52.679977+00:00–23:16:02.750424+00:00**, czyli **2026-12-03 00:15:52–00:16:02 Europe/Warsaw**. Raw SHA-256: 4383012ffd080680461b7abe742c613766f87ce40ed5c4d1f2a700fa8870c7c1. Snapshot: pk5-capture-sha256:10db5543d2c6becafc8fdf67aab6da62feee2b6f7319ce3053afd24d5e4d28a4.

Każdy z 24 rekordów ma publication_ts_utc **2026-12-02T23:14:52.251000+00:00**. Indywidualna publikacja, początek i koniec pobrania są przed właściwym cutoffem dostawy 04.12: **2026-12-03 09:50 Europe/Warsaw = 08:50 UTC**. Okresy UTC obejmują 03.12 23:00–04.12 22:00. H01/H24: **14821.00000 / 15210.00000 MW**. Względem dziesięciu wcześniejszych profili liczba zmienionych wartości wynosi **24/24/24/24/24/24/24/23/23/23**. Wszystkie indywidualne publikacje są nowsze, także przy niezmienionej wartości.

Nowy tests/test_pk5_december4_eleventh.py niezależnie od adaptera odtwarza mapy oryginalnego JSON (koniec okresu PSE minus godzina, Decimal JWCD, publication_ts), sprawdza metadane, rozmiary, hashe, identyfikatory, 24 okresy UTC i dostępność czasową. Weryfikuje pełne listy zmienionych okresów, wybór całego jedenastego profilu we wszystkich **22 uporządkowaniach**, odrzucenie dziesięciu poprzednich jako SUPERSEDED_JWCD_PUBLICATIONS, obie kolejności CLI --require-selection (exit 0, zgodny JSON, pusty stderr) i niezmienność bajtów wszystkich **22 plików źródłowych**. Lokalnie: **1 test OK w 0.409 s**. Pełny CI z izolowanym PostgreSQL zostanie sprawdzony po publikacji; nie deklarujemy jego wyniku z góry.

Brak Fix1 dla 04.12 i nowej pary treningowej. Raport jedenastu par pozostaje niezmieniony; pełne rzeczywiste okna 30/60/90D i wspólna próbka rankingu nadal niekompletne. Zachowano oryginalne źródło, analiza używa wyłącznie JWCD i dowodów czasowych. Bez zmian wcześniejszych źródeł/audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 i harmonogramów; bez sekretów produkcyjnych, nowych automatyzacji i fikcyjnych historycznych pobrań.


## 2026-12-03 — dwunasty rzeczywisty odczyt PK5 dla 2026-12-04

Zweryfikowano aktualny head a1754267405926a71fd4cb8a6de2ef61a5089429, checkpoint, PR #2 (otwarty, osobny head shadow/tge-parser-validation-20261029), drzewo plików i zakończony CI 46993179185: **859 testów OK w 248.290 s**. Przed zapisem ponownie sprawdzono head i zakończenie kontroli; brak nowego commita i aktywnego cyklu modyfikacji.

Dodano nowy fixture tests/fixtures/pse_pk5_delivery_2026-12-04_twelfth/ (oryginalny JSON.gz z mtime=0 i capture.json). Oficjalny endpoint PK5, HTTP 200, zgodny response_url bez przekierowania, **18672 bajty, 24 rekordy**. Rzeczywiste pobranie **2026-12-03T00:14:50.840521+00:00–00:14:57.708008+00:00**, czyli **2026-12-03 01:14:50–01:14:57 Europe/Warsaw**. Raw SHA-256: 21bb66fee5ac7b6ecdf11275878094902cc20f4ef19afa5b3463b39b10410566. Snapshot: pk5-capture-sha256:f826a730a19b03356d22ac36e2f71ece72d65c4eb66e98344eefdbb4e3d0ea33.

Każdy z 24 rekordów ma publication_ts_utc **2026-12-03T00:06:27.297000+00:00**. Indywidualna publikacja, początek i koniec pobrania są przed właściwym cutoffem dostawy 04.12: **2026-12-03 09:50 Europe/Warsaw = 08:50 UTC**. Okresy UTC obejmują 03.12 23:00–04.12 22:00. H01/H24: **14833.00000 / 15188.00000 MW**. Względem jedenastu wcześniejszych profili liczba zmienionych wartości wynosi **24/24/24/24/24/24/24/24/24/24/23**. Wszystkie indywidualne publikacje są nowsze, także przy niezmienionej wartości.

Nowy tests/test_pk5_december4_twelfth.py niezależnie od adaptera odtwarza mapy oryginalnego JSON (koniec okresu PSE minus godzina, Decimal JWCD, publication_ts), sprawdza metadane, rozmiary, hashe, identyfikatory, 24 okresy UTC i dostępność czasową. Weryfikuje pełne listy zmienionych okresów, wybór całego dwunastego profilu we wszystkich **24 uporządkowaniach**, odrzucenie jedenastu poprzednich jako SUPERSEDED_JWCD_PUBLICATIONS, obie kolejności CLI --require-selection (exit 0, zgodny JSON, pusty stderr) i niezmienność bajtów wszystkich **24 plików źródłowych**. Lokalnie: **1 test OK w 0.444 s**. Pełny CI z izolowanym PostgreSQL zostanie sprawdzony po publikacji; nie deklarujemy jego wyniku z góry.

Brak Fix1 dla 04.12 i nowej pary treningowej. Raport jedenastu par pozostaje niezmieniony; pełne rzeczywiste okna 30/60/90D i wspólna próbka rankingu nadal niekompletne. Zachowano oryginalne źródło, analiza używa wyłącznie JWCD i dowodów czasowych. Bez zmian wcześniejszych źródeł/audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 i harmonogramów; bez sekretów produkcyjnych, nowych automatyzacji i fikcyjnych historycznych pobrań.


## 2026-12-03 — trzynasty rzeczywisty odczyt PK5 dla 2026-12-04

Zweryfikowano aktualny head 6300d89f83f073b28d6210e908afc9ee7febfe55, checkpoint, PR #2 (otwarty, osobny head shadow/tge-parser-validation-20261029), drzewo plików i zakończony CI 47001852749: **860 testów OK w 426.016 s**. Przed zapisem ponownie sprawdzono head i zakończenie kontroli; brak nowego commita i aktywnego cyklu modyfikacji. Przejściowy błąd odczytu jednego wcześniejszego fixture przez konektor ustąpił po ponowieniu; nie zmieniono źródła ani jego metadanych.

Dodano nowy fixture tests/fixtures/pse_pk5_delivery_2026-12-04_thirteenth/ (oryginalny JSON.gz z mtime=0 i capture.json). Oficjalny endpoint PK5, HTTP 200, zgodny response_url bez przekierowania, **18687 bajtów, 24 rekordy**. Rzeczywiste pobranie **2026-12-03T01:15:56.477931+00:00–01:16:03.223126+00:00**, czyli **2026-12-03 02:15:56–02:16:03 Europe/Warsaw**. Raw SHA-256: 2125658fbaf78e8770f43ea003c90f2bd10d62841f7ab5d80e8cc54ee1f54c8e. Snapshot: pk5-capture-sha256:cf4de4242132e6a373c1a91ce8e32b5e7ea2beb958f2ca5244ecbfb103ebdea3.

Każdy z 24 rekordów ma publication_ts_utc **2026-12-03T01:15:31.318000+00:00**. Indywidualna publikacja, początek i koniec pobrania są przed właściwym cutoffem dostawy 04.12: **2026-12-03 09:50 Europe/Warsaw = 08:50 UTC**. Okresy UTC obejmują 03.12 23:00–04.12 22:00. H01/H24: **14886.00000 / 15180.00000 MW**. Względem dwunastu wcześniejszych profili liczba zmienionych wartości wynosi **24/24/24/24/24/24/23/24/24/24/24/24**. Wszystkie indywidualne publikacje są nowsze, także przy niezmienionej wartości.

Nowy tests/test_pk5_december4_thirteenth.py niezależnie od adaptera odtwarza mapy oryginalnego JSON (koniec okresu PSE minus godzina, Decimal JWCD, publication_ts), sprawdza metadane, rozmiary, hashe, identyfikatory, 24 okresy UTC i dostępność czasową. Weryfikuje pełne listy zmienionych okresów, wybór całego trzynastego profilu we wszystkich **26 uporządkowaniach**, odrzucenie dwunastu poprzednich jako SUPERSEDED_JWCD_PUBLICATIONS, obie kolejności CLI --require-selection (exit 0, zgodny JSON, pusty stderr) i niezmienność bajtów wszystkich **26 plików źródłowych**. Lokalnie: **1 test OK w 0.504 s**. Pełny CI z izolowanym PostgreSQL zostanie sprawdzony po publikacji; nie deklarujemy jego wyniku z góry.

Brak Fix1 dla 04.12 i nowej pary treningowej. Raport jedenastu par pozostaje niezmieniony; pełne rzeczywiste okna 30/60/90D i wspólna próbka rankingu nadal niekompletne. Zachowano oryginalne źródło, analiza używa wyłącznie JWCD i dowodów czasowych. Bez zmian wcześniejszych źródeł/audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 i harmonogramów; bez sekretów produkcyjnych, nowych automatyzacji i fikcyjnych historycznych pobrań.


## 2026-12-03 — czternasty rzeczywisty odczyt PK5 dla 2026-12-04

Zweryfikowano aktualny head a90714910fe5928ecf383a79bd457d8a96ad8a80, checkpoint, PR #2 (otwarty, osobny head shadow/tge-parser-validation-20261029), drzewo plików i zakończony CI 47010285000: **861 testów OK w 244.075 s**. Przed zapisem ponownie sprawdzono head i zakończenie kontroli; brak nowego commita i aktywnego cyklu modyfikacji.

Dodano nowy fixture tests/fixtures/pse_pk5_delivery_2026-12-04_fourteenth/ (oryginalny JSON.gz z mtime=0 i capture.json). Oficjalny endpoint PK5, HTTP 200, zgodny response_url bez przekierowania, **18687 bajtów, 24 rekordy**. Rzeczywiste pobranie **2026-12-03T02:15:02.147750+00:00–02:15:10.475472+00:00**, czyli **2026-12-03 03:15:02–03:15:10 Europe/Warsaw**. Raw SHA-256: 3013cfd6734ceb8a5254291040d22fd80180262aac5ada37679ed09247905eac. Snapshot: pk5-capture-sha256:c317f5a97bfee193308ac78372dcd4604e7bf2b81de19238ef0c897be1417c96.

Każdy z 24 rekordów ma publication_ts_utc **2026-12-03T02:05:51.286000+00:00**. Indywidualna publikacja, początek i koniec pobrania są przed właściwym cutoffem dostawy 04.12: **2026-12-03 09:50 Europe/Warsaw = 08:50 UTC**. Okresy UTC obejmują 03.12 23:00–04.12 22:00. H01/H24: **14886.00000 / 15180.00000 MW**. Względem trzynastu wcześniejszych profili liczba zmienionych wartości wynosi **24/24/24/24/24/24/23/24/24/24/24/24/6**. Wszystkie indywidualne publikacje są nowsze; jednakowe końce profilu względem trzynastego odczytu nie oznaczają braku rewizji pozostałych okresów.

Nowy tests/test_pk5_december4_fourteenth.py niezależnie od adaptera odtwarza mapy oryginalnego JSON (koniec okresu PSE minus godzina, Decimal JWCD, publication_ts), sprawdza metadane, rozmiary, hashe, identyfikatory, 24 okresy UTC i dostępność czasową. Weryfikuje pełne listy zmienionych okresów, wybór całego czternastego profilu we wszystkich **28 uporządkowaniach**, odrzucenie trzynastu poprzednich jako SUPERSEDED_JWCD_PUBLICATIONS, obie kolejności CLI --require-selection (exit 0, zgodny JSON, pusty stderr) i niezmienność bajtów wszystkich **28 plików źródłowych**. Lokalnie: **1 test OK w 0.593 s**. Pełny CI z izolowanym PostgreSQL zostanie sprawdzony po publikacji; nie deklarujemy jego wyniku z góry.

Brak Fix1 dla 04.12 i nowej pary treningowej. Raport jedenastu par pozostaje niezmieniony; pełne rzeczywiste okna 30/60/90D i wspólna próbka rankingu nadal niekompletne. Zachowano oryginalne źródło, analiza używa wyłącznie JWCD i dowodów czasowych. Bez zmian wcześniejszych źródeł/audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 i harmonogramów; bez sekretów produkcyjnych, nowych automatyzacji i fikcyjnych historycznych pobrań.


## 2026-12-03 — piętnasty rzeczywisty odczyt PK5 dla 2026-12-04

Zweryfikowano aktualny head 5940e810ee32f79685a324e64f4c746a6ed56e77, checkpoint, PR #2 (otwarty, osobny head shadow/tge-parser-validation-20261029), drzewo plików i zakończony CI 47018348159: **862 testy OK w 248.159 s**. Przed zapisem ponownie sprawdzono head i zakończenie kontroli; brak nowego commita i aktywnego cyklu modyfikacji.

Dodano nowy fixture tests/fixtures/pse_pk5_delivery_2026-12-04_fifteenth/ (oryginalny JSON.gz z mtime=0 i capture.json). Oficjalny endpoint PK5, HTTP 200, zgodny response_url bez przekierowania, **18688 bajtów, 24 rekordy**. Rzeczywiste pobranie **2026-12-03T03:16:25.857196+00:00–03:16:32.105029+00:00**, czyli **2026-12-03 04:16:25–04:16:32 Europe/Warsaw**. Raw SHA-256: c8ee3cf558690e14070fd4a2ec8dd071d4fc1f5109135171163ab38b3fed49d4. Snapshot: pk5-capture-sha256:3b2a620a2930ea13ad8be4284fcfc60b31e77f16a70abb31dd8e7cd8949c0d99.

Każdy z 24 rekordów ma publication_ts_utc **2026-12-03T03:06:57.444000+00:00**. Indywidualna publikacja, początek i koniec pobrania są przed właściwym cutoffem dostawy 04.12: **2026-12-03 09:50 Europe/Warsaw = 08:50 UTC**. Okresy UTC obejmują 03.12 23:00–04.12 22:00. H01/H24: **14763.00000 / 15070.00000 MW**. Względem każdego z czternastu wcześniejszych profili zmieniły się wszystkie 24 wartości JWCD i wszystkie indywidualne publikacje są nowsze.

Nowy tests/test_pk5_december4_fifteenth.py niezależnie od adaptera odtwarza mapy oryginalnego JSON (koniec okresu PSE minus godzina, Decimal JWCD, publication_ts), sprawdza metadane, rozmiary, hashe, identyfikatory, 24 okresy UTC i dostępność czasową. Weryfikuje pełne listy zmienionych okresów, wybór całego piętnastego profilu we wszystkich **30 uporządkowaniach**, odrzucenie czternastu poprzednich jako SUPERSEDED_JWCD_PUBLICATIONS, obie kolejności CLI --require-selection (exit 0, zgodny JSON, pusty stderr) i niezmienność bajtów wszystkich **30 plików źródłowych**. Lokalnie: **1 test OK w 0.633 s**. Pełny CI z izolowanym PostgreSQL zostanie sprawdzony po publikacji; nie deklarujemy jego wyniku z góry.

Brak Fix1 dla 04.12 i nowej pary treningowej. Raport jedenastu par pozostaje niezmieniony; pełne rzeczywiste okna 30/60/90D i wspólna próbka rankingu nadal niekompletne. Zachowano oryginalne źródło, analiza używa wyłącznie JWCD i dowodów czasowych. Bez zmian wcześniejszych źródeł/audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 i harmonogramów; bez sekretów produkcyjnych, nowych automatyzacji i fikcyjnych historycznych pobrań.


## 2026-12-03 — szesnasty rzeczywisty odczyt PK5 dla 2026-12-04

Zweryfikowano aktualny head e0a9767fff4f9cf62d9f6b7c2b94c502481ed481, checkpoint, PR #2 (otwarty, osobny head shadow/tge-parser-validation-20261029), drzewo plików i zakończony CI 47026525598: **863 testy OK w 315.411 s**. Przed zapisem ponownie sprawdzono head i zakończenie kontroli; brak nowego commita i aktywnego cyklu modyfikacji.

Dodano nowy fixture tests/fixtures/pse_pk5_delivery_2026-12-04_sixteenth/ (oryginalny JSON.gz z mtime=0 i capture.json). Oficjalny endpoint PK5, HTTP 200, zgodny response_url bez przekierowania, **18687 bajtów, 24 rekordy**. Rzeczywiste pobranie **2026-12-03T04:19:35.223172+00:00–04:19:41.880139+00:00**, czyli **2026-12-03 05:19:35–05:19:41 Europe/Warsaw**. Raw SHA-256: 182a95d37fae210d549f8c65e10421dbfb644484bce0d79ca408ddd18cd59d14. Snapshot: pk5-capture-sha256:62efd04d86e6b4e38953281629933a188655303ab33a6c1e33412f2b497ace5c.

Indywidualne publication_ts_utc: **2026-12-03T04:06:22.764000+00:00 × 10**, **2026-12-03T04:15:41.460000+00:00 × 14**. Publikacja każdego rekordu, początek i koniec pobrania są przed właściwym cutoffem dostawy 04.12: **2026-12-03 09:50 Europe/Warsaw = 08:50 UTC**. Okresy UTC obejmują 03.12 23:00–04.12 22:00. H01/H24: **14886.00000 / 15165.00000 MW**. Względem piętnastu wcześniejszych profili liczba zmienionych wartości wynosi **24/24/24/24/24/24/24/24/24/24/24/24/21/20/24**. Wszystkie indywidualne publikacje są nowsze, także przy niezmienionych wartościach.

Nowy tests/test_pk5_december4_sixteenth.py niezależnie od adaptera odtwarza mapy oryginalnego JSON (koniec okresu PSE minus godzina, Decimal JWCD, publication_ts), sprawdza metadane, rozmiary, hashe, identyfikatory, 24 okresy UTC i dostępność czasową. Weryfikuje pełne listy zmienionych okresów, wybór całego szesnastego profilu we wszystkich **32 uporządkowaniach**, odrzucenie piętnastu poprzednich jako SUPERSEDED_JWCD_PUBLICATIONS, obie kolejności CLI --require-selection (exit 0, zgodny JSON, pusty stderr) i niezmienność bajtów wszystkich **32 plików źródłowych**. Lokalnie: **1 test OK w 0.648 s**. Pełny CI z izolowanym PostgreSQL zostanie sprawdzony po publikacji; nie deklarujemy jego wyniku z góry.

Brak Fix1 dla 04.12 i nowej pary treningowej. Raport jedenastu par pozostaje niezmieniony; pełne rzeczywiste okna 30/60/90D i wspólna próbka rankingu nadal niekompletne. Zachowano oryginalne źródło, analiza używa wyłącznie JWCD i dowodów czasowych. Bez zmian wcześniejszych źródeł/audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 i harmonogramów; bez sekretów produkcyjnych, nowych automatyzacji i fikcyjnych historycznych pobrań.


## 2026-12-03 — siedemnasty rzeczywisty odczyt PK5 dla 2026-12-04

Zweryfikowano aktualny head fad38abc1a721fcf6498b0cabc46bcb3c0874c5e, checkpoint, PR #2 (otwarty, osobny head shadow/tge-parser-validation-20261029), drzewo plików i zakończony CI 47034570486: **864 testy OK w 312.207 s**. Przed zapisem ponownie sprawdzono head i zakończenie kontroli; brak nowego commita i aktywnego cyklu modyfikacji.

Dodano nowy fixture tests/fixtures/pse_pk5_delivery_2026-12-04_seventeenth/ (oryginalny JSON.gz z mtime=0 i capture.json). Oficjalny endpoint PK5, HTTP 200, zgodny response_url bez przekierowania, **18686 bajtów, 24 rekordy**. Rzeczywiste pobranie **2026-12-03T05:13:28.439148+00:00–05:13:33.616355+00:00**, czyli **2026-12-03 06:13:28–06:13:33 Europe/Warsaw**. Raw SHA-256: bb313aa340136451338a151d4721b027bbd59ef57e43b77a677791fcf913f00f. Snapshot: pk5-capture-sha256:4fbfbde52945dde498ca764efe022fe43e687cb2c056654b2c2d12d8e233154d.

Każdy z 24 rekordów ma publication_ts_utc **2026-12-03T05:05:16.254000+00:00**. Indywidualna publikacja, początek i koniec pobrania są przed właściwym cutoffem dostawy 04.12: **2026-12-03 09:50 Europe/Warsaw = 08:50 UTC**. Okresy UTC obejmują 03.12 23:00–04.12 22:00. H01/H24: **14887.00000 / 15160.00000 MW**. Względem szesnastu wcześniejszych profili liczba zmienionych wartości wynosi **24/24/24/24/24/24/23/24/24/24/24/24/23/23/24/22**. Wszystkie indywidualne publikacje są nowsze, także przy niezmienionych wartościach.

Nowy tests/test_pk5_december4_seventeenth.py niezależnie od adaptera odtwarza mapy oryginalnego JSON (koniec okresu PSE minus godzina, Decimal JWCD, publication_ts), sprawdza metadane, rozmiary, hashe, identyfikatory, 24 okresy UTC i dostępność czasową. Weryfikuje pełne listy zmienionych okresów, wybór całego siedemnastego profilu we wszystkich **34 uporządkowaniach**, odrzucenie szesnastu poprzednich jako SUPERSEDED_JWCD_PUBLICATIONS, obie kolejności CLI --require-selection (exit 0, zgodny JSON, pusty stderr) i niezmienność bajtów wszystkich **34 plików źródłowych**. Lokalnie: **1 test OK w 0.813 s**. Pełny CI z izolowanym PostgreSQL zostanie sprawdzony po publikacji; nie deklarujemy jego wyniku z góry.

Brak Fix1 dla 04.12 i nowej pary treningowej. Raport jedenastu par pozostaje niezmieniony; pełne rzeczywiste okna 30/60/90D i wspólna próbka rankingu nadal niekompletne. Zachowano oryginalne źródło, analiza używa wyłącznie JWCD i dowodów czasowych. Bez zmian wcześniejszych źródeł/audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 i harmonogramów; bez sekretów produkcyjnych, nowych automatyzacji i fikcyjnych historycznych pobrań.


## 2026-12-03 — osiemnasty rzeczywisty odczyt PK5 dla 2026-12-04

Zweryfikowano aktualny head 2ea1d5bf288a7f02410ac3d8b40c55a5dd425330, checkpoint, PR #2 (otwarty, osobny head shadow/tge-parser-validation-20261029), drzewo plików i zakończony CI 47041146218: **865 testów OK w 312.857 s**. Przed zapisem ponownie sprawdzono head i zakończenie kontroli; brak nowego commita i aktywnego cyklu modyfikacji.

Dodano nowy fixture tests/fixtures/pse_pk5_delivery_2026-12-04_eighteenth/ (oryginalny JSON.gz z mtime=0 i capture.json). Oficjalny endpoint PK5, HTTP 200, zgodny response_url bez przekierowania, **18663 bajty, 24 rekordy**. Rzeczywiste pobranie **2026-12-03T06:17:05.689694+00:00–06:17:13.253082+00:00**, czyli **2026-12-03 07:17:05–07:17:13 Europe/Warsaw**. Raw SHA-256: 8281802b9faa982aa31626328a13c98ac76d01a9ea1c0977cfcd71c8eac4930a. Snapshot: pk5-capture-sha256:78c2c60f7f2784efa2a10820991436f30d65225e306da9373c156729f06213de.

Każdy z 24 rekordów ma publication_ts_utc **2026-12-03T06:15:32.499000+00:00**. Indywidualna publikacja, początek i koniec pobrania są przed właściwym cutoffem dostawy 04.12: **2026-12-03 09:50 Europe/Warsaw = 08:50 UTC**. Okresy UTC obejmują 03.12 23:00–04.12 22:00. H01/H24: **14847.00000 / 15203.00000 MW**. Względem każdego z siedemnastu wcześniejszych profili zmieniły się wszystkie 24 wartości JWCD i wszystkie indywidualne publikacje są nowsze.

Nowy tests/test_pk5_december4_eighteenth.py niezależnie od adaptera odtwarza mapy oryginalnego JSON (koniec okresu PSE minus godzina, Decimal JWCD, publication_ts), sprawdza metadane, rozmiary, hashe, identyfikatory, 24 okresy UTC i dostępność czasową. Weryfikuje pełne listy zmienionych okresów, wybór całego osiemnastego profilu we wszystkich **36 uporządkowaniach**, odrzucenie siedemnastu poprzednich jako SUPERSEDED_JWCD_PUBLICATIONS, obie kolejności CLI --require-selection (exit 0, zgodny JSON, pusty stderr) i niezmienność bajtów wszystkich **36 plików źródłowych**. Lokalnie: **1 test OK w 0.803 s**. Pełny CI z izolowanym PostgreSQL zostanie sprawdzony po publikacji; nie deklarujemy jego wyniku z góry.

Brak Fix1 dla 04.12 i nowej pary treningowej. Raport jedenastu par pozostaje niezmieniony; pełne rzeczywiste okna 30/60/90D i wspólna próbka rankingu nadal niekompletne. Zachowano oryginalne źródło, analiza używa wyłącznie JWCD i dowodów czasowych. Bez zmian wcześniejszych źródeł/audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 i harmonogramów; bez sekretów produkcyjnych, nowych automatyzacji i fikcyjnych historycznych pobrań.


## 2026-12-03 — dziewiętnasty rzeczywisty odczyt PK5 dla 2026-12-04

Zweryfikowano aktualny head 9765f48e473bb090746dae12a9aa32517b12164a, checkpoint, PR #2 (otwarty, osobny head shadow/tge-parser-validation-20261029), drzewo plików i zakończony CI 47049030171: **866 testów OK w 403.277 s**. Przed zapisem ponownie sprawdzono head i zakończenie kontroli; brak nowego commita i aktywnego cyklu modyfikacji.

Dodano nowy fixture tests/fixtures/pse_pk5_delivery_2026-12-04_nineteenth/ (oryginalny JSON.gz z mtime=0 i capture.json). Oficjalny endpoint PK5, HTTP 200, zgodny response_url bez przekierowania, **18666 bajtów, 24 rekordy**. Rzeczywiste pobranie **2026-12-03T07:20:06.861176+00:00–07:20:15.921638+00:00**, czyli **2026-12-03 08:20:06–08:20:15 Europe/Warsaw**. Raw SHA-256: 6ca7aea33b88d1a2d4a3ea2a884874f03149f0ad48f7075da0506c0d256d3a40. Snapshot: pk5-capture-sha256:507a5a13f91e510f0f68cd669f4bac8b344522bcf6e62b7a29346d2788dbe974.

Każdy z 24 rekordów ma publication_ts_utc **2026-12-03T07:15:12.374000+00:00**. Indywidualna publikacja, początek i koniec pobrania są przed właściwym cutoffem dostawy 04.12: **2026-12-03 09:50 Europe/Warsaw = 08:50 UTC**. Okresy UTC obejmują 03.12 23:00–04.12 22:00. H01/H24: **14741.00000 / 15154.00000 MW**. Względem osiemnastu wcześniejszych profili liczba zmienionych wartości wynosi **24/24/24/24/24/24/24/24/24/24/24/24/23/23/24/24/24/24**. Wszystkie indywidualne publikacje są nowsze, także przy niezmienionych wartościach.

Nowy tests/test_pk5_december4_nineteenth.py niezależnie od adaptera odtwarza mapy oryginalnego JSON (koniec okresu PSE minus godzina, Decimal JWCD, publication_ts), sprawdza metadane, rozmiary, hashe, identyfikatory, 24 okresy UTC i dostępność czasową. Weryfikuje pełne listy zmienionych okresów, wybór całego dziewiętnastego profilu we wszystkich **38 uporządkowaniach**, odrzucenie osiemnastu poprzednich jako SUPERSEDED_JWCD_PUBLICATIONS, obie kolejności CLI --require-selection (exit 0, zgodny JSON, pusty stderr) i niezmienność bajtów wszystkich **38 plików źródłowych**. Lokalnie: **1 test OK w 0.962 s**. Pełny CI z izolowanym PostgreSQL zostanie sprawdzony po publikacji; nie deklarujemy jego wyniku z góry.

Brak Fix1 dla 04.12 i nowej pary treningowej. Raport jedenastu par pozostaje niezmieniony; pełne rzeczywiste okna 30/60/90D i wspólna próbka rankingu nadal niekompletne. Zachowano oryginalne źródło, analiza używa wyłącznie JWCD i dowodów czasowych. Bez zmian wcześniejszych źródeł/audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 i harmonogramów; bez sekretów produkcyjnych, nowych automatyzacji i fikcyjnych historycznych pobrań.


## 2026-12-03 — dwudziesty rzeczywisty odczyt PK5 dla 2026-12-04

Zweryfikowano aktualny head 0c4e3420f28fc65916246c42fdfd5a6525cc599e, checkpoint, PR #2 (otwarty, osobny head shadow/tge-parser-validation-20261029), drzewo plików i zakończony CI 47057270709: **867 testów OK w 324.428 s**. Przed zapisem ponownie sprawdzono head i zakończenie kontroli; brak nowego commita i aktywnego cyklu modyfikacji.

Dodano nowy fixture tests/fixtures/pse_pk5_delivery_2026-12-04_twentieth/ (oryginalny JSON.gz z mtime=0 i capture.json). Oficjalny endpoint PK5, HTTP 200, zgodny response_url bez przekierowania, **18685 bajtów, 24 rekordy**. Rzeczywiste pobranie **2026-12-03T08:12:03.175808+00:00–08:12:13.343373+00:00**, czyli **2026-12-03 09:12:03–09:12:13 Europe/Warsaw**. Raw SHA-256: 68641f7c8099b8879462b9a7bf1bc4d9577311a5dcd17df9d0ee80166c199e6d. Snapshot: pk5-capture-sha256:dac6fb370a08a74c8ce55c2be45b6b849ebd895428869b62e8b827369a56cddb.

Każdy z 24 rekordów ma publication_ts_utc **2026-12-03T08:06:47.206000+00:00**. Indywidualna publikacja, początek i koniec pobrania są przed właściwym cutoffem dostawy 04.12: **2026-12-03 09:50 Europe/Warsaw = 08:50 UTC**. Okresy UTC obejmują 03.12 23:00–04.12 22:00. H01/H24: **14629.00000 / 15143.00000 MW**. Względem każdego z dziewiętnastu wcześniejszych profili zmieniły się wszystkie 24 wartości JWCD i wszystkie indywidualne publikacje są nowsze.

Nowy tests/test_pk5_december4_twentieth.py niezależnie od adaptera odtwarza mapy oryginalnego JSON (koniec okresu PSE minus godzina, Decimal JWCD, publication_ts), sprawdza metadane, rozmiary, hashe, identyfikatory, 24 okresy UTC i dostępność czasową. Weryfikuje pełne listy zmienionych okresów, wybór całego dwudziestego profilu we wszystkich **40 uporządkowaniach**, odrzucenie dziewiętnastu poprzednich jako SUPERSEDED_JWCD_PUBLICATIONS, obie kolejności CLI --require-selection (exit 0, zgodny JSON, pusty stderr) i niezmienność bajtów wszystkich **40 plików źródłowych**. Lokalnie: **1 test OK w 0.952 s**. Pełny CI z izolowanym PostgreSQL zostanie sprawdzony po publikacji; nie deklarujemy jego wyniku z góry.

Brak Fix1 dla 04.12 i nowej pary treningowej. Raport jedenastu par pozostaje niezmieniony; pełne rzeczywiste okna 30/60/90D i wspólna próbka rankingu nadal niekompletne. Zachowano oryginalne źródło, analiza używa wyłącznie JWCD i dowodów czasowych. Bez zmian wcześniejszych źródeł/audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 i harmonogramów; bez sekretów produkcyjnych, nowych automatyzacji i fikcyjnych historycznych pobrań.


## 2026-12-03 — pierwszy rzeczywisty PK5 dla dostawy 2026-12-05

Zweryfikowano aktualny head 1e4a5e71c031391b251ec86152fe4e72b676fbd4, checkpoint, PR #2 (otwarty, osobny head shadow/tge-parser-validation-20261029), drzewo plików i zakończony CI 47064605464: **868 testów OK w 333.248 s**. Przed zapisem ponownie sprawdzono head i zakończenie kontroli; brak nowego commita i aktywnego cyklu modyfikacji.

Dodano nowy fixture tests/fixtures/pse_pk5_delivery_2026-12-05/ (oryginalny JSON.gz z mtime=0 i capture.json). Oficjalny endpoint PK5, HTTP 200, zgodny response_url bez przekierowania, **18592 bajty, 24 rekordy**. Rzeczywiste pobranie **2026-12-03T09:18:45.226703+00:00–09:18:53.467891+00:00**, czyli **2026-12-03 10:18:45–10:18:53 Europe/Warsaw**. Raw SHA-256: b6fa88694451fdb6faac93e8a8b81168efd5524a0b87db97235b8cf680da2fb7. Snapshot: pk5-capture-sha256:425f62a3ff2fff1d360f6a77b69ad94a0fa09c5f6c57ed4d395ee4f5045684c2.

Indywidualne publication_ts_utc: **2026-12-03T09:05:57.436000+00:00 × 20**, **2026-12-03T09:15:01.132000+00:00 × 4**. Publikacja każdego rekordu, początek i koniec pobrania są przed WŁAŚCIWYM cutoffem dostawy 05.12: **2026-12-04 09:50 Europe/Warsaw = 08:50 UTC**. Odczyt jest po cutoffie dostawy 04.12 i nie jest dowodem wcześniejszej dostępności dla tego dnia. Okresy UTC obejmują 04.12 23:00–05.12 22:00. H01/H24: **13956.00000 / 13844.00000 MW**.

Nowy tests/test_pk5_december5_sources.py niezależnie od adaptera odtwarza mapę oryginalnego JSON (koniec okresu PSE minus godzina, Decimal JWCD, publication_ts), sprawdza metadane HTTP/URL, rozmiar, hash, identyfikator, 24 okresy UTC i dostępność czasową. Potwierdza pełną zgodność wybranego profilu, brak odrzuconych odczytów, brak rewizji, CLI --require-selection (exit 0, zgodny JSON, pusty stderr) i niezmienność bajtów obu plików źródłowych. Lokalnie: **1 test OK w 0.109 s**. Pełny CI z izolowanym PostgreSQL zostanie sprawdzony po publikacji; nie deklarujemy jego wyniku z góry.

Nowy PK5 nie zwiększa liczby sparowanych dni: brak Fix1 dla 05.12; raport jedenastu par pozostaje niezmieniony. Pełne rzeczywiste okna 30/60/90D i wspólna próbka rankingu nadal niekompletne. Zachowano oryginalne źródło, analiza używa wyłącznie JWCD i dowodów czasowych. Bez zmian wcześniejszych źródeł/audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 i harmonogramów; bez sekretów produkcyjnych, nowych automatyzacji i fikcyjnych historycznych pobrań.


## 2026-12-03 — rzeczywisty Fix1 dla dostawy 2026-12-04 i połączenie z 20 PK5

Zweryfikowano aktualny head 76cf6552e86b044e8cb210aa12547d7614eaaf95, checkpoint, PR #2 (otwarty, osobny head shadow/tge-parser-validation-20261029), drzewo plików i zakończony CI 47074993318: **869 testów OK w 245.256 s**. Przed zapisem ponownie sprawdzono head i zakończenie kontroli; brak nowego commita i aktywnego cyklu modyfikacji.

Nowy fixture tests/fixtures/tge_delivery_2026-12-04/: manifest, oryginalny HTML.gz (mtime=0) i CSV z niezależnej ekstrakcji XPath z TEGO SAMEGO oficjalnego HTML (nie niezależny oficjalny eksport). Oficjalna sesja **https://tge.pl/energia-elektryczna-rdn?dateShow=03-12-2026**, HTTP 200, **282521 bajtów, 24 ceny Fixing I**. Rzeczywiste pobranie **2026-12-03T10:12:00.459980+00:00–10:12:12.894873+00:00**, czyli **11:12:00–11:12:12 Europe/Warsaw**. Raw SHA-256: 1be9570e96d19fdd5fbc82a710da90ead0212e27131bcf72061710e66a5d34a9. CSV SHA-256: 1e5a9435d7613d9fb2c58444bee01e8d47f40b181c7fd97f8b6a2cc5b7d5306a. H01/H24: **1076.71 / 1100.07 PLN/MWh**; jawne okresy UTC 03.12 23:00–04.12 22:00.

Nowy tests/test_tge_december4_sources.py: **3 testy OK lokalnie w 2.654 s**. Pełna zgodność parsera, niezależnej ekstrakcji XPath, CSV i kanonicznych 24 okresów UTC; dokładne hashe/rozmiar/czasy. Połączenie całego najnowszego profilu z 20 rzeczywistych PK5 dostawy 04.12, niezależność od kolejności (40 pozycji/kierunków), odrzucenie 19 wcześniejszych jako SUPERSEDED_JWCD_PUBLICATIONS, niezmienność 43 plików źródłowych. Wybrany PK5: dac6fb370a08a74c8ce55c2be45b6b849ebd895428869b62e8b827369a56cddb; H01/H24 JWCD **14629.00000 / 15143.00000 MW**. Publikacja każdego rekordu oraz początek i koniec pobrania PK5 przed cutoffem **03.12 09:50 Europe/Warsaw**. Actual_available_at jest rzeczywistym końcem pobrania TGE **10:12:12.894873 UTC**, bez cofania do czasu fixingu czy cutoffu. Test pojedynczej pary przed i dokładnie na tym czasie nadal daje **0 wspólnych dni/okresów i pusty ranking**, bez tworzenia fikcyjnej historii treningowej.

To nowa rzeczywista para źródeł, ale zbiorczy raport jedenastu par pozostaje niezmieniony; aktualizacja zbiorczego audytu oraz scoring/archiwizacja nowej pary stanowią następne ograniczone kroki. Pełne rzeczywiste okna 30/60/90D nadal niekompletne. Pełny CI z izolowanym PostgreSQL zostanie sprawdzony po publikacji; nie deklarujemy jego wyniku z góry. Bez zmian wcześniejszych źródeł/audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 i harmonogramów; bez sekretów produkcyjnych, nowych automatyzacji i fikcyjnych timestampów.


## 2026-12-03 — kontrola scoringu i PostgreSQL dla rzeczywistej pary 2026-12-04

Zweryfikowano aktualny head 4b10948eaeb864e77788b60d8ef27d1c6fe0a270, checkpoint, PR #2 (otwarty, osobny head shadow/tge-parser-validation-20261029), drzewo plików i zakończony CI 47083901285: **872 testy OK w 254.827 s**. Przed zapisem ponownie sprawdzono head i zakończenie kontroli; brak nowego commita i aktywnego cyklu modyfikacji.

Dodano wyłącznie tests/test_tge_december4_scores.py i ten checkpoint; oryginalne fixture pozostają niezmienione. Syntetyczny sygnał kontrolny JWCD/20 wykorzystuje zachowany PK5 z 20. odczytu dostawy 04.12 (publikacje oraz początek/koniec pobrania przed D-1 09:50 Europe/Warsaw) i rzeczywisty Fix1. To test przepływu, nie wytrenowana ani wydana prognoza i nie wynik skuteczności modelu. Niezależny oracle Fraction z oryginalnego PSE JSON oraz CSV TGE: **MAE 1200.549583333333**, **bias -1200.549583333333 PLN/MWh**, **MAPE 52.030177194794%**, **WAPE 58.211357574538%**, 24 okresy, 0 zerowych cen. Test potwierdza zgodność wszystkich metryk i niezmienność pięciu plików źródłowych.

Dwa nowe testy integracyjne używają wyłącznie jawnego FIX1_SHADOW_TEST_DSN i istniejącej ochrony połączenia z lokalną bazą testową. Pierwszy: INSERT i dwa REPLAY archiwum bez zmian jego tabel; scoring blokowany mikrosekundę przed rzeczywistą dostępnością Fix1 **2026-12-03T10:12:12.894873+00:00**, INSERT dokładnie wtedy, następnie REPLAY z CSV i bez CSV, jeden wynik, brak obejścia dostępności przez istniejący wynik. Drugi: kontrolowana lokalna zmiana H01 **1076.71→1077.71**, zgodnie w HTML/CSV/hashu, bez zmiany innych godzin; QUARANTINE bez nadpisania cen i wyniku, powtórzenie konfliktu i oryginału nadal w kwarantannie, blokada scoringu dla starej/nowej tożsamości i CSV/None, niezmienność czterech tabel po powtórzeniach. Zmieniony HTML jest wyłącznie syntetycznym konfliktem w pamięci, nigdy oficjalną obserwacją.

Lokalnie: **1 test OK, 2 integracyjne pominięte (brak jawnego testowego DSN), 0.032 s**. Dodatkowo lokalnie potwierdzono poprawne przygotowanie konfliktu i zmianę tylko H01. Pełne wykonanie dwóch testów PostgreSQL i całego zestawu zostanie sprawdzone w istniejącym CI po publikacji; ten checkpoint nie deklaruje wyniku z góry.

Zbiorczy raport jedenastu par pozostaje niezmieniony; aktualizacja audytu do nowej pary to następny ograniczony krok. Pełne rzeczywiste okna 30/60/90D i wspólna próbka rankingu nadal niekompletne. Bez zmian wcześniejszych źródeł/audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 i harmonogramów; bez sekretów produkcyjnych, nowych automatyzacji i fikcyjnych timestampów.


## 2026-12-03 — zbiorczy checkpoint dwunastu rzeczywistych par PK5/Fix1

Zweryfikowano aktualny head 163569b5150a4bc7888f1a82c9518713d4e5b0f0, checkpoint, PR #2 (otwarty, osobny head shadow/tge-parser-validation-20261029), drzewo plików i zakończony CI 47094381619: **875 testów OK w 331.604 s**, w tym oba nowe testy PostgreSQL dla 04.12. Przed zapisem ponownie sprawdzono head i zakończenie kontroli; brak nowego commita i aktywnego cyklu modyfikacji.

Dodano nowy, odtwarzalny raport docs/validation/paired_source_audit_2026-12-04.json (**178293 bajty**) i tests/test_twelve_day_source_checkpoint.py. Source_commit wskazuje powyższy head, evaluated_at_utc **2026-12-03T10:12:12.894873+00:00**, rzeczywisty koniec pobrania Fix1 dostawy 04.12. Jawne grupy: 20/21/22/24/25/26/27/28 listopada i 1/2/3/4 grudnia; liczby PK5 **1/1/4/6/8/12/13/9/7/18/20/20 = 119**, 12 manifestów Fix1, **274 pliki źródłowe, 288 unikalnych okresów**. Model_ready_days i complete_pair_days **12**, najdłuższy ciąg nadal **5 dni**. Wszystkie dodane pary to doby 24h; nie rozszerza to walidacji rzeczywistych dób 23/25h.

Każdy rekord PK5 ma publication_ts, początek i koniec pobrania przed własnym cutoffem **D-1 09:50 Europe/Warsaw**. Oddzielny audyt dostępności Fix1 według celu: 29/30 listopada **7 z 8** wcześniejszych dni (Fix1 28.11 pobrano dopiero 29.11 21:15:07.301535 UTC), 01.12 **8/8**, 02.12 **9/9**, 03.12 **10/10**, 04.12 **11/11**, 05.12 **12/12**. Ostatni punkt jest obliczeniem kalendarzowym przyszłego cutoffu, nie wydaną prognozą. Nie cofano actual_available_at nowego Fix1 do poranka.

Walk-forward na zakresie celów 23.11–05.12: **13 dni kalendarzowych**, brak źródeł dla 23/29/30 listopada i 5 grudnia (4 dni), **9 dopuszczonych, lecz niescorowanych celów**, **0 wspólnych dni/okresów i pusty ranking**. Dla celu 04.12 jest 11 wcześniejszych dni; nadal brakuje **19/49/79** dla okien 30/60/90D. Brak pełnego okna nie jest uzupełniany fikcyjną historią ani późniejszymi pobraniami.

Dwa testy lokalne **OK w 30.154 s**: 24 pozycje/kierunki grupy 04.12 w kolekcji, pełna zgodność raportu i dostępności, kontrola chronologii każdego rekordu oraz niezmienność SHA-256 **276 plików** (274 źródła, nowy raport i wcześniejszy raport 11 par). CLI w obu kierunkach daje ten sam pełny JSON: diagnostycznie exit 0, --require-common-sample exit 3, pusty stderr. Pierwszy przebieg wykrył pominięty cel 04.12 w nowej tabeli dostępności; uzupełniono go i oba testy wykonano ponownie pomyślnie. Wcześniejszy raport pozostaje niezmieniony. Pełny CI z izolowanym PostgreSQL zostanie sprawdzony po publikacji; nie deklarujemy wyniku z góry.

Bez zmian wcześniejszych źródeł/audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 i harmonogramów; bez Ridge/PV/wiatru/P1/P2, sekretów produkcyjnych, nowych automatyzacji i fikcyjnych timestampów.


## 2026-12-03 — drugi rzeczywisty odczyt PK5 dla 2026-12-05

Zweryfikowano aktualny head e4df5b422012b4976590574810cf22ecde16e974, checkpoint, PR #2 (otwarty, osobny head shadow/tge-parser-validation-20261029), drzewo plików i zakończony CI 47104479792: **877 testów OK w 360.161 s**. Przed zapisem ponownie sprawdzono head i zakończenie kontroli; brak nowego commita i aktywnego cyklu modyfikacji.

Dodano nowy fixture tests/fixtures/pse_pk5_delivery_2026-12-05_second/ (oryginalny JSON.gz z mtime=0 i capture.json). Oficjalny endpoint PK5, HTTP 200, zgodny response_url bez przekierowania, **18592 bajty, 24 rekordy**. Rzeczywiste pobranie **2026-12-03T13:12:42.579123+00:00–13:13:04.506178+00:00**, czyli **2026-12-03 14:12:42–14:13:04 Europe/Warsaw**. Raw SHA-256: aa4e93715e6c6ea02b71421a972e819e68eaf4d2aff6533a105f11617a440e60. Snapshot: pk5-capture-sha256:e5926e1a400a799fcfe4b5aaf72bd123332c81f56fcd5e055e506aea46bea99e.

Każdy z 24 rekordów ma publication_ts_utc **2026-12-03T13:07:56.802000+00:00**. Indywidualna publikacja, początek i koniec pobrania są przed WŁAŚCIWYM cutoffem dostawy 05.12: **2026-12-04 09:50 Europe/Warsaw = 08:50 UTC**. Odczyt nie jest dowodem dostępności przed wcześniejszym cutoffem dostawy 04.12. Okresy UTC obejmują 04.12 23:00–05.12 22:00. H01/H24: **13842.00000 / 13951.00000 MW**. Względem pierwszego profilu zmieniły się wszystkie 24 wartości i wszystkie indywidualne publikacje są nowsze. Nie dopisano fikcyjnych odczytów pomiędzy tymi dwoma rzeczywistymi pobraniami.

Nowy tests/test_pk5_december5_second.py niezależnie od adaptera odtwarza mapy obu oryginalnych JSON (koniec okresu PSE minus godzina, Decimal JWCD, publication_ts), sprawdza metadane, rozmiary, hashe, identyfikatory, 24 okresy UTC i dostępność czasową. Weryfikuje pełną listę zmienionych okresów, wybór całego drugiego profilu w obu kolejnościach, odrzucenie pierwszego jako SUPERSEDED_JWCD_PUBLICATIONS, obie kolejności CLI --require-selection (exit 0, zgodny JSON, pusty stderr) i niezmienność bajtów wszystkich **4 plików źródłowych**. Lokalnie: **1 test OK w 0.138 s**. Pełny CI z izolowanym PostgreSQL zostanie sprawdzony po publikacji; nie deklarujemy wyniku z góry.

Brak Fix1 dla 05.12 i nowej pary treningowej. Raport dwunastu par pozostaje niezmieniony; pełne rzeczywiste okna 30/60/90D i wspólna próbka rankingu nadal niekompletne. Zachowano oryginalne źródło, analiza używa wyłącznie JWCD i dowodów czasowych. Bez zmian wcześniejszych źródeł/audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 i harmonogramów; bez sekretów produkcyjnych, nowych automatyzacji i fikcyjnych timestampów.


## 2026-12-03 — trzeci rzeczywisty odczyt PK5 dla 2026-12-05

Zweryfikowano aktualny head 0be14e3825c5b6282cfc1a41a47d5bc259bc0c60, checkpoint, PR #2 (otwarty, osobny head shadow/tge-parser-validation-20261029), drzewo plików i zakończony CI 47113601429: **878 testów OK w 501.048 s**. Przed zapisem ponownie sprawdzono head i zakończenie kontroli; brak nowego commita i aktywnego cyklu modyfikacji.

Dodano nowy fixture tests/fixtures/pse_pk5_delivery_2026-12-05_third/ (oryginalny JSON.gz z mtime=0 i capture.json). Oficjalny endpoint PK5, HTTP 200, zgodny response_url bez przekierowania, **18558 bajtów, 24 rekordy**. Rzeczywiste pobranie **2026-12-03T14:13:14.385459+00:00–14:13:28.761791+00:00**, czyli **2026-12-03 15:13:14–15:13:28 Europe/Warsaw**. Raw SHA-256: 711723da78f68b9afcb525e17b10084fd431bb4ee9792647f39e582ef7f884f7. Snapshot: pk5-capture-sha256:a9b4de93e7d5994d54a43a01312b7d1a20f7eeeca09b47b190adc04d3afeef64.

Każdy z 24 rekordów ma publication_ts_utc **2026-12-03T14:06:20.328000+00:00**. Indywidualna publikacja, początek i koniec pobrania są przed WŁAŚCIWYM cutoffem dostawy 05.12: **2026-12-04 09:50 Europe/Warsaw = 08:50 UTC**. Odczyt nie jest dowodem dostępności przed wcześniejszym cutoffem dostawy 04.12. Okresy UTC obejmują 04.12 23:00–05.12 22:00. H01/H24: **13870.00000 / 13866.00000 MW**. Względem obu wcześniejszych profili zmieniły się wszystkie 24 wartości i wszystkie indywidualne publikacje są nowsze.

Nowy tests/test_pk5_december5_third.py niezależnie od adaptera odtwarza mapy trzech oryginalnych JSON (koniec okresu PSE minus godzina, Decimal JWCD, publication_ts), sprawdza metadane, rozmiary, hashe, identyfikatory, 24 okresy UTC i dostępność czasową. Weryfikuje pełne listy zmienionych okresów, wybór całego trzeciego profilu we wszystkich **6 uporządkowaniach**, odrzucenie dwóch wcześniejszych jako SUPERSEDED_JWCD_PUBLICATIONS, obie kolejności CLI --require-selection (exit 0, zgodny JSON, pusty stderr) i niezmienność bajtów wszystkich **6 plików źródłowych**. Lokalnie: **1 test OK w 0.176 s**. Pełny CI z izolowanym PostgreSQL zostanie sprawdzony po publikacji; nie deklarujemy wyniku z góry.

Brak Fix1 dla 05.12 i nowej pary treningowej. Raport dwunastu par pozostaje niezmieniony; pełne rzeczywiste okna 30/60/90D i wspólna próbka rankingu nadal niekompletne. Zachowano oryginalne źródło, analiza używa wyłącznie JWCD i dowodów czasowych. Bez zmian wcześniejszych źródeł/audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 i harmonogramów; bez sekretów produkcyjnych, nowych automatyzacji i fikcyjnych timestampów.


## 2026-12-03 — czwarty PK5 dla 2026-12-05: rzeczywista częściowa rewizja publikacji

Zweryfikowano aktualny head 1878620fb2f8a622e02079207038dcd9c5c341b7, checkpoint, PR #2 (otwarty, osobny head shadow/tge-parser-validation-20261029), drzewo plików i zakończony CI 47124454574: **879 testów OK w 501.625 s**. Przed zapisem ponownie sprawdzono head i zakończenie kontroli; brak nowego commita i aktywnego cyklu modyfikacji.

Dodano nowy fixture tests/fixtures/pse_pk5_delivery_2026-12-05_fourth/ (oryginalny JSON.gz z mtime=0 i capture.json). Oficjalny endpoint PK5, HTTP 200, zgodny response_url bez przekierowania, **18558 bajtów, 24 rekordy**. Rzeczywiste pobranie **2026-12-03T15:18:35.039891+00:00–15:18:49.429757+00:00**, czyli **2026-12-03 16:18:35–16:18:49 Europe/Warsaw**. Raw SHA-256: d4ae9c0c1d5ed1d031fadd7e2cc81f2498130e50fb45f2ba9850040432f118f6. Snapshot: pk5-capture-sha256:0aa89332f83bb50c8af9291ef2dc5fc04d5039508f69961e96540c5b33845003.

Indywidualne publication_ts_utc: **2026-12-03T14:06:20.328000+00:00 × 11**, **2026-12-03T14:15:46.374000+00:00 × 13**. Względem trzeciego odczytu dokładnie 13 okresów ma nowszą publikację, 11 zachowuje tę samą, żaden nie cofa publikacji. Zmieniły się **3 wartości JWCD**, mimo niezmienionych H01/H24 **13870.00000 / 13866.00000 MW**. Względem pierwszego i drugiego profilu zmieniły się wszystkie 24 wartości. Publikacja każdego rekordu oraz początek i koniec pobrania są przed WŁAŚCIWYM cutoffem dostawy 05.12: **2026-12-04 09:50 Europe/Warsaw = 08:50 UTC**. Odczyt nie jest dowodem dostępności przed wcześniejszym cutoffem dostawy 04.12. Okresy UTC obejmują 04.12 23:00–05.12 22:00.

Nowy tests/test_pk5_december5_fourth.py niezależnie od adaptera odtwarza mapy czterech oryginalnych JSON (koniec okresu PSE minus godzina, Decimal JWCD, publication_ts), sprawdza metadane, rozmiary, hashe, identyfikatory, 24 okresy UTC i dostępność czasową. Jawnie potwierdza 13 nowszych i 11 równych publikacji oraz pełne listy zmienionych okresów **24/24/3**. Wybór całego czwartego profilu we wszystkich **8 uporządkowaniach**, odrzucenie trzech wcześniejszych jako SUPERSEDED_JWCD_PUBLICATIONS, obie kolejności CLI --require-selection (exit 0, zgodny JSON, pusty stderr), niezmienność bajtów wszystkich **8 plików źródłowych**. Lokalnie: **1 test OK w 0.180 s**. Pełny CI z izolowanym PostgreSQL zostanie sprawdzony po publikacji; nie deklarujemy wyniku z góry.

Brak Fix1 dla 05.12 i nowej pary treningowej. Raport dwunastu par pozostaje niezmieniony; pełne rzeczywiste okna 30/60/90D i wspólna próbka rankingu nadal niekompletne. Zachowano oryginalne źródło, analiza używa wyłącznie JWCD i dowodów czasowych. Bez zmian wcześniejszych źródeł/audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 i harmonogramów; bez sekretów produkcyjnych, nowych automatyzacji i fikcyjnych timestampów.


## 2026-12-03 — piąty PK5 dla 2026-12-05: kolejna częściowa rewizja publikacji

Zweryfikowano aktualny head 66524420fb94d2cad14f2739b86301d52b34acad, checkpoint, PR #2 (otwarty, osobny head shadow/tge-parser-validation-20261029), drzewo plików i zakończony CI 47137304278: **880 testów OK w 363.834 s**. Przejściowy błąd odczytu metadanych PR ustąpił po ponowieniu. Przed zapisem ponownie sprawdzono head i zakończenie kontroli; brak nowego commita i aktywnego cyklu modyfikacji.

Dodano nowy fixture tests/fixtures/pse_pk5_delivery_2026-12-05_fifth/ (oryginalny JSON.gz z mtime=0 i capture.json). Oficjalny endpoint PK5, HTTP 200, zgodny response_url bez przekierowania, **18558 bajtów, 24 rekordy**. Rzeczywiste pobranie **2026-12-03T16:14:37.644474+00:00–16:14:45.475900+00:00**, czyli **2026-12-03 17:14:37–17:14:45 Europe/Warsaw**. Raw SHA-256: fd673b0b81a98ca877a263bda5173e58aad26db2e7ba790523dc4d97f5e5e8de. Snapshot: pk5-capture-sha256:4ce1768619da4f8e4769ec381c236e72ff2bdd68f3e0534f2a6cb83f772fccd6.

Indywidualne publication_ts_utc: **2026-12-03T14:06:20.328000+00:00 × 11**, **2026-12-03T14:26:47.305000+00:00 × 13**. Względem czwartego odczytu dokładnie 13 okresów ma nowszą publikację, 11 zachowuje tę samą, żaden nie cofa publikacji. Zmieniły się **2 wartości JWCD**, mimo niezmienionych H01/H24 **13870.00000 / 13866.00000 MW**. Względem czterech wcześniejszych profili liczba zmienionych wartości wynosi **24/24/4/2**. Publikacja każdego rekordu oraz początek i koniec pobrania są przed WŁAŚCIWYM cutoffem dostawy 05.12: **2026-12-04 09:50 Europe/Warsaw = 08:50 UTC**. Odczyt nie jest dowodem dostępności przed wcześniejszym cutoffem dostawy 04.12. Okresy UTC obejmują 04.12 23:00–05.12 22:00.

Nowy tests/test_pk5_december5_fifth.py niezależnie od adaptera odtwarza mapy pięciu oryginalnych JSON (koniec okresu PSE minus godzina, Decimal JWCD, publication_ts), sprawdza metadane, rozmiary, hashe, identyfikatory, 24 okresy UTC i dostępność czasową. Jawnie potwierdza 13 nowszych i 11 równych publikacji oraz pełne listy zmienionych okresów. Wybór całego piątego profilu we wszystkich **10 uporządkowaniach**, odrzucenie czterech wcześniejszych jako SUPERSEDED_JWCD_PUBLICATIONS, obie kolejności CLI --require-selection (exit 0, zgodny JSON, pusty stderr), niezmienność bajtów wszystkich **10 plików źródłowych**. Lokalnie: **1 test OK w 0.226 s**. Pełny CI z izolowanym PostgreSQL zostanie sprawdzony po publikacji; nie deklarujemy wyniku z góry.

Brak Fix1 dla 05.12 i nowej pary treningowej. Raport dwunastu par pozostaje niezmieniony; pełne rzeczywiste okna 30/60/90D i wspólna próbka rankingu nadal niekompletne. Zachowano oryginalne źródło, analiza używa wyłącznie JWCD i dowodów czasowych. Bez zmian wcześniejszych źródeł/audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 i harmonogramów; bez sekretów produkcyjnych, nowych automatyzacji i fikcyjnych timestampów.


## 2026-12-03 — rzeczywiste ponowne pobranie Fix1 2026-12-04 i zachowanie pierwszej akceptacji

Zweryfikowano aktualny head 51c672b09019a7629b3600d813e1daed966bc2e8, checkpoint, PR #2 (otwarty, osobny head shadow/tge-parser-validation-20261029), drzewo plików i zakończony CI 47148510921: **881 testów OK w 502.130 s**. Przed zapisem ponownie sprawdzono head i zakończenie kontroli; brak nowego commita i aktywnego cyklu modyfikacji.

Nowy fixture tests/fixtures/tge_delivery_2026-12-04_recaptured/: manifest, oryginalny HTML.gz (mtime=0) i CSV z niezależnej ekstrakcji XPath z TEGO SAMEGO oficjalnego HTML (nie niezależny oficjalny eksport). Oficjalna sesja https://tge.pl/energia-elektryczna-rdn?dateShow=03-12-2026, HTTP 200, **426720 bajtów, 24 ceny Fixing I**. Rzeczywiste pobranie **2026-12-03T17:14:29.307355+00:00–17:14:40.627416+00:00**, czyli **18:14:29–18:14:40 Europe/Warsaw**. Raw SHA-256: 940328d4358266d80672987cfa64f25df00106dcb1b3c7f13c70a54147a44aa0. CSV SHA-256 **1e5a9435d7613d9fb2c58444bee01e8d47f40b181c7fd97f8b6a2cc5b7d5306a**, identyczne bajty CSV i wszystkie 24 ceny jak przy pierwszym pobraniu; sam HTML i jego hash są inne. Nie zastąpiono pierwszego źródła ani jego timestampów.

Nowy tests/test_tge_december4_recapture.py: lokalnie **1 test OK, 2 integracyjne pominięte bez jawnego testowego DSN, 0.115 s**. Test źródeł potwierdza dokładne czasy/rozmiar/hash, parser i XPath dla 24 cen, zgodność CSV, różny oryginalny HTML i niezmienność sześciu plików. Dwa testy integracyjne wyłącznie na FIX1_SHADOW_TEST_DSN: (1) INSERT pierwszego pobrania, ingest_manifest drugiego/pierwszego/drugiego daje REPLAY bez nowych cen, dwa raw batch, zero kwarantanny, przyjęte ceny/identyfikator/czas pozostają pierwsze; (2) w OBU kolejnościach importu scoring wiąże actual_version i actual_captured_at_utc z pierwszą zaakceptowaną obserwacją, blokuje ocenę mikrosekundę przed jej czasem, INSERT dokładnie wtedy, po imporcie drugiej obserwacji REPLAY z CSV i bez CSV nie zmienia czterech tabel ani nie obchodzi bramki czasu. Kontrolny sygnał JWCD/20 i metryki pochodzą z wcześniejszego testu 04.12; nadal nie są oceną skuteczności wytrenowanego modelu.

Pełne wykonanie nowych testów PostgreSQL i całego zestawu zostanie sprawdzone w istniejącym CI po publikacji; nie deklarujemy wyniku z góry. Raport dwunastu par i wcześniejsze archiwa pozostają niezmienione; ponowne pobranie nie zwiększa liczby dni historii. Pełne okna 30/60/90D nadal niekompletne. Bez zmian produkcyjnego JWCD 90D/FROZEN, Railway, konfiguracji, wdrożeń, PR #2 i harmonogramów; bez sekretów produkcyjnych, nowych automatyzacji i fikcyjnych timestampów.


## 2026-12-03 — szósty rzeczywisty PK5 dla 2026-12-05

Zweryfikowano aktualny head 4622e782d0b37c52891b3bb3c5ab620518e0f87a, checkpoint, PR #2 (otwarty, osobny head shadow/tge-parser-validation-20261029), drzewo plików i zakończony CI 47160379378: **884 testy OK w 359.135 s**, w tym nowe testy PostgreSQL ponownego pobrania TGE. Przed zapisem ponownie sprawdzono head i zakończenie kontroli; brak nowego commita i aktywnego cyklu modyfikacji.

Dodano nowy fixture tests/fixtures/pse_pk5_delivery_2026-12-05_sixth/ (oryginalny JSON.gz z mtime=0 i capture.json). Oficjalny endpoint PK5, HTTP 200, zgodny response_url bez przekierowania, **18558 bajtów, 24 rekordy**. Rzeczywiste pobranie **2026-12-03T18:18:33.888274+00:00–18:18:42.418579+00:00**, czyli **2026-12-03 19:18:33–19:18:42 Europe/Warsaw**. Raw SHA-256: 917234ad681459f77e782a1f788932a3e3cd9fe598872ac64408c5ace19ef745. Snapshot: pk5-capture-sha256:aca9985e2e5b30b5bb90043733622f129982d4a48e557f7f53b333c11be1addc.

Każdy z 24 rekordów ma publication_ts_utc **2026-12-03T14:36:01.598000+00:00**. Względem piątego odczytu wszystkie publikacje są nowsze, 11 wartości JWCD zmienionych; H01/H24 **13870.00000 / 13867.00000 MW**. Względem pięciu wcześniejszych profili liczba zmienionych wartości wynosi **24/24/11/11/11**. Publikacja każdego rekordu oraz początek i koniec pobrania są przed WŁAŚCIWYM cutoffem dostawy 05.12: **2026-12-04 09:50 Europe/Warsaw = 08:50 UTC**. Odczyt nie jest dowodem dostępności przed wcześniejszym cutoffem dostawy 04.12. Okresy UTC obejmują 04.12 23:00–05.12 22:00. Nie dopisano fikcyjnego odczytu w pominiętej godzinie.

Nowy tests/test_pk5_december5_sixth.py niezależnie od adaptera odtwarza mapy sześciu oryginalnych JSON (koniec okresu PSE minus godzina, Decimal JWCD, publication_ts), sprawdza metadane, rozmiary, hashe, identyfikatory, 24 okresy UTC i dostępność czasową. Jawnie potwierdza 24 nowsze i 0 równych publikacji względem piątego odczytu oraz pełne listy zmienionych okresów. Wybór całego szóstego profilu we wszystkich **12 uporządkowaniach**, odrzucenie pięciu wcześniejszych jako SUPERSEDED_JWCD_PUBLICATIONS, obie kolejności CLI --require-selection (exit 0, zgodny JSON, pusty stderr), niezmienność bajtów wszystkich **12 plików źródłowych**. Lokalnie: **1 test OK w 0.395 s**. Pełny CI z izolowanym PostgreSQL zostanie sprawdzony po publikacji; nie deklarujemy wyniku z góry.

Brak Fix1 dla 05.12 i nowej pary treningowej. Raport dwunastu par pozostaje niezmieniony; pełne rzeczywiste okna 30/60/90D i wspólna próbka rankingu nadal niekompletne. Zachowano oryginalne źródło, analiza używa wyłącznie JWCD i dowodów czasowych. Bez zmian wcześniejszych źródeł/audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 i harmonogramów; bez sekretów produkcyjnych, nowych automatyzacji i fikcyjnych timestampów.


## 2026-12-03 — siódmy rzeczywisty PK5 dla 2026-12-05

Zweryfikowano aktualny head b33dad167ad7d038473ffb57491e136b97504149, checkpoint, PR #2 (otwarty, osobny head shadow/tge-parser-validation-20261029), drzewo plików i zakończony CI 47172581573: **885 testów OK w 270.140 s**. Przejściowe rozłączenie lokalnego środowiska podczas przygotowania plików ustąpiło po ponowieniu; pobranie nowego źródła rozpoczęto dopiero po odtworzeniu plików, bez fikcyjnego timestampu. Przed zapisem ponownie sprawdzono head i zakończenie kontroli; brak nowego commita i aktywnego cyklu modyfikacji.

Dodano nowy fixture tests/fixtures/pse_pk5_delivery_2026-12-05_seventh/ (oryginalny JSON.gz z mtime=0 i capture.json). Oficjalny endpoint PK5, HTTP 200, zgodny response_url bez przekierowania, **18558 bajtów, 24 rekordy**. Rzeczywiste pobranie **2026-12-03T19:12:23.908050+00:00–19:12:30.705718+00:00**, czyli **2026-12-03 20:12:23–20:12:30 Europe/Warsaw**. Raw SHA-256: 46a74fe0373d1b70ab14515b8361b799df23f3299d8046d97e307a663d0634fc. Snapshot: pk5-capture-sha256:a796ab2a0d01f6d82266506f7c2e20d26add617f9aa24efed22e72c9aa9d00c5.

Każdy z 24 rekordów ma publication_ts_utc **2026-12-03T15:06:31.969000+00:00**. Względem szóstego odczytu wszystkie publikacje są nowsze, 2 wartości JWCD zmienione, mimo identycznych H01/H24 **13870.00000 / 13867.00000 MW**. Względem sześciu wcześniejszych profili liczba zmienionych wartości wynosi **24/24/11/11/9/2**. Publikacja każdego rekordu oraz początek i koniec pobrania są przed WŁAŚCIWYM cutoffem dostawy 05.12: **2026-12-04 09:50 Europe/Warsaw = 08:50 UTC**. Odczyt nie jest dowodem dostępności przed wcześniejszym cutoffem dostawy 04.12. Okresy UTC obejmują 04.12 23:00–05.12 22:00.

Nowy tests/test_pk5_december5_seventh.py niezależnie od adaptera odtwarza mapy siedmiu oryginalnych JSON (koniec okresu PSE minus godzina, Decimal JWCD, publication_ts), sprawdza metadane, rozmiary, hashe, identyfikatory, 24 okresy UTC i dostępność czasową. Jawnie potwierdza 24 nowsze i 0 równych publikacji względem szóstego odczytu oraz pełne listy zmienionych okresów. Wybór całego siódmego profilu we wszystkich **14 uporządkowaniach**, odrzucenie sześciu wcześniejszych jako SUPERSEDED_JWCD_PUBLICATIONS, obie kolejności CLI --require-selection (exit 0, zgodny JSON, pusty stderr), niezmienność bajtów wszystkich **14 plików źródłowych**. Lokalnie: **1 test OK w 0.352 s**. Pełny CI z izolowanym PostgreSQL zostanie sprawdzony po publikacji; nie deklarujemy wyniku z góry.

Brak Fix1 dla 05.12 i nowej pary treningowej. Raport dwunastu par pozostaje niezmieniony; pełne rzeczywiste okna 30/60/90D i wspólna próbka rankingu nadal niekompletne. Zachowano oryginalne źródło, analiza używa wyłącznie JWCD i dowodów czasowych. Bez zmian wcześniejszych źródeł/audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 i harmonogramów; bez sekretów produkcyjnych, nowych automatyzacji i fikcyjnych timestampów.


## 2026-12-03 — ósmy rzeczywisty PK5 dla 2026-12-05

Zweryfikowano aktualny head be4d8e0813cd1be224051c3aabbb9d6fc4e94d43, checkpoint, PR #2 (otwarty, osobny head shadow/tge-parser-validation-20261029), drzewo plików i zakończony CI 47182653760: **886 testów OK w 504.518 s**. Przed zapisem ponownie sprawdzono head i zakończenie kontroli; brak nowego commita i aktywnego cyklu modyfikacji.

Dodano nowy fixture tests/fixtures/pse_pk5_delivery_2026-12-05_eighth/ (oryginalny JSON.gz z mtime=0 i capture.json). Oficjalny endpoint PK5, HTTP 200, zgodny response_url bez przekierowania, **18559 bajtów, 24 rekordy**. Rzeczywiste pobranie **2026-12-03T20:16:19.681920+00:00–20:16:47.527216+00:00**, czyli **2026-12-03 21:16:19–21:16:47 Europe/Warsaw**. Raw SHA-256: 35e81e358d81a76fdbba5be5799a059028483477ef487caa9f944585e3fd5c38. Snapshot: pk5-capture-sha256:c3db82d15704e9d4f90c94e2bc502b2167a5561f865ae4cbca5636200d2f653b.

Każdy z 24 rekordów ma publication_ts_utc **2026-12-03T16:05:42.349000+00:00**. Względem siódmego odczytu wszystkie publikacje są nowsze, 20 wartości JWCD zmienionych; H01/H24 **13870.00000 / 13866.00000 MW**. Względem siedmiu wcześniejszych profili liczba zmienionych wartości wynosi **24/24/19/19/19/20/20**. Publikacja każdego rekordu oraz początek i koniec pobrania są przed WŁAŚCIWYM cutoffem dostawy 05.12: **2026-12-04 09:50 Europe/Warsaw = 08:50 UTC**. Odczyt nie jest dowodem dostępności przed wcześniejszym cutoffem dostawy 04.12. Okresy UTC obejmują 04.12 23:00–05.12 22:00.

Nowy tests/test_pk5_december5_eighth.py niezależnie od adaptera odtwarza mapy ośmiu oryginalnych JSON (koniec okresu PSE minus godzina, Decimal JWCD, publication_ts), sprawdza metadane, rozmiary, hashe, identyfikatory, 24 okresy UTC i dostępność czasową. Jawnie potwierdza 24 nowsze i 0 równych publikacji względem siódmego odczytu oraz pełne listy zmienionych okresów. Wybór całego ósmego profilu we wszystkich **16 uporządkowaniach**, odrzucenie siedmiu wcześniejszych jako SUPERSEDED_JWCD_PUBLICATIONS, obie kolejności CLI --require-selection (exit 0, zgodny JSON, pusty stderr), niezmienność bajtów wszystkich **16 plików źródłowych**. Lokalnie: **1 test OK w 0.323 s**. Pełny CI z izolowanym PostgreSQL zostanie sprawdzony po publikacji; nie deklarujemy wyniku z góry.

Brak Fix1 dla 05.12 i nowej pary treningowej. Raport dwunastu par pozostaje niezmieniony; pełne rzeczywiste okna 30/60/90D i wspólna próbka rankingu nadal niekompletne. Zachowano oryginalne źródło, analiza używa wyłącznie JWCD i dowodów czasowych. Bez zmian wcześniejszych źródeł/audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 i harmonogramów; bez sekretów produkcyjnych, nowych automatyzacji i fikcyjnych timestampów.


## 2026-12-03 — dziewiąty rzeczywisty PK5 dla 2026-12-05

Zweryfikowano aktualny head 66f25c782d18eb95bd81ff198b3a2c551ada5351, checkpoint, PR #2 (otwarty, osobny head shadow/tge-parser-validation-20261029), drzewo plików i zakończony CI 47194504216: **887 testów OK w 506.707 s**. Przed zapisem ponownie sprawdzono head i zakończenie kontroli; brak nowego commita i aktywnego cyklu modyfikacji.

Dodano nowy fixture tests/fixtures/pse_pk5_delivery_2026-12-05_ninth/ (oryginalny JSON.gz z mtime=0 i capture.json). Oficjalny endpoint PK5, HTTP 200, zgodny response_url bez przekierowania, **18564 bajty, 24 rekordy**. Rzeczywiste pobranie **2026-12-03T21:24:23.405467+00:00–21:24:31.854751+00:00**, czyli **2026-12-03 22:24:23–22:24:31 Europe/Warsaw**. Raw SHA-256: d11baec1b14e2d473e9f35a2ed0c972315c21610e798696d9968434fb665ef3a. Snapshot: pk5-capture-sha256:d9f9a8034958fd6434d7f1ef41b2c2787303db29db90e483057f66c5e1aca77c.

Każdy z 24 rekordów ma publication_ts_utc **2026-12-03T17:36:17.698000+00:00**. Względem ósmego odczytu wszystkie publikacje są nowsze i wszystkie 24 wartości JWCD zmienione; H01/H24 **13860.00000 / 13857.00000 MW**. Względem każdego z ośmiu wcześniejszych profili zmieniły się wszystkie 24 wartości. Publikacja każdego rekordu oraz początek i koniec pobrania są przed WŁAŚCIWYM cutoffem dostawy 05.12: **2026-12-04 09:50 Europe/Warsaw = 08:50 UTC**. Odczyt nie jest dowodem dostępności przed wcześniejszym cutoffem dostawy 04.12. Okresy UTC obejmują 04.12 23:00–05.12 22:00.

Nowy tests/test_pk5_december5_ninth.py niezależnie od adaptera odtwarza mapy dziewięciu oryginalnych JSON (koniec okresu PSE minus godzina, Decimal JWCD, publication_ts), sprawdza metadane, rozmiary, hashe, identyfikatory, 24 okresy UTC i dostępność czasową. Potwierdza pełne listy zmienionych okresów, wybór całego dziewiątego profilu we wszystkich **18 uporządkowaniach**, odrzucenie ośmiu wcześniejszych jako SUPERSEDED_JWCD_PUBLICATIONS, obie kolejności CLI --require-selection (exit 0, zgodny JSON, pusty stderr), niezmienność bajtów wszystkich **18 plików źródłowych**. Pierwsze lokalne wykonanie ujawniło błędny typ oczekiwanych H01/H24 w nowym teście (float zamiast kanonicznego tekstu Decimal); poprawiono wyłącznie oczekiwanie przed publikacją. Ponowne wykonanie: **1 test OK w 0.373 s**. Pełny CI z izolowanym PostgreSQL zostanie sprawdzony po publikacji; nie deklarujemy wyniku z góry.

Brak Fix1 dla 05.12 i nowej pary treningowej. Raport dwunastu par pozostaje niezmieniony; pełne rzeczywiste okna 30/60/90D i wspólna próbka rankingu nadal niekompletne. Zachowano oryginalne źródło, analiza używa wyłącznie JWCD i dowodów czasowych. Bez zmian wcześniejszych źródeł/audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 i harmonogramów; bez sekretów produkcyjnych, nowych automatyzacji i fikcyjnych timestampów.


## 2026-12-03 — dziesiąty rzeczywisty PK5 dla 2026-12-05

Zweryfikowano aktualny head 96ad7cf72b7f0e3a005ad75615c8e22b28c8bfa3, checkpoint, PR #2 (otwarty, osobny head shadow/tge-parser-validation-20261029), drzewo plików i zakończony CI 47206521312: **888 testów OK w 507.400 s**. Przed zapisem ponownie sprawdzono head i zakończenie kontroli; brak nowego commita i aktywnego cyklu modyfikacji.

Dodano nowy fixture tests/fixtures/pse_pk5_delivery_2026-12-05_tenth/ (oryginalny JSON.gz z mtime=0 i capture.json). Oficjalny endpoint PK5, HTTP 200, zgodny response_url bez przekierowania, **18578 bajtów, 24 rekordy**. Rzeczywiste pobranie **2026-12-03T22:21:06.583558+00:00–22:21:14.734507+00:00**, czyli **2026-12-03 23:21:06–23:21:14 Europe/Warsaw**. Raw SHA-256: 0f719237652a96d91404c1206579539b785465578af0b08ed76fe7cd477f56e7. Snapshot: pk5-capture-sha256:df97f51dc0993652a01af7c2201dc6523a1838f0829be94b6f266b7ba0bd860c.

Indywidualne publication_ts_utc wynoszą **2026-12-03T18:35:57.355000+00:00 dla 11 rekordów** i **18:45:12.413000+00:00 dla 13 rekordów**. Względem dziewiątego odczytu wszystkie publikacje są nowsze, 23 wartości JWCD zmienione; H01/H24 **13838.00000 / 13834.00000 MW**. Względem dziewięciu wcześniejszych profili liczba zmienionych wartości wynosi **24/24/24/24/24/24/24/24/23**. Publikacja każdego rekordu oraz początek i koniec pobrania są przed WŁAŚCIWYM cutoffem dostawy 05.12: **2026-12-04 09:50 Europe/Warsaw = 08:50 UTC**. Odczyt nie jest dowodem dostępności przed wcześniejszym cutoffem dostawy 04.12. Okresy UTC obejmują 04.12 23:00–05.12 22:00.

Nowy tests/test_pk5_december5_tenth.py niezależnie od adaptera odtwarza mapy dziesięciu oryginalnych JSON (koniec okresu PSE minus godzina, Decimal JWCD, publication_ts), sprawdza metadane, rozmiary, hashe, identyfikatory, 24 okresy UTC i dostępność czasową. Potwierdza obie grupy indywidualnych publikacji, pełne listy zmienionych okresów, wybór całego dziesiątego profilu we wszystkich **20 uporządkowaniach**, odrzucenie dziewięciu wcześniejszych jako SUPERSEDED_JWCD_PUBLICATIONS, obie kolejności CLI --require-selection (exit 0, zgodny JSON, pusty stderr), niezmienność bajtów wszystkich **20 plików źródłowych**. Lokalnie: **1 test OK w 0.397 s**. Pełny CI z izolowanym PostgreSQL zostanie sprawdzony po publikacji; nie deklarujemy wyniku z góry.

Brak Fix1 dla 05.12 i nowej pary treningowej. Raport dwunastu par pozostaje niezmieniony; pełne rzeczywiste okna 30/60/90D i wspólna próbka rankingu nadal niekompletne. Zachowano oryginalne źródło, analiza używa wyłącznie JWCD i dowodów czasowych. Bez zmian wcześniejszych źródeł/audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 i harmonogramów; bez sekretów produkcyjnych, nowych automatyzacji i fikcyjnych timestampów.


## 2026-12-04 — jedenasty rzeczywisty PK5 dla 2026-12-05

Zweryfikowano aktualny head a882c40a85c56ccb92d5e2e2b9fa6cde8303daf1, checkpoint, PR #2 (otwarty, osobny head shadow/tge-parser-validation-20261029), drzewo plików i zakończony CI 47216647161: **889 testów OK w 360.367 s**. Przed zapisem ponownie sprawdzono head i zakończenie kontroli; brak nowego commita i aktywnego cyklu modyfikacji.

Dodano nowy fixture tests/fixtures/pse_pk5_delivery_2026-12-05_eleventh/ (oryginalny JSON.gz z mtime=0 i capture.json). Oficjalny endpoint PK5, HTTP 200, zgodny response_url bez przekierowania, **18562 bajty, 24 rekordy**. Rzeczywiste pobranie **2026-12-03T23:20:26.155806+00:00–23:20:33.622681+00:00**, czyli **2026-12-04 00:20:26–00:20:33 Europe/Warsaw**. Raw SHA-256: 44126030f1fb39563a1b10e835e5b795ee324afeaee31662feeabbd7d293844a. Snapshot: pk5-capture-sha256:805b00c31db91209d71ba3001e028c450bbcfec3c0272a25391d939defb92a9b.

Indywidualne publication_ts_utc wynoszą **2026-12-03T20:24:52.211000+00:00 dla 14 rekordów**, **20:06:24.519000+00:00 dla 5** i **20:15:16.153000+00:00 dla 5**. Względem dziesiątego odczytu wszystkie publikacje są nowsze, 23 wartości JWCD zmienione; H01/H24 **13777.00000 / 13816.00000 MW**. Względem dziesięciu wcześniejszych profili liczba zmienionych wartości wynosi **24/24/24/24/24/24/24/23/24/23**. Publikacja każdego rekordu oraz początek i koniec pobrania są przed WŁAŚCIWYM cutoffem dostawy 05.12: **2026-12-04 09:50 Europe/Warsaw = 08:50 UTC**. Odczyt nie jest dowodem dostępności przed wcześniejszym cutoffem dostawy 04.12. Okresy UTC obejmują 04.12 23:00–05.12 22:00.

Nowy tests/test_pk5_december5_eleventh.py niezależnie od adaptera odtwarza mapy jedenastu oryginalnych JSON (koniec okresu PSE minus godzina, Decimal JWCD, publication_ts), sprawdza metadane, rozmiary, hashe, identyfikatory, 24 okresy UTC i dostępność czasową. Potwierdza trzy grupy indywidualnych publikacji, pełne listy zmienionych okresów, wybór całego jedenastego profilu we wszystkich **22 uporządkowaniach**, odrzucenie dziesięciu wcześniejszych jako SUPERSEDED_JWCD_PUBLICATIONS, obie kolejności CLI --require-selection (exit 0, zgodny JSON, pusty stderr), niezmienność bajtów wszystkich **22 plików źródłowych**. Lokalnie: **1 test OK w 0.388 s**. Pełny CI z izolowanym PostgreSQL zostanie sprawdzony po publikacji; nie deklarujemy wyniku z góry.

Brak Fix1 dla 05.12 i nowej pary treningowej. Raport dwunastu par pozostaje niezmieniony; pełne rzeczywiste okna 30/60/90D i wspólna próbka rankingu nadal niekompletne. Zachowano oryginalne źródło, analiza używa wyłącznie JWCD i dowodów czasowych. Bez zmian wcześniejszych źródeł/audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 i harmonogramów; bez sekretów produkcyjnych, nowych automatyzacji i fikcyjnych timestampów.


## 2026-12-04 — dwunasty rzeczywisty PK5 dla 2026-12-05

Zweryfikowano aktualny head c7ec0bcfc6a6e695a2852fe97de5f6d214d75fc0, checkpoint, PR #2 (otwarty, osobny head shadow/tge-parser-validation-20261029), drzewo plików i zakończony CI 47226604320: **890 testów OK w 362.605 s**. Przed zapisem ponownie sprawdzono head i zakończenie kontroli; brak nowego commita i aktywnego cyklu modyfikacji.

Dodano nowy fixture tests/fixtures/pse_pk5_delivery_2026-12-05_twelfth/ (oryginalny JSON.gz z mtime=0 i capture.json). Oficjalny endpoint PK5, HTTP 200, zgodny response_url bez przekierowania, **18545 bajtów, 24 rekordy**. Rzeczywiste pobranie **2026-12-04T00:13:35.743867+00:00–00:13:43.289951+00:00**, czyli **2026-12-04 01:13:35–01:13:43 Europe/Warsaw**. Raw SHA-256: 631bbda00bc3db099f2c11e77bceaf74022203f756278dec85ab8913f3c5aeee. Snapshot: pk5-capture-sha256:263b25b1673ead440b00a91addb8ec236c765712b9d44058baaee542ba145557.

Każdy z 24 rekordów ma publication_ts_utc **2026-12-04T00:06:10.833000+00:00**. Względem jedenastego odczytu wszystkie publikacje są nowsze i wszystkie 24 wartości JWCD zmienione; H01/H24 **13728.00000 / 13750.00000 MW**. Względem jedenastu wcześniejszych profili liczba zmienionych wartości wynosi **24/24/24/24/24/24/24/23/24/24/24**. Publikacja każdego rekordu oraz początek i koniec pobrania są przed WŁAŚCIWYM cutoffem dostawy 05.12: **2026-12-04 09:50 Europe/Warsaw = 08:50 UTC**. Odczyt nie jest dowodem dostępności przed wcześniejszym cutoffem dostawy 04.12. Okresy UTC obejmują 04.12 23:00–05.12 22:00.

Nowy tests/test_pk5_december5_twelfth.py niezależnie od adaptera odtwarza mapy dwunastu oryginalnych JSON (koniec okresu PSE minus godzina, Decimal JWCD, publication_ts), sprawdza metadane, rozmiary, hashe, identyfikatory, 24 okresy UTC i dostępność czasową. Potwierdza pełne listy zmienionych okresów, wybór całego dwunastego profilu we wszystkich **24 uporządkowaniach**, odrzucenie jedenastu wcześniejszych jako SUPERSEDED_JWCD_PUBLICATIONS, obie kolejności CLI --require-selection (exit 0, zgodny JSON, pusty stderr), niezmienność bajtów wszystkich **24 plików źródłowych**. Lokalnie: **1 test OK w 0.553 s**. Pełny CI z izolowanym PostgreSQL zostanie sprawdzony po publikacji; nie deklarujemy wyniku z góry.

Brak Fix1 dla 05.12 i nowej pary treningowej. Raport dwunastu par pozostaje niezmieniony; pełne rzeczywiste okna 30/60/90D i wspólna próbka rankingu nadal niekompletne. Zachowano oryginalne źródło, analiza używa wyłącznie JWCD i dowodów czasowych. Bez zmian wcześniejszych źródeł/audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 i harmonogramów; bez sekretów produkcyjnych, nowych automatyzacji i fikcyjnych timestampów.


## 2026-12-04 — trzynasty rzeczywisty PK5 dla 2026-12-05

Zweryfikowano aktualny head de5d4e76e2f86cd7e9d35565548c0bdba7534907, checkpoint, PR #2 (otwarty, osobny head shadow/tge-parser-validation-20261029), drzewo plików i zakończony CI 47234621020: **891 testów OK w 287.729 s**. Przed zapisem ponownie sprawdzono head i zakończenie kontroli; brak nowego commita i aktywnego cyklu modyfikacji.

Dodano nowy fixture tests/fixtures/pse_pk5_delivery_2026-12-05_thirteenth/ (oryginalny JSON.gz z mtime=0 i capture.json). Oficjalny endpoint PK5, HTTP 200, zgodny response_url bez przekierowania, **18547 bajtów, 24 rekordy**. Rzeczywiste pobranie **2026-12-04T01:17:48.510219+00:00–01:17:54.786949+00:00**, czyli **2026-12-04 02:17:48–02:17:54 Europe/Warsaw**. Raw SHA-256: 1ed7a1c21a19bb2f7151ee097f4bbf5ba7a619008f9355457d990e011595da79. Snapshot: pk5-capture-sha256:30e6005b5c31d3def7cc51fcda991fa8032329ae1ef9b84e88a7afe929d038a4.

Indywidualne publication_ts_utc wynoszą **2026-12-04T01:05:36.371000+00:00 dla 11 rekordów** i **01:15:07.385000+00:00 dla 13**. Względem dwunastego odczytu wszystkie publikacje są nowsze i wszystkie 24 wartości JWCD zmienione; H01/H24 **13681.00000 / 13705.00000 MW**. Względem każdego z dwunastu wcześniejszych profili zmieniły się wszystkie 24 wartości. Publikacja każdego rekordu oraz początek i koniec pobrania są przed WŁAŚCIWYM cutoffem dostawy 05.12: **2026-12-04 09:50 Europe/Warsaw = 08:50 UTC**. Odczyt nie jest dowodem dostępności przed wcześniejszym cutoffem dostawy 04.12. Okresy UTC obejmują 04.12 23:00–05.12 22:00.

Nowy tests/test_pk5_december5_thirteenth.py niezależnie od adaptera odtwarza mapy trzynastu oryginalnych JSON (koniec okresu PSE minus godzina, Decimal JWCD, publication_ts), sprawdza metadane, rozmiary, hashe, identyfikatory, 24 okresy UTC i dostępność czasową. Potwierdza obie grupy indywidualnych publikacji, pełne listy zmienionych okresów, wybór całego trzynastego profilu we wszystkich **26 uporządkowaniach**, odrzucenie dwunastu wcześniejszych jako SUPERSEDED_JWCD_PUBLICATIONS, obie kolejności CLI --require-selection (exit 0, zgodny JSON, pusty stderr), niezmienność bajtów wszystkich **26 plików źródłowych**. Lokalnie: **1 test OK w 0.543 s**. Pełny CI z izolowanym PostgreSQL zostanie sprawdzony po publikacji; nie deklarujemy wyniku z góry.

Brak Fix1 dla 05.12 i nowej pary treningowej. Raport dwunastu par pozostaje niezmieniony; pełne rzeczywiste okna 30/60/90D i wspólna próbka rankingu nadal niekompletne. Zachowano oryginalne źródło, analiza używa wyłącznie JWCD i dowodów czasowych. Bez zmian wcześniejszych źródeł/audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 i harmonogramów; bez sekretów produkcyjnych, nowych automatyzacji i fikcyjnych timestampów.


## 2026-12-04 — czternasty rzeczywisty PK5 dla 2026-12-05

Zweryfikowano aktualny head a9d53a4fff1afcd5130c5d851261e6812fe0c095, checkpoint, PR #2 (otwarty, osobny head shadow/tge-parser-validation-20261029), drzewo plików i zakończony CI 47242792157: **892 testy OK w 366.691 s**. Przed zapisem ponownie sprawdzono head i zakończenie kontroli; brak nowego commita i aktywnego cyklu modyfikacji.

Dodano nowy fixture tests/fixtures/pse_pk5_delivery_2026-12-05_fourteenth/ (oryginalny JSON.gz z mtime=0 i capture.json). Oficjalny endpoint PK5, HTTP 200, zgodny response_url bez przekierowania, **18547 bajtów, 24 rekordy**. Rzeczywiste pobranie **2026-12-04T02:12:07.744481+00:00–02:12:14.847465+00:00**, czyli **2026-12-04 03:12:07–03:12:14 Europe/Warsaw**. Raw SHA-256: b81cc58155cce84e1a075ddcd27cb8a7ad34c410129ecd1bf949ba7dc2e90004. Snapshot: pk5-capture-sha256:808b0662ba9ca1ce6eb719e4e097ba75718bfb04dd47ea4dd15eee057e2d9c8f.

Każdy z 24 rekordów ma publication_ts_utc **2026-12-04T02:05:51.646000+00:00**. Względem trzynastego odczytu wszystkie publikacje są nowsze, 6 wartości JWCD zmienionych, mimo identycznych H01/H24 **13681.00000 / 13705.00000 MW**. Względem trzynastu wcześniejszych profili liczba zmienionych wartości wynosi **24/24/24/24/24/24/24/24/24/24/24/24/6**. Publikacja każdego rekordu oraz początek i koniec pobrania są przed WŁAŚCIWYM cutoffem dostawy 05.12: **2026-12-04 09:50 Europe/Warsaw = 08:50 UTC**. Odczyt nie jest dowodem dostępności przed wcześniejszym cutoffem dostawy 04.12. Okresy UTC obejmują 04.12 23:00–05.12 22:00.

Nowy tests/test_pk5_december5_fourteenth.py niezależnie od adaptera odtwarza mapy czternastu oryginalnych JSON (koniec okresu PSE minus godzina, Decimal JWCD, publication_ts), sprawdza metadane, rozmiary, hashe, identyfikatory, 24 okresy UTC i dostępność czasową. Potwierdza pełne listy zmienionych okresów, wybór całego czternastego profilu we wszystkich **28 uporządkowaniach**, odrzucenie trzynastu wcześniejszych jako SUPERSEDED_JWCD_PUBLICATIONS, obie kolejności CLI --require-selection (exit 0, zgodny JSON, pusty stderr), niezmienność bajtów wszystkich **28 plików źródłowych**. Lokalnie: **1 test OK w 0.573 s**. Pełny CI z izolowanym PostgreSQL zostanie sprawdzony po publikacji; nie deklarujemy wyniku z góry.

Brak Fix1 dla 05.12 i nowej pary treningowej. Raport dwunastu par pozostaje niezmieniony; pełne rzeczywiste okna 30/60/90D i wspólna próbka rankingu nadal niekompletne. Zachowano oryginalne źródło, analiza używa wyłącznie JWCD i dowodów czasowych. Bez zmian wcześniejszych źródeł/audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 i harmonogramów; bez sekretów produkcyjnych, nowych automatyzacji i fikcyjnych timestampów.


## 2026-12-04 — piętnasty rzeczywisty PK5 dla 2026-12-05

Zweryfikowano aktualny head e227ed660f27f062c892a6b340cad933562b7486, checkpoint, PR #2 (otwarty, osobny head shadow/tge-parser-validation-20261029), drzewo plików i zakończony CI 47249889132: **893 testy OK w 328.829 s**. Przed zapisem ponownie sprawdzono head i zakończenie kontroli; brak nowego commita i aktywnego cyklu modyfikacji.

Dodano nowy fixture tests/fixtures/pse_pk5_delivery_2026-12-05_fifteenth/ (oryginalny JSON.gz z mtime=0 i capture.json). Oficjalny endpoint PK5, HTTP 200, zgodny response_url bez przekierowania, **18547 bajtów, 24 rekordy**. Rzeczywiste pobranie **2026-12-04T03:19:21.096887+00:00–03:19:28.780143+00:00**, czyli **2026-12-04 04:19:21–04:19:28 Europe/Warsaw**. Raw SHA-256: 3472e363d7dc1ae1aebe9032a2ff2416f0c5528a858202356f0fdb295160b942. Snapshot: pk5-capture-sha256:8155784362529108090d34392e1632a5c6bbab901ac71b7b8e7d62251c33b8aa.

Każdy z 24 rekordów ma publication_ts_utc **2026-12-04T03:05:19.201000+00:00**. Względem czternastego odczytu wszystkie publikacje są nowsze, 6 wartości JWCD zmienionych, mimo identycznych H01/H24 **13681.00000 / 13705.00000 MW**. Względem czternastu wcześniejszych profili liczba zmienionych wartości wynosi **24/24/24/24/24/24/24/24/24/24/24/24/10/6**. Publikacja każdego rekordu oraz początek i koniec pobrania są przed WŁAŚCIWYM cutoffem dostawy 05.12: **2026-12-04 09:50 Europe/Warsaw = 08:50 UTC**. Odczyt nie jest dowodem dostępności przed wcześniejszym cutoffem dostawy 04.12. Okresy UTC obejmują 04.12 23:00–05.12 22:00.

Nowy tests/test_pk5_december5_fifteenth.py niezależnie od adaptera odtwarza mapy piętnastu oryginalnych JSON (koniec okresu PSE minus godzina, Decimal JWCD, publication_ts), sprawdza metadane, rozmiary, hashe, identyfikatory, 24 okresy UTC i dostępność czasową. Potwierdza pełne listy zmienionych okresów, wybór całego piętnastego profilu we wszystkich **30 uporządkowaniach**, odrzucenie czternastu wcześniejszych jako SUPERSEDED_JWCD_PUBLICATIONS, obie kolejności CLI --require-selection (exit 0, zgodny JSON, pusty stderr), niezmienność bajtów wszystkich **30 plików źródłowych**. Lokalnie: **1 test OK w 0.637 s**. Pełny CI z izolowanym PostgreSQL zostanie sprawdzony po publikacji; nie deklarujemy wyniku z góry.

Brak Fix1 dla 05.12 i nowej pary treningowej. Raport dwunastu par pozostaje niezmieniony; pełne rzeczywiste okna 30/60/90D i wspólna próbka rankingu nadal niekompletne. Zachowano oryginalne źródło, analiza używa wyłącznie JWCD i dowodów czasowych. Bez zmian wcześniejszych źródeł/audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 i harmonogramów; bez sekretów produkcyjnych, nowych automatyzacji i fikcyjnych timestampów.


## 2026-12-04 — szesnasty rzeczywisty PK5 dla 2026-12-05

Zweryfikowano aktualny head 2e4937a8164d784775d3e59f2df1c1b54a99f887, checkpoint, PR #2 (otwarty, osobny head shadow/tge-parser-validation-20261029), drzewo plików i zakończony CI 47258450638: **894 testy OK w 504.760 s**. Przed zapisem ponownie sprawdzono head i zakończenie kontroli; brak nowego commita i aktywnego cyklu modyfikacji.

Dodano nowy fixture tests/fixtures/pse_pk5_delivery_2026-12-05_sixteenth/ (oryginalny JSON.gz z mtime=0 i capture.json). Oficjalny endpoint PK5, HTTP 200, zgodny response_url bez przekierowania, **18545 bajtów, 24 rekordy**. Rzeczywiste pobranie **2026-12-04T04:12:33.999892+00:00–04:12:40.976012+00:00**, czyli **2026-12-04 05:12:33–05:12:40 Europe/Warsaw**. Raw SHA-256: 80507c967dbb2d7da5a176b10cfa020f16fe3acf9ae50b57d4dce038fdbfd46c. Snapshot: pk5-capture-sha256:af916e8133779400a28eaf288f577cfa688ee2422e951a3a84edf4a7793e6ab3.

Każdy z 24 rekordów ma publication_ts_utc **2026-12-04T04:06:07.509000+00:00**. Względem piętnastego odczytu wszystkie publikacje są nowsze, 21 wartości JWCD zmienionych; H01/H24 **13679.00000 / 13712.00000 MW**. Względem piętnastu wcześniejszych profili liczba zmienionych wartości wynosi **24/24/24/24/24/24/24/24/24/24/24/24/23/23/21**. Publikacja każdego rekordu oraz początek i koniec pobrania są przed WŁAŚCIWYM cutoffem dostawy 05.12: **2026-12-04 09:50 Europe/Warsaw = 08:50 UTC**. Odczyt nie jest dowodem dostępności przed wcześniejszym cutoffem dostawy 04.12. Okresy UTC obejmują 04.12 23:00–05.12 22:00.

Nowy tests/test_pk5_december5_sixteenth.py niezależnie od adaptera odtwarza mapy szesnastu oryginalnych JSON (koniec okresu PSE minus godzina, Decimal JWCD, publication_ts), sprawdza metadane, rozmiary, hashe, identyfikatory, 24 okresy UTC i dostępność czasową. Potwierdza pełne listy zmienionych okresów, wybór całego szesnastego profilu we wszystkich **32 uporządkowaniach**, odrzucenie piętnastu wcześniejszych jako SUPERSEDED_JWCD_PUBLICATIONS, obie kolejności CLI --require-selection (exit 0, zgodny JSON, pusty stderr), niezmienność bajtów wszystkich **32 plików źródłowych**. Lokalnie: **1 test OK w 0.723 s**. Pełny CI z izolowanym PostgreSQL zostanie sprawdzony po publikacji; nie deklarujemy wyniku z góry.

Brak Fix1 dla 05.12 i nowej pary treningowej. Raport dwunastu par pozostaje niezmieniony; pełne rzeczywiste okna 30/60/90D i wspólna próbka rankingu nadal niekompletne. Zachowano oryginalne źródło, analiza używa wyłącznie JWCD i dowodów czasowych. Bez zmian wcześniejszych źródeł/audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 i harmonogramów; bez sekretów produkcyjnych, nowych automatyzacji i fikcyjnych timestampów.


## 2026-12-04 — siedemnasty rzeczywisty PK5 dla 2026-12-05

Zweryfikowano aktualny head fbaec600e5930c8b378e4771cc7b1d5ac2105f41, checkpoint, PR #2 (otwarty, osobny head shadow/tge-parser-validation-20261029), drzewo plików i zakończony CI 47265015800: **895 testów OK w 363.832 s**. Przejściowe rozłączenie środowiska podczas przygotowania plików ustąpiło po ponowieniu; przed ponowieniem sprawdzono brak plików nowego pobrania. Pobranie źródła rozpoczęto dopiero po odtworzeniu plików, bez fikcyjnego timestampu. Przed zapisem ponownie sprawdzono head i zakończenie kontroli; brak nowego commita i aktywnego cyklu modyfikacji.

Dodano nowy fixture tests/fixtures/pse_pk5_delivery_2026-12-05_seventeenth/ (oryginalny JSON.gz z mtime=0 i capture.json). Oficjalny endpoint PK5, HTTP 200, zgodny response_url bez przekierowania, **18547 bajtów, 24 rekordy**. Rzeczywiste pobranie **2026-12-04T05:19:07.837614+00:00–05:19:14.917762+00:00**, czyli **2026-12-04 06:19:07–06:19:14 Europe/Warsaw**. Raw SHA-256: fd722d0b7b03fb84f3ae79220a41a381d259d77802dee915c3803b175504cbaa. Snapshot: pk5-capture-sha256:2d3e477e85638f54ea7a842ee8104479619fa34c2c93ac2f18cf7ae5d342c658.

Każdy z 24 rekordów ma publication_ts_utc **2026-12-04T05:15:26.084000+00:00**. Względem szesnastego odczytu wszystkie publikacje są nowsze, 23 wartości JWCD zmienione; H01/H24 **13684.00000 / 13703.00000 MW**. Względem szesnastu wcześniejszych profili liczba zmienionych wartości wynosi **24/24/24/24/24/24/24/24/24/24/24/24/22/22/23/23**. Publikacja każdego rekordu oraz początek i koniec pobrania są przed WŁAŚCIWYM cutoffem dostawy 05.12: **2026-12-04 09:50 Europe/Warsaw = 08:50 UTC**. Odczyt nie jest dowodem dostępności przed wcześniejszym cutoffem dostawy 04.12. Okresy UTC obejmują 04.12 23:00–05.12 22:00.

Nowy tests/test_pk5_december5_seventeenth.py niezależnie od adaptera odtwarza mapy siedemnastu oryginalnych JSON (koniec okresu PSE minus godzina, Decimal JWCD, publication_ts), sprawdza metadane, rozmiary, hashe, identyfikatory, 24 okresy UTC i dostępność czasową. Potwierdza pełne listy zmienionych okresów, wybór całego siedemnastego profilu we wszystkich **34 uporządkowaniach**, odrzucenie szesnastu wcześniejszych jako SUPERSEDED_JWCD_PUBLICATIONS, obie kolejności CLI --require-selection (exit 0, zgodny JSON, pusty stderr), niezmienność bajtów wszystkich **34 plików źródłowych**. Lokalnie: **1 test OK w 0.798 s**. Pełny CI z izolowanym PostgreSQL zostanie sprawdzony po publikacji; nie deklarujemy wyniku z góry.

Brak Fix1 dla 05.12 i nowej pary treningowej. Raport dwunastu par pozostaje niezmieniony; pełne rzeczywiste okna 30/60/90D i wspólna próbka rankingu nadal niekompletne. Zachowano oryginalne źródło, analiza używa wyłącznie JWCD i dowodów czasowych. Bez zmian wcześniejszych źródeł/audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 i harmonogramów; bez sekretów produkcyjnych, nowych automatyzacji i fikcyjnych timestampów.


## 2026-12-04 — osiemnasty rzeczywisty PK5 dla 2026-12-05

Zweryfikowano aktualny head fd5a54650817dc7cc10636cb60488e11b1712d16, checkpoint, PR #2 (otwarty, osobny head shadow/tge-parser-validation-20261029), drzewo plików i zakończony CI 47273134313: **896 testów OK w 503.215 s**. Przed zapisem ponownie sprawdzono head i zakończenie kontroli; brak nowego commita i aktywnego cyklu modyfikacji.

Dodano nowy fixture tests/fixtures/pse_pk5_delivery_2026-12-05_eighteenth/ (oryginalny JSON.gz z mtime=0 i capture.json). Oficjalny endpoint PK5, HTTP 200, zgodny response_url bez przekierowania, **18567 bajtów, 24 rekordy**. Rzeczywiste pobranie **2026-12-04T06:19:15.362804+00:00–06:19:22.331521+00:00**, czyli **2026-12-04 07:19:15–07:19:22 Europe/Warsaw**. Raw SHA-256: d55ae3b836749a84543d9d7e1bc33dd0de64ac2446dd8a6f3ddb4c2996beb2bc. Snapshot: pk5-capture-sha256:60ebf80ba02b567497450739a2cd78ed69bfe30620f5465071ff3ea49e7eaef4.

Indywidualne publication_ts_utc wynoszą **2026-12-04T06:05:56.533000+00:00 dla 22 rekordów** i **05:55:31.572000+00:00 dla 2**. Względem siedemnastego odczytu wszystkie publikacje są nowsze i wszystkie 24 wartości JWCD zmienione; H01/H24 **13610.00000 / 13565.00000 MW**. Względem siedemnastu wcześniejszych profili liczba zmienionych wartości wynosi **24/24/24/24/24/24/24/24/24/24/24/24/24/24/24/23/24**. Publikacja każdego rekordu oraz początek i koniec pobrania są przed WŁAŚCIWYM cutoffem dostawy 05.12: **2026-12-04 09:50 Europe/Warsaw = 08:50 UTC**. Odczyt nie jest dowodem dostępności przed wcześniejszym cutoffem dostawy 04.12. Okresy UTC obejmują 04.12 23:00–05.12 22:00.

Nowy tests/test_pk5_december5_eighteenth.py niezależnie od adaptera odtwarza mapy osiemnastu oryginalnych JSON (koniec okresu PSE minus godzina, Decimal JWCD, publication_ts), sprawdza metadane, rozmiary, hashe, identyfikatory, 24 okresy UTC i dostępność czasową. Potwierdza obie grupy indywidualnych publikacji, pełne listy zmienionych okresów, wybór całego osiemnastego profilu we wszystkich **36 uporządkowaniach**, odrzucenie siedemnastu wcześniejszych jako SUPERSEDED_JWCD_PUBLICATIONS, obie kolejności CLI --require-selection (exit 0, zgodny JSON, pusty stderr), niezmienność bajtów wszystkich **36 plików źródłowych**. Lokalnie: **1 test OK w 0.891 s**. Pełny CI z izolowanym PostgreSQL zostanie sprawdzony po publikacji; nie deklarujemy wyniku z góry.

Brak Fix1 dla 05.12 i nowej pary treningowej. Raport dwunastu par pozostaje niezmieniony; pełne rzeczywiste okna 30/60/90D i wspólna próbka rankingu nadal niekompletne. Zachowano oryginalne źródło, analiza używa wyłącznie JWCD i dowodów czasowych. Bez zmian wcześniejszych źródeł/audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 i harmonogramów; bez sekretów produkcyjnych, nowych automatyzacji i fikcyjnych timestampów.


## 2026-12-04 — dziewiętnasty rzeczywisty PK5 dla 2026-12-05

Zweryfikowano aktualny head 469be1e390b92144152e6676d6b5069bc530e60e, checkpoint, PR #2 (otwarty, osobny head shadow/tge-parser-validation-20261029), drzewo plików i zakończony CI 47280568799: **897 testów OK w 388.651 s**. Przed zapisem ponownie sprawdzono head i zakończenie kontroli; brak nowego commita i aktywnego cyklu modyfikacji.

Dodano nowy fixture tests/fixtures/pse_pk5_delivery_2026-12-05_nineteenth/ (oryginalny JSON.gz z mtime=0 i capture.json). Oficjalny endpoint PK5, HTTP 200, zgodny response_url bez przekierowania, **18555 bajtów, 24 rekordy**. Rzeczywiste pobranie **2026-12-04T07:11:36.529873+00:00–07:11:43.303326+00:00**, czyli **2026-12-04 08:11:36–08:11:43 Europe/Warsaw**. Raw SHA-256: b320deb35981921b5239d7199dae356f034d6ac32080f01aad392dcd85237e44. Snapshot: pk5-capture-sha256:e1f523db5921c723b789f71593f17d905dc17b4edfdfa43f01123ba8b30fbd1c.

Każdy z 24 rekordów ma publication_ts_utc **2026-12-04T07:05:21.288000+00:00**. Względem osiemnastego odczytu wszystkie publikacje są nowsze, 23 wartości JWCD zmienione; H01/H24 **13227.00000 / 13356.00000 MW**. Względem osiemnastu wcześniejszych profili liczba zmienionych wartości wynosi **24/24/24/24/24/24/24/24/24/24/24/24/24/24/24/24/24/23**. Publikacja każdego rekordu oraz początek i koniec pobrania są przed WŁAŚCIWYM cutoffem dostawy 05.12: **2026-12-04 09:50 Europe/Warsaw = 08:50 UTC**. Odczyt nie jest dowodem dostępności przed wcześniejszym cutoffem dostawy 04.12. Okresy UTC obejmują 04.12 23:00–05.12 22:00.

Nowy tests/test_pk5_december5_nineteenth.py niezależnie od adaptera odtwarza mapy dziewiętnastu oryginalnych JSON (koniec okresu PSE minus godzina, Decimal JWCD, publication_ts), sprawdza metadane, rozmiary, hashe, identyfikatory, 24 okresy UTC i dostępność czasową. Potwierdza pełne listy zmienionych okresów, wybór całego dziewiętnastego profilu we wszystkich **38 uporządkowaniach**, odrzucenie osiemnastu wcześniejszych jako SUPERSEDED_JWCD_PUBLICATIONS, obie kolejności CLI --require-selection (exit 0, zgodny JSON, pusty stderr), niezmienność bajtów wszystkich **38 plików źródłowych**. Lokalnie: **1 test OK w 0.951 s**. Pełny CI z izolowanym PostgreSQL zostanie sprawdzony po publikacji; nie deklarujemy wyniku z góry.

Brak Fix1 dla 05.12 i nowej pary treningowej. Raport dwunastu par pozostaje niezmieniony; pełne rzeczywiste okna 30/60/90D i wspólna próbka rankingu nadal niekompletne. Zachowano oryginalne źródło, analiza używa wyłącznie JWCD i dowodów czasowych. Bez zmian wcześniejszych źródeł/audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 i harmonogramów; bez sekretów produkcyjnych, nowych automatyzacji i fikcyjnych timestampów.


## 2026-12-04 — dwudziesty rzeczywisty PK5 dla 2026-12-05

Zweryfikowano aktualny head 4db853aedbdbdc01625ccb27ee612b180f6f9bd7, checkpoint, PR #2 (otwarty, osobny head shadow/tge-parser-validation-20261029), drzewo plików i zakończony CI 47287409000: **898 testów OK w 289.082 s**. Przed zapisem ponownie sprawdzono head i zakończenie kontroli; brak nowego commita i aktywnego cyklu modyfikacji.

Dodano nowy fixture tests/fixtures/pse_pk5_delivery_2026-12-05_twentieth/ (oryginalny JSON.gz z mtime=0 i capture.json). Oficjalny endpoint PK5, HTTP 200, zgodny response_url bez przekierowania, **18597 bajtów, 24 rekordy**. Rzeczywiste pobranie **2026-12-04T08:15:20.957139+00:00–08:15:28.461981+00:00**, czyli **2026-12-04 09:15:20–09:15:28 Europe/Warsaw**. Raw SHA-256: ac85c3dfb84e1ad6fe322ee2b832d5272641eb2ebd2f9c5ae6b488bc25a589d5. Snapshot: pk5-capture-sha256:a2500a2540ef50affbfc680ec47b2f2885829a0b19984fb6efd6f0719083c2f6.

Każdy z 24 rekordów ma publication_ts_utc **2026-12-04T08:05:41.467000+00:00**. Względem dziewiętnastego odczytu wszystkie publikacje są nowsze i wszystkie 24 wartości JWCD zmienione; H01/H24 **13448.00000 / 13284.00000 MW**. Względem każdego z dziewiętnastu wcześniejszych profili zmieniły się wszystkie 24 wartości. Publikacja każdego rekordu oraz początek i koniec pobrania są przed WŁAŚCIWYM cutoffem dostawy 05.12: **2026-12-04 09:50 Europe/Warsaw = 08:50 UTC**. Odczyt nie jest dowodem dostępności przed wcześniejszym cutoffem dostawy 04.12. Okresy UTC obejmują 04.12 23:00–05.12 22:00.

Nowy tests/test_pk5_december5_twentieth.py niezależnie od adaptera odtwarza mapy dwudziestu oryginalnych JSON (koniec okresu PSE minus godzina, Decimal JWCD, publication_ts), sprawdza metadane, rozmiary, hashe, identyfikatory, 24 okresy UTC i dostępność czasową. Potwierdza pełne listy zmienionych okresów, wybór całego dwudziestego profilu we wszystkich **40 uporządkowaniach**, odrzucenie dziewiętnastu wcześniejszych jako SUPERSEDED_JWCD_PUBLICATIONS, obie kolejności CLI --require-selection (exit 0, zgodny JSON, pusty stderr), niezmienność bajtów wszystkich **40 plików źródłowych**. Lokalnie: **1 test OK w 1.045 s**. Pełny CI z izolowanym PostgreSQL zostanie sprawdzony po publikacji; nie deklarujemy wyniku z góry.

Brak Fix1 dla 05.12 i nowej pary treningowej. Raport dwunastu par pozostaje niezmieniony; pełne rzeczywiste okna 30/60/90D i wspólna próbka rankingu nadal niekompletne. Zachowano oryginalne źródło, analiza używa wyłącznie JWCD i dowodów czasowych. Bez zmian wcześniejszych źródeł/audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 i harmonogramów; bez sekretów produkcyjnych, nowych automatyzacji i fikcyjnych timestampów.


## 2026-12-04 — pierwszy rzeczywisty PK5 dla 2026-12-06

Zweryfikowano aktualny head 17664b2c8c697746ebf00db43d459b571ee3a305, checkpoint, PR #2 (otwarty, osobny head shadow/tge-parser-validation-20261029), drzewo plików i zakończony CI 47296126394: **899 testów OK w 390.082 s**. Przed zapisem ponownie sprawdzono head i zakończenie kontroli; brak nowego commita i aktywnego cyklu modyfikacji.

Cutoff dostawy 05.12 już minął; nie dopisano do niej nowego odczytu jako dostępnego wcześniej. Dodano nowy fixture tests/fixtures/pse_pk5_delivery_2026-12-06/ (oryginalny JSON.gz z mtime=0 i capture.json). Oficjalny endpoint PK5, HTTP 200, zgodny response_url bez przekierowania, **18590 bajtów, 24 rekordy**. Rzeczywiste pobranie **2026-12-04T09:17:53.222471+00:00–09:17:59.991966+00:00**, czyli **2026-12-04 10:17:53–10:17:59 Europe/Warsaw**. Raw SHA-256: 462d40a4cdc77146e8d823fc0b170668b356ac5274152e85cb83d8b03c4c7eb8. Snapshot: pk5-capture-sha256:27004fe913268e2fa0fc0785e2c67b4f65625b15f84faff9eef6fc9a62ba7304.

Każdy z 24 rekordów ma publication_ts_utc **2026-12-04T09:06:21.727000+00:00**. H01/H24 **11555.00000 / 12492.00000 MW**. Publikacja każdego rekordu oraz początek i koniec pobrania są przed WŁAŚCIWYM cutoffem dostawy 06.12: **2026-12-05 09:50 Europe/Warsaw = 08:50 UTC**. Odczyt nie jest dowodem dostępności przed wcześniejszym cutoffem dostawy 05.12. Okresy UTC obejmują 05.12 23:00–06.12 22:00.

Nowy tests/test_pk5_december6_sources.py niezależnie od adaptera odtwarza mapę oryginalnego JSON (koniec okresu PSE minus godzina, Decimal JWCD, publication_ts), sprawdza metadane, rozmiar, hash, identyfikator, 24 okresy UTC i dostępność czasową. Potwierdza pełną zgodność wybranego profilu, brak odrzuconych odczytów, zerową różnicę względem samego siebie, CLI --require-selection (exit 0, zgodny JSON, pusty stderr), niezmienność bajtów obu plików źródłowych. Lokalnie: **1 test OK w 0.082 s**. Pełny CI z izolowanym PostgreSQL zostanie sprawdzony po publikacji; nie deklarujemy wyniku z góry.

Brak Fix1 dla 06.12 i nowej pary treningowej. Raport dwunastu par pozostaje niezmieniony; pełne rzeczywiste okna 30/60/90D i wspólna próbka rankingu nadal niekompletne. Zachowano oryginalne źródło, analiza używa wyłącznie JWCD i dowodów czasowych. Bez zmian wcześniejszych źródeł/audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 i harmonogramów; bez sekretów produkcyjnych, nowych automatyzacji i fikcyjnych timestampów.


## 2026-12-04 — rzeczywisty Fix1 dla dostawy 2026-12-05 i połączenie z PK5

Zweryfikowano aktualny head 6846585c814fddb4a4d8a72cf6a5169311b72a1d, checkpoint, PR #2 (otwarty, osobny head shadow/tge-parser-validation-20261029), drzewo plików i zakończony CI 47305382468: **900 testów OK w 318.663 s**. Przed zapisem ponownie sprawdzono head i zakończenie kontroli; brak nowego commita i aktywnego cyklu modyfikacji.

Nowy fixture tests/fixtures/tge_delivery_2026-12-05/: manifest, oryginalny HTML.gz (mtime=0) i CSV z niezależnej ekstrakcji XPath z TEGO SAMEGO oficjalnego HTML (nie niezależny oficjalny eksport). Oficjalna sesja https://tge.pl/energia-elektryczna-rdn?dateShow=04-12-2026, HTTP 200, **279845 bajtów, 24 ceny Fixing I**. Rzeczywiste pobranie **2026-12-04T10:18:26.602542+00:00–10:18:36.262917+00:00**, czyli **11:18:26–11:18:36 Europe/Warsaw**. Raw SHA-256: 737abe0de4a6ac62f35199c8a51ad3744251e753bade85ca4b9c310a83b41773. CSV SHA-256: 4f105f62e1fab03e20338b76844b42abc76399269e989e01b07e7be8030353de. H01/H24 **1129.28 / 920.29 PLN/MWh**; 24 jawne klucze UTC od 04.12 23:00 do 05.12 22:00. Nie przypisano wcześniejszej dostępności Fix1: actual_available_at jest rzeczywistym końcem pobrania, po cutoffie własnej prognozy.

Nowy tests/test_tge_december5_sources.py: **3 testy lokalne OK w 2.994 s**. (1) Parser, XPath i CSV zgodne dla wszystkich 24 cen, dokładne hashe/rozmiar/czasy/UTC. (2) Połączenie całego najnowszego profilu PK5 spośród 20 autentycznych pobrań, odrzucenie 19 wcześniejszych jako SUPERSEDED_JWCD_PUBLICATIONS, wszystkie **40 uporządkowań**, indywidualne publication_ts oraz początek i koniec pobrania PK5 przed cutoffem **2026-12-04 09:50 Europe/Warsaw = 08:50 UTC**, właściwa tożsamość źródła i actual_available_at, niezmienność wszystkich **43 plików źródłowych**. Wybrany PK5: a2500a2540ef50affbfc680ec47b2f2885829a0b19984fb6efd6f0719083c2f6, H01/H24 13448.00000 / 13284.00000 MW. (3) Jedna para źródłowa nie tworzy historii treningowej: przed i dokładnie w chwili pobrania Fix1 zero wspólnych dni/okresów rankingu, ranking pusty; nie deklarujemy wytrenowanych prognoz. Pełny CI z izolowanym PostgreSQL zostanie sprawdzony po publikacji; nie deklarujemy wyniku z góry.

Nowa para stanowi materiał do kolejnego audytu/scoringu; istniejący raport dwunastu par pozostaje niezmieniony. Pełne rzeczywiste okna 30/60/90D i wspólna próbka rankingu nadal niekompletne. Bez zmian wcześniejszych źródeł/audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 i harmonogramów; bez sekretów produkcyjnych, nowych automatyzacji i fikcyjnych timestampów.


## 2026-12-04 — kontrola scoringu i kwarantanny rzeczywistej pary 2026-12-05

Zweryfikowano aktualny head 2778b4c5bac5efe8132c37be0b13c2ac90d1095f, checkpoint, PR #2 (otwarty, osobny head shadow/tge-parser-validation-20261029), drzewo plików i zakończony CI 47314901159: **903 testy OK w 297.110 s**. Przed zapisem ponownie sprawdzono head i zakończenie kontroli; brak nowego commita i aktywnego cyklu modyfikacji.

Dodano tests/test_tge_december5_scores.py na zachowanych rzeczywistych źródłach: TGE 05.12 oraz PK5 05.12_twentieth. Stały sygnał **JWCD/20 jest wyłącznie syntetyczną kontrolą scoringu**, nie wytrenowanym modelem ani wydaną prognozą. Niezależny oracle Fraction łączy etykiety oryginalnego PSE z CSV Fix1 i potwierdza: **MAE 665.225416666667 PLN/MWh, bias -665.225416666667 PLN/MWh, MAPE 44.714807728941%, WAPE 46.901620172143%**, 24 okresy, 24 niezerowe ceny. Test weryfikuje metryki i niezmienność pięciu plików źródłowych.

Dwa nowe testy integracyjne używają wyłącznie jawnego FIX1_SHADOW_TEST_DSN. (1) INSERT archiwum, dwa REPLAY bez zmiany cen/batch/kwarantanny; scoring mikrosekundę przed rzeczywistą dostępnością Fix1 blokowany, dokładnie w chwili pobrania INSERT; kolejne wywołania z CSV i bez CSV dają REPLAY tego samego pojedynczego wyniku, wcześniejszy evaluated_at nadal blokowany również przy istniejącym wyniku. (2) Kontrolne lokalne uszkodzenie wyłącznie H01 **1129.28→1130.28 PLN/MWh** w kopii HTML i CSV, zgodne hashe/reference; QUARANTINE bez nadpisania cen ani score, powtórzenie konfliktu i oryginału pozostaje w kwarantannie, stary i nowy forecast_id z CSV/bez CSV blokowane bez zmian czterech tabel. Syntetyczny konflikt nie jest oficjalną obserwacją i nie zapisuje się do fixture.

Lokalnie niezależnie potwierdzono poprawne przygotowanie konfliktu i zmianę tylko H01. Wykonanie zestawu: **1 test OK, 2 integracyjne pominięte bez jawnego testowego DSN, 0.030 s**. Pełne wykonanie nowych testów PostgreSQL i całego zestawu zostanie sprawdzone w istniejącym CI po publikacji; nie deklarujemy wyniku z góry.

Raport dwunastu par i wcześniejsze archiwa pozostają niezmienione; pełne rzeczywiste okna 30/60/90D i wspólna próbka rankingu nadal niekompletne. Bez zmian produkcyjnego JWCD 90D/FROZEN, Railway, konfiguracji, wdrożeń, PR #2 i harmonogramów; bez sekretów produkcyjnych, nowych automatyzacji i fikcyjnych timestampów.


## 2026-12-04 — odtwarzalny audyt trzynastu rzeczywistych par PK5/Fix1

Zweryfikowano aktualny head 70948a3080898b101447f482b28b56c674787417, checkpoint, PR #2 (otwarty, osobny head shadow/tge-parser-validation-20261029), drzewo plików i zakończony CI 47324488204: **906 testów OK w 479.467 s**, w tym nowe testy PostgreSQL scoringu i kwarantanny. Przed zapisem ponownie sprawdzono head i zakończenie kontroli; brak nowego commita i aktywnego cyklu modyfikacji.

Dodano odrębny docs/validation/paired_source_audit_2026-12-05.json (**202111 bajtów**, source_commit 70948a3080898b101447f482b28b56c674787417). Poprzedni raport dwunastu par i wszystkie wcześniejsze artefakty pozostają niezmienione. Nowy zakres to **13 par**: 20/21/22/24/25/26/27/28.11 oraz 01/02/03/04/05.12. **139 obserwacji PK5**, po **1/1/4/6/8/12/13/9/7/18/20/20/20** na dzień; 13 manifestów Fix1, **317 plików źródłowych**, 312 unikalnych okresów. Oceniono względem rzeczywistej dostępności nowego Fix1: **2026-12-04T10:18:36.262917+00:00**, bez cofania timestampów.

Wszystkie 13 par ma kompletne 24 okresy i indywidualne publication_ts, retrieved_at oraz retrieval_completed_at PK5 przed WŁASNYM cutoffem D-1 09:50 Europe/Warsaw. Najdłuższy ciąg kompletnych dni nadal **5**. Dostępność rzeczywistych cen przed cutoffem kolejnego celu: dla 29/30.11 dostępne 7 z 8 wcześniejszych dni (Fix1 28.11 pobrano zbyt późno), dla 01.12 8/8, 02.12 9/9, 03.12 10/10, 04.12 11/11, 05.12 12/12; dla 06.12 13/13 jest wyłącznie obliczeniem kalendarzowym, nie wydaną prognozą.

Jawny zakres celów 23.11–06.12: 14 dni kalendarzowych, brak par 23/29/30.11 i 06.12, 10 dopuszczonych lecz nieocenionych dni. Walk-forward nadal **0 wspólnych dni i okresów, ranking pusty**. Dla celu 05.12 wcześniejszych 12 dopuszczonych dni pozostawia **18/48/78** brakujących dni odpowiednio w oknach 30/60/90D; żaden z tych 12 Fix1 nie jest późniejszy od cutoffu celu. Nie uzupełniono luk fikcyjnymi rekordami ani nie uznano samej kompletności wierszy za wcześniejszą dostępność.

Nowy tests/test_thirteen_day_source_checkpoint.py: **2 testy lokalne OK w 38.307 s**. Niezależne potwierdzenie metadanych raportu, indywidualnych bramek czasu, kompletności i braków okien, odtworzenie raportu we wszystkich **26 pozycjach wstawienia nowej pary** względem rosnącej i odwróconej historii. Obie kolejności CLI: diagnostycznie exit 0, --require-common-sample exit 3, zgodny pełny JSON i pusty stderr. Hashe wszystkich **319 plików** (317 źródeł, nowy i poprzedni raport) pozostają identyczne. Pełny CI z izolowanym PostgreSQL zostanie sprawdzony po publikacji; nie deklarujemy wyniku z góry.

Wszystkie nowe rzeczywiste pary nadal mają 24h; nie rozszerzono twierdzeń o dostępności rzeczywistych 23/25h ani o pełnych oknach 30/60/90D. Bez zmian produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 i harmonogramów; bez sekretów produkcyjnych, nowych automatyzacji i fikcyjnych timestampów.


## 2026-12-04 — drugi rzeczywisty PK5 dla 2026-12-06

Zweryfikowano aktualny head 6d5f3a3c4f452ad860680f784222f8329fdc8a18, checkpoint, PR #2 (otwarty, osobny head shadow/tge-parser-validation-20261029), drzewo plików i zakończony CI 47332851172: **908 testów OK w 420.857 s**. Przed zapisem ponownie sprawdzono head i zakończenie kontroli; brak nowego commita i aktywnego cyklu modyfikacji.

Dodano nowy fixture tests/fixtures/pse_pk5_delivery_2026-12-06_second/ (oryginalny JSON.gz z mtime=0 i capture.json). Oficjalny endpoint PK5, HTTP 200, zgodny response_url bez przekierowania, **18624 bajty, 24 rekordy**. Rzeczywiste pobranie **2026-12-04T13:17:47.264702+00:00–13:17:54.446282+00:00**, czyli **2026-12-04 14:17:47–14:17:54 Europe/Warsaw**. Raw SHA-256: 00c67892e3fa7a4a590ae1794c7100d4a4ef34e9d4e9f00f758dd096c587eb8a. Snapshot: pk5-capture-sha256:f3de0dbb050f64a7e6270d211b655aed811b94eb4768ed57bb85578eb5ca5090.

Każdy z 24 rekordów ma publication_ts_utc **2026-12-04T13:06:17.840000+00:00**. Względem pierwszego odczytu wszystkie publikacje są nowsze i wszystkie 24 wartości JWCD zmienione; H01/H24 **11466.00000 / 12383.00000 MW**. Publikacja każdego rekordu oraz początek i koniec pobrania są przed WŁAŚCIWYM cutoffem dostawy 06.12: **2026-12-05 09:50 Europe/Warsaw = 08:50 UTC**. Odczyt nie jest dowodem dostępności przed wcześniejszym cutoffem dostawy 05.12. Okresy UTC obejmują 05.12 23:00–06.12 22:00. Nie dopisano fikcyjnych pobrań pomiędzy dwoma zachowanymi obserwacjami.

Nowy tests/test_pk5_december6_second.py niezależnie od adaptera odtwarza mapy obu oryginalnych JSON (koniec okresu PSE minus godzina, Decimal JWCD, publication_ts), sprawdza metadane, rozmiary, hashe, identyfikatory, 24 okresy UTC i dostępność czasową. Potwierdza pełną listę 24 zmienionych okresów, wybór całego drugiego profilu w obu kolejnościach, odrzucenie pierwszego jako SUPERSEDED_JWCD_PUBLICATIONS, obie kolejności CLI --require-selection (exit 0, zgodny JSON, pusty stderr), niezmienność bajtów wszystkich czterech plików źródłowych. Lokalnie: **1 test OK w 0.149 s**. Pełny CI z izolowanym PostgreSQL zostanie sprawdzony po publikacji; nie deklarujemy wyniku z góry.

Brak Fix1 dla 06.12 i nowej pary treningowej. Raport trzynastu par pozostaje niezmieniony; pełne rzeczywiste okna 30/60/90D i wspólna próbka rankingu nadal niekompletne. Zachowano oryginalne źródło, analiza używa wyłącznie JWCD i dowodów czasowych. Bez zmian wcześniejszych źródeł/audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 i harmonogramów; bez sekretów produkcyjnych, nowych automatyzacji i fikcyjnych timestampów.


## 2026-12-04 — trzeci rzeczywisty PK5 dla 2026-12-06

Zweryfikowano aktualny head e8a5f735f04c876f4a517eb6e9fd51f85b08192f, checkpoint, PR #2 (otwarty, osobny head shadow/tge-parser-validation-20261029), drzewo plików i zakończony CI 47342572227: **909 testów OK w 313.216 s**. Przed zapisem ponownie sprawdzono head i zakończenie kontroli; brak nowego commita i aktywnego cyklu modyfikacji.

Dodano nowy fixture tests/fixtures/pse_pk5_delivery_2026-12-06_third/ (oryginalny JSON.gz z mtime=0 i capture.json). Oficjalny endpoint PK5, HTTP 200, zgodny response_url bez przekierowania, **18628 bajtów, 24 rekordy**. Rzeczywiste pobranie **2026-12-04T14:11:29.335368+00:00–14:11:38.289599+00:00**, czyli **2026-12-04 15:11:29–15:11:38 Europe/Warsaw**. Raw SHA-256: a9079abd869e25351cbab28a9f35479d5d2db60e84beabadc8f5a55c06e41ccf. Snapshot: pk5-capture-sha256:ceb6e2c0a8d1f51c800dab5157a3eda09c0dd9e84352ebb575814292d4e6dc30.

Każdy z 24 rekordów ma publication_ts_utc **2026-12-04T14:06:07.144000+00:00**. Względem obu wcześniejszych odczytów wszystkie publikacje są nowsze i wszystkie 24 wartości JWCD zmienione; H01/H24 **11415.00000 / 12333.00000 MW**. Publikacja każdego rekordu oraz początek i koniec pobrania są przed WŁAŚCIWYM cutoffem dostawy 06.12: **2026-12-05 09:50 Europe/Warsaw = 08:50 UTC**. Odczyt nie jest dowodem dostępności przed wcześniejszym cutoffem dostawy 05.12. Okresy UTC obejmują 05.12 23:00–06.12 22:00.

Nowy tests/test_pk5_december6_third.py niezależnie od adaptera odtwarza mapy trzech oryginalnych JSON (koniec okresu PSE minus godzina, Decimal JWCD, publication_ts), sprawdza metadane, rozmiary, hashe, identyfikatory, 24 okresy UTC i dostępność czasową. Potwierdza pełne listy zmienionych okresów, wybór całego trzeciego profilu we wszystkich **6 uporządkowaniach**, odrzucenie dwóch wcześniejszych jako SUPERSEDED_JWCD_PUBLICATIONS, obie kolejności CLI --require-selection (exit 0, zgodny JSON, pusty stderr), niezmienność bajtów wszystkich sześciu plików źródłowych. Lokalnie: **1 test OK w 0.149 s**. Pełny CI z izolowanym PostgreSQL zostanie sprawdzony po publikacji; nie deklarujemy wyniku z góry.

Brak Fix1 dla 06.12 i nowej pary treningowej. Raport trzynastu par pozostaje niezmieniony; pełne rzeczywiste okna 30/60/90D i wspólna próbka rankingu nadal niekompletne. Zachowano oryginalne źródło, analiza używa wyłącznie JWCD i dowodów czasowych. Bez zmian wcześniejszych źródeł/audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 i harmonogramów; bez sekretów produkcyjnych, nowych automatyzacji i fikcyjnych timestampów.


## 2026-12-04 — czwarty rzeczywisty PK5 dla 2026-12-06

Zweryfikowano aktualny head 2b8c40e933a60f0251114832f49d6dc71918e193, checkpoint, PR #2 (otwarty, osobny head shadow/tge-parser-validation-20261029), drzewo plików i zakończony CI 47351532998: **910 testów OK w 564.589 s**. Przed zapisem ponownie sprawdzono head i zakończenie kontroli; brak nowego commita i aktywnego cyklu modyfikacji.

Dodano nowy fixture tests/fixtures/pse_pk5_delivery_2026-12-06_fourth/ (oryginalny JSON.gz z mtime=0 i capture.json). Oficjalny endpoint PK5, HTTP 200, zgodny response_url bez przekierowania, **18628 bajtów, 24 rekordy**. Rzeczywiste pobranie **2026-12-04T15:16:55.151069+00:00–15:17:03.366722+00:00**, czyli **2026-12-04 16:16:55–16:17:03 Europe/Warsaw**. Raw SHA-256: caee37b927ef053134c5c8bb6e1f5a045fc1f20db8ad64dab2de6147eef74d84. Snapshot: pk5-capture-sha256:0073c0d0a27d7c67e334c087f57ba4dc8792905d75fa448b04555516680521b3.

Każdy z 24 rekordów ma publication_ts_utc **2026-12-04T15:06:52.436000+00:00**. Względem wszystkich wcześniejszych odczytów publikacje są nowsze; liczba zmienionych wartości JWCD wynosi **24/24/5**. H01/H24 **11412.00000 / 12333.00000 MW**. Publikacja każdego rekordu oraz początek i koniec pobrania są przed WŁAŚCIWYM cutoffem dostawy 06.12: **2026-12-05 09:50 Europe/Warsaw = 08:50 UTC**. Odczyt nie jest dowodem dostępności przed wcześniejszym cutoffem dostawy 05.12. Okresy UTC obejmują 05.12 23:00–06.12 22:00.

Nowy tests/test_pk5_december6_fourth.py niezależnie od adaptera odtwarza mapy czterech oryginalnych JSON (koniec okresu PSE minus godzina, Decimal JWCD, publication_ts), sprawdza metadane, rozmiary, hashe, identyfikatory, 24 okresy UTC i dostępność czasową. Potwierdza pełne listy zmienionych okresów, wybór całego czwartego profilu we wszystkich **8 uporządkowaniach**, odrzucenie trzech wcześniejszych jako SUPERSEDED_JWCD_PUBLICATIONS, obie kolejności CLI --require-selection (exit 0, zgodny JSON, pusty stderr), niezmienność bajtów wszystkich ośmiu plików źródłowych. Lokalnie: **1 test OK w 0.306 s**. Pełny CI z izolowanym PostgreSQL zostanie sprawdzony po publikacji; nie deklarujemy wyniku z góry.

Brak Fix1 dla 06.12 i nowej pary treningowej. Raport trzynastu par pozostaje niezmieniony; pełne rzeczywiste okna 30/60/90D i wspólna próbka rankingu nadal niekompletne. Zachowano oryginalne źródło, analiza używa wyłącznie JWCD i dowodów czasowych. Bez zmian wcześniejszych źródeł/audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 i harmonogramów; bez sekretów produkcyjnych, nowych automatyzacji i fikcyjnych timestampów.


### Korekta limitu testowego CI po pełnym wykonaniu 911 testów

Commit 7206b9817cae8840e5d87693468174434bcff9de: log CI 47363312803/job 145146343274 potwierdził **911 testów OK w 577.728 s**, ale status całego zadania to **cancelled** przy limicie 10 minut podczas kończenia. Nie deklarujemy tego uruchomienia jako sukcesu workflow. Poprzedni pełny zestaw trwał 564.589 s; obecny zestaw wymaga zapasu na przygotowanie usług i cleanup.

Zmieniono wyłącznie timeout-minutes testowego workflow .github/workflows/fix1-shadow-postgres.yml z **10 na 15** na gałęzi testowej. Kontrola dokładnej różnicy tekstu: jeden parametr, bez zmiany pełnego polecenia unittest, usług PostgreSQL16, jawnego DSN loopback, filtrowania gałęzi, braku sekretów i sekwencyjnej współbieżności. Nie pominięto ani nie ograniczono testów. Konfiguracje i wdrożenia produkcyjne pozostają niezmienione. Przed korektą ponownie sprawdzono head 7206b9817cae8840e5d87693468174434bcff9de oraz zakończenie poprzedniego CI. Kolejne pełne wykonanie zostanie zweryfikowane po publikacji.


## 2026-12-04 — piąty rzeczywisty PK5 dla 2026-12-06

Zweryfikowano aktualny head eba6523b304af8636ce9c1592754ac11538ef38d, checkpoint, PR #2 (otwarty, osobny head shadow/tge-parser-validation-20261029), drzewo plików i zakończony CI 47365459377: **911 testów OK w 424.872 s, status success**. Potwierdza to pełne zakończenie workflow po korekcie wyłącznie testowego limitu czasu do 15 minut. Przed zapisem ponownie sprawdzono head i zakończenie kontroli; brak nowego commita i aktywnego cyklu modyfikacji.

Dodano nowy fixture tests/fixtures/pse_pk5_delivery_2026-12-06_fifth/ (oryginalny JSON.gz z mtime=0 i capture.json). Oficjalny endpoint PK5, HTTP 200, zgodny response_url bez przekierowania, **18628 bajtów, 24 rekordy**. Rzeczywiste pobranie **2026-12-04T16:18:02.455405+00:00–16:18:10.742307+00:00**, czyli **2026-12-04 17:18:02–17:18:10 Europe/Warsaw**. Raw SHA-256: 346c3dc8839a6b328c86882d89a1a258c751e479a65abb00a7fb3177e0e51bf1. Snapshot: pk5-capture-sha256:0638e06770f8070e4d4b67ab517b639e4dfe9f5a4078d5c817fb5ff04886d663.

Każdy z 24 rekordów ma publication_ts_utc **2026-12-04T16:05:47.173000+00:00**. Względem wszystkich wcześniejszych odczytów publikacje są nowsze; liczba zmienionych wartości JWCD wynosi **24/24/22/22**. H01/H24 **11411.00000 / 12332.00000 MW**. Publikacja każdego rekordu oraz początek i koniec pobrania są przed WŁAŚCIWYM cutoffem dostawy 06.12: **2026-12-05 09:50 Europe/Warsaw = 08:50 UTC**. Odczyt nie jest dowodem dostępności przed wcześniejszym cutoffem dostawy 05.12. Okresy UTC obejmują 05.12 23:00–06.12 22:00.

Nowy tests/test_pk5_december6_fifth.py niezależnie od adaptera odtwarza mapy pięciu oryginalnych JSON (koniec okresu PSE minus godzina, Decimal JWCD, publication_ts), sprawdza metadane, rozmiary, hashe, identyfikatory, 24 okresy UTC i dostępność czasową. Potwierdza pełne listy zmienionych okresów, wybór całego piątego profilu we wszystkich **10 uporządkowaniach**, odrzucenie czterech wcześniejszych jako SUPERSEDED_JWCD_PUBLICATIONS, obie kolejności CLI --require-selection (exit 0, zgodny JSON, pusty stderr), niezmienność bajtów wszystkich dziesięciu plików źródłowych. Lokalnie: **1 test OK w 0.200 s**. Pełny CI z izolowanym PostgreSQL zostanie sprawdzony po publikacji; nie deklarujemy wyniku z góry.

Brak Fix1 dla 06.12 i nowej pary treningowej. Raport trzynastu par pozostaje niezmieniony; pełne rzeczywiste okna 30/60/90D i wspólna próbka rankingu nadal niekompletne. Zachowano oryginalne źródło, analiza używa wyłącznie JWCD i dowodów czasowych. Bez zmian wcześniejszych źródeł/audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 i harmonogramów; bez sekretów produkcyjnych, nowych automatyzacji i fikcyjnych timestampów.


## 2026-12-04 — rzeczywiste ponowne pobranie Fix1 2026-12-05 i zachowanie pierwszej akceptacji

Zweryfikowano aktualny head 10c17c580a51d631a8dddcb52130357f8a1d2687, checkpoint, PR #2 (otwarty, osobny head shadow/tge-parser-validation-20261029), drzewo plików i zakończony CI 47374607532: **912 testów OK w 570.313 s**. Przed zapisem ponownie sprawdzono head i zakończenie kontroli; brak nowego commita i aktywnego cyklu modyfikacji.

Nowy fixture tests/fixtures/tge_delivery_2026-12-05_recaptured/: manifest, oryginalny HTML.gz (mtime=0) i CSV z niezależnej ekstrakcji XPath z TEGO SAMEGO oficjalnego HTML (nie niezależny oficjalny eksport). Oficjalna sesja https://tge.pl/energia-elektryczna-rdn?dateShow=04-12-2026, HTTP 200, **426855 bajtów, 24 ceny Fixing I**. Rzeczywiste pobranie **2026-12-04T17:13:13.983300+00:00–17:13:24.515109+00:00**, czyli **18:13:13–18:13:24 Europe/Warsaw**. Raw SHA-256: 9934d54c5b9d3765d419e5882967124a5d3a911d8b9382e15fd1ace5dedd7821. CSV SHA-256 **4f105f62e1fab03e20338b76844b42abc76399269e989e01b07e7be8030353de**, identyczne bajty CSV i wszystkie 24 ceny jak przy pierwszym pobraniu; sam HTML i jego hash są inne. Nie zastąpiono pierwszego źródła ani jego timestampów.

Nowy tests/test_tge_december5_recapture.py: lokalnie **1 test OK, 2 integracyjne pominięte bez jawnego testowego DSN, 0.099 s**. Test źródeł potwierdza dokładne czasy/rozmiar/hash, parser i XPath dla 24 cen, zgodność CSV, różny oryginalny HTML i niezmienność sześciu plików. Dwa testy integracyjne wyłącznie na FIX1_SHADOW_TEST_DSN: (1) INSERT pierwszego pobrania, ingest_manifest drugiego/pierwszego/drugiego daje REPLAY bez nowych cen, dwa raw batch, zero kwarantanny, przyjęte ceny/identyfikator/czas pozostają pierwsze; (2) w OBU kolejnościach importu scoring wiąże actual_version i actual_captured_at_utc z pierwszą zaakceptowaną obserwacją, blokuje ocenę mikrosekundę przed jej czasem, INSERT dokładnie wtedy, po imporcie drugiej obserwacji REPLAY z CSV i bez CSV nie zmienia czterech tabel ani nie obchodzi bramki czasu. Kontrolny sygnał JWCD/20 i metryki pochodzą z wcześniejszego testu 05.12; nadal nie są oceną skuteczności wytrenowanego modelu.

Pełne wykonanie nowych testów PostgreSQL i całego zestawu zostanie sprawdzone w istniejącym CI po publikacji; nie deklarujemy wyniku z góry. Raport trzynastu par i wcześniejsze archiwa pozostają niezmienione; ponowne pobranie nie zwiększa liczby dni historii. Pełne okna 30/60/90D nadal niekompletne. Bez zmian produkcyjnego JWCD 90D/FROZEN, Railway, konfiguracji, wdrożeń, PR #2 i harmonogramów; bez sekretów produkcyjnych, nowych automatyzacji i fikcyjnych timestampów.


## 2026-12-04 — szósty rzeczywisty PK5 dla 2026-12-06

Zweryfikowano aktualny head 87d9cb49c92311288673ca5d8659529a03084b48, checkpoint, PR #2 (otwarty, osobny head shadow/tge-parser-validation-20261029), drzewo plików i zakończony CI 47384834783: **915 testów OK w 424.835 s**, w tym nowe testy PostgreSQL ponownego pobrania TGE i pierwszej akceptacji. Przed zapisem ponownie sprawdzono head i zakończenie kontroli; brak nowego commita i aktywnego cyklu modyfikacji.

Dodano nowy fixture tests/fixtures/pse_pk5_delivery_2026-12-06_sixth/ (oryginalny JSON.gz z mtime=0 i capture.json). Oficjalny endpoint PK5, HTTP 200, zgodny response_url bez przekierowania, **18626 bajtów, 24 rekordy**. Rzeczywiste pobranie **2026-12-04T18:15:52.340307+00:00–18:15:59.233471+00:00**, czyli **2026-12-04 19:15:52–19:15:59 Europe/Warsaw**. Raw SHA-256: e6a244c1f406039dd3b34e294ff654a76fe1745a2a66545a2da2994a4b19830b. Snapshot: pk5-capture-sha256:68c1c45c97cc15c41f6bc07ed44f02f22dfbfa9950d45c0845bb3451f35a146b.

Indywidualne publication_ts_utc wynoszą **2026-12-04T18:15:07.286000+00:00 dla 18 rekordów** i **18:05:31.596000+00:00 dla 6**. Względem wszystkich pięciu wcześniejszych odczytów publikacje są nowsze i wszystkie 24 wartości JWCD zmienione. H01/H24 **11426.00000 / 12348.00000 MW**. Publikacja każdego rekordu oraz początek i koniec pobrania są przed WŁAŚCIWYM cutoffem dostawy 06.12: **2026-12-05 09:50 Europe/Warsaw = 08:50 UTC**. Odczyt nie jest dowodem dostępności przed wcześniejszym cutoffem dostawy 05.12. Okresy UTC obejmują 05.12 23:00–06.12 22:00. Nie dopisano fikcyjnego odczytu w pominiętej godzinie.

Nowy tests/test_pk5_december6_sixth.py niezależnie od adaptera odtwarza mapy sześciu oryginalnych JSON (koniec okresu PSE minus godzina, Decimal JWCD, publication_ts), sprawdza metadane, rozmiary, hashe, identyfikatory, 24 okresy UTC i dostępność czasową. Potwierdza obie grupy indywidualnych publikacji, pełne listy zmienionych okresów, wybór całego szóstego profilu we wszystkich **12 uporządkowaniach**, odrzucenie pięciu wcześniejszych jako SUPERSEDED_JWCD_PUBLICATIONS, obie kolejności CLI --require-selection (exit 0, zgodny JSON, pusty stderr), niezmienność bajtów wszystkich dwunastu plików źródłowych. Lokalnie: **1 test OK w 0.268 s**. Pełny CI z izolowanym PostgreSQL zostanie sprawdzony po publikacji; nie deklarujemy wyniku z góry.

Brak Fix1 dla 06.12 i nowej pary treningowej. Raport trzynastu par pozostaje niezmieniony; pełne rzeczywiste okna 30/60/90D i wspólna próbka rankingu nadal niekompletne. Zachowano oryginalne źródło, analiza używa wyłącznie JWCD i dowodów czasowych. Bez zmian wcześniejszych źródeł/audytów, produkcyjnego JWCD 90D/FROZEN, istniejących archiwów, Railway, konfiguracji, wdrożeń, PR #2 i harmonogramów; bez sekretów produkcyjnych, nowych automatyzacji i fikcyjnych timestampów.


## 2026-12-04 — KM1: odbiór ścieżki harmonogramu z kontem append-only

Priorytet KM1: bez kolejnego snapshotu PK5, backtestu i rankingu. Zweryfikowano aktualny head 4c9b158783a223d4f3578e8d3238ca6b02af9234, docs/KM1_COLLECTOR_ACCEPTANCE.md, shadow_km1_collector.py, nowe wejście shadow_km1_cron.py, otwarty PR #2 z osobnym head oraz zakończony CI 47402885524 (success). Uwzględniono cudze commity d4852cb i 4c9b158; przed zapisem ponownie potwierdzono niezmieniony head i brak aktywnego workflow.

Dodano tryb --require-append-only oraz jego przekazanie z no-argumentowego wejścia harmonogramu przez FIX1_KM1_REQUIRE_APPEND_ONLY=1. Tryb wymaga jawnego zapisu izolowanego, wcześniej utworzonego schematu oraz skutecznych SELECT/INSERT bez UPDATE (także kolumnowego), DELETE/TRUNCATE/TRIGGER, własności lub członkostwa w roli właściciela, CREATE schematu i administracji rolami. Bez zmiany domyślnego dry-run i dotychczasowej zgodności testowego write; do odbioru wymagany jest nowy tryb strict. Adapter nadal odrzuca bazę inną niż jawny loopback fix1_shadow_test*. Nie jest to wdrożony adapter produkcyjny.

Nowy tests/test_km1_append_only_acceptance.py: 9 testów, w tym 8 z rzeczywistym lokalnym PostgreSQL 16.2. Oddzielny LOGIN, połączenie jako ten użytkownik (bez SET ROLE administratora), schemat provisionowany osobno. Sprawdzono rzeczywistą odmowę UPDATE/DELETE/TRUNCATE na trzech tabelach; INSERT 24 / REPLAY 0 ze stałymi zaakceptowanymi wierszami i czasem; konflikt kontrolny H01 1129.28→1130.28 i sticky quarantine bez nadpisania cen; błąd po pełnym zapisie batch powoduje rollback batch+cen; LockNotAvailable po zapisie wycofuje pierwszą próbę i ponawia ten sam dowód bez kolejnego HTTP. Wstrzyknięcie wyjątku sprawdza integrację retry, nie zastępuje wcześniejszych testów rzeczywistych blokad. Osobny subprocess uruchamia __main__ harmonogramu bez argumentów dwukrotnie pod ograniczonym LOGIN; tylko czas harmonogramu i odpowiedź HTTP są kontrolowane. Właściciel, UPDATE kolumny oraz odziedziczony DELETE są odrzucane przed zapisem.

Dni 23/25h: jawne exit 2 / UNSUPPORTED_DST_DELIVERY z liczbą okresów i archive_written=false przed HTTP/DB, bez obcięcia do 24h. Jest to fail-closed i zdarzenie wymagające monitorowania, nie udany import DST ani trwały rekord kwarantanny DB.

Lokalna regresja trzech modułów KM1 na izolowanym PostgreSQL 16.2: **19 testów OK w 2.605 s, bez pominięć** (9 nowych + 10 istniejących). Zweryfikowano także istniejący fixture 18 dni / 432 ceny TGE jako referencję; nie dopisano czasów PK5. Pełny CI całego repozytorium zostanie sprawdzony po publikacji, bez deklarowania wyniku z góry.

Zapisano docs/KM1_APPEND_ONLY_REHEARSAL.md: kontrakt wywołania/roli, znaczenie exitów, ograniczenia DST, dalsze bramki i plan wycofania usługi bez odwracania/naprawiania zaakceptowanych wierszy. Rzeczywisty raport różnic istniejącego archiwum nie został wykonany: nie dostarczono ani nie odczytano autoryzowanego pliku DSN read-only. Istniejące shadow_readonly_audit.py obsługuje porównanie tych CSV w wymuszonej transakcji read-only; nie pobierano zmiennych produkcyjnych. Odbiór kolektora nie zależy od kompletnych okien modeli 30/60/90D. KM1 nie zadeklarowano jako zamknięty; pozostają audyt archiwum, docelowa integracja/rola i monitoring. Bez zmian Railway, produkcji, archiwów, FROZEN, konfiguracji produkcyjnej, PR #2 i harmonogramów; bez nowych automatyzacji i prośby o wdrożenie.


## 2026-12-04 — KM1: rzeczywisty timeout blokady i wznowienie bez HTTP

Zweryfikowano aktualny head e9ea36b742d786f0ebff200c44670d076b39cfc3, checkpoint, docs/KM1_COLLECTOR_ACCEPTANCE.md, kolektor i wejście harmonogramu oraz PR #2 (otwarty, osobny head shadow/tge-parser-validation-20261029). CI poprzedniego etapu 47408411428/job 145305075815: **935 testów OK w 425.887 s, status success**. Przed zapisem ponownie potwierdzono niezmieniony head i brak aktywnego workflow; zapis wyłącznie CAS na gałęzi testowej.

Dodano opcjonalny retry_observer w ingest_manifest, wywoływany po rollback wyłącznie dla LockNotAvailable z następnym opóźnieniem. Domyślne raporty importu i transakcyjność pozostają zgodne. Kolektor raportuje lock_retries i lock_retry_delays_seconds w sukcesie i błędzie; błąd zapisu zwraca ścieżkę zachowanego manifestu do ponowienia offline. Nie publikuje tekstu wyjątku sterownika ani DSN. Błąd przed utworzeniem manifestu zwraca null; błędy inne niż blokada nie są automatycznie ponawiane.

Dwa dodatkowe testy w tests/test_km1_append_only_acceptance.py uruchamiają wejście harmonogramu z prawdziwym ograniczonym LOGIN oraz faktyczną blokadą advisory (716101, ordinal daty) trzymaną przez inne połączenie. Używają jawnego testowego lock_timeout=100ms, zachowanego przez adapter; brak wstrzykniętego wyjątku DB. (1) Pierwszy timeout, sprawdzenie rollback/zero wierszy w trzech tabelach, zwolnienie blokady i INSERT 24 z tego samego pojedynczego pobrania; raport 1 retry / [0.25]. (2) Blokada utrzymana przez trzy próby: exit 1 / LockNotAvailable / isolated_write, 2 retry / [0.25, 0.5], zero batch/cen/kwarantanny, istniejący manifest i brak hasła/DSN w JSON. Po zwolnieniu blokady ten sam manifest przechodzi przez --manifest --write-test --require-append-only: INSERT, potem REPLAY, zero HTTP, niezmienione bajty wszystkich plików dowodowych, hash i pierwotny retrieved_at_utc przyjętego batch. Kontrolowany jest wyłącznie retry sleep, aby zwolnić/obserwować blokadę; wcześniejszy test wstrzyknięcia awarii po zapisie nadal osobno weryfikuje rollback.

Lokalnie PostgreSQL 16.2, tylko jawny loopback fix1_shadow_test_km1_retry: **22 testy OK w 4.979 s, bez pominięć** — 11 testów ograniczonego konta/trybu + 10 istniejących KM1 + wcześniejszy test rzeczywistej blokady i retry całej transakcji siedmiodniowego manifestu. Pełny CI całego repozytorium zostanie sprawdzony po publikacji; nie deklarujemy wyniku z góry.

Uzupełniono instrukcję odbioru i wycofania o monitoring retry oraz wznowienie z zachowanego manifestu. Nie pobrano kolejnych snapshotów ani nie zmieniono istniejących źródeł. Fixture 18 dni / 432 ceny pozostaje wyłącznie referencją TGE, bez dopisanych czasów PK5. Raport istniejącego archiwum nadal wymaga autoryzowanego dostępu read-only; nie pobierano sekretów ani zmiennych produkcyjnych. KM1 pozostaje otwarty do audytu archiwum, docelowej integracji/roli i monitoringu; komplet modeli 30/60/90D nie blokuje odbioru kolektora. Bez zmian Railway, produkcyjnego JWCD90D/FROZEN, istniejących archiwów, konfiguracji produkcyjnych, wdrożeń, PR #2 i harmonogramów; bez nowych automatyzacji i prośby o wdrożenie.


## 2026-12-04 — KM1: zachowany raport odmowy dla dni 23/25h

Zweryfikowano aktualny head 29e14977114177886733d1895d20f9c152a5ff37, checkpoint, docs/KM1_COLLECTOR_ACCEPTANCE.md, shadow_km1_collector.py i shadow_km1_cron.py oraz PR #2 (otwarty, osobny head shadow/tge-parser-validation-20261029). CI poprzedniego etapu 47417748814/job 145337870138: **937 testów OK w 452.415 s, status success**. Przed zapisem ponownie potwierdzono niezmieniony head i brak aktywnego workflow; zapis wyłącznie CAS na gałęzi testowej.

Kolejny ograniczony krok KM1: stdout-only odmowa dla 23/25h otrzymała zachowany raport plikowy. Wejście harmonogramu tworzy unikalny prywatny katalog km1-blocked-DATA-*/ i kompletny event.json, korzystając z dotychczasowego helpera publikacji atomowej/exclusive bez zastępowania plików. Po fsync pliku synchronizuje katalog zdarzenia i katalog nadrzędny; dopiero potem emituje event_file / event_persisted=true i exit 2. Kolejne wywołanie zachowuje wcześniejsze bajty w osobnym katalogu. Zdarzenie zawiera expected_periods=23/25, archive_written=false, czas wywołania scheduler_at_utc i rzeczywisty czas utworzenia recorded_at_utc, bez cen, publication_ts/retrieved_at i bez dopisanych czasów PK5.

Brak/niedostępność katalogu, błąd publikacji lub fsync oznacza teraz exit 1 / FAILED / DST_EVENT_NOT_PERSISTED / event_persisted=false oraz zanonimizowany typ błędu. Dotyczy to również dawniej dopuszczanej odmowy stdout-only bez evidence root; udokumentowano zmianę kontraktu. Po błędzie fsync kompletny plik może pozostać, ale trwałość nie jest potwierdzona. Każdy wariant odmawia pracy przed HTTP, kolektorem i bazą; nie jest to udany import DST ani trwała kwarantanna w PostgreSQL.

Nowy tests/test_km1_dst_event_evidence.py — 5 testów: oba kalendarze, zgodność pliku/stdout i prawdziwe czasy zdarzenia w granicach wykonania, prywatne uprawnienia 0700/0600, fsync obu katalogów; osobne niezmienne pliki przy kolejnym tick; brak/niewłaściwy root; błędy hard-link i directory-fsync bez fałszywego sukcesu, wycieku tekstu wyjątku i plików staging; standardowy dzień i tick przed bramką zachowują poprzednie zdarzenia. W każdym scenariuszu DST potwierdzono brak wywołania HTTP i DB. Zaktualizowano dotychczasowy test harmonogramu, aby odmowę exit 2 wykonywał ze skonfigurowanym katalogiem dowodowym.

Lokalnie PostgreSQL 16.2, jawny loopback fix1_shadow_test_km1_dst: **26 testów OK w 3.231 s, bez pominięć** — 5 nowych oraz 21 istniejących KM1 (w tym rzeczywiste ograniczone konto, retry/wyczerpanie blokad, rollback, replay i sticky quarantine). py_compile zmienionych modułów/testów OK. Pełny CI całego repozytorium zostanie sprawdzony po publikacji; nie deklarujemy wyniku z góry. Testy potwierdzają protokół Linux/POSIX, nie test awarii zasilania ani trwałość docelowego wolumenu.

Fixture 18 dni / 432 ceny pozostaje referencją TGE bez nowych czasów PK5; bez kolejnych snapshotów, backtestu i rankingu. Raport istniejącego archiwum nadal wymaga autoryzowanego dostępu read-only; nie pobierano sekretów ani zmiennych produkcyjnych. KM1 pozostaje otwarty do audytu archiwum i docelowej integracji/monitoringu/wolumenu; komplet modeli 30/60/90D nie blokuje odbioru kolektora. Bez zmian Railway, produkcyjnego JWCD90D/FROZEN, istniejących archiwów, konfiguracji produkcyjnych, wdrożeń, PR #2 i harmonogramów; bez nowych automatyzacji i prośby o wdrożenie.


## 2026-12-04 — KM1: blokada nakładających się pobrań i granica integracji

Zweryfikowano aktualny head 4f358b232f4245fe428c6215b64df316df86753d, checkpoint, docs/KM1_COLLECTOR_ACCEPTANCE.md, kolektor i wejście harmonogramu oraz PR #2 (otwarty, osobny head shadow/tge-parser-validation-20261029). CI poprzedniego etapu 47427878519/job 145373058137: **942 testy OK w 331.677 s, status success**. Przed zapisem ponownie potwierdzono niezmieniony head i brak aktywnego workflow; zapis wyłącznie CAS na gałęzi testowej.

Kolejny ograniczony krok KM1: capture mode otrzymał nieblokującą blokadę flock na prywatnym regularnym pliku we wspólnym katalogu dowodowym, przed utworzeniem katalogu capture, HTTP i połączeniem DB. Descriptor jest utrzymany przez walidację, cały zapis/retry i obsługę wyniku. Drugie aktywne pobranie daje exit 0 / SKIPPED / COLLECTOR_ALREADY_RUNNING / inserted_periods=0 / manifest=null. Nie jest to potwierdzenie kompletności dnia. Blokada zwalnia się przy return, wyjątku i śmierci procesu. Plik/inode pozostaje, bez zapisu PID i bez usuwania/podmiany pliku; odrzucane są symlinki, FIFO/nieregularne pliki, wielokrotne hard-linki i nieprywatne uprawnienia, bez zmiany wcześniejszych bajtów/uprawnień.

Nowy tests/test_km1_capture_lease.py — 4 testy z osobnymi rzeczywistymi procesami: aktywny właściciel blokuje kolejne capture przed HTTP/DB, bez dodatkowych katalogów/manifestów; po zwolnieniu udana walidacja 24 cen i ten sam inode; błąd capture zwalnia blokadę; SIGKILL wyłącznie testowego procesu właściciela pozwala na kolejne pobranie bez czyszczenia PID; niebezpieczne ścieżki lease odrzucane z phase capture_lease bez modyfikacji istniejących plików. Dodatkowy test PostgreSQL w tests/test_km1_append_only_acceptance.py wykonuje prawdziwy zapis pod ograniczonym LOGIN i probe z oddzielnego procesu wewnątrz transakcji: BUSY podczas zapisu, INSERT 24 / jeden batch, następnie LOCKED po commicie/return. Nie mockuje blokady kernelowej ani bazy.

Lokalnie PostgreSQL 16.2, jawny loopback fix1_shadow_test_km1_lease: **31 testów OK w 4.505 s, bez pominięć** — 5 nowych i 26 wcześniejszych KM1 (retry, rollback, replay, konflikt, 23/25h i trwałe raporty odmowy). py_compile zmienionych modułów/testów OK. Pełny CI całego repozytorium zostanie sprawdzony po publikacji; nie deklarujemy wyniku z góry.

Przegląd read-only źródła tge_collector.py wykazał, że starsza ścieżka używa DATABASE_URL, actual.tge_fix1 z DO UPDATE i wywołuje scoring FROZEN. Nie zmieniono ani nie wykonano tego kodu. W docs/KM1_APPEND_ONLY_REHEARSAL.md zapisano tabelę różnic kontraktu: kandydat zachowuje no-argumentowy kształt i bramkę 10:35, ale nadal ma izolowany adapter i nie wywołuje produkcyjnego scoringu. Nie jest zamiennikiem live bez osobno przejrzanej integracji; nie deklarujemy stanu wdrożenia na podstawie samego źródła. Blokada dotyczy współpracujących procesów na tym samym katalogu/filesystemie, nie osobnych replik, innych katalogów lub starego kolektora. Nie usuwa dotychczasowych blokad transakcyjnych/day-lock przy offline replay.

Bez kolejnych snapshotów, backtestu i rankingu. Fixture 18 dni / 432 ceny pozostaje referencją TGE bez nowych czasów PK5. Raport istniejącego archiwum nadal wymaga autoryzowanego dostępu read-only; nie pobierano sekretów ani zmiennych produkcyjnych. KM1 pozostaje otwarty do audytu archiwum i docelowej integracji/monitoringu/topologii wolumenu; komplet modeli 30/60/90D nie blokuje odbioru kolektora. Bez zmian Railway, produkcyjnego JWCD90D/FROZEN, istniejących archiwów, konfiguracji produkcyjnych, wdrożeń, PR #2 i harmonogramów; bez nowych automatyzacji i prośby o wdrożenie.


## 2026-12-05 — KM1: wąskie porównanie zweryfikowanej referencji z archiwum legacy

Zweryfikowano aktualny head dfa7cbad1b3f05270b625e8c12ebd38374e499c1, checkpoint, docs/KM1_COLLECTOR_ACCEPTANCE.md, shadow_km1_collector.py, otwarty PR #2 z osobnym head shadow/tge-parser-validation-20261029 i zakończony CI poprzedniego etapu 47437631653/job 145406763707: **947 testów OK w 331.631 s, status success**. Przed zapisem ponownie potwierdzono niezmieniony head i brak aktywnego workflow; zapis wyłącznie CAS na gałęzi testowej.

Kolejny ograniczony krok ścieżki archiwum KM1: nowy shadow_km1_reconcile.py waliduje manifest, oryginalny HTML, CSV i hashe przez load_batches przed odczytem jawnego pliku DSN. Następnie odczytuje wyłącznie metadane schematu oraz ceny actual.tge_fix1 dla wskazanych dat, w dedykowanej transakcji REPEATABLE READ / READ ONLY / UTC ze statement_timeout=30s. Brak DATABASE_URL fallback, DDL, napraw/importów, odczytów PK5/history/model i admission treningowego. Raportuje brak tabeli/dnia, niepełne/niefinitywne ceny i różnice per okres UTC z dokładnym delta archive-minus-reference. Exit 0 MATCH, exit 3 DIFFERENCES_FOUND, exit 1 FAILED z fazą i typem błędu bez DSN/tekstu sterownika. Zwraca hashe i rzeczywisty czas pobrania referencji jako provenance, nie nowe czasy PK5.

Adapter jest ograniczony do 1–31 zweryfikowanych standardowych dni i starego układu delivery_date/hour/price_pln_mwh. Odmawia nieoczekiwanego schematu UTC oraz nadmiernej liczby wierszy zamiast pomijać okresy lub obcinać wynik. Szerszy dotychczasowy audyt UTC pozostaje osobną ścieżką. Zakres raportu to tylko daty referencji, bez deklarowania kompletności całego archiwum i bez bramkowania modelowego na D-1 09:50.

Nowy tests/test_km1_archive_reconciliation.py definiuje 7 testów: 3 walidacji źródeł i bezpiecznego błędu przed DB/odczytem credentials oraz 4 integracyjne. Integracyjne tworzą osobne jednorazowe bazy fix1_shadow_test_km1r_* wyłącznie po guardzie loopback DSN, dokładny stary schemat tabeli i oddzielny LOGIN z samym SELECT. Scenariusze obejmują 18 dni/432 zgodne ceny, porównanie CLI, odmowę DELETE przez READ ONLY, brak/niepełny dzień i różnicę 0.01 PLN, niefinitywną cenę, brak tabeli, błędny schemat i aktywną transakcję caller; migawki przed/po sprawdzają brak napraw. Seed i kontrolowane zmiany dotyczą wyłącznie tych baz testowych, nie rzeczywistego archiwum.

W tym uruchomieniu brak podłączonego środowiska lokalnego i dostępnego attach, więc **nie deklarujemy lokalnego wykonania ani wyniku testów**. Kod i testy są przekazane do istniejącego CI z izolowanym PostgreSQL; pełny wynik zostanie sprawdzony po publikacji. Dodano docs/KM1_ARCHIVE_RECONCILIATION.md z kontraktem wywołania, ograniczeniami i exitami.

Rzeczywisty raport istniejącego archiwum nadal nie został wykonany: brak autoryzowanego dostępu read-only lub eksportu. Nowe testy mają wykazać gotowość ścieżki porównania, nie stan produkcyjnych cen. Fixture 18 dni pozostaje referencją bez nowych czasów PK5; bez kolejnych snapshotów, backtestu i rankingu. KM1 pozostaje otwarty do rzeczywistego audytu i docelowej integracji/monitoringu/topologii wolumenu. Bez zmian Railway, produkcyjnego JWCD90D/FROZEN, istniejących archiwów, konfiguracji produkcyjnych, wdrożeń, PR #2 i harmonogramów; bez nowych automatyzacji i prośby o wdrożenie.


## 2026-12-05 — KM1: potwierdzenie trwałości dowodów przed połączeniem DB

Zweryfikowano aktualny head 8a37d32397b43e88dcd76d14f5aec91e922f9ad5, checkpoint, docs/KM1_COLLECTOR_ACCEPTANCE.md, kolektor i wejście harmonogramu oraz PR #2 (otwarty, osobny head shadow/tge-parser-validation-20261029). CI poprzedniego etapu 47445855550/job 145435013768: **954 testy OK w 291.167 s, status success**. Przed zapisem ponownie potwierdzono niezmieniony head i brak aktywnego workflow; zapis wyłącznie CAS na gałęzi testowej.

Kolejny ograniczony krok KM1: nowy shadow_km1_durability.py waliduje manifest/źródła, następnie fsync payloadów, fsync kompletnego manifestu jako ostatniego pliku i fsync katalogów od najgłębszych do nadrzędnego (wraz z rodzicem katalogu capture). Obsługuje zagnieżdżone ścieżki raw/CSV ograniczone do katalogu manifestu; nie zapisuje treści ani nie podmienia plików. Kolektor wykonuje ten krok dla capture i każdego jawnego --write-test (także offline --manifest) przed otwarciem połączenia PostgreSQL. Błąd daje phase evidence_durability, zachowuje manifest, zwalnia capture lease i nie otwiera DB. Offline dry-run pozostaje bez żądania fsync. Wspólny helper synchronizacji katalogu zastąpił tę samą lokalną funkcję ścieżki odmowy DST, zachowując istniejący punkt testowy/import.

Nowy tests/test_km1_evidence_durability.py definiuje 5 testów: rzeczywisty fsync plików i katalogów w oczekiwanej kolejności, niezmienione bajty, zły hash przed jakimkolwiek sync, błędy file/directory sync bez połączenia DB i bez wycieku tekstu wyjątku, offline dry-run bez sync, a także poprawna kolejność zagnieżdżonych katalogów. Dwa nowe testy w tests/test_km1_append_only_acceptance.py weryfikują na ograniczonym LOGIN potwierdzenie sync przed otwarciem DB oraz zero wierszy po błędzie directory sync i udany offline INSERT/REPLAY z tego samego manifestu i pierwotnego retrieved_at_utc. Seed i zapisy dotyczą wyłącznie jawnego loopback fix1_shadow_test; brak sekretów produkcyjnych.

**Nie deklarujemy lokalnego wykonania ani wyniku nowych testów.** Kod, 7 nowych przypadków i checkpoint są przekazane do istniejącego pełnego CI z izolowanym PostgreSQL; wynik zostanie sprawdzony po publikacji. Protokół fsync jest potwierdzeniem OS przy niezmiennych wejściach, nie testem zaniku zasilania ani certyfikacją wolumenu Railway lub transakcji między filesystemem a DB.

Bez kolejnych snapshotów, backtestu i rankingu. Fixture 18 dni / 432 ceny pozostaje referencją TGE bez nowych czasów PK5. Rzeczywisty raport archiwum nadal wymaga autoryzowanego dostępu read-only lub eksportu; nie pobierano sekretów ani zmiennych produkcyjnych. KM1 pozostaje otwarty do rzeczywistego audytu i docelowej integracji/monitoringu/topologii wolumenu. Bez zmian Railway, produkcyjnego JWCD90D/FROZEN, istniejących archiwów, konfiguracji produkcyjnych, wdrożeń, PR #2 i harmonogramów; bez nowych automatyzacji i prośby o wdrożenie.


## 2026-12-05 — KM1: zapis zgodnego układu legacy z zaakceptowanego dnia SHADOW

Zweryfikowano aktualny head a11fc8efde5145bea06fd5828538019bfafbc83b, checkpoint, docs/KM1_COLLECTOR_ACCEPTANCE.md, kolektor oraz otwarty PR #2 z osobnym head shadow/tge-parser-validation-20261029. CI poprzedniego etapu 47454450763/job 145464239825: **961 testów OK w 595.430 s, status success**. Przed zapisem ponownie potwierdzono niezmieniony head i brak aktywnego workflow; zapis wyłącznie CAS na gałęzi testowej.

Kolejny ograniczony krok integracji archiwum KM1: shadow_km1_legacy_projection.py zawiera initializer i runtime API project_accepted_day. Stały target km1_legacy_test.tge_fix1 ma dokładne kolumny starej tabeli cen (w tym NUMERIC(12,4), czasy i raw_hash); żadna nazwa targetu produkcyjnego nie jest konfigurowalna. Guard dopuszcza wyłącznie loopback fix1_shadow_test*, runtime wymaga nie-właściciela z SELECT/INSERT bez UPDATE/DELETE/TRUNCATE/TRIGGER i bez CREATE schematu. Schemat tworzy oddzielnie administrator testowy.

Wejściem jest kompletny single-batch 24h już zaakceptowany w SHADOW. Funkcja odtwarza i rewaliduje batch z oryginalnego HTML, cen, URL, parsera, hashy i czasu przed projekcją; używa tej samej transakcyjnej blokady dnia READ COMMITTED. Empty target → atomowy INSERT 24; identyczne ceny/metadane → REPLAY; niepełny/różny target pozostaje bez zmian, a zaakceptowany dzień otrzymuje sticky quarantine LEGACY_COMPATIBILITY_CONFLICT. Nie ma napraw ani UPDATE/DELETE cen. Błąd w połowie inserta wycofuje całą nową projekcję. 23/25h i niepełny/uszkodzony source są odrzucane. Wartości wymagające zaokrąglenia/poza NUMERIC(12,4) nie są publikowane. Oba timestampy w mapowaniu testowym zachowują czas pierwotnego zaakceptowanego capture, nie czas projekcji; nie zmienia to semantyki czasów istniejącego archiwum produkcyjnego.

Nowy tests/test_km1_legacy_projection.py definiuje 7 testów: 2 granic wejścia/połączenia oraz 5 integracyjnych w osobnych jednorazowych bazach loopback z ograniczonym LOGIN. Scenariusze obejmują prawdziwe odmowy UPDATE/DELETE/TRUNCATE, INSERT/REPLAY z niezmienionym source, failure CHECK przy H12 i rollback/ponowienie, konflikt bez nadpisania target i blokadę canonical replay przez kwarantannę, uszkodzony/niepełny source oraz kontrolowane ceny czterodecymalne i overflow. Rekordy testowe FROZEN i forecast_scores pozostają sentinelami chronionymi bez grantów dla writer. Zmiany overflow/raw są wyłącznie kontrolowanym testem, nie nowym rzeczywistym źródłem TGE.

**Nie deklarujemy lokalnego wykonania ani wyniku nowych testów.** Kod, testy i checkpoint są przekazane do istniejącego pełnego CI z izolowanym PostgreSQL; wynik zostanie sprawdzony po publikacji. Dodano docs/KM1_LEGACY_COMPATIBILITY.md z kontraktem i ograniczeniami. API projekcji nie jest jeszcze podłączone do wejścia harmonogramu; source capture i projekcja to oddzielne operacje prototypu. Następna integracja musi przejrzeć wspólną granicę transakcji, initial-state reconciliation i zachowanie scoringu. Nie przedstawiamy tej ścieżki jako wdrożonej lub drop-in dla produkcji.

Bez kolejnych snapshotów, backtestu i rankingu. Fixture 18 dni / 432 ceny pozostaje referencją TGE bez nowych czasów PK5. Rzeczywisty raport archiwum nadal wymaga autoryzowanego dostępu read-only lub eksportu; nie pobierano sekretów ani zmiennych produkcyjnych. KM1 pozostaje otwarty do rzeczywistego audytu i docelowej integracji/monitoringu/topologii wolumenu. Bez zmian Railway, produkcyjnego JWCD90D/FROZEN, istniejących archiwów, konfiguracji produkcyjnych, wdrożeń, PR #2 i harmonogramów; bez nowych automatyzacji i prośby o wdrożenie.


## 2026-12-05 — KM1: wspólna transakcja kolektora i testowej projekcji legacy

Zweryfikowano aktualny head 4f74c6b3cb673204615560f07587a035240b4f1c, checkpoint, docs/KM1_COLLECTOR_ACCEPTANCE.md, kolektor/cron/adapter oraz PR #2 (otwarty, osobny head shadow/tge-parser-validation-20261029). CI poprzedniego etapu 47461255013/job 145487068614: **968 testów OK w 334.390 s, status success**. Przed zapisem ponownie potwierdzono niezmieniony head i brak aktywnego workflow; zapis wyłącznie CAS na gałęzi testowej.

Kolejny ograniczony krok KM1: opcjonalny --project-legacy-test i FIX1_KM1_PROJECT_LEGACY_TEST=1 podłączają adapter do kolektora i no-argumentowego wejścia harmonogramu. Tryb wymaga --write-test i --require-append-only, jawnego DSN loopback i wcześniej provisionowanej tabeli km1_legacy_test.tge_fix1. Preflight weryfikuje skuteczne uprawnienia obu archiwów przed pierwszym canonical INSERT. Domyślny tryb i jego raporty pozostają zgodne; żadna konfiguracja Railway/produkcyjna nie została zmieniona.

Opcja legacy_projection w ingest_manifest obejmuje ingest kanoniczny i projekcję tą samą transakcją CAŁEGO manifestu. Błąd SQL w projekcji wycofuje nowe batches/prices i nową projekcję; istniejący retry LockNotAvailable ponawia oba zapisy ze zweryfikowanego capture bez kolejnego HTTP. Zachowano sortowaną kolejność blokad dat. Konflikt poprawnego źródła z istniejącym partial/różnym target zachowuje target, zachowuje kompletny source jako dowód forensic i utrwala kwarantannę dnia. Raport odróżnia canonical_inserted_periods i legacy_inserted_periods; BLOCKED/accepted_capture=null jest nadrzędne wobec liczby dowodowych canonical rows i blokuje scoring. Nie przedstawiamy zachowania dowodu jako dopuszczenia dnia do modelu.

Nowy tests/test_km1_integrated_projection.py definiuje 7 testów: 2 trybu/API przed I/O i 5 integracyjnych w osobnych jednorazowych bazach loopback z ograniczonym LOGIN oraz sentinelami FROZEN/scoringu. Scenariusze: wejście harmonogramu INSERT 24+24 i REPLAY przy różnym HTML/zgodnych cenach z zachowaniem pierwszej wersji/czasów; CHECK przy H12 wycofuje OBA archiwa, a zachowany manifest przechodzi offline INSERT/REPLAY bez HTTP i zmiany bajtów/czasu; rzeczywisty SHARE lock targetu powoduje timeout po canonical INSERT, observer widzi zero wierszy w obu archiwach po rollback, zwalnia lock i ta sama próba wejścia ponawia cały zapis; partial target daje sticky Q bez naprawy i osobne liczniki; kolumnowy UPDATE grant targetu jest odrzucany przed canonical INSERT. HTTP jest kontrolowane, PostgreSQL, role, blokady i constraints są rzeczywiste. 23/25h pozostają odmową przed HTTP/DB.

**Nie deklarujemy lokalnego wykonania ani wyniku nowych testów.** Kod, testy i checkpoint są przekazane do istniejącego pełnego CI z izolowanym PostgreSQL; wynik zostanie sprawdzony po publikacji. Dokumentacja API legacy i odbioru opisuje teraz faktyczną izolowaną integrację oraz znaczenie forensic quarantine, bez deklaracji live cutover.

Bez kolejnych snapshotów, backtestu i rankingu. Fixture 18 dni / 432 ceny pozostaje referencją TGE bez nowych czasów PK5. Rzeczywisty raport archiwum nadal wymaga autoryzowanego dostępu read-only lub eksportu; nie pobierano sekretów ani zmiennych produkcyjnych. KM1 pozostaje otwarty do rzeczywistego audytu i docelowej integracji/monitoringu/topologii wolumenu. Bez zmian Railway, produkcyjnego JWCD90D/FROZEN, istniejących archiwów, konfiguracji produkcyjnych, wdrożeń, PR #2 i harmonogramów; bez nowych automatyzacji i prośby o wdrożenie.


## 2026-12-05 — KM1: kontrola rzeczywistego schematu testowego targetu legacy

Zweryfikowano aktualny head e4334959ea5747221816ab7e8ebee4baaef4f587, checkpoint, docs/KM1_COLLECTOR_ACCEPTANCE.md, kolektor/adapter oraz PR #2 (otwarty, osobny head shadow/tge-parser-validation-20261029). CI poprzedniego etapu 47467309557/job 145507186097: **975 testów OK w 451.221 s, status success**. Przed zapisem ponownie potwierdzono niezmieniony head i brak aktywnego workflow; zapis wyłącznie CAS na gałęzi testowej.

Konkretny problem: dotychczasowe preflight sprawdzało uprawnienia, ale CREATE TABLE IF NOT EXISTS nie potwierdza istniejącego typu kolumn. Inne NUMERIC mogłoby zaokrąglić zaakceptowaną cenę, a aktywny trigger zmienić INSERT. Nowe _validate_target_schema czyta katalog PostgreSQL i wymaga dokładnej kolejności 7 kolumn, typów (w tym NUMERIC(12,4)), nullability, braku generated/identity, zwykłej tabeli bez rules/RLS oraz immediate PK(delivery_date,hour) i braku enabled user triggers. Inicjalizacja sprawdza również istniejącą tabelę i nie wykonuje ALTER/napraw.

Runtime preflight odrzuca zły schemat przed pierwszym canonical INSERT. Projekcja dodatkowo bierze ROW EXCLUSIVE na stałym target km1_legacy_test.tge_fix1 i ponownie weryfikuje schemat w transakcji przed publikacją. Tryb ten jest dozwolony z INSERT (bez UPDATE/DELETE) w PostgreSQL 16; sprawdzono oficjalną dokumentację LOCK. Blokada trwa do końca transakcji manifestu. Dotychczasowy day-lock, retry timeoutów, Q i rollback przy CHECK pozostają. Dzień już objęty Q wraca jako Q przed nową blokadą targetu.

Cztery nowe testy w tests/test_km1_integrated_projection.py zmieniają wyłącznie jednorazowe bazy loopback: NUMERIC(12,2), usunięty PK, aktywny trigger podbijający cenę oraz RLS. Sprawdzają phase writer_permissions / zero wierszy w obu archiwach i nienaruszone sentinele FROZEN/scoringu. Błędne provisionowanie nie jest auto-naprawiane; po jawnej korekcie typu lub wyłączeniu triggera przez administratora TESTU ten sam manifest przechodzi offline, bez nowego capture. Kontrola schematu nie jest audytem dowolnych funkcji SQL ani certyfikacją rzeczywistej tabeli produkcyjnej.

**Nie deklarujemy lokalnego wykonania ani wyniku nowych testów.** Kod, 4 nowe przypadki i checkpoint są przekazane do istniejącego pełnego CI z izolowanym PostgreSQL; wynik zostanie sprawdzony po publikacji. Dodano opis kontraktu schematu i link do oficjalnej dokumentacji PostgreSQL w KM1_LEGACY_COMPATIBILITY.md.

Bez kolejnych snapshotów, backtestu i rankingu. Fixture 18 dni / 432 ceny pozostaje referencją TGE bez nowych czasów PK5. Rzeczywisty raport archiwum nadal wymaga autoryzowanego dostępu read-only lub eksportu; nie pobierano sekretów ani zmiennych produkcyjnych. KM1 pozostaje otwarty do rzeczywistego audytu i docelowej integracji/monitoringu/topologii wolumenu. Bez zmian Railway, produkcyjnego JWCD90D/FROZEN, istniejących archiwów, konfiguracji produkcyjnych, wdrożeń, PR #2 i harmonogramów; bez nowych automatyzacji i prośby o wdrożenie.


## 2026-12-05 — KM1 live deployment metadata and isolated config preflight

Base 1a9ce9578f3546efcf8ef970190ab2f554e0d3a3, prior CI 47473421206:
979 tests OK (438.800s), terminal success. PR #2 open and unchanged.
Fresh branch head rechecked before commit; no parallel modification started.

Read-only Railway get-service-config/describe-service now confirm tge-collector:
python tge_collector.py, cron */15 * * * *, NEVER restart, one sfo replica,
DATABASE_URL name only, no mounted volumes, state live and no staged patch.
No variable values or database rows read, no Railway mutations. Deployed Git
revision not established. Existence of km1-readonly-audit is not a reconciliation
report; it was not executed.

Added shadow_km1_config_preflight.py with sanitized metadata CLI and seven tests.
It checks exact isolated scheduler entrypoint/cadence/restart, replica topology,
strict opt-in flags, variable names, live evidence volume ancestry and staged
changes; never echoes input and always production_ready=false. Expected live
result: BLOCKED (four configuration gaps), not a ready deployment.
Evidence snapshot and limits: docs/KM1_DEPLOYMENT_PREFLIGHT.md.

Validation: python -m unittest -v test_km1_config_preflight locally: 7 tests OK.
Full PostgreSQL regression CI to run on this commit; no local PostgreSQL claim.
Existing isolated collector tests and rollback plan preserved. KM1 remains open
for real archive differences and target-topology acceptance/integration; no
production approval requested. No PK5 timestamps inferred from 18 reference
days; no model ranking, production/archive/FROZEN/PR changes or automation added.


## 2026-12-05 — KM1 process-loss recovery around COMMIT

Verified current branch cc8dde9d9efc72e940766330084d58da1be0a640, PR #2
open with separate unchanged head, prior CI 47478215337 completed success:
986 tests OK in 311.295s. No previous workflow active; fresh head rechecked
before this write. Changes restricted to test branch via expected-head CAS.

Collector JSON now includes archive_outcome: NOT_REQUESTED, NOT_ATTEMPTED,
UNCONFIRMED or COMMIT_ACKNOWLEDGED. On ingestion exception the UNCONFIRMED
diagnostic says REPLAY_SAME_MANIFEST, retains manifest and avoids publishing
exception text. Failure does not assert rollback or zero rows; connection
errors are not automatically retried. Commit acknowledgement can include
quarantine and is not scoring admission. Busy-lease/dry-run/early validation
results remain explicit. No database or production write logic changed.

Three new isolated PostgreSQL acceptance tests run the no-argument scheduler
in a test-owned child and abruptly exit after both inserts but before COMMIT,
or after COMMIT but before collector output. The parent checks backend
disconnect/transaction outcome, lease release, unchanged evidence and actual
acquisition time, offline INSERT/REPLAY counts and untouched model sentinels.
A third case loses return confirmation after a real commit and verifies
UNCONFIRMED plus replay without duplicates. Credentials stay in the isolated
test environment; child argv/marker never contain a DSN. No runtime crash
switch added. Existing collector tests assert dry-run/not-attempted outcomes.

Local Python compilation/AST checks passed. Local PostgreSQL/psycopg are not
available, so no local execution of new database tests is claimed. Existing
full PostgreSQL CI will run on this commit; terminal result will be inspected.
Contract and limits: docs/KM1_CRASH_RECOVERY.md. This certifies neither host
power loss nor a production durable volume. Live archive differences and
target integration remain open; KM1 is not declared complete.

No new PK5 snapshots, backtest/ranking, filled PK5 timestamps, Railway changes,
production/archive/FROZEN changes, deployments, PR mutations or automations.
No production approval requested; existing rollback plan remains required.


### KM1 crash-recovery test harness correction

CI 47483319856 on 8f2baa258be265ed2ad1311fac5fcf687eff6e57 ran 989 tests in
350.393s with one failure: the after-commit test hook also ran during initial
dry validation (conn=None), so its child never reached the intended crash
boundary. The before-commit crash and lost-confirmation cases passed, as did
all existing tests. The test hook now returns the real dry-validation result
and exits only after ingestion using a real connection. Runtime collector code
is unchanged by this correction. Python syntax check passed; full CI is being
rerun, with no passing result claimed in advance.


## 2026-12-05 — KM1 bounded offline archive reconciliation and read-only SQL handoff

Fresh head 67f1784f451d2ee16114da500ad4325107c731f3; PR #2 remains open with
its separate unchanged head. Prior CI 47483997862 completed success:
989 tests OK in 611.526s, including all three crash-recovery cases. No prior
workflow is running. Head rechecked before changes; use expected-head CAS.

Attempted authorized read-only retrieval of existing km1-readonly-audit runtime
logs via service and exact latest deployment 46d6ebb0-5cd3-4748-9a93-ae26476e547a
(created 2026-11-26): both returned no entries. No trigger/redeploy, config
changes or variable-value reads. Thus no actual archive difference report is
claimed. Production/archive/FROZEN/PR remain untouched.

Implemented --archive-export as a mutually exclusive alternative to --dsn-file
in shadow_km1_reconcile.py. Existing direct database mode and offline mode share
the exact same inventory/Decimal comparator. A separate bounded parser checks
explicit exact reference scope, schema, UTC declared export time, decimal text,
JSON duplicate keys/size/cardinality. Null/nonfinite and duplicate-hour defects
are retained for the audit. It never writes/reconstructs prices or PK5 times.
Offline results bind original bytes with SHA-256, say OFFLINE_EXPORT and
source_origin_verified=false, and transaction_read_only=null; no live-database,
source authentication or model-admission claim is made.

tools/km1_readonly_export.sql supplies a single bounded SELECT for the 18 known
reference dates, price::text, fixed schema and explicit scope. It emits only
when transaction_read_only is on. The isolated test executes this exact SQL
through a SELECT-only login, compares its differences to direct read-only mode,
and checks the archive snapshot is unchanged. SQL is not executed on production.
Full export format and limitations: docs/KM1_EXPORT_RECONCILIATION.md.

Local validation: 8 pure export-reader tests passed; Python compilation checks
passed. Five additional reconciliation tests (including one real PostgreSQL
round-trip) are submitted to full existing CI, not claimed locally executed.
The new tests cover 432 verified reference prices, no DB fallback, missing/
partial/duplicate/nonfinite rows, exact cent differences and sanitized failures.
A usable authorized read-only export/connection and target deployment/storage/
integration acceptance still remain to close KM1; no production approval asked.

No new snapshot-only work, backtest/ranking, filled PK5 timestamps, Railway or
production/archive/FROZEN configuration changes, PR mutations or automations.


## 2026-12-05 — KM1 standalone isolated candidate package

Verified head 67a34aa7d621c1028648136beb58c7e4603a10d9 and PR #2 open with
separate unchanged head. Prior CI 47488555263 completed success:
1002 tests OK in 356.143s; no prior job running. Fresh branch head checked
before writing via expected-head CAS. No parallel modification or deployment.

Added shadow_km1_package.py: fixed reviewed source closure, static local import
check, no production collector/model/config/fixtures/environment values, fixed
ZIP order/timestamps/permissions, per-source hashes and exclusive atomic
publication without replacing existing output. CLI checks clean tracked sources
and compares captured bytes to the declared full Git revision before publication.
Manifest/receipt explicitly distinguish verified Git source from a caller label.
Package main invokes the existing no-argument scheduler; all isolated connection
guards and fixed schemas remain unchanged. This is not a production adapter.

Added requirements-km1-candidate.txt with versions observed in prior successful
CI: lxml 6.2.1, psycopg/binary 3.3.9, typing_extensions 4.16.0. Production
requirements.txt is unchanged. Existing test-branch CI uses those pins, runs
the full suite, builds the verified package and retains a 14-day Actions artifact
only after successful tests. No new workflow, service or automation is created.

Seven new tests cover deterministic contents/hash closure, no overwrite,
missing/symlink/unreviewed imports, actual Git verification, ZIP-origin imports
from outside the checkout, standard-day/DST scheduler behaviour and restricted
PostgreSQL insert/replay into both isolated archives with unchanged model
sentinels. PYTHONPATH is cleared; HTTP is fixture-controlled; no production
modules/credentials are included. Runtime evidence stays outside the package.

Local Python compilation and an actual bundle build from fetched current sources
passed: deterministic bytes, manifest hashes and no-overwrite checks. Local
Git verification/isolated PostgreSQL execution are not claimed; full CI will
execute those tests and the build/upload stages. Inspect terminal status and
artifact receipt before claiming this candidate accepted. Documentation and
backout boundaries: docs/KM1_ISOLATED_CANDIDATE.md.

No new PK5 snapshots or times, backtest/ranking, Railway changes, production/
archive/FROZEN changes, deployments or PR mutations. Actual archive differences,
target integration/storage/topology/monitoring remain to close KM1; no production
approval requested. Existing 18-day TGE evidence stays reference-only.


## 2026-12-05 — KM1 actual-name archive contract in the isolated scheduler package

Fresh head d0f3ef1cd5ffa1f505fe5a2fb300fec5205012b4; PR #2 remains open with
its separate unchanged head. Prior CI 47493486710 completed success: 1009 tests
OK in 470.189s. Verified source package artifact 15922170170 was built/uploaded
with source_revision_verified=true and PYZ SHA-256
a57d1e77757754c42f9d79361cd470bc4e49415e8489fc211da86ddc2fca73a1.
No prior workflow running; branch head checked before expected-head CAS.

Concrete integration gap: existing package writes the default km1_legacy_test
clone, while the read-only legacy consumer selects actual.tge_fix1. Added an
explicit --legacy-contract-test / FIX1_KM1_LEGACY_CONTRACT_TEST=1 mode to rehearse
that exact target name/schema inside the same disposable loopback database.
The mode requires strict isolated write plus explicit projection. Selection is
an exact boolean between two constants, never arbitrary SQL identifiers.
_guard is enforced before either target's provisioning/permission/schema/write
operations. Production/non-loopback names/connections still fail before SQL;
DATABASE_URL remains unused. Default target behaviour is unchanged.

The same projection engine/manifest transaction now carries target selection
through catalog/permission checks, schema-stabilizing lock, SELECT/INSERT and
sticky quarantine. Result JSON states legacy_target. SQL-error rollback,
lock retry, evidence durability and original accepted metadata remain intact.
Existing actual rows are never updated or deleted by the candidate; partial
or differing provenance stays quarantined even when prices agree. No silent
adoption of old metadata/model admission or timestamp reconstruction occurs.

Eleven new test cases: 5 pure mode/connection-boundary tests; 5 actual PostgreSQL
contract cases (standalone ZIP outside checkout with restricted-login INSERT/
REPLAY plus direct DML denials and read-only consumer MATCH; atomic H12 failure/
same-manifest resume; retained partial rows/sticky Q; column UPDATE privilege
preflight; retained equal prices/different original metadata Q); and 1 optional
config-flag test. Default clone and FROZEN/scoring sentinels must stay unchanged.
All DDL/controlled old-row changes exist solely in UUID-named disposable test DBs.

Local validation: 13 pure mode/config tests OK and Python compilation OK. No
local PostgreSQL execution claimed. Full CI will execute actual database and
package checks, then rebuild the verified artifact; its terminal result will
be inspected. Contract/backout limits: docs/KM1_ACTUAL_CONTRACT_REHEARSAL.md.

No Railway/production/existing archive/FROZEN changes, deployments, PR mutations,
new PK5 snapshots/times, ranking/backtest or automations. Real read-only archive
differences and target storage/privilege/topology/monitoring/integration gates
remain open; no production cutover approval requested.


### KM1 contract rehearsal — strict SQL-error diagnostics and live catalog

CI 47498927260 on acd5b96d73189e3fcbdcc424fa7a5d3bf362470d ran 1020 tests in
626.537s, ending with 2 JSONDecodeError errors in the new actual-target and
existing default-target H12 constraint-failure cases. Other cases passed,
including the packaged actual-target INSERT/REPLAY/read-only consumer case.
Implicit psycopg pipeline termination warnings can precede sanitized JSON
on these executemany failure paths (also observed on canonical failure logs).
Do not parse around/ignore the contamination or declare acceptance successful.

Both bounded price INSERT paths now use per-row synchronous execute within the
same pre-existing manifest transaction and locks: up to 25 canonical/24 legacy
rows. No commit boundary, overwrite permission, retry policy or source time is
changed. The actual-target H12 case now asserts no psycopg WARNING log. One new
canonical CHECK(false) test requires a single sanitized failure, zero rows in
both targets, no driver warnings and offline recovery from the same manifest.
Python compilation passed; full SQL regression and artifact build are being
rerun, with no passing result claimed in advance.

A separate read-only Railway catalog call confirmed actual.tge_fix1's seven
column names/order/types and valid primary unique btree key (delivery_date,hour).
Evidence: docs/validation/km1_actual_catalog_2026-12-05T083126Z.json. Metadata recorded at
2026-12-05T08:31:26Z is catalog retrieval only, never a PK5 or price acquisition
timestamp. No prices/credentials were requested and no database mutation was
made. Nullability/table kind/rules/triggers/RLS/effective writer privileges and
actual price/source rows remain unverified by this tool. This is not the
outstanding live archive difference report or production cutover approval.


### Confirmed terminal acceptance of ad41882

CI 47500143780/job 145612090396 completed SUCCESS: **1021 tests OK in 643.428s**.
The actual-target H12, canonical CHECK failure and default-target H12 JSON/rollback
cases all passed. Verified candidate source revision ad41882b27f4a47f5acbb48f4d8fcc8919a5190f
was built and uploaded as artifact 15924044105, PYZ SHA-256
870bcf021536a3b6e8a8a299afca3ccaffc669ff6825b55a3c7cc52e93c71ef0.
Receipt: docs/validation/km1_actual_contract_acceptance_2026-12-05.json.
This checkpoint-only follow-up does not change tested executable files or
claim a production deployment/live price MATCH. PR #2 stays open and untouched.


## 2026-12-05 — KM1 review-only bootstrap plan and least-privilege provisioning

Verified head 2bdde871b9d43ab3bb49b3750eb93eef40035423, checkpoint and PR #2
(open, separate unchanged head). Prior executable revision ad41882 passed CI
47500143780: 1021 tests OK in 643.428s with a verified uploaded package.
The intervening commit was checkpoint-only; no active prior CI job.
Fresh head checked before expected-head CAS.

Added shadow_km1_bootstrap_plan.py: renders only, no database driver/connection
or credentials. Strict exact database binding and distinct bounded km1_ role
names; atomic private new-file publication/hash; existing outputs never replaced.
The single transaction plans a NOLOGIN owner and restricted LOGIN writer, fixed
fix1_evidence ledger and SELECT/INSERT grants including actual.tge_fix1, without
changing any price, source timestamp, password or existing role. Namespace/table
ownership, exact schema, keys/FKs/sequence/defaults, active behaviour and effective
unsafe privileges are refused, not repaired. Wrong database/original identity
binding fails before role/object creation. Advisory lock serializes preparation.

Four local pure generator tests passed; Python compilation checks passed.
Six new PostgreSQL tests are submitted, not claimed locally executed: actual
SQL provisioning/idempotence, complete evidence inserts/quarantine and denied
mutations through a non-owner login; wrong bound DB rollback; retained unsafe
role; retained namespace owner; retained type drift; and actual-trigger rejection
with rollback of new roles/schema/grants. 432 seeded legacy prices and FROZEN
sentinel must remain unchanged. All operations are guarded disposable loopback
test databases, never production secrets or connections.

Existing CI adds a focused bootstrap check before the full suite, then renders
the review SQL beside the source ZIP in its retained artifact. SQL is bound to
fix1_shadow_test and never applied by CI to a live service. Full terminal result/
artifact receipts will be checked after publication. No new workflow or
automation. Requirements and production configuration remain unchanged.

Important limit: the current runtime still maps its canonical ledger to
fix1_shadow_test, not fix1_evidence. This is a tested preparation component, not
a claim of a wired production adapter or permission to apply the SQL. Runtime
mapping/preflight, real read-only archive differences, target storage/topology/
monitoring and reviewed cutover/approval remain open. See KM1_BOOTSTRAP_PLAN.md
for precise scope and backout without dropping evidence or rewriting archives.
No new PK5 snapshots/times, backtest/ranking, Railway changes, deployments,
existing archive/FROZEN changes or PR mutations were performed.


### Confirmed bootstrap-plan acceptance and explicit database access

Initial CI 47504385326 completed SUCCESS: focused bootstrap tests and full
1031-test suite passed (see retained job logs). Review SQL and verified source
package were built/uploaded. Before further writes, that job was terminal and
the branch head was rechecked.

A review then found the initial provisioning/login test depended on default
PUBLIC CONNECT. The SQL now explicitly grants CONNECT on its exact quoted bound
database. The positive login test revokes PUBLIC CONNECT only in its disposable
database before applying the plan; the new role must still connect and insert.
One additional case gives PUBLIC database CREATE in a disposable database and
requires refusal/rollback without rewriting that pre-existing ACL. The plan
checks effective database CREATE as well as schema/sequence privileges.

Backout documentation now makes stopped collection the safe default until an
older writer's UPDATE/UPSERT credentials are reviewed; a broad-privilege legacy
writer is not automatically restored against preserved accepted prices.
The change is submitted to the focused/native checks and full regression again;
no result of that rerun is claimed before terminal completion. No production
database ACL, role, archive, runtime mapping or service was changed.


### Confirmed terminal bootstrap-plan acceptance of c99215e

CI 47505066550/job 145627375026 completed SUCCESS: **11 focused tests OK in
3.666s**, then **1032 full-suite tests OK in 347.242s**. Verified source package
and review-only SQL were built and uploaded as artifact 15926253646.
PYZ SHA-256 df11863022ebc049559b0bdc43397f4204f31d023cde1802660a1a5c441a8921;
review SQL SHA-256 ac03ea1cd9d6a0fc0c9f88d4488a3a6f7f6bf41f9a5a3383dd6d96231641e0f4.
Receipt: docs/validation/km1_bootstrap_acceptance_2026-12-05.json.

The SQL was executed only by guarded disposable-DB tests; the artifact generation
step rendered it without execution and bound it to fix1_shadow_test. Production
SQL/service/ACL/archives remain untouched. This checkpoint-only follow-up does
not change tested executable files or claim runtime mapping, live price
reconciliation, production readiness or completion of KM1.


### 2026-12-05 — prepared evidence namespace runtime wiring (CI pending)

Baseline: test branch 55de9aec9479c4bec71cae94de36223504bafa0b; previous CI
47505066550 succeeded at c99215e3b39b13aa6d7ce2f9f031fa7349bb18b8
(11 focused / 1032 full tests). PR #2 remains open on its separate head.
No prior cycle was running before this implementation.

Added explicit evidence-contract-test session binding to fix1_evidence through
scheduler, collector, archive, projection, replay and quarantine. Strict actual
contract mode is required. Runtime reuses only the bootstrap catalog validator,
refuses missing/drifted prepared schema without DDL, and rechecks under source
table locks. Default mode and all production code/configuration remain unchanged.
Added planner module to deterministic 17-file standalone package.

Local: 6 new guard/flag/schema tests + 4 bootstrap-plan + 8 config tests passed;
compileall and deterministic candidate build passed. Added 6 native PostgreSQL
tests, including packaged scheduler/login with no old namespace, atomic source/
target failure and offline retry, sticky conflict quarantine, schema drift,
real lock retry and 23/25h durable refusal. Native/full CI pending at this commit.
See docs/KM1_EVIDENCE_CONTRACT_REHEARSAL.md for invocation and backout limits.
No production secrets, Railway mutations, PR changes or fabricated PK5 times.
Live authorized archive export/difference report and production adapter remain
outstanding; no production readiness or completed KM1 claim.


### 2026-12-05 — prepared ledger acceptance receipt

Implementation commit: d2362366e68942007d04229f3e8300f46e94ebbf.
[CI run 47509643210](https://github.com/mateuszpielka-arch/model-b-energy/actions/runs/47509643210),
job 145641779234: completed/success, including build and artifact upload.
Logs: 11 bootstrap tests in 4.806s, 12 new prepared-ledger tests in 7.161s,
1044 full-suite tests in 342.841s, all OK. No native tests were replaced
with local mocks; the native run used the existing disposable PostgreSQL16 CI.

[Candidate artifact 15928004540](https://github.com/mateuszpielka-arch/model-b-energy/actions/runs/47509643210/artifacts/15928004540)
contains the 17-file source candidate and review SQL. Inner PYZ SHA256:
faea7ceaf9a6c542de73a025d2d6c20983e7515aacbbe149333915017f69e462;
source_revision_verified=true for implementation commit above.
Outer Actions ZIP digest (not PYZ digest):
ca624b2d03b585eb4efa73478de7ca0b99a662d3f331241c36036b3ad65c700b.

Confirmed scheduler insert/replay through provisioned fix1_evidence + actual
contracts with a restricted login, no old canonical namespace, preserved raw
bytes/first metadata, transactional source/H12-target failures followed by
offline same-manifest recovery, sticky partial-target quarantine, drift refusal,
real day-lock retry from an idle session after rollback, and durable 23/25h
refusals. Existing 432 reference fixture prices and FROZEN sentinel preserved.

This receipt is documentation-only; executable revision/artifact remain the
implementation commit. The bootstrap guide's obsolete runtime-mapping and
package-content statements were corrected. Railway, production archive,
production configuration, FROZEN and PR #2 were not modified.
Remaining KM1 gates: reviewed remote production adapter, authenticated effective
target privileges/catalog/authorized read-only archive differences, durable
volume/single-writer cutover and explicit production approval. No production
approval requested before those concrete release gates are ready.

Review SQL SHA256 (bound to disposable fix1_shadow_test, never applied remotely):
ac03ea1cd9d6a0fc0c9f88d4488a3a6f7f6bf41f9a5a3383dd6d96231641e0f4.


### 2026-12-05 — bind prepared-ledger catalog resolution (CI pending)

Fresh baseline 0db49910ba3091adb9089b593117b971ffe0e183; previous CI
47509643210 completed/success (1044 full tests). PR #2 open/separate.
The explicit evidence-contract-test session now pins search_path=pg_catalog
before metadata validation and requires raw session PQTRANS_IDLE; rollback and
retry cannot undo this binding. No production/default connection is changed.
Added two unit cases for active/failed-session refusal and idempotent binding,
plus two native cases: shadow privilege functions under a manipulated login
path with genuine forbidden UPDATE grants, and rollback-safe binding followed
by ingest without affecting a new default connection. Local 8+4+8 tests and
deterministic build passed. Native/full CI pending at implementation commit.
No Railway mutations, production secrets, archive/FROZEN/PR changes or PK5 times.


### 2026-12-05 — catalog hardening refinement, temporary relations

First implementation bda38b9afecf95d27332c10e443278165abff78b passed CI
47513928342 / job145655148100: 11 bootstrap tests in 4.957s,
16 prepared-ledger tests in 12.634s, 1048 full tests in 471.949s, all OK.
Build/upload succeeded. Waited for terminal success before this follow-up write.

Refinement: explicitly place pg_temp after pg_catalog in both session binding
and the rendered LOCAL preparation context; omission of pg_temp implicitly
searches temporary relations first. Added native runtime and bootstrap cases
using temporary pg_roles snapshots that hide real CREATEDB attributes. Both
must reject actual unsafe roles without inserting archive rows or repairing
existing role/schema state. Local 8 prepared-ledger + 4 planner tests and
compile checks passed. Native/full CI for the refinement pending.
No production/Railway/PR/FROZEN changes; reference prices retain their real times.


### 2026-12-05 — catalog resolution acceptance, final receipt

Implementation sequence: bda38b9afecf95d27332c10e443278165abff78b then
fb62ff097c93b67a3c71524d91afcb03df4d0139. Each successor write waited for the
preceding native/full workflow to finish. Fresh branch head and PR #2 were
checked again before the documentation receipt; no concurrent commits found.

[CI run 47514814261](https://github.com/mateuszpielka-arch/model-b-energy/actions/runs/47514814261),
job145657898028 completed/success, including build and artifact upload.
Logs: 12 bootstrap tests in 7.490s; 17 prepared-ledger tests in 15.215s;
1050 full-suite tests in 646.706s, all OK (no skips).
The additional cases proved public function masking of actual forbidden UPDATE
rights, temporary pg_roles masking of real CREATEDB attributes, idle-session
binding/refusal, persistence across rollback and ingest, and unchanged fresh
default-adapter context. The source/archive, replay/quarantine/retry and 23/25h
acceptance remains green. No production identity or data was used in tests.

[Artifact 15931125926](https://github.com/mateuszpielka-arch/model-b-energy/actions/runs/47514814261/artifacts/15931125926):
17-file PYZ SHA256
5064219751c1e1e35d2dec6229874e5636a4669c23c522c526e801af0c6fb2b7,
source_revision_verified=true for fb62ff097c93b67a3c71524d91afcb03df4d0139.
Review SQL SHA256:
badcb2f926e39119b68cff6e5306301835152a1d5aa49d844d682ee9284c004d
(bound to disposable fix1_shadow_test, REVIEW_ONLY, never applied remotely).
Outer Actions ZIP digest (not inner PYZ):
43e29de0cd92a439272545f280d213c3bc307b87129b1d454426d924ce2b2589.

Runtime binding and review SQL now put pg_catalog first and pg_temp explicitly
last, closing both catalog-function and temporary-relation resolution gaps.
Missing/drifted/unsafe targets still refuse without automatic repair. This
receipt changes documentation only; the tested executable remains fb62ff0.
No Railway, production archive/configuration, JWCD90, FROZEN or PR #2 changes.
The 18 TGE days remain reference-only without invented PK5 timestamps.

KM1 is not declared complete: reviewed remote production adapter, authenticated
effective target permissions/catalog, authorized read-only archive differences,
durable evidence volume/single-writer cutover and explicit production approval
remain release gates. Continue concrete collector integration before PK5
snapshots/backtests/ranking; no additional snapshot was created in this stage.


### 2026-12-05 — verified-TLS transport candidate (CI pending)

Fresh baseline 4286373cac3cd9fe978c0a0f5b8a8bbd97eb930a. Previous CI
47514814261 completed/success with 1050 full tests; PR #2 open/separate.
Added explicit versioned transport contract + verified-TLS connector and
read-only probe: exact hostname/IP/port/database/login, pinned bounded CA
snapshot, verify-full/TLS1.2+, bounded timeout, trusted search path and
authenticated-session checks. No implicit DATABASE_URL/test-DSN fallback,
service/options override, driver error/credential echo or production invocation.

Added module to the existing deterministic candidate package (18 files).
Default scheduler and loopback archive guards remain unchanged; remote
archive/session binding and scheduler integration are still outstanding.
CI enables TLS only on its existing disposable PostgreSQL16 service using
generated test cert/key, then tests genuine TLS insert/replay with restricted
login, wrong CA, hostname mismatch, environment overrides and packaged probe
outside checkout. No production secrets or Railway mutations are used.
Local 7 contract tests, compile checks and deterministic build passed;
native TLS/full regression pending. See docs/KM1_TLS_TRANSPORT_CANDIDATE.md.
The 18 TGE days remain reference-only; no PK5 times, snapshots or model ranking.


### 2026-12-05 — verified-TLS transport acceptance receipt

Implementation commit 6d209105281a9236bd7030f7c7d944131cca2bb5.
[CI run 47519557421](https://github.com/mateuszpielka-arch/model-b-energy/actions/runs/47519557421),
job145672603822 completed/success, including TLS setup, package build and upload.
12 transport tests (7 unit + 5 native) in 3.334s; 12 bootstrap tests in 4.172s;
17 prepared-ledger tests in 9.509s; 1062 full tests in 361.150s, all OK/no skips.
No production target or credential was used. TLS was enabled only in the
existing disposable CI PostgreSQL16 container with generated test cert/key.

Confirmed real verify-full handshake and TLS1.2+ session checks, restricted
TLS-backed isolated INSERT/REPLAY preserving 432 original reference rows and
FROZEN sentinel, wrong validly-pinned CA refusal, certificate-hostname mismatch
despite pinned correct IP, explicit parameters overriding malicious environment
defaults, and outside-checkout packaged read-only probe with sanitized errors.
Source/manifest/retry/quarantine/23/25h acceptance remains green.

[Artifact 15932668244](https://github.com/mateuszpielka-arch/model-b-energy/actions/runs/47519557421/artifacts/15932668244):
18-file source PYZ SHA256
2479a1b08acf3c3497ab70c79bd5e2014f28f138b1ca07cca9259de630107708,
source_revision_verified=true for implementation commit above.
Review SQL SHA256 unchanged:
badcb2f926e39119b68cff6e5306301835152a1d5aa49d844d682ee9284c004d.
Outer Actions ZIP digest (not inner PYZ):
3831be0ec5e6eacd80e00117ebcb95783974fd6bd105897d38a1199735cc41d3.
Generated test CA/private key are not artifact source inputs or uploaded paths.

This receipt changes documentation only; tested executable remains 6d20910.
Fresh test branch head and open/separate PR #2 were checked before the receipt.
No Railway, production archive/configuration, JWCD90, FROZEN or PR changes.
The 18 TGE days remain reference-only without invented PK5 timestamps.

Next concrete KM1 integration: bind the reviewed authenticated transport to the
fixed canonical/actual archive contract and scheduler under explicit opt-in,
while keeping all default/test guards and proving the complete path in isolated
TLS PostgreSQL. That wiring is not completed by a transport probe. Authorized
live read-only differences, durable evidence storage/single-writer cutover and
explicit production approval also remain gates. No production readiness claim,
new automation, PK5 snapshot, backtest or model ranking in this stage.


### 2026-12-05 — isolated TLS scheduler/archive wiring (CI pending)

Fresh baseline 75fcc85830f590bdd11bfecfe4e3b31905c0c72e; prior CI
47519557421 completed/success with 1062 full tests. PR #2 open/separate.
Added --tls-contract-test / FIX1_KM1_TLS_CONTRACT_TEST_FILE, requiring the
complete strict evidence/actual test flag chain and dedicated candidate DSN
without old-test/production fallback. TLS contract test endpoints are checked
for loopback/prefix before connect; archive _guard is unchanged.

Collector now routes verified TLS into the existing bound prepared namespace,
append-only/actual preflight, manifest transaction/retry and commit diagnostics.
Success identifies VERIFIED_TLS_CONTRACT_TEST; pre-write failures retain the
durable manifest and tls_transport/NOT_ATTEMPTED outcome. Conditional metadata
preflight selects the candidate DSN name only for this explicit mode.

Added 5 local tests + 6 native outside-checkout scheduler cases for TLS
insert/replay, first metadata, H12 rollback/offline recovery, conflict quarantine,
TLS failure/recovery, observed real lock-timeout/idle-after-rollback retry, and
23/25h events before TLS input use. Local 5+8+7+8 tests and deterministic
18-file candidate build passed; native/full CI pending at implementation commit.
See docs/KM1_TLS_SCHEDULER_REHEARSAL.md for invocation/backout and limits.
No Railway, production archive/configuration, JWCD90, FROZEN or PR changes;
18 TGE days stay reference-only without invented PK5 times or new snapshots.


### 2026-12-05 — isolated TLS scheduler/archive acceptance receipt

Implementation commit d013bcdf684b47f2a9ccbefe783393ea8473d1a1.
[CI run 47524845311](https://github.com/mateuszpielka-arch/model-b-energy/actions/runs/47524845311),
job145688979889 completed/success, including build and artifact upload.
Logs: 12 transport tests in 4.416s; 11 new TLS scheduler tests in 9.428s
(5 unit + 6 native); 12 bootstrap tests in 5.559s; 17 prepared-ledger tests
in 12.358s; 1073 full-suite tests in 488.249s, all OK/no skips.

Confirmed complete outside-checkout no-argument scheduler -> durable capture ->
verified TLS -> prepared evidence/actual transaction. Native cases covered
24+24 INSERT and zero-row REPLAY with accepted metadata retained, atomic H12
target failure followed by same-manifest offline recovery, retained partial
target/sticky quarantine, TLS identity failure before any DB write followed by
recovery using the original retrieval time, a real advisory timeout observed
through rollback to an idle writer before release/whole-manifest retry, and
23/25h durable events before TLS input/credential parsing. Original 432 reference
prices and FROZEN sentinel preserved. No production identity or endpoint used.

[Artifact 15934088962](https://github.com/mateuszpielka-arch/model-b-energy/actions/runs/47524845311/artifacts/15934088962):
18-file source PYZ SHA256
defa449454f3a19e5b1f594bdc738d98d805faa981f884ee34c00890e13262e7,
source_revision_verified=true for implementation commit above.
Review SQL SHA256 unchanged:
badcb2f926e39119b68cff6e5306301835152a1d5aa49d844d682ee9284c004d.
Outer Actions ZIP digest (not inner PYZ):
db1c7005ce99ead9bf987222693241e5e865cbfd89b93d2baf208f9fd1d30965.

This receipt is documentation-only; tested executable remains d013bcd. Fresh
branch head and open/separate PR #2 were checked before the receipt. No new
Railway service, automation, production configuration/archive/JWCD90/FROZEN/PR
mutation, secret retrieval, PK5 snapshot, invented timestamp or model ranking.

The isolated TLS scheduler-to-archive step is complete. Production is still
gated: a reviewed authenticated remote archive/session adapter, authorized
read-only live archive differences, durable target evidence storage and explicit
single-writer cutover/backout approval. Existing loopback/prefix guards remain
unchanged and remote contracts fail before collector connection. KM1 is not
declared production-ready or fully complete; no approval requested yet.


### 2026-12-05 — exact-bound candidate archive session (CI pending)

Fresh baseline 4df815f0c35da3ea1af0d04b07d54e7fe6aebda3; previous CI
47524845311 completed/success with 1073 full tests; PR #2 open/separate.
Added explicit connect_archive_session(contract, dsn) API: verified TLS handoff,
immutable exact identity/live-session checks and prepared evidence/actual
append-only preflight before return. Candidate schema is fixed to fix1_evidence
and actual; manifest ingest requires both explicit projection flags. Clone
provisioning/test re-binding/raw connection bypass remain forbidden.
Raw/test prefix/loopback guards and existing CLI/scheduler selections unchanged.

Added 5 local boundary cases and 6 native cases using guarded, freshly created
km1_candidate_test UUID databases outside the old test prefix, on private CI TLS.
Cases cover INSERT/REPLAY, H12 rollback/recovery, sticky conflict quarantine,
admin/UPDATE/type drift refusal without repair, unsupported test/provisioning
modes, and packaged API outside checkout. Fixture originals: 18 TGE days/432
prices plus FROZEN sentinel; no production identity or endpoint.
Local 5+8+7+5 tests, compile checks and deterministic 18-file build passed.
Native/full CI pending at implementation commit; see
docs/KM1_CANDIDATE_ARCHIVE_SESSION.md. No Railway/config/production archive/
JWCD90/FROZEN/PR mutation, new automation, PK5 times/snapshots or ranking.


### 2026-12-05 — exact-bound candidate archive session acceptance receipt

Implementation commit e0e894c134f5c6d6645de1e943dafa72049880e3.
[CI run 47530585565](https://github.com/mateuszpielka-arch/model-b-energy/actions/runs/47530585565),
job145706635630 completed/success, including build and artifact upload.
Logs: 12 transport tests in 3.383s; 11 TLS scheduler tests in 7.905s;
11 new archive session tests (5 unit + 6 native) in 4.761s;
12 bootstrap tests in 4.192s; 17 prepared-ledger tests in 9.266s;
1084 full-suite tests in 381.210s, all OK/no skips.

Native proof used only freshly created km1_candidate_test UUID databases on
the guarded private CI loopback TLS cluster, deliberately outside the old test
database prefix. Confirmed exact-bound candidate INSERT/REPLAY with unchanged
first metadata, H12 rollback/recovery, retained partial target/sticky quarantine,
admin/UPDATE/type drift rejection without repair, raw/test/provisioning refusal
and outside-checkout packaged factory+ingest. Original 432 reference prices and
FROZEN sentinel preserved. No production identity, endpoint or data used.

[Artifact 15937212235](https://github.com/mateuszpielka-arch/model-b-energy/actions/runs/47530585565/artifacts/15937212235):
18-file source PYZ SHA256
8aa0c4d22d9292eb1ac84739e401d5eef559da6ece407e6b1d5f53caf5a47599,
source_revision_verified=true for implementation commit above.
Review SQL SHA256 unchanged:
badcb2f926e39119b68cff6e5306301835152a1d5aa49d844d682ee9284c004d.
Outer Actions ZIP digest (not inner PYZ):
759f24ae64ba57668888bf9093a270d2d771b08e88dedbc3aee636f2975f37e3.

This receipt is documentation-only; tested executable remains e0e894c. Fresh
branch head and open/separate PR #2 were checked before the receipt. No Railway,
production configuration/archive, JWCD90, FROZEN or PR changes; no new
automation, production secret retrieval, PK5 snapshot/time invention or ranking.
Raw/test guards and existing CLI/scheduler selections remain unchanged. The new
explicit candidate factory alone admits an exact verified transport after
append-only prepared/actual preflight, without relying on a test-name prefix.

Next concrete integration is an explicit reviewed candidate selector through
the collector/scheduler, exercised with the same non-prefix disposable TLS
fixture. The library API is not yet a production scheduler entry point.
Authorized live read-only archive differences, real contract/CA and privileges,
durable target evidence storage, single-writer handoff and explicit rollout/
backout approval also remain gates. No production-ready/KM1-complete claim or
approval request in this stage.


### 2026-12-05 — explicit candidate collector/scheduler selector (CI pending)

Fresh baseline 812f7bee003262a73d37c50703ec3e8ac67c918c; previous CI
47530585565 completed/success with 1084 full tests; PR #2 open/separate.
Added paired --write-candidate/--candidate-contract and scheduler selectors
FIX1_KM1_WRITE_CANDIDATE=1 + FIX1_KM1_CANDIDATE_CONTRACT_FILE. Requires dedicated
candidate DSN without test/production fallback; mixed/partial test modes refuse.
Candidate mode always opens the verified exact-bound append-only session and
sets canonical-plus-actual manifest options internally. Default/test modes and
raw guards are unchanged. Metadata checker adds CANDIDATE_CONFIG_COMPLETE with
production_ready=false, explicit mode/names/path and existing topology gates.

Added 5 local mode/credential/metadata cases and 7 native no-argument packaged
candidate cases in guarded fresh non-prefix TLS fixture DBs: INSERT/REPLAY,
H12 rollback/offline recovery, sticky quarantine, pre-write permission and TLS
refusal/recovery, observed real lock timeout/idle rollback retry, and 23/25h
events before input use. Original 432 reference rows/FROZEN sentinel preserved
by assertions. Local 5+8+5+8 tests and deterministic 18-file build passed;
native/full CI pending at implementation commit. See
docs/KM1_EXPLICIT_CANDIDATE_COMMAND.md for selection, recovery and backout.
No Railway/production config, archive, JWCD90/FROZEN/PR mutation; no secret
retrieval, new automation, PK5 timestamps/snapshots or ranking.


### 2026-12-05 — explicit candidate command isolated acceptance receipt

Implementation commit 4ba0ea4bccf3f7ec3d555e355650bb7246be9ce2.
[CI run 47536444136](https://github.com/mateuszpielka-arch/model-b-energy/actions/runs/47536444136),
job145724865562 completed/success, including build and artifact upload.
Logs: 12 transport tests in 4.821s; 11 isolated TLS scheduler tests in 9.782s;
11 candidate archive-session tests in 7.216s; 12 new candidate scheduler cases
(5 unit + 7 native) in 13.858s; 12 bootstrap tests in 6.558s;
17 prepared-ledger tests in 13.262s; 1096 full tests in 502.672s, all OK/no skips.

Milestone: the explicit candidate command is implemented and accepted end-to-end
in isolation. No-argument packaged scheduler selected the exact-bound candidate
API in a fresh non-prefix private TLS DB without test flags/old credential
input. Verified INSERT/REPLAY and first metadata, H12 rollback/offline resume,
sticky retained conflict quarantine, pre-write UPDATE/TLS identity refusal and
same-manifest recovery, observed real timeout/idle rollback retry, and 23/25h
durable events before candidate input loading. Original 432 reference prices
and FROZEN sentinel preserved. No production identity, endpoint or data used.

[Artifact 15940131117](https://github.com/mateuszpielka-arch/model-b-energy/actions/runs/47536444136/artifacts/15940131117):
18-file source PYZ SHA256
889764b49c67e93635c1b12e18f87e52addb97c87522bf3c02d69dc39d2ee6f9,
source_revision_verified=true for implementation commit above.
Review SQL SHA256 unchanged:
badcb2f926e39119b68cff6e5306301835152a1d5aa49d844d682ee9284c004d.
Outer Actions ZIP digest (not inner PYZ):
8d938833e4df67f86f0672d387243876f054d215b8922c05cf36913bb49a88c9.

This receipt is documentation-only; tested executable remains 4ba0ea4. Fresh
branch head and open/separate PR #2 were checked before the receipt. No Railway,
production config/archive/JWCD90/FROZEN/PR mutation, production secret retrieval,
new automation, PK5 timestamps/snapshots or ranking. Existing default and test
entry points keep their boundaries; only the separately paired candidate mode
uses the verified generic session. Candidate metadata success remains
production_ready=false and never grants rollout authority.

Operational KM1 remains gated on a real reviewed target contract/CA and effective
privilege/catalog evidence, authorized read-only live archive differences,
durable target evidence volume and a concrete single-writer cutover/backout
review with explicit production approval. The isolated variant and documented
stop/preserve/same-manifest recovery are ready for that review; no live approval
request or production invocation in this stage. No 30/60/90-day dataset gate was
used to postpone collector acceptance.


### 2026-12-05 — startup-read-only target preflight and price audit (CI pending)

Fresh baseline dfbd9e35b850a1a68223a9284b86b0e3efcc9596; previous CI
47536444136 completed/success with 1096 full tests; PR #2 open/separate.
Added explicit read_only boolean to verified transport/archive factory:
startup default_transaction_read_only=on and 30s statement timeout precede all
SQL and are checked. Normal writer defaults unchanged.

Added source-checkout shadow_km1_preflight.py: validate original 1..31-day
reference before credential input, use verified TLS/read-only snapshots to
reuse the existing bounded price comparison and independently check candidate
writer readiness. A blocked/unprepared/SELECT-only writer does not discard the
price report. READY_FOR_REVIEW is never production approval/admission; no
repairs or credential/driver-message echo. The preflight tool is intentionally
outside the candidate ZIP closure; its transport changes remain inside it.

Added 5 local cases + 6 native tests for exact 432-price report, INSERT denial
with writer rights, preserved role defaults/ACL/sequence/FROZEN, changed/missing
price rows without repair, unprepared namespace, SELECT-only reader and
source CLI outside checkout/TLS failure. Local 5+7+5+5 checks and deterministic
18-file candidate build passed; native/full CI pending at implementation commit.
See docs/KM1_READ_ONLY_TARGET_PREFLIGHT.md. All tests use fresh guarded private
TLS DBs, not production credentials/targets. No Railway/config/archive/JWCD90/
FROZEN/PR changes, new automation, PK5 timestamps/snapshots or ranking.


### 2026-12-05 — verified read-only target preflight receipt

Implementation b459bb65c53b08f4584475d9b34f1952b3bd6b6a; isolated PostgreSQL 16/TLS CI
47542345021, job 145743239902 completed/success. Focused stages:
12 transport (3.398s), 11 TLS scheduler (7.887s), 11 candidate sessions
(5.020s), 12 candidate scheduler (9.718s), **11 read-only preflight
(6.671s)**, 12 bootstrap (4.381s), 17 prepared-ledger (9.678s).
Full discovery: **1107 tests, 381.879s, OK, no skips**. Build and artifact
upload steps completed/success. The six native new cases passed alongside
five local cases; disposable fixtures, never a production archive/credential.

Artifact 15941867956, retained through 2026-12-19:
https://github.com/mateuszpielka-arch/model-b-energy/actions/runs/47542345021
Inner 18-file PYZ SHA256:
21c962a2ddec40c05f7972f400e8fb388c1f9c50cb1fc0ba3a2fa0f7a35a1249
Source revision verified against Git in CI, production_ready=false.
Outer Actions ZIP SHA256 (different object):
15e885cc3c65fae7471b6a6bfaea8c37fbc6111fbd33394d83db147872e0206e
Local deterministic two-build check had source_revision_verified=false,
because scratch is not a Git checkout; the CLI's strict Git check correctly
refused there. CI supplied the verified checkout build. No local strict-build
success is claimed.

Read-only acceptance covered all 432 known reference prices; permitted INSERT
was rejected by PostgreSQL READ ONLY; fixture price/hour/day differences were
reported without repair. Before/after assertions preserved target rows,
role defaults, ACLs, sequence state and FROZEN sentinel. Separate writer
readiness failure retained price audit for SELECT-only/unprepared targets.
These are fixture results, not a live difference report or production approval.
No PK5 times were added or inferred, and references are not admitted to models.

Fresh head and PR #2 were checked before the receipt: no intervening commit;
PR #2 remains open with head 5e993ee966458af7457a074c6083e3cf383d6ca9.
No Railway, production archive/config/deployment, JWCD90, FROZEN or PR changes.
Remaining operational gates: separately authorized target TLS/CA and read-only
access/export for actual 18-day comparison, durable storage and single-writer
cutover/backout review, then explicit production approval. Existing rollback
plan remains applicable; this source-only review tool does not enable writes.


### 2026-12-05 — abrupt candidate process recovery acceptance (CI pending)

Fresh head 4c265fe69f4b74926206bf3880fca3d10ae4738b, previous run
47542345021 completed/success (1107 full tests); PR #2 open/separate,
unchanged head 5e993ee966458af7457a074c6083e3cf383d6ca9. No overlapping
workflow or foreign commit was present before this cycle.

Added two native acceptance cases to the existing candidate scheduler harness:
SIGKILL after actual H12 INSERT before COMMIT, and SIGKILL after committed
ingest returns but before collector JSON acknowledgement. Each runs the ZIP
in a separate process with disposable private TLS credentials and a fresh
guarded non-prefix test DB. Fault instrumentation remains test-only, with no
runtime selector/hook added to the candidate.

The first waits for the dead DB session to disappear before starting recovery,
asserts both archives empty and original rows intact, then replays the preserved
manifest. The second requires both archives already accepted, replay inserting
zero rows, and full target/batch metadata unchanged. Both assert immutable
capture hashes and original reference/FROZEN preservation. Backout guidance
now explicitly distinguishes missing acknowledgement from rollback and bounds
the test to process loss, not host power/volume durability.

Local selector checks: 5 tests OK (0.012s); native module syntax compiled.
Native crash tests/full regression are pending CI; no native success is claimed
at this implementation commit. No Railway/config/deployment/live archive,
JWCD90, FROZEN or PR changes. No PK5 timestamps, snapshots, ranking, model
admission or new automation. This is additional failure-boundary acceptance;
the actual authorized 18-day archive difference report remains outstanding.


### 2026-12-05 — abrupt-process recovery receipt

Implementation 6af50cc3ae34b38acce410c2765816a90f005afa; isolated PostgreSQL 16/TLS workflow
47547304545 / job 145758713028 completed/success. Focused stages:
12 transport (4.647s), 11 TLS scheduler (10.233s), 11 candidate sessions
(6.302s), **14 candidate scheduler including both SIGKILL cases (15.598s)**,
11 preflight (9.306s), 12 bootstrap (6.801s), 17 prepared-ledger (14.950s).
Full discovery: **1109 tests, 522.445s, OK, no skips**. Candidate build,
bootstrap-plan build and artifact upload all completed/success.

Both observed crash boundaries passed: H12 transaction rollback before a
separate recovery process, and committed-but-unacknowledged recovery inserting
zero duplicate rows while retaining complete first metadata. The child exited
by SIGKILL without success output. Immutable source capture hashes, all
original reference rows and FROZEN were preserved. No production fault hook
was added; only tests and operational documentation changed in this commit.

Artifact 15944583103, retained through 2026-12-19:
https://github.com/mateuszpielka-arch/model-b-energy/actions/runs/47547304545
Inner 18-file PYZ SHA256:
715814bfc2e81581c1a9f99556cac20f5500f9878a332e0bcb74b0c46ad5cc46
Git source revision verified=true, production_ready=false.
Outer Actions ZIP SHA256 (separate object):
d2a9575a0e937b654986db8f8be0b06dbcf95c01a64e17191b1276b99c002a94

Fresh head and PR #2 were rechecked before this receipt, without foreign
commits. PR #2 remains open at 5e993ee966458af7457a074c6083e3cf383d6ca9.
No Railway/config/deployment/live archive, JWCD90, FROZEN, PK5 time or model
admission changes. Actual authorized archive comparison and durable live
storage/single-writer cutover/backout approval remain operational gates.
This result proves process-crash recovery in disposable PostgreSQL, not
host-power-loss durability or a completed production KM1 rollout.


### 2026-12-05 — package-shaped configuration preflight (CI pending)

Fresh head 2b49ec9f5d919943699ab9ff7bb470655eaa30e3; preceding CI
47547304545 completed/success with 1109 full tests and process-crash recovery.
PR #2 remains open/separate at 5e993ee966458af7457a074c6083e3cf383d6ca9;
no prior cycle was running and no foreign commit was present.

Fixed an actionable release-review mismatch: config preflight accepted only
python shadow_km1_cron.py, despite isolated acceptance producing an executable
PYZ. It now also assesses an exact canonical absolute package start command
against an explicit reviewedCandidate path/full SHA256/full Git revision.
Package metadata requires explicit candidate mode; test flags remain excluded,
and durable mount/replica/schedule/restart/staged-change checks still apply.

This remains metadata-only: no file, credential, network, Railway or DB access.
Results identify SOURCE_CHECKOUT or DECLARED_SOURCE_PACKAGE, explicitly report
artifact_bytes_verified=false and keep runtime_acceptance_required=true and
production_ready=false. Expected digest declarations do not certify mounted
or running bytes. Unknown artifact fields, malformed pins, noncanonical paths,
shell syntax and extra arguments fail closed. Existing source command remains
supported. See docs/KM1_PACKAGE_CONFIG_PREFLIGHT.md, whose example identifies a
real earlier artifact but explicitly labels paths/mount state as illustrative.

Five new cases plus eight existing config cases passed: 13 tests (0.004s).
Existing candidate selector, read-only preflight and TLS selector: 5+5+5 OK.
Full CI pending at this implementation commit. This source-checkout assessment
tool is outside the runtime ZIP closure; no collector runtime or deployment
was changed. Real archive differences/live durable-storage/target privilege
review remain unfulfilled operational gates. No Railway/config/production,
archive/FROZEN/JWCD90/PR changes, PK5 times, ranking or new automation.


### 2026-12-05 — package configuration preflight receipt

Implementation 3e23847f90eaa80d4aa56ab14d268f57d7b43b45; isolated PostgreSQL 16/TLS workflow
47552853278 / job 145776256175 completed/success. Focused stages:
12 transport (5.877s), 11 TLS scheduler (12.607s), 11 candidate sessions
(8.442s), 14 candidate scheduler including process-crash recovery (19.414s),
11 target preflight (11.308s), 12 bootstrap (7.572s), 17 prepared-ledger
(15.845s). Full discovery: **1114 tests, 719.038s, OK, no skips**.
All five new config cases passed. Build, bootstrap-plan build and artifact
upload steps completed/success. Full suite took longer than the previous
522.445s run but completed inside the existing workflow timeout.

Artifact 15947290555, retained through 2026-12-19:
https://github.com/mateuszpielka-arch/model-b-energy/actions/runs/47552853278
Inner 18-file PYZ SHA256:
55386943646596b70803ff37b98fe10e0b67d4f75a15159fad17453fe38f38de
Git source revision verified=true, production_ready=false.
Outer Actions ZIP SHA256 (separate object):
fe11732bb0868439d2340f3a1791431a1d415a811576443298876e2201e889c4
Runtime source files did not change; the package embeds its new source revision.
The config tool itself remains outside the runtime closure. Its declared
artifact pin is not a claim that those bytes are mounted/running.

Bounded read-only access check while CI ran: existing Railway project
model-b-energy / production contains km1-readonly-audit
9fe92282-db3c-4249-ad01-526c69f45a02. A deploy-log read for
2026-11-26T00:00:00Z..2026-12-05T18:25:00Z returned an empty deploy array,
service deployment 46d6ebb0-5cd3-4748-9a93-ae26476e547a, status SUCCESS.
That platform status provides no archive rows or actual difference report.
No function was executed/restarted/changed, no variables or secrets were read,
and no Railway resource/configuration was mutated. Available direct operations
did not expose arbitrary read-only production SQL; fork-exec is limited to
existing fork sandboxes and was not used. Real archive comparison still needs
a separately authorized verified TLS read target/credential or bounded export;
no fixture result is substituted for it, and no PK5 times were invented.

Fresh head and PR #2 were rechecked before this receipt, without foreign
commits. PR #2 remains open at 5e993ee966458af7457a074c6083e3cf383d6ca9.
No production archive/config/deployment, JWCD90, FROZEN or PR changes.
This bounded release-review fix is complete; actual archive differences,
live durable storage/privilege review and single-writer cutover/backout approval
remain outstanding. It does not certify production KM1 completion.


### 2026-12-05 — offline package-byte verification (CI pending)

Fresh head 89dfda0a203ea51a66d66b9aab055229e0b34d26; previous CI
47552853278 completed/success (1114 full tests). PR #2 open/separate,
unchanged head 5e993ee966458af7457a074c6083e3cf383d6ca9. No overlapping
cycle or foreign commit was present.

Added source-checkout shadow_km1_verify_package.py to close the gap between a
config declaration and bytes actually downloaded for review. Explicit full
lowercase SHA256/revision pins are validated before opening a bounded regular
O_NOFOLLOW/O_NONBLOCK artifact. Digest comparison precedes ZIP parsing. Strict
closure, unique entries/manifest keys, sizes/encoding, member hashes, verified
source flag, revision, non-production readiness and scheduler entrypoint are
checked without importing/executing/extracting candidate code. CLI failure is
sanitized. No network, Git subprocess, credentials or database are used by the
verifier itself; only its test fixture builds in a temporary local Git repo.

Added 11 offline cases, including malicious self-consistent entrypoint refusal,
special-file/oversize rejection, wrong external pins, malformed ZIP, closure/
manifest tampering and CLI output. Existing actual-checkout verified-build test
now calls this verifier too. All 11 new tests passed locally (0.119s), along
with 13 config preflight tests (0.005s). Full CI pending at implementation commit.
See docs/KM1_ARTIFACT_VERIFICATION.md for independent inner-PYZ receipt pins,
trust scope and the explicit lack of a pathname/launch lease or production
approval. Runtime collector ZIP closure is unchanged; verifier remains outside.

This completes a concrete artifact-review implementation, not live archive
comparison, storage certification, target privilege acceptance or production
rollout. No Railway/config/deployment/live archive, JWCD90, FROZEN or PR changes,
PK5 timestamps, snapshots, ranking, model admission or new automation.


### 2026-12-05 — artifact verification receipt and required live-audit input

Implementation b82bce4cc69382d17075548f9eaf74baa6d0e471; isolated PostgreSQL 16/TLS workflow
47558889923 / job 145795331620 completed/success. Focused stages:
12 transport (4.249s), 11 TLS scheduler (9.406s), 11 candidate sessions
(5.952s), 14 candidate scheduler including process-crash recovery (14.355s),
11 target preflight (7.940s), 12 bootstrap (5.413s), 17 prepared-ledger
(11.478s). Full discovery: **1125 tests, 511.377s, OK, no skips**.
All 11 new offline cases and the actual-checkout build/verifier check passed.
Candidate build, bootstrap-plan build and artifact upload completed/success.

Artifact 15949915974, retained through 2026-12-19:
https://github.com/mateuszpielka-arch/model-b-energy/actions/runs/47558889923
Inner 18-file PYZ SHA256:
b014e25db2331e59e2b33c0073d2f4c58f1a85cf919c75db327fe8ecabc48d85
Git source revision verified=true, production_ready=false.
Outer Actions ZIP SHA256 (separate object):
4a5bf9414e15498021c28a8844cf185d8d2f23739ca0eaea1a5ce02eb13d7d5a
The release verifier checks independently supplied pins without executing the
candidate and grants no pathname/launch lease or production authorization.

**Next required KM1 step: BLOCKED_ON_AUTHORIZED_LIVE_AUDIT_INPUT.**
The isolated candidate command, append-only permissions, atomicity/retry,
quarantine, explicit 23/25h refusal, process-crash recovery, TLS transport,
configuration assessment, artifact verification and backout instructions are
concrete and tested. More same-state snapshots do not complete the real-archive
comparison, live privilege/storage assessment or single-writer handoff.

Required input: an authorized read-only export of actual.tge_fix1 columns
(delivery_date,hour,price_pln_mwh), exact dates 2026-11-05..19 inclusive plus
2026-11-23,29,30, with actual UTC export time/source identity; alternatively an
explicitly authorized verified-TLS read target and reviewed private transport
contract/credential. No PK5 timestamps or 30/60/90-day dataset is needed for
this collector acceptance step. The exact 18-day scope was freshly read from
the repository manifest; these 432 TGE reference prices remain reference-only.

Current available Railway tools expose platform/database health metadata and
logs, not arbitrary SELECT of the live archive. fork-exec is limited to already
existing fork sandboxes and was not used. Last recorded existing read-only
service log read returned no report/price rows (see preceding receipt).
No production credentials were recovered, and no Railway resource was created,
changed, restarted, executed or deployed to bypass that access boundary.

Added docs/KM1_LIVE_AUDIT_HANDOFF.md: concrete bounded READ ONLY query recipe,
actual export timestamp, no silent cardinality truncation, preserve missing/
invalid/duplicate prices, strict offline conversion provenance and resume scope.
The recipe was not executed against production; no live match/difference result
is claimed. Further unattended progress on the required operational review
needs the missing authorized input; the programming task can be paused at this
checkpoint rather than adding repetitive snapshots or claiming KM1 complete.
Morning forecast and evening report are separate tasks and remain unchanged.

Fresh head and PR #2 were checked before the receipt: no foreign commit;
PR #2 remains open at 5e993ee966458af7457a074c6083e3cf383d6ca9.
No production archive/config/deployment, JWCD90, FROZEN, model admission or PR
changes. No production rollout approval is requested before actual target
review. This is a tested isolated candidate plus an explicit operational block,
not completed production KM1.
