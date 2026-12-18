import html, json, os, sys, time
from datetime import datetime, timezone, timedelta
import numpy as np, pandas as pd
import yfinance as yf

# ================= PENGATURAN (boleh diubah) =================
TUNGGU_HARI = 5    # berapa hari bursa nunggu harga nyentuh area beli sebelum dibatalkan
MAKS_HARI = 20     # posisi ditutup paksa setelah sekian hari bursa
BIAYA = 0.004      # total fee beli + jual (0,4%)
STOP_ATR = 2       # cadangan kalau analisa.py gak ngasih stop loss
TARGET_ATR = 3     # cadangan kalau analisa.py gak ngasih target
MIN_BERARTI = 30   # jumlah catatan selesai per kelompok sebelum angkanya layak dipercaya
JARAK_HARI = (5, 10, 20)   # hasil sinyal harian diukur setelah sekian hari bursa
# =============================================================

KURANG_LIKUID = "⚫ Kurang likuid"
URUTAN_REKOM = ["🟢 Layak beli", "🟡 Pantau / cicil", "⚪ Tunggu", "🔴 Hindari dulu"]
RENTANG_SKOR = [(80, 101, "80 ke atas"), (70, 80, "70 sampai 79"), (60, 70, "60 sampai 69"),
                (50, 60, "50 sampai 59"), (40, 50, "40 sampai 49"), (0, 40, "Di bawah 40")]
NAMA_STATUS = {"target": "🎯 Kena target", "stop": "🛑 Kena stop loss", "waktu": "⏱ Waktu habis",
               "berjalan": "Berjalan", "menunggu": "Menunggu masuk", "batal": "Batal, gak nyentuh area beli"}
URUTAN_KELOMPOK = ["bank", "komoditas", "konsumer", "properti", "infra", "siklikal", "teknologi", "konglo", "umum"]
URUTAN_KARAKTER = ["stabil", "normal", "volatil"]
URUTAN_VALUASI = ["murah", "wajar", "mahal", "campur", ""]
NAMA_VALUASI = {"murah": "🟢 Murah", "wajar": "⚪ Wajar", "mahal": "🔴 Mahal", "campur": "🟡 Campur",
                "": "➖ Belum bisa dinilai"}
SELESAI = ("target", "stop", "waktu")
TERBUKA = ("menunggu", "berjalan")

def ambil(simbol):
    for _ in range(3):
        try:
            df = yf.Ticker(simbol).history(period="1y", auto_adjust=False)
            if df is not None and len(df) > 30:
                df.index = pd.to_datetime(df.index).tz_localize(None).normalize()
                return df[["Open", "High", "Low", "Close"]].dropna()
        except Exception:
            pass
        time.sleep(3)
    return None

