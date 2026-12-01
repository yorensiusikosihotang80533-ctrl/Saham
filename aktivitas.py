#!/usr/bin/env python3
"""Bikin aktivitas.html: saham dengan volume tak biasa di hari bursa terakhir."""
import datetime as dt
from zoneinfo import ZoneInfo

import pandas as pd
import yfinance as yf

KODE = """SRTG AALI BTPS PGAS ASII INDF GEMS ACES LSIP BSSR MAPA BBNI ULTJ AADI INTP
ADRO DMAS ITMG KLBF BJBR ICBP PWON AKRA GJTL PTBA ESSA ERAA BBRI UNVR TAPG NCKL SIDO
HMSP BMRI BBCA ANTM BDMN CPIN BBTN HRUM SMAR SCMA PNBN AVIA MIKA SMRA BRIS NISP UNTR
ADMR PGEO TLKM MBMA JPFA MTEL TINS AMRT CDIA MAPI MNCN INCO EXCL GGRM BNGA CTRA MEGA
MYOR TOWR JSMR GOOD BYAN GOTO BUMI MSIN BSDE MEDC ARTO SMGR HEAL ISAT MDIY AMMN CMRY
CBDK BREN TBIG DSSA TKIM FILM BELI JARR MDKA BUVA SILO BNLI INKP INDY EMTK BRPT DCII
PANI BRMS CUAN TPIA PTRO SINI""".split()

MIN_RASIO = 2.0      # volume hari ini minimal sekian kali rata-rata 20 hari
MIN_NILAI = 2e9      # nilai transaksi minimal (Rp), buang saham yang terlalu sepi
WIB = ZoneInfo("Asia/Jakarta")


def ambil(data, kode):
    """Ambil tabel satu saham dari hasil yf.download, apa pun bentuk kolomnya."""
    if isinstance(data.columns, pd.MultiIndex):
        if kode not in data.columns.get_level_values(0):
            return None
        return data[kode].dropna(how="all")
    return data.dropna(how="all")


def rp(x):
    return f"{x:,.0f}".replace(",", ".")


def label(rasio, posisi, ubah):
    if posisi >= 0.75 and ubah > 0:
        return "🟢 Borong", "Tutup dekat harga tertinggi dengan volume besar"
    if posisi <= 0.25 and ubah < 0:
        return "🔴 Dump", "Tutup dekat harga terendah dengan volume besar"
    if abs(ubah) < 0.005:
        return "🟡 Diam-diam", "Volume besar tapi harga hampir tidak bergerak"
    return "⚪ Campur", "Ramai, tapi arahnya tidak jelas"


def pasang_tautan():
    """Taruh link ke halaman ini di bawah judul index.html (sama seperti rekam.py dan pola.py)."""
    jalur = "docs/index.html"
    try:
        with open(jalur, encoding="utf-8") as fh:
            isi = fh.read()
    except FileNotFoundError:
        return
    if "aktivitas.html" in isi:
        return
    isi = isi.replace("</h1>", "</h1><p><a href='aktivitas.html'>🔎 Lihat aktivitas tak biasa →</a></p>", 1)
    with open(jalur, "w", encoding="utf-8") as fh:
        fh.write(isi)


