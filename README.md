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

## Catatan valuasi (Murah / Wajar / Mahal)

Tiap saham dapat catatan valuasi. Ini **catatan aja, gak ngubah skor atau rekomendasi**.

- PER (atau P/S kalau labanya belum positif) dan PBV dibanding median saham satu kelompok di `saham.txt`. Di bawah 0,75x = murah, di atas 1,33x = mahal.
- Target rata-rata analis dari Yahoo (minimal 3 analis) dibanding rata-rata semua saham di daftar, karena target analis sering telat ngikutin harga. Target lebih dari +100% dianggap basi.
- Saham yang laporan keuangannya bukan dalam rupiah: P/S dan PBV gak dipakai.
- Rekam jejak punya tabel "Hasil per catatan valuasi" buat ngecek catatan ini beneran berguna atau gak.
