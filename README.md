# Saham

Ringkasan harian saham IDX: skor teknikal (voting strategi + backtest) dan fundamental, plus area beli,
stop loss, target, dan maks lot. Hasilnya di GitHub Pages (folder `docs`).

- `analisa.py` → `docs/index.html`
- `rekam.py` → `docs/rekam.html` (rekam jejak rekomendasi)
- `pola.py` → `docs/pola.html` (pola jam-jaman)
- `aktivitas.py` → `docs/aktivitas.html` (volume tak biasa)
- Jalan otomatis hari kerja lewat GitHub Actions (`.github/workflows/harian.yml`).

## Analisa per kelompok

Tiap saham dinilai sesuai jenisnya, bukan pakai satu rumus buat semua.

**Kelompok** (ditulis manual di `saham.txt` pakai baris `[nama]`): bank, komoditas, konsumer, properti,
infra, siklikal, teknologi, konglo, umum. Kelompok nentuin:
- rumus fundamental (misalnya bank dinilai dari ROE + PBV tanpa DER, konglo valuasi tinggi gak pakai PER/PBV),
- porsi teknikal vs fundamental di skor akhir,
- strategi teknikal tambahan ("beli pas turun" buat saham kalem, "ikut tren" buat saham yang geraknya panjang).

**Karakter harga** (dihitung otomatis dari volatilitas setahun): stabil, normal, volatil. Karakter nentuin
jarak stop loss dan target, dan sedikit menggeser bobot teknikal.

Semua angkanya ada di bagian `KELOMPOK` dan `KARAKTER` di atas `analisa.py`, boleh diubah.
Saham baru yang gak ditaruh di bawah kelompok mana pun otomatis pakai rumus "umum".

Bukan saran investasi.