def main():
    tiker = [k + ".JK" for k in KODE]
    harian = yf.download(tiker, period="3mo", interval="1d", group_by="ticker",
                         auto_adjust=False, threads=True, progress=False)

    hasil = []
    for kode in KODE:
        df = ambil(harian, kode + ".JK")
        if df is None:
            continue
        df = df.dropna(subset=["Close", "Volume"])
        if len(df) < 21:
            continue
        h, kemarin = df.iloc[-1], df.iloc[-2]
        rata20 = df["Volume"].iloc[-21:-1].mean()
        if rata20 <= 0:
            continue
        rasio = h["Volume"] / rata20
        nilai = h["Close"] * h["Volume"]
        if rasio < MIN_RASIO or nilai < MIN_NILAI:
            continue
        rentang = h["High"] - h["Low"]
        posisi = (h["Close"] - h["Low"]) / rentang if rentang > 0 else 0.5
        ubah = h["Close"] / kemarin["Close"] - 1
        tanda, arti = label(rasio, posisi, ubah)
        hasil.append(dict(kode=kode, tanggal=df.index[-1].date(), harga=h["Close"],
                          ubah=ubah, rasio=rasio, lot=h["Volume"] / 100, nilai=nilai,
                          posisi=posisi, tanda=tanda, arti=arti,
                          beli=None, puncak="-", akhir=None))

    # Rincian per 5 menit, cuma untuk saham yang lolos saringan
    if hasil:
        intra = yf.download([r["kode"] + ".JK" for r in hasil], period="5d",
                            interval="5m", group_by="ticker", auto_adjust=False,
                            threads=True, progress=False)
        for r in hasil:
            df = ambil(intra, r["kode"] + ".JK")
            if df is None or df.empty:
                continue
            df = df.dropna(subset=["Close", "Volume"])
            if df.index.tz is not None:
                df = df.tz_convert(WIB)
            df = df[df.index.date == df.index[-1].date()]
            total = df["Volume"].sum()
            if total <= 0:
                continue
            naik = df.loc[df["Close"] > df["Open"], "Volume"].sum()
            turun = df.loc[df["Close"] < df["Open"], "Volume"].sum()
            if naik + turun > 0:
                r["beli"] = naik / (naik + turun)
            per_jam = df["Volume"].groupby(df.index.hour).sum()
            r["puncak"] = f"{int(per_jam.idxmax()):02d}:00"
            batas = df.index[-1] - pd.Timedelta(minutes=30)
            r["akhir"] = df.loc[df.index > batas, "Volume"].sum() / total

    hasil.sort(key=lambda r: r["rasio"], reverse=True)
    tanggal = hasil[0]["tanggal"].strftime("%d %b %Y") if hasil else "-"
    dibuat = dt.datetime.now(WIB).strftime("%d %b %Y %H:%M WIB")

    baris = []
    for r in hasil:
        beli = f"{r['beli']:.0%}" if r["beli"] is not None else "-"
        akhir = f"{r['akhir']:.0%}" if r["akhir"] is not None else "-"
        baris.append(
            f"<tr><td><a href='index.html#{r['kode']}'><b>{r['kode']}</b></a></td>"
            f"<td title='{r['arti']}'>{r['tanda']}</td>"
            f"<td>{rp(r['harga'])}</td><td>{r['ubah']:+.1%}</td>"
            f"<td>{r['rasio']:.1f}x</td><td>{rp(r['lot'])}</td>"
            f"<td>{rp(r['nilai'] / 1e9)} M</td><td>{r['posisi']:.0%}</td>"
            f"<td>{beli}</td><td>{r['puncak']}</td><td>{akhir}</td>"
            f"<td><a href='https://www.tradingview.com/chart/?symbol=IDX:{r['kode']}'"
            f" target='_blank'>grafik ↗</a></td></tr>")
    isi = "\n".join(baris) or "<tr><td colspan='12'>Tidak ada saham yang lolos saringan.</td></tr>"

    halaman = f"""<!doctype html>
<html lang="id"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Aktivitas Tak Biasa</title>
<style>
body{{font-family:system-ui,sans-serif;max-width:1100px;margin:auto;padding:16px;line-height:1.5}}
.wrap{{overflow-x:auto}} table{{border-collapse:collapse;width:100%;font-size:14px}}
th,td{{padding:6px 8px;border-bottom:1px solid #8884;text-align:right;white-space:nowrap}}
th:first-child,td:first-child,th:nth-child(2),td:nth-child(2){{text-align:left}}
small{{opacity:.7}}
</style></head><body>
<h1>🔎 Aktivitas Tak Biasa</h1>
<p><a href="index.html">← Ringkasan harian</a></p>
<p>Data bursa per {tanggal} · diperbarui {dibuat} · {len(hasil)} saham dengan volume
minimal {MIN_RASIO:.0f}x rata-rata 20 hari dan nilai transaksi minimal Rp {rp(MIN_NILAI / 1e9)} miliar.</p>
<div class="wrap"><table>
<tr><th>Kode</th><th>Tanda</th><th>Harga</th><th>Ubah</th><th>Volume</th><th>Lot</th>
<th>Nilai (Rp)</th><th>Posisi tutup</th><th>Tekanan beli</th><th>Jam teramai</th>
<th>30 mnt akhir</th><th></th></tr>
{isi}
</table></div>
<p><small><b>Cara baca.</b> Volume = berapa kali rata-rata 20 hari. Posisi tutup = letak harga
penutupan di rentang hari itu (100% = di harga tertinggi). Tekanan beli = porsi volume yang
terjadi saat harga naik per 5 menit, ini perkiraan, bukan data pembeli sebenarnya.
30 mnt akhir = porsi volume di 30 menit terakhir. Halaman ini menunjukkan jejak transaksi
besar, bukan siapa pelakunya, dan bukan rekomendasi beli atau jual.</small></p>
</body></html>"""

    with open("docs/aktivitas.html", "w", encoding="utf-8") as f:
        f.write(halaman)
    pasang_tautan()
    print(f"aktivitas.html dibuat, {len(hasil)} saham.")


if __name__ == "__main__":
    main()