def atr(df, n=14):
    c0 = df["Close"].shift(1)
    tr = pd.concat([df["High"] - df["Low"], (df["High"] - c0).abs(), (df["Low"] - c0).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1/n, adjust=False).mean()

def bulatkan(h):
    f = 1 if h < 200 else 2 if h < 500 else 5 if h < 2000 else 10 if h < 5000 else 25
    return int(max(h, 1) // f * f)

def banding_ihsg(ihsg, awal, akhir):
    if ihsg is None:
        return None
    a, b = ihsg["Close"].asof(awal), ihsg["Close"].asof(akhir)
    if pd.isna(a) or pd.isna(b) or a <= 0:
        return None
    return float(b / a - 1)

def perbarui(r, df, ihsg):
    """Cek apakah catatan ini sudah masuk, batal, kena target, kena stop loss, atau habis waktu."""
    sinyal = pd.Timestamp(r["tgl_sinyal"])
    sesudah = df[df.index > sinyal]
    if len(sesudah) == 0:
        return
    batas_masuk = r.get("masuk")

    # --- tentuin hari dan harga masuk ---
    i_masuk, masuk = None, None
    if batas_masuk is None:
        i_masuk, masuk = 0, float(sesudah["Open"].iloc[0])        # aturan lama: masuk di pembukaan besoknya
    else:
        for i in range(min(len(sesudah), TUNGGU_HARI)):
            b = sesudah.iloc[i]
            if b["Open"] <= batas_masuk:
                i_masuk, masuk = i, float(b["Open"])
                break
            if b["Low"] <= batas_masuk:
                i_masuk, masuk = i, float(batas_masuk)
                break
        if i_masuk is None:
            if len(sesudah) >= TUNGGU_HARI:
                r["status"] = "batal"
                r["tgl_keluar"] = sesudah.index[TUNGGU_HARI - 1].strftime("%Y-%m-%d")
            return
    if masuk <= 0:
        return

    r["status"] = "berjalan"
    r["tgl_masuk"] = sesudah.index[i_masuk].strftime("%Y-%m-%d")
    r["harga_masuk"] = masuk
    pegang = sesudah.iloc[i_masuk:]
    for i, (tgl, b) in enumerate(pegang.iterrows()):
        keluar, status = None, None
        buka = masuk if i == 0 else float(b["Open"])
        if b["Low"] <= r["stop"]:                           # kalau target dan stop kena di hari yang sama, dianggap stop
            keluar, status = min(buka, float(r["stop"])), "stop"
        elif i > 0 and b["High"] >= r["target"]:            # di hari masuk, target belum dihitung (urutan harga gak diketahui)
            keluar, status = max(buka, float(r["target"])), "target"
        elif i + 1 >= MAKS_HARI:
            keluar, status = float(b["Close"]), "waktu"
        if keluar is not None:
            r["status"] = status
            r["tgl_keluar"] = tgl.strftime("%Y-%m-%d")
            r["harga_keluar"] = keluar
            r["hari"] = i + 1
            r["hasil"] = keluar / masuk - 1 - BIAYA
            r["ihsg"] = banding_ihsg(ihsg, pd.Timestamp(r["tgl_masuk"]), tgl)
            r.pop("hasil_sementara", None)
            return
    r["hari"] = len(pegang)
    r["hasil_sementara"] = float(pegang["Close"].iloc[-1]) / masuk - 1

# ---------- SINYAL HARIAN ----------
# Semua saham likuid dicatat tiap hari ke docs/sinyal.json, tanpa aturan kunci. Hasilnya diukur dengan cara sederhana:
# beli di harga pembukaan besoknya, jual di harga penutupan N hari bursa setelah sinyal, dipotong biaya.

def catat_sinyal(sinyal_harian, data, teks_sinyal):
    """Ganti semua catatan tanggal ini pakai data.json terbaru (jadi run ulang di hari yang sama gak dobel)."""
    sinyal_harian[:] = [s for s in sinyal_harian if s["tgl"] != teks_sinyal]
    for kode, s in data["saham"].items():
        if s["rekom"] == KURANG_LIKUID:
            continue
        sinyal_harian.append({"tgl": teks_sinyal, "kode": kode, "rekom": s["rekom"], "skor": int(s["skor"]),
                              "kelompok": s.get("kelompok"), "karakter": s.get("karakter"),
                              "valuasi": s.get("valuasi")})
    return sum(1 for s in sinyal_harian if s["tgl"] == teks_sinyal)

def ukur_sinyal(s, df, ihsg):
    """Isi hasil 5/10/20 hari yang datanya udah ada. Hasil yang udah keisi gak dihitung ulang."""
    if df is None or all(f"h{n}" in s for n in JARAK_HARI):
        return
    sesudah = df[df.index > pd.Timestamp(s["tgl"])]
    if len(sesudah) == 0:
        return
    buka = float(sesudah["Open"].iloc[0])
    if buka <= 0:
        return
    for n in JARAK_HARI:
        if f"h{n}" in s or len(sesudah) < n:
            continue
        tgl_n = sesudah.index[n - 1]
        s[f"h{n}"] = round(float(sesudah["Close"].iloc[n - 1]) / buka - 1 - BIAYA, 5)
        i = banding_ihsg(ihsg, pd.Timestamp(s["tgl"]), tgl_n)
        s[f"i{n}"] = None if i is None else round(i, 5)

def baris_sinyal(nama, xs):
    """Satu baris tabel: jumlah saham-hari & saham unik, rata-rata hasil 5/10/20 hari, dan selisih ke IHSG."""
    sel = [f"<td>{e(nama)}</td>"]
    n10 = [s for s in xs if "h10" in s]
    jumlah = len(n10)
    sel.append(f"<td>{jumlah if jumlah >= MIN_BERARTI else f'{jumlah} ⚠️'}</td><td>{len({s['kode'] for s in n10})}</td>")
    for n in JARAK_HARI:
        ada = [s[f"h{n}"] for s in xs if f"h{n}" in s]
        sel.append(f"<td>{pct(float(np.mean(ada))) if ada else '-'}</td>")
    naik = [s["h10"] > 0 for s in n10]
    sel.append(f"<td>{sum(naik) / len(naik) * 100:.0f}%</td>" if naik else "<td>-</td>")
    beda = [s["h10"] - s["i10"] for s in n10 if s.get("i10") is not None]
    sel.append(f"<td><b>{pct(float(np.mean(beda)))}</b></td>" if beda else "<td>-</td>")
    return "<tr>" + "".join(sel) + "</tr>"

def bagian_sinyal(sinyal_harian):
    b = ["<h2>Hasil N hari setelah sinyal (semua sinyal harian)</h2>",
         "<p class='info'>Tiap hari semua saham likuid dicatat, tanpa aturan kunci. Hasil = beli di pembukaan besoknya, "
         f"jual di penutupan {', '.join(str(n) for n in JARAK_HARI)} hari bursa setelah sinyal, dipotong biaya {BIAYA * 100:.1f}%. "
         "Saham-hari = jumlah sinyal yang udah lewat 10 hari bursa. Satu saham bisa kecatat berkali-kali di hari berbeda, "
         "jadi lihat juga kolom saham unik. Selisih = hasil 10 hari dikurangi IHSG di periode yang sama.</p>",
         "<p class='info'>Yang dicari: urutan Layak beli &gt; Pantau &gt; Tunggu &gt; Hindari di kolom 10 hari dan Selisih. "
         f"Tanda ⚠️ = belum sampai {MIN_BERARTI} saham-hari. Sinyal di hari-hari berdekatan saling nempel, jadi angkanya "
         "lebih gampang kebetulan dari kelihatannya.</p>"]
    if not sinyal_harian:
        b.append("<p class='info'>Belum ada sinyal.</p>")
        return "".join(b)
    tgl = sorted({s["tgl"] for s in sinyal_harian})
    b.append(f"<p class='info'>{len(sinyal_harian)} sinyal dari {len(tgl)} hari bursa ({tgl_pendek(tgl[0])} sampai {tgl_pendek(tgl[-1])}).</p>")
    kepala = ("<tr><th>{}</th><th>Saham-hari</th><th>Saham unik</th>" +
              "".join(f"<th>{n} hari</th>" for n in JARAK_HARI) + "<th>Naik (10 hari)</th><th>Selisih vs IHSG</th></tr>")
    b.append("<div class='geser'><table>" + kepala.format("Rekomendasi"))
    for nama in URUTAN_REKOM:
        b.append(baris_sinyal(nama, [s for s in sinyal_harian if s["rekom"] == nama]))
    b.append("</table></div><div class='geser'><table>" + kepala.format("Skor"))
    for bawah, atas, nama in RENTANG_SKOR:
        b.append(baris_sinyal(nama, [s for s in sinyal_harian if bawah <= s["skor"] < atas]))
    b.append("</table></div>")
    return "".join(b)

# ---------- BIKIN HALAMAN ----------
def e(x):
    return html.escape(str(x))

def pct(x):
    return "-" if x is None else f"{x * 100:+.2f}%"

def angka(x):
    return f"{x:,.0f}".replace(",", ".")

def tgl_pendek(s):
    return datetime.strptime(s, "%Y-%m-%d").strftime("%d %b")

def baris_ringkas(nama, rek, batal):
    n = len(rek)
    if n == 0:
        return f"<tr><td>{e(nama)}</td><td>0</td><td>{batal}</td>" + "<td>-</td>" * 6 + "</tr>"
    bagian = lambda st: f"{sum(1 for r in rek if r['status'] == st) / n * 100:.0f}%"
    rata = float(np.mean([r["hasil"] for r in rek]))
    ada = [r["ihsg"] for r in rek if r.get("ihsg") is not None]
    ihsg = float(np.mean(ada)) if ada else None
    selisih = None if ihsg is None else rata - ihsg
    jumlah = str(n) if n >= MIN_BERARTI else f"{n} ⚠️"
    return (f"<tr><td>{e(nama)}</td><td>{jumlah}</td><td>{batal}</td><td>{bagian('target')}</td><td>{bagian('stop')}</td>"
            f"<td>{bagian('waktu')}</td><td><b>{pct(rata)}</b></td><td>{pct(ihsg)}</td><td><b>{pct(selisih)}</b></td></tr>")

KEPALA_RINGKAS = ("<tr><th>{}</th><th>Selesai</th><th>Batal</th><th>Kena target</th><th>Kena stop loss</th>"
                  "<th>Waktu habis</th><th>Rata-rata hasil</th><th>IHSG periode sama</th><th>Selisih</th></tr>")

CSS = """
body{font-family:system-ui,sans-serif;max-width:1000px;margin:0 auto;padding:16px;color:#1a1a1a;background:#fafafa;line-height:1.5}
h1{font-size:1.5rem;margin-bottom:0} h2{font-size:1.15rem;margin-top:32px;border-bottom:2px solid #ddd;padding-bottom:4px}
.info{color:#555;font-size:.9rem} .catatan{background:#fff3cd;padding:8px 12px;border-radius:8px;font-size:.9rem}
.geser{overflow-x:auto} table{border-collapse:collapse;width:100%;background:#fff;font-size:.9rem;margin:8px 0}
th,td{padding:6px 10px;border-bottom:1px solid #e5e5e5;text-align:right;white-space:nowrap}
th:first-child,td:first-child,th.kiri,td.kiri{text-align:left} th{background:#f0f0f0}
a{color:#0b5cad;text-decoration:none} footer{margin-top:32px;color:#777;font-size:.8rem}
"""

def rencana_sinyal(r):
    """Untung banding rugi dan jarak target (%) saat sinyal keluar."""
    masuk = r.get("masuk") or r.get("harga_sinyal")
    if not masuk or masuk <= r["stop"]:
        return None
    return (r["target"] - masuk) / (masuk - r["stop"]), r["target"] / masuk - 1

def bagian_rencana(rekam):
    """Rata-rata U:R dan jarak target saat sinyal, per bulan sinyal. Buat ngecek target yang kelewat mepet."""
    per_bulan = {}
    for r in rekam:
        if r["status"] == "batal" or r["rekom"] == KURANG_LIKUID:
            continue
        x = rencana_sinyal(r)
        if x:
            per_bulan.setdefault(r["tgl_sinyal"][:7], []).append(x)
    b = ["<h2>Rencana transaksi saat sinyal</h2>",
         "<p class='info'>Untung banding rugi (U:R) dan jarak target dari harga masuk saat sinyal keluar. "
         f"Target di bawah biaya bolak-balik ({BIAYA * 100:.1f}%) praktis cuma impas.</p>"]
    if not per_bulan:
        b.append("<p class='info'>Belum ada catatan.</p>")
        return "".join(b)
    b.append("<div class='geser'><table><tr><th>Bulan sinyal</th><th>Catatan</th><th>Rata-rata U:R</th>"
             "<th>U:R di bawah 1</th><th>Rata-rata jarak target</th><th>Target di bawah biaya</th></tr>")
    for bulan in sorted(per_bulan, reverse=True):
        xs = per_bulan[bulan]
        n = len(xs)
        b.append(f"<tr><td>{datetime.strptime(bulan, '%Y-%m'):%b %Y}</td><td>{n}</td>"
                 f"<td>{np.mean([u for u, _ in xs]):.2f}</td><td>{sum(u < 1 for u, _ in xs) / n * 100:.0f}%</td>"
                 f"<td>{pct(float(np.mean([t for _, t in xs])))}</td><td>{sum(t < BIAYA for _, t in xs) / n * 100:.0f}%</td></tr>")
    b.append("</table></div>")
    return "".join(b)

def bikin_halaman(rekam, sinyal_harian=()):
    wib = datetime.now(timezone(timedelta(hours=7)))
    selesai = [r for r in rekam if r["status"] in SELESAI]
    batal = [r for r in rekam if r["status"] == "batal"]
    jalan = [r for r in rekam if r["status"] == "berjalan"]
    tunggu = [r for r in rekam if r["status"] == "menunggu"]
    b = []
    b.append("<!doctype html><html lang='id'><head><meta charset='utf-8'>")
    b.append("<meta name='viewport' content='width=device-width,initial-scale=1'>")
    b.append("<title>Rekam Jejak Rekomendasi</title><style>" + CSS + "</style></head><body>")
    b.append("<h1>📒 Rekam Jejak Rekomendasi</h1>")
    b.append("<p><a href='index.html'>← Kembali ke ringkasan harian</a></p>")
    b.append(f"<p class='info'>Diperbarui {wib:%d %b %Y %H:%M} WIB · {len(selesai)} selesai · {len(jalan)} berjalan · "
             f"{len(tunggu)} menunggu masuk · {len(batal)} batal</p>")
    b.append(f"<p class='catatan'>Aturan: pasang beli di batas atas area beli dan tunggu maksimal {TUNGGU_HARI} hari bursa. "
             f"Kalau harga gak nyentuh, catatannya batal. Setelah masuk, keluar saat kena target, kena stop loss, atau setelah "
             f"{MAKS_HARI} hari bursa. Hasil sudah dipotong biaya {BIAYA * 100:.1f}%. "
             f"Tanda ⚠️ berarti catatannya belum sampai {MIN_BERARTI}, jadi angkanya belum bisa dijadiin pegangan.</p>")

    b.append(bagian_sinyal(list(sinyal_harian)))

    b.append("<h2>Hasil per rekomendasi (simulasi transaksi)</h2>")
    b.append("<p class='info'>Yang dicari: makin bagus rekomendasinya, makin tinggi kolom Rata-rata hasil dan Selisih. "
             "Kalau urutannya acak, skornya belum terbukti berguna.</p>")
    b.append("<div class='geser'><table>" + KEPALA_RINGKAS.format("Rekomendasi awal"))
    for nama in URUTAN_REKOM:
        b.append(baris_ringkas(nama, [r for r in selesai if r["rekom"] == nama],
                               sum(1 for r in batal if r["rekom"] == nama)))
    b.append("</table></div>")

    b.append("<h2>Hasil per rentang skor</h2><div class='geser'><table>" + KEPALA_RINGKAS.format("Skor awal"))
    for bawah, atas, nama in RENTANG_SKOR:
        b.append(baris_ringkas(nama, [r for r in selesai if bawah <= r["skor"] < atas],
                               sum(1 for r in batal if bawah <= r["skor"] < atas)))
    b.append("</table></div>")

    b.append(bagian_rencana(rekam))

    for kunci, judul, urutan in (("kelompok", "Hasil per kelompok saham", URUTAN_KELOMPOK),
                                 ("karakter", "Hasil per karakter harga", URUTAN_KARAKTER)):
        ada = [r for r in selesai + batal if r.get(kunci)]
        b.append(f"<h2>{judul}</h2>")
        if not ada:
            b.append("<p class='info'>Belum ada catatan yang selesai atau batal. Kelompok dan karakter mulai dicatat sejak analisa per kelompok dipakai.</p>")
            continue
        b.append("<p class='info'>Buat ngecek apakah rumus per kelompok/karakter beneran bikin hasil lebih bagus. "
                 "Catatan lama (sebelum fitur ini) gak ikut dihitung.</p>")
        b.append("<div class='geser'><table>" + KEPALA_RINGKAS.format(judul.split(" per ")[1].capitalize()))
        nilai = sorted({r[kunci] for r in ada}, key=lambda x: urutan.index(x) if x in urutan else 99)
        for x in nilai:
            b.append(baris_ringkas(x.capitalize(), [r for r in selesai if r.get(kunci) == x],
                                   sum(1 for r in batal if r.get(kunci) == x)))
        b.append("</table></div>")

    ada = [r for r in selesai + batal if r.get("valuasi") is not None]
    b.append("<h2>Hasil per catatan valuasi</h2>")
    if not ada:
        b.append("<p class='info'>Belum ada catatan yang selesai atau batal. Valuasi mulai dicatat sejak fitur catatan valuasi dipakai.</p>")
    else:
        b.append("<p class='info'>Buat ngecek apakah saham yang dicatat Murah beneran hasilnya lebih bagus dari yang Mahal. "
                 "Kalau iya dan catatannya udah cukup, valuasi bisa dipertimbangkan masuk skor.</p>")
        b.append("<div class='geser'><table>" + KEPALA_RINGKAS.format("Valuasi"))
        for x in URUTAN_VALUASI:
            b.append(baris_ringkas(NAMA_VALUASI[x], [r for r in selesai if r.get("valuasi") == x],
                                   sum(1 for r in batal if r.get("valuasi") == x)))
        b.append("</table></div>")

    b.append("<h2>Masih berjalan</h2>")
    if jalan:
        b.append("<div class='geser'><table><tr><th>Kode</th><th class='kiri'>Rekomendasi awal</th><th>Skor</th><th>Masuk</th>"
                 "<th>Harga masuk</th><th>Stop loss</th><th>Target</th><th>Hari ke</th><th>Hasil sementara</th></tr>")
        for r in sorted(jalan, key=lambda r: r.get("hasil_sementara", 0), reverse=True):
            b.append(f"<tr><td><b>{r['kode']}</b></td><td class='kiri'>{e(r['rekom'])}</td><td>{r['skor']}</td>"
                     f"<td>{tgl_pendek(r['tgl_masuk'])}</td><td>{angka(r['harga_masuk'])}</td><td>{angka(r['stop'])}</td>"
                     f"<td>{angka(r['target'])}</td><td>{r.get('hari', 0)}</td><td>{pct(r.get('hasil_sementara'))}</td></tr>")
        b.append("</table></div>")
    else:
        b.append("<p class='info'>Belum ada posisi yang masuk.</p>")

    b.append("<h2>Menunggu harga nyentuh area beli</h2>")
    if tunggu:
        b.append("<div class='geser'><table><tr><th>Kode</th><th class='kiri'>Rekomendasi awal</th><th>Skor</th>"
                 "<th>Tanggal sinyal</th><th>Harga saat sinyal</th><th>Pasang beli di</th><th>Stop loss</th><th>Target</th></tr>")
        for r in sorted(tunggu, key=lambda r: r["skor"], reverse=True):
            pasang = "pembukaan besok" if r.get("masuk") is None else angka(r["masuk"])
            b.append(f"<tr><td><b>{r['kode']}</b></td><td class='kiri'>{e(r['rekom'])}</td><td>{r['skor']}</td>"
                     f"<td>{tgl_pendek(r['tgl_sinyal'])}</td><td>{angka(r['harga_sinyal'])}</td><td>{pasang}</td>"
                     f"<td>{angka(r['stop'])}</td><td>{angka(r['target'])}</td></tr>")
        b.append("</table></div>")
    else:
        b.append("<p class='info'>Gak ada yang lagi nunggu.</p>")

    b.append("<h2>50 catatan selesai terakhir</h2>")
    if selesai:
        b.append("<div class='geser'><table><tr><th>Kode</th><th class='kiri'>Rekomendasi awal</th><th>Skor</th><th>Masuk</th>"
                 "<th>Keluar</th><th class='kiri'>Akhirnya</th><th>Hari</th><th>Hasil</th><th>IHSG</th></tr>")
        for r in sorted(selesai, key=lambda r: r["tgl_keluar"], reverse=True)[:50]:
            b.append(f"<tr><td><b>{r['kode']}</b></td><td class='kiri'>{e(r['rekom'])}</td><td>{r['skor']}</td>"
                     f"<td>{tgl_pendek(r['tgl_masuk'])}</td><td>{tgl_pendek(r['tgl_keluar'])}</td>"
                     f"<td class='kiri'>{NAMA_STATUS[r['status']]}</td><td>{r['hari']}</td>"
                     f"<td><b>{pct(r['hasil'])}</b></td><td>{pct(r.get('ihsg'))}</td></tr>")
        b.append("</table></div>")
    else:
        b.append("<p class='info'>Belum ada catatan yang selesai. Yang paling cepat selesai biasanya butuh beberapa hari bursa.</p>")

    b.append("<footer>Ini simulasi di atas kertas, bukan transaksi beneran. Bukan saran investasi. "
             "Data dari Yahoo Finance, bisa telat atau tidak lengkap.</footer></body></html>")
    return "\n".join(b)

def pasang_tautan():
    jalur = "docs/index.html"
    if not os.path.exists(jalur):
        return
    with open(jalur, encoding="utf-8") as fh:
        isi = fh.read()
    if "rekam.html" in isi:
        return
    isi = isi.replace("</h1>", "</h1><p><a href='rekam.html'>📒 Lihat rekam jejak rekomendasi →</a></p>", 1)
    with open(jalur, "w", encoding="utf-8") as fh:
        fh.write(isi)

# ---------- JALANKAN ----------
def utama():
    if not os.path.exists("docs/data.json"):
        print("docs/data.json belum ada. Jalankan analisa.py dulu.")
        sys.exit(0)
    with open("docs/data.json", encoding="utf-8") as fh:
        data = json.load(fh)
    sinyal = pd.Timestamp(datetime.strptime(data["tanggal"], "%d %b %Y"))
    teks_sinyal = sinyal.strftime("%Y-%m-%d")

    rekam = []
    if os.path.exists("docs/rekam.json"):
        try:
            with open("docs/rekam.json", encoding="utf-8") as fh:
                rekam = json.load(fh)
        except Exception:
            rekam = []

    sinyal_harian = []
    if os.path.exists("docs/sinyal.json"):
        try:
            with open("docs/sinyal.json", encoding="utf-8") as fh:
                sinyal_harian = json.load(fh)
        except Exception:
            sinyal_harian = []
    jumlah_sinyal = catat_sinyal(sinyal_harian, data, teks_sinyal)

    terbuka = {r["kode"] for r in rekam if r["status"] in TERBUKA}
    belum_diukur = {s["kode"] for s in sinyal_harian if any(f"h{n}" not in s for n in JARAK_HARI)}
    semua_kode = sorted(set(data["saham"]) | terbuka | belum_diukur)
    ihsg = ambil("^JKSE")
    harga = {}
    for kode in semua_kode:
        print("Rekam", kode)
        df = ambil(kode + ".JK")
        if df is not None:
            harga[kode] = df
        time.sleep(0.3)

    # perbarui catatan yang masih terbuka dulu, biar catatan yang barusan selesai gak ngunci sinyal hari ini
    for r in rekam:
        if r["status"] in TERBUKA and r["kode"] in harga:
            perbarui(r, harga[r["kode"]], ihsg)

    # catat rekomendasi baru. Satu saham boleh punya beberapa catatan terbuka asal labelnya beda,
    # jadi sinyal Layak beli tetap kecatat walaupun saham itu masih punya catatan Tunggu yang berjalan.
    baru, diperbarui = 0, 0
    terbuka_label = {(r["kode"], r["rekom"]) for r in rekam if r["status"] in TERBUKA and r["tgl_sinyal"] != teks_sinyal}
    for kode, s in data["saham"].items():
        if s["rekom"] == KURANG_LIKUID or kode not in harga:
            continue
        lama = next((r for r in rekam if r["kode"] == kode and r["tgl_sinyal"] == teks_sinyal), None)
        if lama is not None:
            # workflow dijalanin ulang di tanggal data yang sama: pakai label dan rencana terbaru
            if lama["status"] == "menunggu":
                sebelum = (lama["rekom"], lama["skor"], lama.get("masuk"), lama["stop"], lama["target"])
                lama.update({"rekom": s["rekom"], "skor": int(s["skor"]), "masuk": s.get("masuk"),
                             "area": s.get("area", ""), "valuasi": s.get("valuasi"),
                             "kelompok": s.get("kelompok"), "karakter": s.get("karakter")})
                if s.get("stop"):
                    lama["stop"] = int(s["stop"])
                if s.get("target"):
                    lama["target"] = int(s["target"])
                if sebelum != (lama["rekom"], lama["skor"], lama.get("masuk"), lama["stop"], lama["target"]):
                    diperbarui += 1
            continue
        if (kode, s["rekom"]) in terbuka_label:
            continue
        df = harga[kode]
        if sinyal not in df.index:
            continue
        sampai = df.loc[:sinyal]
        if len(sampai) < 20:
            continue
        c = float(sampai["Close"].iloc[-1])
        a = float(atr(sampai).iloc[-1])
        rekam.append({"kode": kode, "tgl_sinyal": teks_sinyal, "rekom": s["rekom"], "skor": int(s["skor"]),
                      "harga_sinyal": c, "masuk": s.get("masuk"), "area": s.get("area", ""),
                      "kelompok": s.get("kelompok"), "karakter": s.get("karakter"), "valuasi": s.get("valuasi"),
                      "stop": int(s.get("stop") or bulatkan(c - STOP_ATR * a)),
                      "target": int(s.get("target") or bulatkan(c + TARGET_ATR * a)),
                      "status": "menunggu"})
        baru += 1

    for s in sinyal_harian:
        ukur_sinyal(s, harga.get(s["kode"]), ihsg)

    os.makedirs("docs", exist_ok=True)
    with open("docs/rekam.json", "w", encoding="utf-8") as fh:
        json.dump(rekam, fh, ensure_ascii=False)
    with open("docs/sinyal.json", "w", encoding="utf-8") as fh:
        json.dump(sinyal_harian, fh, ensure_ascii=False, separators=(",", ":"))
    with open("docs/rekam.html", "w", encoding="utf-8") as fh:
        fh.write(bikin_halaman(rekam, sinyal_harian))
    pasang_tautan()
    print("Selesai:", baru, "catatan baru,", diperbarui, "diperbarui (run ulang),", len(rekam), "total ·",
          jumlah_sinyal, "sinyal harian hari ini,", len(sinyal_harian), "total")

utama()
