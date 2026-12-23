# Seriallar paneli

- İstifadəçi ilə Azərbaycan dilində, sadə sözlərlə yaz.
- Bu repo public-dir (və ya olacaq): açar, e-poçt, iş məlumatı, Excel faylı heç vaxt commit olunmur. Başqa repolardan heç nə köçürülmür.
- Pulsuz qalmalıdır: GitHub Pages, GitHub Actions, TVmaze (açarsız), Wikidata, IMDb-nin açıq reytinq faylı (açarsız), TMDB və OMDb (pulsuz açar, yalnız cihazın yaddaşında, heç vaxt repoda).
- Dizayn təsdiqlənib (tünd, kinematoqrafik; telefon, planşet, notebook, böyük monitor üçün ayrıca düzülüş). Yenidən dizayn etmə.
- `data/library.json` faylını yalnız panel yazır, skriptlər yazmır; `data/catalog.json` əksinə.
- `compact()` həm `app.js`, həm `scripts/update.py` içində eyni quruluşda olmalıdır.
- Panel heç bir build tələb etmir: `python3 -m http.server` ilə aç. Kənar kitabxana yoxdur, CSP `index.html` içindədir.
- Telegram: secrets `TELEGRAM_TOKEN`, `TELEGRAM_CHAT`.
