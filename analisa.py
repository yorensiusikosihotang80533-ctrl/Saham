import html, json, os, sys, time
from datetime import datetime, timezone, timedelta
import numpy as np, pandas as pd
import yfinance as yf

# ================= PENGATURAN (boleh diubah) =================
MODAL = 10_000_000   # angka awal di kotak modal (bisa diganti langsung di halaman)
RISIKO = 1           # angka awal maksimal rugi per transaksi, % dari modal
MIN_LIKUID = 5       # minimal nilai transaksi harian, miliar rupiah
JUMLAH_TOP = 5       # berapa saham yang ditampilin di bagian "layak beli"
MACD_MIN_SKOR = 50   # MACD ditampilin buat saham yang skornya di atas angka ini
MACD_BARU = 3        # cross disebut "baru" kalau terjadi dalam sekian hari bursa terakhir
AREA_HARI = 250      # area demand/supply dicari dari sekian hari bursa terakhir
AREA_JENDELA = 5     # titik balik = harga terendah/tertinggi dalam 5 hari sebelum dan sesudahnya
AREA_MIN_SENTUH = 2  # area yang disentuh kurang dari ini ditandai lemah
AREA_BUFFER = 0.5    # stop loss ditaruh 0,5x gerak harian di bawah area demand
TARGET_MAKS_ATR = 6  # target paling jauh 6x gerak harian dari harga masuk
RR_MIN = 1.5         # untung banding rugi di bawah ini dianggap kurang layak, dan gak boleh dapat label "Layak beli"
TARGET_MIN_ATR = 1   # target minimal sekian x gerak harian di atas harga masuk (area supply yang lebih dekat dilewati)
PBV_MAKS = 50        # PBV di atas ini dianggap data rusak (biasanya laporan dalam dolar)
GRAFIK_HARI = 250    # berapa hari bursa yang disimpan buat grafik
BIAYA = 0.002        # perkiraan fee + selisih harga tiap transaksi (0,2%)
STOP_ATR = 2         # cadangan kalau area demand gak ketemu: stop = harga - 2x gerak harian
TARGET_ATR = 3       # cadangan kalau area supply gak ketemu: target = harga + 3x gerak harian
VOLUME_RAMAI = 1.5   # volume disebut ramai kalau 1,5x rata-rata 20 hari
VOL_STABIL = 0.40    # volatilitas setahun di bawah 40% (dan transaksinya besar) = karakter "stabil"
VOL_LIAR = 0.65      # volatilitas setahun di atas 65% = karakter "volatil"
LIKUID_STABIL = 20   # saham "stabil" minimal nilai transaksi harian segini, miliar rupiah
BOBOT_TEK_MAKS = 0.8 # porsi teknikal paling besar, biar fundamental tetap kepakai
# =============================================================

# ================= KELOMPOK SAHAM (boleh diubah) =================
# Kelompok ditulis di saham.txt pakai baris [nama]. Tiap kelompok punya rumus fundamental sendiri.
# Aturan metrik: ("rendah", [(batas, nilai), ...], sisa) = makin kecil makin bagus, nilai dipakai kalau angka < batas.
#                ("tinggi", [(batas, nilai), ...], sisa) = makin besar makin bagus, nilai dipakai kalau angka > batas.
#                None = metrik ini gak dipakai buat kelompok itu.
# bobot_fun = porsi fundamental di skor akhir (sisanya teknikal). berat = metrik yang dihitung lebih dari sekali.
# gaya = strategi teknikal tambahan: "balik" (beli pas turun, cocok buat saham kalem), "tren" (ikut arus, cocok buat saham yang geraknya panjang).
_PER = ("rendah", [(10, 100), (15, 75), (25, 50)], 25)
_PBV = ("rendah", [(1, 100), (2, 75), (4, 50)], 25)
_ROE = ("tinggi", [(0.20, 100), (0.15, 80), (0.10, 60), (0.05, 40)], 20)
_DER = ("rendah", [(50, 100), (100, 70), (200, 40)], 20)
_DIV = ("tinggi", [(0.05, 100), (0.03, 75), (0.01, 50)], 30)
_GRW = ("tinggi", [(0.15, 100), (0.05, 70), (0, 50)], 20)
KELOMPOK = {
    "umum": {"nama": "Umum", "bobot_fun": 0.5, "gaya": None,
             "PER": _PER, "PBV": _PBV, "ROE": _ROE, "DER": _DER, "Dividen": _DIV, "Growth": _GRW,
             "catatan": "Rumus standar."},
    "bank": {"nama": "Bank", "bobot_fun": 0.6, "gaya": "balik",
             "PER": ("rendah", [(8, 100), (12, 75), (18, 50)], 25),
             "PBV": ("rendah", [(1, 100), (1.8, 80), (3, 55)], 30),
             "ROE": ("tinggi", [(0.18, 100), (0.15, 80), (0.12, 60), (0.08, 40)], 15),
             "DER": None, "Dividen": ("tinggi", [(0.05, 100), (0.03, 75), (0.015, 50)], 30), "Growth": ("tinggi", [(0.12, 100), (0.05, 70), (0, 50)], 20),
             "berat": {"ROE": 2, "PBV": 1.5},
             "catatan": "Bank dinilai dari ROE dan PBV. Utang (DER) gak dipakai karena simpanan nasabah memang dicatat sebagai utang."},
    "komoditas": {"nama": "Komoditas", "bobot_fun": 0.4, "gaya": "tren",
                  "PER": ("rendah", [(8, 80), (15, 60), (25, 40)], 20), "PER_puncak": 5,
                  "PBV": _PBV, "ROE": _ROE, "DER": _DER, "Dividen": _DIV, "Growth": None,
                  "berat": {"DER": 1.5},
                  "catatan": "Laba ikut naik-turun harga komoditas. PER yang kelewat rendah bisa tanda laba lagi di puncak, jadi gak dikasih nilai penuh. Pertumbuhan laba gak dipakai."},
    "konsumer": {"nama": "Konsumer", "bobot_fun": 0.55, "gaya": "balik",
                 "PER": ("rendah", [(15, 100), (20, 75), (30, 50)], 25),
                 "PBV": ("rendah", [(2, 100), (4, 75), (8, 50)], 25),
                 "ROE": _ROE, "DER": _DER, "Dividen": ("tinggi", [(0.04, 100), (0.025, 75), (0.01, 50)], 30), "Growth": _GRW,
                 "berat": {"ROE": 1.5},
                 "catatan": "Saham defensif wajar dihargai lebih mahal, jadi batas PER dan PBV lebih longgar. ROE dikasih bobot lebih."},
    "properti": {"nama": "Properti", "bobot_fun": 0.5, "gaya": None,
                 "PER": ("rendah", [(8, 100), (12, 75), (20, 50)], 25),
                 "PBV": ("rendah", [(0.6, 100), (1, 75), (1.5, 50)], 25),
                 "ROE": ("tinggi", [(0.12, 100), (0.08, 75), (0.05, 50)], 25),
                 "DER": ("rendah", [(40, 100), (80, 70), (150, 40)], 20), "Dividen": _DIV, "Growth": _GRW,
                 "berat": {"PBV": 2},
                 "catatan": "Properti biasanya diperdagangkan di bawah nilai buku, jadi PBV jadi patokan utama dan batasnya lebih ketat."},
    "infra": {"nama": "Infrastruktur & telko", "bobot_fun": 0.5, "gaya": "balik",
              "PER": ("rendah", [(12, 100), (18, 75), (25, 50)], 25),
              "PBV": ("rendah", [(1.5, 100), (2.5, 75), (4, 50)], 25),
              "ROE": ("tinggi", [(0.15, 100), (0.10, 75), (0.06, 50)], 25),
              "DER": ("rendah", [(100, 100), (200, 70), (300, 40)], 20), "Dividen": _DIV, "Growth": _GRW,
              "catatan": "Bisnis padat modal, utang besar itu wajar. Batas DER lebih longgar."},
    "siklikal": {"nama": "Siklikal", "bobot_fun": 0.45, "gaya": None,
                 "PER": _PER, "PBV": _PBV, "ROE": _ROE, "DER": _DER, "Dividen": _DIV, "Growth": _GRW,
                 "catatan": "Rumus standar, teknikal sedikit lebih berat karena ikut siklus ekonomi."},
    "teknologi": {"nama": "Teknologi & media", "bobot_fun": 0.3, "gaya": "tren",
                  "PER": None, "PBV": _PBV, "ROE": ("tinggi", [(0.10, 100), (0.05, 70), (0, 45)], 15),
                  "DER": _DER, "Dividen": None, "Growth": ("tinggi", [(0.20, 100), (0.10, 75), (0, 50)], 20),
                  "berat": {"Growth": 1.5},
                  "catatan": "Banyak yang belum untung atau gak bagi dividen, jadi PER dan dividen gak dipakai. Pertumbuhan dikasih bobot lebih."},
    "konglo": {"nama": "Konglo / valuasi tinggi", "bobot_fun": 0.25, "gaya": "tren", "min_metrik": 2,
               "PER": None, "PBV": None, "ROE": _ROE, "DER": ("rendah", [(100, 100), (200, 60), (300, 30)], 15),
               "Dividen": None, "Growth": _GRW,
               "catatan": "PER dan PBV-nya jauh di atas pasar, jadi angka itu gak dipakai. Skor lebih banyak dari teknikal."},
}
# Karakter dihitung otomatis dari volatilitas harga. Nentuin jarak stop loss/target dan geser bobot teknikal.
KARAKTER = {
    "stabil": {"nama": "Stabil", "stop_atr": 1.5, "target_atr": 2.5, "buffer": 0.5, "target_maks": 5,
               "geser_tek": -0.05, "gaya": "balik"},
    "normal": {"nama": "Normal", "stop_atr": STOP_ATR, "target_atr": TARGET_ATR, "buffer": AREA_BUFFER,
               "target_maks": TARGET_MAKS_ATR, "geser_tek": 0.0, "gaya": None},
    "volatil": {"nama": "Volatil", "stop_atr": 2.5, "target_atr": 4, "buffer": 1.0, "target_maks": 8,
                "geser_tek": 0.05, "gaya": "tren"},
}
VAL_MURAH = 0.75     # valuasi di bawah 0,75x median pembanding = murah (catatan aja, gak ngubah skor)
VAL_MAHAL = 1.33     # valuasi di atas 1,33x median pembanding = mahal
VAL_MIN_PEMBANDING = 4   # kalau pembanding sekelompok kurang dari ini, dibanding ke semua saham di daftar
VAL_ANALIS_MIN = 3   # target analis baru dipakai kalau minimal 3 analis
VAL_ANALIS_SELISIH = 0.15  # target analis 15 poin % di atas rata-rata daftar = murah, 15 poin di bawahnya = mahal
VAL_ANALIS_BASI = 1.0    # target analis lebih dari +100% dari harga dianggap basi, gak dipakai
VAL_PER_MIN = 3      # PER di bawah ini biasanya karena laba sekali dapat, jadi pakai P/S
PS_MAKS = 100        # P/S di atas ini dianggap data rusak
MATA_UANG = "IDR"    # laporan keuangan dalam mata uang lain = P/S dan PBV dari Yahoo gak bisa dipercaya
# =============================================================

LABEL = ["🟢 Layak beli", "🟡 Pantau / cicil", "⚪ Tunggu", "🔴 Hindari dulu", "⚫ Kurang likuid"]
TEKS_MACD = {"baru-naik": "▲ Baru naik", "naik": "▲ Naik", "baru-turun": "▼ Baru turun", "turun": "▼ Turun"}
TEKS_AREA = {"di": "✅ Di area beli", "dekat": "🟡 Dekat area beli", "jauh": "⏳ Jauh, tunggu turun",
             "": "Area demand gak ketemu"}
DIV_CURIGA = 0.08     # dividend yield di atas ini ditandai (sering dividen sekali bayar, bukan yang rutin)
TEKS_UJI = {"lulus": "LULUS", "tipis": "LULUS TIPIS, kalah jauh dari beli-diamkan",
            "gagal": "GAGAL, sinyalnya kurang bisa dipercaya"}
BOBOT_UJI = {"lulus": 1.0, "tipis": 0.7, "gagal": 0.4}
SIMPANAN_FUN = {}

# ---------- AMBIL DATA ----------
def ambil_harga(kode):
    """Harga asli (belum disesuaiin dividen) plus kolom Adj Close dan Dividends."""
    for _ in range(3):
        try:
            df = yf.Ticker(kode + ".JK").history(period="5y", auto_adjust=False)
            if df is not None and len(df) >= 300:
                df = df.copy()
                df.index = pd.to_datetime(df.index).tz_localize(None)
                if "Adj Close" not in df.columns:
                    df["Adj Close"] = df["Close"]
                if "Dividends" not in df.columns:
                    df["Dividends"] = 0.0
                df = df[["Open", "High", "Low", "Close", "Adj Close", "Volume", "Dividends"]]
                df = df.dropna(subset=["Open", "High", "Low", "Close"]).copy()
                df["Adj Close"] = df["Adj Close"].fillna(df["Close"])
                df["Dividends"] = df["Dividends"].fillna(0.0)
                if len(df) >= 300:
                    return df
        except Exception:
            pass
        time.sleep(3)
    return None

def versi_disesuaikan(df):
    """Harga yang sudah disesuaiin dividen, khusus buat nguji strategi dan ngukur tren."""
    f = df["Adj Close"] / df["Close"]
    return pd.DataFrame({"High": df["High"] * f, "Low": df["Low"] * f,
                         "Close": df["Adj Close"], "Volume": df["Volume"]})

def hitung_dividen(df, harga):
    batas = df.index[-1] - pd.Timedelta(days=365)
    total_div = float(df["Dividends"][df.index > batas].sum())
    return total_div / harga if harga > 0 else None

def ambil_fundamental(kode):
    try:
        info = yf.Ticker(kode + ".JK").info or {}
    except Exception:
        info = {}
    def angka(k):
        v = info.get(k)
        return float(v) if isinstance(v, (int, float)) and np.isfinite(v) else None
    f = {"nama": info.get("shortName"), "sektor": info.get("sector"),
         "PER": angka("trailingPE"), "PBV": angka("priceToBook"),
         "ROE": angka("returnOnEquity"), "DER": angka("debtToEquity"),
         "Dividen": None, "Growth": angka("earningsGrowth"),
         "PS": angka("priceToSalesTrailing12Months"), "Target": angka("targetMeanPrice"),
         "Analis": angka("numberOfAnalystOpinions"), "Laporan": info.get("financialCurrency")}
    lama = SIMPANAN_FUN.get(kode, {})
    for k in f:
        if f[k] is None and lama.get(k) is not None:
            f[k] = lama[k]
    if f["PBV"] is not None and (f["PBV"] <= 0 or f["PBV"] > PBV_MAKS):
        f["PBV"] = None
    if f["PER"] is not None and abs(f["PER"]) > 1000:
        f["PER"] = None
    if f["PS"] is not None and (f["PS"] <= 0 or f["PS"] > PS_MAKS):
        f["PS"] = None
    SIMPANAN_FUN[kode] = dict(f)
    f["nama"] = f["nama"] or kode
    f["sektor"] = f["sektor"] or "Lainnya"
    return f

def cek_ihsg():
    try:
        c = yf.Ticker("^JKSE").history(period="2y")["Close"]
        if len(c) < 200:
            return None
        return bool(c.iloc[-1] > c.rolling(200).mean().iloc[-1])
    except Exception:
        return None

def baca_daftar():
    """Daftar kode dari saham.txt, plus kelompok tiap kode (dari baris [nama])."""
    kode, kelompok, sekarang = [], {}, "umum"
    with open("saham.txt", encoding="utf-8") as fh:
        for baris in fh:
            baris = baris.split("#")[0].strip()
            if baris.startswith("[") and baris.endswith("]"):
                sekarang = baris[1:-1].strip().lower()
                if sekarang not in KELOMPOK:
                    print(f"Kelompok [{sekarang}] gak dikenal, dianggap umum")
                    sekarang = "umum"
                continue
            for k in baris.replace(";", ",").replace(" ", ",").split(","):
                k = k.strip().upper().replace(".JK", "")
                if k and k not in kode:
                    kode.append(k)
                    kelompok[k] = sekarang
    return kode, kelompok

def cari_karakter(dfa, nilai_harian):
    """Stabil / normal / volatil, dari volatilitas harian setahun terakhir."""
    r = dfa["Close"].pct_change().iloc[-250:].dropna()
    vol = float(r.std() * np.sqrt(252)) if len(r) > 20 else 0.0
    if vol >= VOL_LIAR:
        return "volatil", vol
    if vol < VOL_STABIL and nilai_harian >= LIKUID_STABIL * 1e9:
        return "stabil", vol
    return "normal", vol

# ---------- INDIKATOR ----------
def rsi(c, n=14):
    d = c.diff()
    naik = d.clip(lower=0).ewm(alpha=1/n, adjust=False).mean()
    turun = (-d.clip(upper=0)).ewm(alpha=1/n, adjust=False).mean()
    return 100 - 100 / (1 + naik / turun.replace(0, np.nan))

def atr(df, n=14):
    c0 = df["Close"].shift(1)
    tr = pd.concat([df["High"] - df["Low"], (df["High"] - c0).abs(), (df["Low"] - c0).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1/n, adjust=False).mean()

def info_volume(df):
    v, c = df["Volume"], df["Close"]
    rata = v.rolling(20).mean().iloc[-1]
    rasio = float(v.iloc[-1] / rata) if rata > 0 else 0.0
    obv = (np.sign(c.diff()).fillna(0) * v).cumsum()
    akumulasi = bool(obv.iloc[-1] > obv.rolling(20).mean().iloc[-1])
    nilai_harian = float((c * v).rolling(20).mean().iloc[-1])
    return rasio, akumulasi, nilai_harian

def info_macd(c):
    """MACD standar 12/26/9."""
    garis = c.ewm(span=12, adjust=False).mean() - c.ewm(span=26, adjust=False).mean()
    sinyal = garis.ewm(span=9, adjust=False).mean()
    hist = garis - sinyal
    di_atas = hist > 0
    ganti = np.flatnonzero((di_atas != di_atas.shift(1)).to_numpy())
    hari = len(hist) - 1 - int(ganti[-1]) if len(ganti) else 999
    naik = bool(di_atas.iloc[-1])
    status = ("baru-" if hari <= MACD_BARU else "") + ("naik" if naik else "turun")
    return {"garis": garis, "sinyal": sinyal, "hist": hist, "status": status, "hari": hari,
            "menguat": bool(hist.iloc[-1] > hist.iloc[-2]), "atas_nol": bool(garis.iloc[-1] > 0)}

# ---------- AREA DEMAND DAN SUPPLY ----------
def fraksi(h):
    return 1 if h < 200 else 2 if h < 500 else 5 if h < 2000 else 10 if h < 5000 else 25

def bulatkan(h):
    f = fraksi(h)
    return int(max(h, 1) // f * f)

def titik_balik(seri, cari_terendah):
    w = 2 * AREA_JENDELA + 1
    batas = seri.rolling(w, center=True).min() if cari_terendah else seri.rolling(w, center=True).max()
    out, terakhir = [], -999
    for i in np.flatnonzero((seri == batas).to_numpy()):
        if i - terakhir > AREA_JENDELA:
            out.append((float(seri.iloc[i]), int(i)))
        terakhir = i
    return out

def cari_area(df, harga, a):
    """Kelompokin titik balik harga yang berdekatan jadi area."""
    d = df.iloc[-AREA_HARI:]
    titik = sorted(titik_balik(d["Low"], True) + titik_balik(d["High"], False))
    lebar = max(a, harga * 0.015)
    grup_semua, grup = [], []
    for p, i in titik:
        if grup and p - grup[0][0] > lebar:
            grup_semua.append(grup)
            grup = []
        grup.append((p, i))
    if grup:
        grup_semua.append(grup)
    area = []
    for g in grup_semua:
        area.append({"bawah": min(p for p, _ in g) - 0.25 * a, "atas": max(p for p, _ in g) + 0.25 * a,
                     "sentuh": len(g), "lalu": len(d) - 1 - max(i for _, i in g)})
    return area

def bikin_rencana(df, harga, a, k=None):
    """k = pengaturan karakter (stop/target). Kosong = karakter normal."""
    k = k or KARAKTER["normal"]
    area = cari_area(df, harga, a)
    calon_d = [z for z in area if z["bawah"] <= harga]
    demand = max(calon_d, key=lambda z: z["atas"]) if calon_d else None
    lantai = max(harga, demand["atas"]) if demand else harga
    calon_s = [z for z in area if z["bawah"] > lantai]
    supply = min(calon_s, key=lambda z: z["bawah"]) if calon_s else None

    if demand:
        beli_bawah, beli_atas = bulatkan(demand["bawah"]), bulatkan(demand["atas"])
        stop = bulatkan(demand["bawah"] - k["buffer"] * a)
        masuk = min(harga, float(beli_atas))
        posisi = "di" if harga <= beli_atas else "dekat" if harga <= beli_atas + a else "jauh"
    else:
        beli_bawah = beli_atas = bulatkan(harga)
        stop, masuk, posisi = bulatkan(harga - k["stop_atr"] * a), harga, ""
    if stop >= masuk:
        stop = bulatkan(masuk - k["stop_atr"] * a)

    # Target = area supply pertama yang cukup jauh. Area yang nempel di atas harga masuk dilewati
    # (dicatat sebagai "hambatan"), biar target gak cuma beberapa tick dan untung banding rugi gak jeblok.
    jarak_min = max(a * TARGET_MIN_ATR, RR_MIN * (masuk - stop))
    calon_t = [z for z in calon_s if z["bawah"] >= masuk + jarak_min]
    supply_target = min(calon_t, key=lambda z: z["bawah"]) if calon_t else None
    hambatan = supply if supply is not None and supply is not supply_target else None

    batas_target = masuk + k["target_maks"] * a
    if supply_target and supply_target["bawah"] <= batas_target:
        target, asal = bulatkan(supply_target["bawah"]), "supply"
    elif supply_target:
        target, asal = bulatkan(batas_target), "dibatasi"
    else:
        target, asal = bulatkan(min(masuk + max(k["target_atr"] * a, jarak_min), batas_target)), "atr"
    if target <= masuk:
        target = bulatkan(masuk) + fraksi(masuk)
    rr = (target - masuk) / (masuk - stop) if masuk > stop else 0.0
    return {"demand": demand, "supply": supply, "supply_target": supply_target, "hambatan": hambatan,
            "beli_bawah": beli_bawah, "beli_atas": beli_atas,
            "masuk": float(masuk), "stop": stop, "target": target, "asal_target": asal,
            "rr": float(max(rr, 0)), "posisi_area": posisi,
            "potensi": float(max((target - masuk) / masuk, 0))}

def hitung_lot(masuk, stop):
    rugi_per_lot = (masuk - stop) * 100
    if rugi_per_lot <= 0:
        return 0
    return int(max(0, min(MODAL * RISIKO / 100 // rugi_per_lot, MODAL // (masuk * 100))))

# ---------- STRATEGI YANG DIUJI ----------
def posisi_dari_sinyal(masuk, keluar):
    s = pd.Series(np.nan, index=masuk.index)
    s[masuk] = 1.0
    s[keluar] = 0.0
    return s.ffill().fillna(0.0)

def kandidat(df, gaya=()):
    """13 strategi dasar, plus strategi tambahan sesuai gaya kelompok/karakter saham."""
    c, h, l, v = df["Close"], df["High"], df["Low"], df["Volume"]
    out = dasar(c, h, l, v)
    ma200 = c.rolling(200).mean()
    if "balik" in gaya:
        ma20, sd20 = c.rolling(20).mean(), c.rolling(20).std()
        out.append(("Pantul Bollinger 20 (beli di bawah pita, jual di MA20)",
                    posisi_dari_sinyal(c < ma20 - 2 * sd20, c > ma20)))
        r2 = rsi(c, 2)
        out.append(("RSI 2 hari <10 di atas MA200, jual >70",
                    posisi_dari_sinyal((r2 < 10) & (c > ma200), (r2 > 70) | (c < ma200))))
    if "tren" in gaya:
        out.append(("Tren MA20>MA50 dan di atas MA200",
                    ((c.rolling(20).mean() > c.rolling(50).mean()) & (c > ma200)).astype(float)))
        out.append(("Momentum 3 bulan positif dan di atas MA50",
                    ((c > c.shift(63)) & (c > c.rolling(50).mean())).astype(float)))
    return out

def dasar(c, h, l, v):
    out = []
    for f, s in [(5, 20), (10, 30), (10, 50), (20, 50), (20, 100), (50, 200)]:
        out.append((f"MA cross {f}/{s}", (c.rolling(f).mean() > c.rolling(s).mean()).astype(float)))
    r = rsi(c)
    for lo, hi in [(30, 70), (25, 65), (35, 65)]:
        out.append((f"RSI beli <{lo}, jual >{hi}", posisi_dari_sinyal(r < lo, r > hi)))
    ramai = v > VOLUME_RAMAI * v.rolling(20).mean()
    for n, m in [(20, 10), (55, 20)]:
        tembus = c > h.rolling(n).max().shift(1)
        jebol = c < l.rolling(m).min().shift(1)
        out.append((f"Breakout {n} hari", posisi_dari_sinyal(tembus, jebol)))
        out.append((f"Breakout {n} hari + volume", posisi_dari_sinyal(tembus & ramai, jebol)))
    return out

# ---------- BAGIAN "BELAJAR SENDIRI": GABUNGAN SEMUA STRATEGI ----------
def hasil_harian(c, pos):
    p = pos.shift(1).fillna(0)
    return p * c.pct_change().fillna(0) - p.diff().abs().fillna(0) * BIAYA

def sharpe(r):
    return 0.0 if r.std() == 0 else float(r.mean() / r.std() * np.sqrt(252))

def total(r):
    return float((1 + r).prod() - 1)

def belajar(df, gaya=()):
    """Bobot tiap strategi dari data belajar (70% awal), lalu gabungannya diuji di 30% akhir."""
    c = df["Close"]
    batas = int(len(df) * 0.7)
    tabel, daftar_pos = [], []
    for nama, pos in kandidat(df, gaya):
        r = hasil_harian(c, pos)
        tabel.append({"nama": nama, "sharpe_latih": sharpe(r.iloc[:batas]),
                      "ret_uji": total(r.iloc[batas:]), "posisi": int(pos.iloc[-1])})
        daftar_pos.append(pos)
    w = np.array([max(t["sharpe_latih"], 0.0) for t in tabel])
    if w.sum() <= 0:
        w = np.ones(len(tabel))
    w = w / w.sum()
    suara = pd.Series(0.0, index=c.index)
    for t, bobot, pos in zip(tabel, w, daftar_pos):
        t["bobot"] = float(bobot)
        suara = suara + bobot * (2 * pos - 1)        # +1 kalau strategi itu lagi beli, -1 kalau lagi di luar
    pos_gab = (suara > 0).astype(float)
    r = hasil_harian(c, pos_gab)
    m = {"pos": pos_gab, "suara": float(suara.iloc[-1]), "tabel": sorted(tabel, key=lambda t: t["bobot"], reverse=True),
         "jumlah_beli": sum(t["posisi"] for t in tabel), "jumlah": len(tabel),
         "ret_uji": total(r.iloc[batas:]), "sharpe_uji": sharpe(r.iloc[batas:]),
         "bh_uji": total(c.pct_change().fillna(0).iloc[batas:]), "mulai_uji": df.index[batas]}
    untung = m["ret_uji"] > 0 and m["sharpe_uji"] > 0
    if not untung:
        m["tingkat"] = "gagal"
    elif m["bh_uji"] > 0 and m["ret_uji"] < 0.5 * m["bh_uji"]:
        m["tingkat"] = "tipis"
    else:
        m["tingkat"] = "lulus"
    m["lulus"] = m["tingkat"] == "lulus"
    return m

# ---------- SKOR ----------
def skor_teknikal(df, m, akumulasi, ihsg_sehat):
    c = df["Close"]
    skor = 50 + 25 * m["suara"] * BOBOT_UJI[m["tingkat"]]
    skor += 12 if c.iloc[-1] > c.rolling(200).mean().iloc[-1] else -12
    skor += 8 if c.iloc[-1] > c.iloc[-63] else -8
    skor += 5 if akumulasi else -5
    if ihsg_sehat is False:
        skor -= 15
    return float(np.clip(skor, 0, 100))

def tangga(x, anak_tangga, sisa):
    for batas, nilai in anak_tangga:
        if x < batas:
            return nilai
    return sisa

def nilai_metrik(x, aturan):
    arah, anak_tangga, sisa = aturan
    if arah == "rendah":
        return tangga(x, anak_tangga, sisa)
    return tangga(-x, [(-b, n) for b, n in anak_tangga], sisa)

def skor_fundamental(f, kel=None):
    """Skor 0-100 pakai rumus kelompoknya. Butuh minimal 3 metrik (2 buat konglo)."""
    kel = kel or KELOMPOK["umum"]
    berat = kel.get("berat", {})
    nilai, bobot = [], []
    for nama in ("PER", "PBV", "ROE", "DER", "Dividen", "Growth"):
        aturan, x = kel.get(nama), f.get(nama)
        if aturan is None or x is None:
            continue
        if nama == "PER" and x <= 0:
            n = 0                                            # rugi
        elif nama == "PER" and x < kel.get("PER_puncak", 0):
            n = 50                                           # PER kelewat rendah di saham siklikal: laba mungkin lagi puncak
        else:
            n = nilai_metrik(x, aturan)
        nilai.append(n)
        bobot.append(berat.get(nama, 1))
    if len(nilai) < kel.get("min_metrik", 3):
        return None
    return float(np.average(nilai, weights=bobot))

# ---------- VALUASI (catatan aja, gak ngubah skor) ----------
TEKS_VALUASI = {"murah": "🟢 Murah", "wajar": "⚪ Wajar", "mahal": "🔴 Mahal", "campur": "🟡 Campur",
                "": "➖ Belum bisa dinilai"}

def kelipatan(f):
    """Rasio valuasi satu saham: PER (cuma kalau labanya positif dan masuk akal), P/S, PBV."""
    m = {}
    if f.get("PER") is not None and f["PER"] >= VAL_PER_MIN:
        m["PER"] = f["PER"]
    if f.get("Laporan") and f["Laporan"] != MATA_UANG:
        return m
    if f.get("PS") is not None:
        m["P/S"] = f["PS"]
    if f.get("PBV") is not None:
        m["PBV"] = f["PBV"]
    return m

def naik_analis(d):
    """Jarak harga ke target rata-rata analis, None kalau analisnya kurang atau targetnya basi."""
    t, n = d["f"].get("Target"), d["f"].get("Analis")
    if not (t and n and n >= VAL_ANALIS_MIN):
        return None
    naik = t / d["harga"] - 1
    return naik if naik <= VAL_ANALIS_BASI else None

def nilai_valuasi(hasil, grup, nama_grup):
    """Isi d["val"] tiap saham: murah / wajar / mahal / campur, plus alasannya.
    grup(d) = kunci pembanding, nama_grup(d) = namanya buat ditampilin."""
    for d in hasil:
        d["_kl"] = kelipatan(d["f"])
    semua_naik = [x for x in (naik_analis(d) for d in hasil) if x is not None]
    rata_naik = float(np.median(semua_naik)) if len(semua_naik) >= VAL_MIN_PEMBANDING else None
    def pembanding(d, metrik):
        teman = [x["_kl"][metrik] for x in hasil if x is not d and grup(x) == grup(d) and metrik in x["_kl"]]
        asal = nama_grup(d)
        if len(teman) < VAL_MIN_PEMBANDING:
            teman = [x["_kl"][metrik] for x in hasil if x is not d and metrik in x["_kl"]]
            asal = "semua saham di daftar"
        if len(teman) < VAL_MIN_PEMBANDING:
            return None, None
        return float(np.median(teman)), asal
    for d in hasil:
        f, alasan, rasio = d["f"], [], []
        # PER kalau labanya positif, P/S kalau belum. PBV selalu ikut kalau ada.
        dipakai = {k: v for k, v in d["_kl"].items() if k != "P/S" or "PER" not in d["_kl"]}
        for metrik, v in dipakai.items():
            med, asal = pembanding(d, metrik)
            if not med:
                continue
            r = v / med
            rasio.append(r)
            alasan.append(f"{metrik} {v:.1f} vs median {asal} {med:.1f} ({r:.2f}x)")
        if f.get("Laporan") and f["Laporan"] != MATA_UANG:
            alasan.append(f"Laporan keuangannya dalam {f['Laporan']}, jadi P/S dan PBV dari Yahoo gak dipakai (sering salah konversi)")
        if "P/S" in dipakai:
            alasan.append("PER kosong, minus, atau di bawah " + f"{VAL_PER_MIN:g}" +
                          " (laba belum positif atau laba sekali dapat), jadi pakai P/S = harga banding penjualan")
        arah_sektor = arah_analis = None
        if rasio:
            g = float(np.exp(np.mean(np.log(rasio))))
            arah_sektor = 1 if g < VAL_MURAH else -1 if g > VAL_MAHAL else 0
            alasan.insert(0, "Dibanding pembanding: " + {1: "lebih murah", 0: "sekitar rata-rata",
                                                          -1: "lebih mahal"}[arah_sektor] + f" ({g:.2f}x)")
        t, n = f.get("Target"), f.get("Analis")
        naik = naik_analis(d)
        if naik is not None and rata_naik is not None:
            arah_analis = (1 if naik >= rata_naik + VAL_ANALIS_SELISIH else
                           -1 if naik <= rata_naik - VAL_ANALIS_SELISIH else 0)
            alasan.append(f"Target rata-rata {n:.0f} analis {rp(t)} ({naik * 100:+.0f}% dari harga sekarang, "
                          f"rata-rata semua saham di daftar {rata_naik * 100:+.0f}%)")
        elif t and n and n >= VAL_ANALIS_MIN:
            alasan.append(f"Target analis {rp(t)} ({(t / d['harga'] - 1) * 100:+.0f}%) kemungkinan basi, "
                          "harga udah jauh berubah. Gak dipakai")
        elif t and n:
            alasan.append(f"Target analis gak dipakai, cuma {n:.0f} analis")
        arah = [x for x in (arah_sektor, arah_analis) if x is not None]
        if not arah:
            label_val = ""
        elif 1 in arah and -1 in arah:
            label_val = "campur"
        else:
            label_val = "murah" if sum(arah) > 0 else "mahal" if sum(arah) < 0 else "wajar"
        d["val"] = {"label": label_val, "alasan": alasan}

def label(skor):
    if skor >= 70: return LABEL[0]
    if skor >= 55: return LABEL[1]
    if skor >= 40: return LABEL[2]
    return LABEL[3]

# ---------- ANALISA SATU SAHAM ----------
def proses(kode, ihsg, kelompok="umum"):
    df = ambil_harga(kode)
    if df is None:
        return None
    dfa = versi_disesuaikan(df)
    harga = float(df["Close"].iloc[-1])
    rasio, akumulasi, nilai_harian = info_volume(df)
    kel = KELOMPOK.get(kelompok, KELOMPOK["umum"])
    karakter, vol = cari_karakter(dfa, nilai_harian)
    k = KARAKTER[karakter]
    gaya = tuple(dict.fromkeys(g for g in (kel["gaya"], k["gaya"]) if g))
    m, f = belajar(dfa, gaya), ambil_fundamental(kode)
    f["Dividen"] = hitung_dividen(df, harga)
    tek, fun = skor_teknikal(dfa, m, akumulasi, ihsg), skor_fundamental(f, kel)
    bobot_tek = float(np.clip(1 - kel["bobot_fun"] + k["geser_tek"], 0.2, BOBOT_TEK_MAKS))
    akhir = tek if fun is None else bobot_tek * tek + (1 - bobot_tek) * fun
    a = float(atr(df).iloc[-1])
    likuid = nilai_harian >= MIN_LIKUID * 1e9
    d = {"kode": kode, "df": df, "m": m, "f": f, "tek": tek, "fun": fun, "akhir": akhir,
         "kelompok": kelompok if kelompok in KELOMPOK else "umum", "kel": kel,
         "karakter": karakter, "k": k, "vol": vol, "bobot_tek": bobot_tek, "gaya": gaya,
         "rekom": label(akhir) if likuid else LABEL[4],
         "posisi": int(m["suara"] > 0), "harga": harga, "rasio": rasio, "akumulasi": akumulasi,
         "nilai_harian": nilai_harian, "likuid": likuid,
         "macd": info_macd(df["Close"]), "pakai_macd": round(akhir) > MACD_MIN_SKOR}
    d.update(bikin_rencana(df, harga, a, k))
    # Skor bagus tapi ujian gabungan GAGAL = sinyalnya gak bisa dipercaya, jangan dikasih label "Layak beli".
    if d["rekom"] == LABEL[0] and m["tingkat"] == "gagal":
        d["rekom"] = LABEL[1]
    # Untung banding rugi di bawah RR_MIN = rencana transaksinya gak sepadan, jangan dikasih label "Layak beli".
    d["turun_rr"] = d["rekom"] == LABEL[0] and d["rr"] < RR_MIN
    if d["turun_rr"]:
        d["rekom"] = LABEL[1]
    d["lot"] = hitung_lot(d["masuk"], d["stop"])
    return d

def cari_perubahan(hasil, pembanding):
    out = []
    for d in hasil:
        lama = pembanding.get(d["kode"])
        if not lama:
            continue
        if lama["posisi"] != d["posisi"]:
            out.append((d["kode"], "sinyal gabungan berubah jadi " + ("BELI" if d["posisi"] == 1 else "JUAL")))
        if lama["rekom"] != d["rekom"]:
            out.append((d["kode"], f"{lama['rekom']} → {d['rekom']} (skor {lama['skor']} → {round(d['akhir'])})"))
    return out

# ---------- DATA GRAFIK (ringkas, digambar di browser saat detail dibuka) ----------
def daftar(seri, digit=0):
    out = []
    for v in seri:
        if pd.isna(v):
            out.append(None)
        elif digit == 0:
            out.append(int(round(float(v))))
        else:
            out.append(round(float(v), digit))
    return out

def data_grafik(d):
    df, m = d["df"], d["m"]
    k = df.iloc[-GRAFIK_HARI:]
    c = df["Close"]
    ubah = m["pos"].diff().reindex(k.index).to_numpy()
    g = {"t": [x.strftime("%Y-%m-%d") for x in k.index],
         "o": daftar(k["Open"]), "h": daftar(k["High"]), "l": daftar(k["Low"]), "c": daftar(k["Close"]),
         "m50": daftar(c.rolling(50).mean().reindex(k.index), 1),
         "m200": daftar(c.rolling(200).mean().reindex(k.index), 1),
         "b": [int(i) for i in np.flatnonzero(ubah == 1)],
         "j": [int(i) for i in np.flatnonzero(ubah == -1)],
         "uji": m["mulai_uji"].strftime("%Y-%m-%d") if m["mulai_uji"] >= k.index[0] else None,
         "dm": [round(d["demand"]["bawah"], 1), round(d["demand"]["atas"], 1)] if d["demand"] else None,
         "sp": [round(d["supply"]["bawah"], 1), round(d["supply"]["atas"], 1)] if d["supply"] else None,
         "st": d["stop"], "tg": d["target"]}
    if d["pakai_macd"]:
        mc = d["macd"]
        g["mg"] = daftar(mc["garis"].iloc[-120:], 2)
        g["ms"] = daftar(mc["sinyal"].iloc[-120:], 2)
        g["mh"] = daftar(mc["hist"].iloc[-120:], 2)
    return g

# ---------- BIKIN HALAMAN ----------
def e(x):
    return html.escape(str(x))

def angka(x):
    return f"{x:,.0f}".replace(",", ".")

def rp(x):
    return "Rp " + angka(x)

def fmt(v, persen=False):
    if v is None: return "tidak ada data"
    return f"{v*100:.1f}%" if persen else f"{v:.2f}"

def fmt_der(v):
    return "tidak ada data" if v is None else f"{v / 100:.2f}x"

def data_lot(d):
    return f"data-harga='{d['masuk']:.2f}' data-stop='{d['stop']}'"

def teks_area_beli(d):
    if not d["demand"]:
        return "-"
    return f"{angka(d['beli_bawah'])} - {angka(d['beli_atas'])}"

def teks_macd_panjang(mc):
    arah = TEKS_MACD[mc["status"]]
    sejak = "hari ini" if mc["hari"] == 0 else f"{mc['hari']} hari bursa lalu"
    tenaga = "membesar (dorongan menguat)" if mc["menguat"] else "mengecil (dorongan melemah)"
    nol = "di atas garis nol (tren menengah naik)" if mc["atas_nol"] else "di bawah garis nol (tren menengah masih turun)"
    return f"MACD: <b>{arah}</b>, cross terakhir {sejak}. Histogram {tenaga}. Garis MACD {nol}."

def kekuatan(z):
    lemah = " (area lemah)" if z["sentuh"] < AREA_MIN_SENTUH else ""
    return f"disentuh {z['sentuh']} kali setahun terakhir, terakhir {z['lalu']} hari bursa lalu{lemah}"

def tabel_strategi(m):
    """Ringkasan suara berbobot + tabel strategi yang berpengaruh; yang bobotnya 0% dilipat."""
    beli = sum(t["bobot"] for t in m["tabel"] if t["posisi"] == 1) * 100
    luar = sum(t["bobot"] for t in m["tabel"] if t["posisi"] != 1) * 100
    kesimpulan = "condong BELI" if m["suara"] > 0 else "condong JUAL / di luar"

    def baris(t):
        return (f"<tr><td>{e(t['nama'])}</td><td>{t['sharpe_latih']:+.2f}</td><td>{t['bobot'] * 100:.0f}%</td>"
                f"<td>{t['ret_uji'] * 100:+.1f}%</td><td>{'Beli' if t['posisi'] == 1 else 'Di luar'}</td></tr>")

    kepala = ("<table class='kecil'><tr><th>Strategi</th><th>Skor latihan</th><th>Pengaruh</th>"
              "<th>Hasil periode uji</th><th>Sekarang</th></tr>")
    aktif = [t for t in m["tabel"] if t["bobot"] > 0]
    diabaikan = [t for t in m["tabel"] if t["bobot"] <= 0]
    b = [f"<p class='info'>Suara berbobot: <b>{beli:.0f}% beli</b> vs <b>{luar:.0f}% di luar</b> → <b>{kesimpulan}</b></p>",
         "<div class='geser'>", kepala, "".join(baris(t) for t in aktif), "</table></div>"]
    if diabaikan:
        b.append(f"<details><summary>{len(diabaikan)} strategi diabaikan (pengaruh 0%, skor latihannya nol atau negatif)</summary>"
                 f"<div class='geser'>{kepala}{''.join(baris(t) for t in diabaikan)}</table></div></details>")
    b.append("<p class='info'><b>Cara baca:</b> <i>Skor latihan</i> = seberapa konsisten strategi untung di 70% data awal. "
             "<i>Pengaruh</i> = besar suaranya, ditentukan dari skor latihan. <i>Hasil periode uji</i> = return di 30% data terakhir, "
             "yang tidak dipakai buat belajar. Suara dijumlahkan: kalau yang bilang beli lebih berat dari yang bilang di luar, sinyalnya beli. "
             "Jumlah strategi yang bilang beli (mis. 6/13) bisa beda dari hasil akhir karena suaranya berbobot.</p>")
    return "".join(b)

def blok_detail(d, ihsg):
    m, f = d["m"], d["f"]
    harga, masuk, stop, target = d["harga"], d["masuk"], d["stop"], d["target"]
    arah = "BELI" if d["posisi"] == 1 else "JUAL / DI LUAR"
    ujian = TEKS_UJI[m["tingkat"]]
    teks_fun = "tidak cukup data" if d["fun"] is None else f"{d['fun']:.0f}/100"
    teks_ihsg = {True: "sehat", False: "lemah (skor dipotong 15)", None: "data tidak tersedia"}[ihsg]
    teks_vol = "akumulasi" if d["akumulasi"] else "distribusi"
    teks_likuid = "cukup likuid" if d["likuid"] else "⚠️ KURANG LIKUID, bisa susah dijual"
    stop_pct = (stop / masuk - 1) * 100
    target_pct = (target / masuk - 1) * 100
    if d["demand"]:
        baris_beli = (f"Area beli (demand): <b>{rp(d['beli_bawah'])} sampai {rp(d['beli_atas'])}</b>, "
                      + kekuatan(d["demand"]))
        asal_stop = "sedikit di bawah area beli"
    else:
        baris_beli = "Area demand gak ketemu di bawah harga sekarang, jadi rencana dihitung dari harga sekarang pakai rumus ATR"
        asal_stop = "rumus ATR"
    st = d["supply_target"]
    if d["asal_target"] == "supply":
        asal_target = "batas bawah area supply, " + kekuatan(st)
    elif d["asal_target"] == "dibatasi":
        asal_target = (f"dibatasi {d['k']['target_maks']:g}x gerak harian, karena area supply berikutnya masih jauh "
                       f"(mulai {rp(bulatkan(st['bawah']))})")
    else:
        asal_target = "rumus ATR, karena gak ada area supply yang cukup jauh di atas harga"
    baris_hambatan = ""
    if d["hambatan"]:
        h = d["hambatan"]
        baris_hambatan = (f"<li>⚠️ Hambatan terdekat {rp(bulatkan(h['bawah']))} sampai {rp(bulatkan(h['atas']))} "
                          f"({(h['bawah'] / masuk - 1) * 100:+.1f}%), {kekuatan(h)}. Terlalu dekat buat dijadiin target, "
                          f"tapi harga bisa ketahan di sini.</li>")
    layak = "layak" if d["rr"] >= RR_MIN else f"kurang layak, di bawah {RR_MIN:g}"
    if d.get("turun_rr"):
        layak += ", jadi labelnya diturunin dari Layak beli"
    atribut = data_lot(d)
    wadah_macd = f"<div id='m-{d['kode']}'></div>" if d["pakai_macd"] else ""
    baris_macd = "<li>" + teks_macd_panjang(d["macd"]) + "</li>" if d["pakai_macd"] else ""
    strategi = tabel_strategi(m)
    kel, k = d["kel"], d["k"]
    teks_gaya = {"balik": "beli pas turun", "tren": "ikut tren"}
    tambahan = " + ".join(teks_gaya[g] for g in d["gaya"])
    teks_tambahan = f" Strategi tambahan: {tambahan}." if tambahan else ""
    baris_kelompok = (f"<p class='info'>Kelompok <b>{e(kel['nama'])}</b> · karakter <b>{k['nama']}</b> "
                      f"(naik-turun sekitar {d['vol'] * 100:.0f}% setahun) · bobot teknikal {d['bobot_tek'] * 100:.0f}% : "
                      f"fundamental {(1 - d['bobot_tek']) * 100:.0f}%. {e(kel['catatan'])}{teks_tambahan} "
                      f"Stop loss cadangan {k['stop_atr']:g}x gerak harian, target paling jauh {k['target_maks']:g}x.</p>")
    return f"""<details class="blok" id="{d['kode']}">
<summary><b>{d['kode']}</b> {e(f['nama'])} · {d['rekom']} · skor {d['akhir']:.0f}</summary>
<div id="g-{d['kode']}"></div>
{wadah_macd}
<button class="tv" type="button" data-kode="{d['kode']}">Tampilkan grafik TradingView</button><div></div>
<p class="info">Sektor: {e(f['sektor'])} · <a href="https://www.tradingview.com/chart/?symbol=IDX:{d['kode']}" target="_blank" rel="noopener">Buka di TradingView ↗</a> · <a href="https://stockbit.com/symbol/{d['kode']}" target="_blank" rel="noopener">Buka di Stockbit ↗</a></p>
{baris_kelompok}
<p><b>Rencana transaksi</b></p>
<ul>
<li>Harga sekarang {rp(harga)} · <b>{TEKS_AREA[d['posisi_area']]}</b></li>
<li>{baris_beli}</li>
<li>Stop loss <b>{rp(stop)}</b> ({stop_pct:+.1f}% dari harga masuk acuan {rp(masuk)}), {asal_stop}</li>
<li>Target <b>{rp(target)}</b> ({target_pct:+.1f}%), {asal_target}</li>
{baris_hambatan}
<li>Untung banding rugi: <b>{d['rr']:.1f} banding 1</b> ({layak})</li>
<li>Maksimal beli: <span data-mode='panjang' {atribut}>{d['lot']} lot</span></li>
</ul>
<p><b>Teknikal: {d['tek']:.0f}/100</b></p>
<ul>
<li>Suara gabungan {m['jumlah']} strategi: <b>{m['suara']:+.2f}</b> (skala -1 sampai +1), {m['jumlah_beli']} dari {m['jumlah']} strategi lagi posisi beli → <b>{arah}</b></li>
<li>Ujian gabungan sejak {m['mulai_uji']:%b %Y}: {m['ret_uji']*100:+.1f}% vs beli-diamkan {m['bh_uji']*100:+.1f}% → <b>{ujian}</b></li>
{baris_macd}
<li>Kondisi IHSG: {teks_ihsg}</li>
<li>Volume terakhir {d['rasio']:.1f}x rata-rata 20 hari, arah {teks_vol}</li>
<li>Nilai transaksi harian rata-rata {rp(d['nilai_harian'])} → {teks_likuid}</li>
</ul>
<p class="info">Rincian tiap strategi. Bobot suara dihitung dari nilai belajar, strategi yang nilai belajarnya negatif gak dapat suara.</p>
{strategi}
<p><b>Fundamental: {teks_fun}</b></p>
<ul>
<li>PER {fmt(f['PER'])} · PBV {fmt(f['PBV'])} · ROE {fmt(f['ROE'], True)}</li>
<li>Utang banding modal (DER) {fmt_der(f['DER'])} · Dividen setahun terakhir {fmt(f['Dividen'], True)}{' ⚠️ <small>tinggi, bisa jadi dividen sekali bayar. Cek riwayatnya</small>' if f['Dividen'] and f['Dividen'] > DIV_CURIGA else ''} · Pertumbuhan laba {fmt(f['Growth'], True)}</li>
</ul>
<p><b>Valuasi: {TEKS_VALUASI[d['val']['label']]}</b> <small>(catatan aja, gak ngubah skor)</small></p>
<ul>{''.join('<li>' + e(x) + '</li>' for x in d['val']['alasan']) or '<li>Data PER, PBV, P/S, dan target analis kosong</li>'}</ul>
</details>"""

CSS = """
body{font-family:system-ui,sans-serif;max-width:1100px;margin:0 auto;padding:16px;color:#1a1a1a;background:#fafafa;line-height:1.5}
h1{font-size:1.5rem;margin-bottom:0} h2{font-size:1.15rem;margin-top:32px;border-bottom:2px solid #ddd;padding-bottom:4px}
.info{color:#555;font-size:.9rem} .peringatan{background:#fff3cd;padding:8px 12px;border-radius:8px}
.modal-box{background:#eef5ff;border:1px solid #b9d3f5;border-radius:8px;padding:12px;margin:16px 0}
.modal-box label{display:inline-block;margin:4px 16px 4px 0;font-weight:600}
.modal-box input{font-size:1rem;padding:6px 8px;border:1px solid #999;border-radius:6px;width:150px}
.modal-box input#risiko{width:60px} #modal-teks{font-weight:700;color:#0b5cad}
.filter{background:#f3f3f3;border:1px solid #ddd;border-radius:8px;padding:10px;margin:10px 0;display:flex;flex-wrap:wrap;gap:8px;align-items:center}
.filter input[type=text],.filter select,.filter button{font-size:.95rem;padding:6px 8px;border:1px solid #999;border-radius:6px;background:#fff}
.filter #f-cari{width:190px} .filter #f-skor{width:50px} .filter button{cursor:pointer}
.filter label{font-size:.9rem} #f-jumlah{width:100%;font-size:.9rem;color:#555}
.kartu-wrap{display:grid;grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:12px}
.kartu{background:#fff;border:1px solid #ddd;border-left:5px solid #2e9e4f;border-radius:8px;padding:12px}
.kartu.lemah{border-left-color:#e08a00}
.kartu .kode{font-size:1.2rem;font-weight:700} .kartu .skor{float:right;color:#2e9e4f;font-weight:700}
.kartu small{color:#555}
.geser{overflow-x:auto} table{border-collapse:collapse;width:100%;background:#fff;font-size:.9rem}
th,td{padding:6px 10px;border-bottom:1px solid #e5e5e5;text-align:right;white-space:nowrap}
th{background:#f0f0f0} th:first-child,td:first-child{text-align:left}
#tabel-peringkat th:nth-child(4),#tabel-peringkat td:nth-child(4),#tabel-peringkat th:nth-child(5),#tabel-peringkat td:nth-child(5),
#tabel-peringkat th:nth-child(6),#tabel-peringkat td:nth-child(6),#tabel-peringkat th:nth-child(13),#tabel-peringkat td:nth-child(13),
#tabel-peringkat th:nth-child(14),#tabel-peringkat td:nth-child(14),
#tabel-peringkat th:last-child,#tabel-peringkat td:last-child{text-align:left}
#tabel-peringkat th{cursor:pointer;user-select:none}
#tabel-peringkat.ringkas .ekstra{display:none}
#tabel-peringkat th:first-child,#tabel-peringkat td:first-child{position:sticky;left:0;background:#fff;box-shadow:1px 0 0 #e5e5e5}
#tabel-peringkat th:first-child{background:#f0f0f0}
#tombol-kolom{cursor:pointer;margin:4px 0;padding:6px 10px}
@media (max-width:600px){#tabel-peringkat{font-size:.8rem} #tabel-peringkat th,#tabel-peringkat td{padding:5px 6px}}
table.kecil{font-size:.85rem;margin:6px 0 12px}
details{background:#fff;border:1px solid #ddd;border-radius:8px;padding:10px 14px;margin:8px 0}
button.tv{font-size:.9rem;padding:6px 12px;border:1px solid #999;border-radius:6px;background:#fff;cursor:pointer;margin:8px 0}
summary{cursor:pointer} a{color:#0b5cad;text-decoration:none} footer{margin-top:32px;color:#777;font-size:.8rem}
"""

JS = """
// ----- grafik: digambar saat detail saham dibuka -----
function gambar(kode){
  var d=DATA[kode];
  if(!d||d.sudah||typeof Plotly==='undefined'){return;}
  d.sudah=true;
  var n=d.t.length, awal=Math.max(0,n-120);
  var jejak=[
    {type:'candlestick',x:d.t,open:d.o,high:d.h,low:d.l,close:d.c,name:'Harga',
     increasing:{line:{color:'#2e9e4f'}},decreasing:{line:{color:'#d64545'}}},
    {type:'scatter',mode:'lines',x:d.t,y:d.m50,name:'MA50',line:{dash:'dot'}},
    {type:'scatter',mode:'lines',x:d.t,y:d.m200,name:'MA200',line:{dash:'dot'}},
    {type:'scatter',mode:'markers',name:'Sinyal beli',x:d.b.map(function(i){return d.t[i];}),y:d.b.map(function(i){return d.c[i];}),
     marker:{symbol:'triangle-up',size:12,color:'green'}},
    {type:'scatter',mode:'markers',name:'Sinyal jual',x:d.j.map(function(i){return d.t[i];}),y:d.j.map(function(i){return d.c[i];}),
     marker:{symbol:'triangle-down',size:12,color:'red'}}
  ];
  var bentuk=[];
  function pita(z,warna){if(z){bentuk.push({type:'rect',xref:'paper',x0:0,x1:1,yref:'y',y0:z[0],y1:z[1],fillcolor:warna,opacity:0.15,line:{width:0}});}}
  function garis(y,warna){bentuk.push({type:'line',xref:'paper',x0:0,x1:1,yref:'y',y0:y,y1:y,line:{color:warna,dash:'dot'}});}
  pita(d.dm,'green'); pita(d.sp,'red'); garis(d.st,'red'); garis(d.tg,'green');
  if(d.uji){bentuk.push({type:'line',xref:'x',x0:d.uji,x1:d.uji,yref:'paper',y0:0,y1:1,line:{color:'gray',dash:'dash'}});}
  var bawah=Math.min.apply(null,d.l.slice(awal).concat([d.st]))*0.97;
  var atas=Math.max.apply(null,d.h.slice(awal).concat([d.tg]))*1.03;
  Plotly.newPlot('g-'+kode,jejak,{height:460,margin:{l:50,r:10,t:20,b:30},legend:{orientation:'h'},shapes:bentuk,
    annotations:[
      {xref:'paper',x:1,yref:'y',y:d.st,text:'Stop loss',showarrow:false,xanchor:'right',yanchor:'top'},
      {xref:'paper',x:1,yref:'y',y:d.tg,text:'Target',showarrow:false,xanchor:'right',yanchor:'bottom'}],
    xaxis:{rangeslider:{visible:false},range:[d.t[awal],d.t[n-1]],rangebreaks:[{bounds:['sat','mon']}]},
    yaxis:{range:[bawah,atas]}},{responsive:true,displayModeBar:false});
  if(d.mg){
    var tm=d.t.slice(n-d.mg.length);
    var warna=d.mh.map(function(v){return v>=0?'#2e9e4f':'#d64545';});
    Plotly.newPlot('m-'+kode,[
      {type:'bar',x:tm,y:d.mh,name:'Histogram',marker:{color:warna}},
      {type:'scatter',mode:'lines',x:tm,y:d.mg,name:'MACD',line:{color:'#0b5cad'}},
      {type:'scatter',mode:'lines',x:tm,y:d.ms,name:'Sinyal',line:{color:'#e08a00'}}],
      {height:240,margin:{l:50,r:10,t:10,b:30},legend:{orientation:'h'},xaxis:{rangebreaks:[{bounds:['sat','mon']}]}},
      {responsive:true,displayModeBar:false});
  }
}
document.querySelectorAll('details.blok').forEach(function(el){
  el.addEventListener('toggle',function(){if(el.open){gambar(el.id);}});
});
function buka(){var el=document.getElementById(location.hash.slice(1));
  if(el&&el.tagName==='DETAILS'){el.style.display='';el.open=true;gambar(el.id);el.scrollIntoView();}}
window.addEventListener('hashchange',buka);buka();

// ----- TradingView -----
function muatTV(tombol){
  var wadah=tombol.nextElementSibling;
  wadah.style.height='640px';
  wadah.innerHTML='<div class="tradingview-widget-container" style="height:100%;width:100%"><div class="tradingview-widget-container__widget" style="height:100%;width:100%"></div></div>';
  var s=document.createElement('script');
  s.src='https://s3.tradingview.com/external-embedding/embed-widget-advanced-chart.js';
  s.async=true;
  s.innerHTML=JSON.stringify({autosize:true,symbol:'IDX:'+tombol.dataset.kode,interval:'D',timezone:'Asia/Jakarta',theme:'light',style:'1',locale:'id',allow_symbol_change:false,withdateranges:true,hide_side_toolbar:false,studies:['STD;SMA','STD;MACD','STD;RSI']});
  wadah.firstChild.appendChild(s);
  tombol.style.display='none';
}
document.querySelectorAll('button.tv').forEach(function(t){t.addEventListener('click',function(){muatTV(t);});});

// ----- filter -----
function ambilNilai(id){return document.getElementById(id).value;}
function saring(){
  var cari=ambilNilai('f-cari').toUpperCase().split(/[ ,]+/).filter(function(k){return k;});
  var rekom=ambilNilai('f-rekom'), sinyal=ambilNilai('f-sinyal'), sektor=ambilNilai('f-sektor');
  var macd=ambilNilai('f-macd'), area=ambilNilai('f-area');
  var kelompok=ambilNilai('f-kelompok'), karakter=ambilNilai('f-karakter');
  var skor=parseFloat(ambilNilai('f-skor'))||0;
  var pot=parseFloat(ambilNilai('f-potensi').replace(',','.'))||0;
  var lulus=document.getElementById('f-lulus').checked, kebeli=document.getElementById('f-lot').checked;
  var rrOk=document.getElementById('f-rr').checked;
  var val=ambilNilai('f-valuasi');
  var tampil={}, n=0, semua=0;
  document.querySelectorAll('tr.baris').forEach(function(tr){
    semua++;
    var d=tr.dataset, lot=parseInt(tr.querySelector('[data-harga]').textContent)||0;
    var okMacd=!macd||(macd.indexOf('baru')===0?d.macd===macd:d.macd.indexOf(macd)>=0);
    var ok=(cari.length===0||cari.some(function(k){return d.kode.indexOf(k)>=0;}))
      &&(!rekom||d.rekom===rekom)&&(!sinyal||d.sinyal===sinyal)&&(!sektor||d.sektor===sektor)&&okMacd
      &&(!area||d.area===area)&&(!val||d.valuasi===val)&&(!rrOk||parseFloat(d.rr)>=RR_MIN_NILAI)
      &&(!kelompok||d.kelompok===kelompok)&&(!karakter||d.karakter===karakter)
      &&parseFloat(d.skor)>=skor&&parseFloat(d.potensi)>=pot&&(!lulus||d.lulus==='1')&&(!kebeli||lot>=1);
    tr.style.display=ok?'':'none'; tampil[d.kode]=ok; if(ok){n++;}
  });
  document.querySelectorAll('details.blok').forEach(function(el){el.style.display=tampil[el.id]===false?'none':'';});
  document.getElementById('f-jumlah').textContent='Menampilkan '+n+' dari '+semua+' saham';
}
['f-cari','f-skor','f-potensi'].forEach(function(id){document.getElementById(id).addEventListener('input',saring);});
['f-rekom','f-sinyal','f-sektor','f-macd','f-area','f-kelompok','f-karakter','f-valuasi','f-lulus','f-lot','f-rr'].forEach(function(id){document.getElementById(id).addEventListener('change',saring);});
document.getElementById('f-reset').addEventListener('click',function(){
  ['f-cari','f-rekom','f-sinyal','f-sektor','f-macd','f-area','f-kelompok','f-karakter','f-valuasi'].forEach(function(id){document.getElementById(id).value='';});
  document.getElementById('f-skor').value='0'; document.getElementById('f-potensi').value='0';
  ['f-lulus','f-lot','f-rr'].forEach(function(id){document.getElementById(id).checked=false;});
  saring();
});

// ----- kolom ringkas / lengkap -----
document.getElementById('tombol-kolom').addEventListener('click',function(){
  var r=document.getElementById('tabel-peringkat').classList.toggle('ringkas');
  this.textContent=r?'➕ Tampilkan kolom lengkap (volume, MACD, sektor, kelompok)':'➖ Ringkas kolom';
});

// ----- urutkan dengan klik judul kolom -----
document.querySelectorAll('#tabel-peringkat th').forEach(function(th,i){
  th.addEventListener('click',function(){
    var rows=Array.prototype.slice.call(document.querySelectorAll('#tabel-peringkat tr.baris'));
    var naik=th.dataset.arah!=='naik'; th.dataset.arah=naik?'naik':'turun';
    function isi(tr){var v=tr.children[i].dataset.v; if(v!==undefined){return parseFloat(v);} var t=tr.children[i].textContent.trim();
      var x=parseFloat(t.split('.').join('').replace('x',''));return isNaN(x)?t:x;}
    rows.sort(function(a,b){var x=isi(a),y=isi(b);
      if(typeof x==='number'&&typeof y==='number'){return naik?x-y:y-x;}
      return naik?String(x).localeCompare(String(y)):String(y).localeCompare(String(x));});
    rows.forEach(function(r){r.parentNode.appendChild(r);});
  });
});

// ----- modal dan maks lot -----
var kotakModal=document.getElementById('modal'), kotakRisiko=document.getElementById('risiko');
function titik(x){return Math.round(x).toLocaleString('id-ID');}
function hitung(){
  var modal=parseFloat(kotakModal.value.replace(/[^0-9]/g,''))||0;
  var risiko=parseFloat(kotakRisiko.value.replace(',','.'))||0;
  document.getElementById('modal-teks').textContent='= Rp '+titik(modal)+', maks rugi Rp '+titik(modal*risiko/100)+' per transaksi';
  try{localStorage.setItem('modal',modal);localStorage.setItem('risiko',risiko);}catch(err){}
  document.querySelectorAll('[data-harga]').forEach(function(el){
    var h=parseFloat(el.dataset.harga), s=parseFloat(el.dataset.stop), rugi=(h-s)*100, lot=0;
    if(rugi>0){lot=Math.max(0,Math.min(Math.floor(modal*risiko/100/rugi),Math.floor(modal/(h*100))));}
    if(el.dataset.mode==='panjang'){
      el.innerHTML=lot>0
        ? '<b>'+lot+' lot</b> (sekitar Rp '+titik(lot*h*100)+'), rugi sekitar Rp '+titik(lot*rugi)+' kalau kena stop loss'
        : '<b>0 lot</b>, modal atau batas risikonya terlalu kecil buat saham ini';
    } else { el.textContent=lot; }
  });
  saring();
}
try{
  var m0=localStorage.getItem('modal'), r0=localStorage.getItem('risiko');
  if(m0&&parseFloat(m0)>0){kotakModal.value=m0;}
  if(r0&&parseFloat(r0)>0){kotakRisiko.value=r0;}
}catch(err){}
kotakModal.addEventListener('input',hitung);
kotakRisiko.addEventListener('input',hitung);
hitung();
"""

def bikin_filter(hasil):
    pilihan_rekom = "".join(f"<option value='{e(x)}'>{e(x)}</option>" for x in LABEL)
    sektor = sorted({d["f"]["sektor"] for d in hasil})
    pilihan_sektor = "".join(f"<option value='{e(x)}'>{e(x)}</option>" for x in sektor)
    ada = {d["kelompok"] for d in hasil}
    pilihan_kelompok = "".join(f"<option value='{x}'>{e(v['nama'])}</option>" for x, v in KELOMPOK.items() if x in ada)
    pilihan_karakter = "".join(f"<option value='{x}'>{v['nama']}</option>" for x, v in KARAKTER.items())
    return ("<div class='filter'>"
            "<input id='f-cari' type='text' placeholder='Cari kode, misal BREN, CUAN'>"
            f"<select id='f-rekom'><option value=''>Semua rekomendasi</option>{pilihan_rekom}</select>"
            "<select id='f-sinyal'><option value=''>Semua sinyal</option><option value='Beli'>Beli</option>"
            "<option value='Jual'>Jual</option></select>"
            "<select id='f-area'><option value=''>Semua posisi harga</option><option value='di'>Di area beli</option>"
            "<option value='dekat'>Dekat area beli</option><option value='jauh'>Jauh dari area beli</option></select>"
            "<select id='f-macd'><option value=''>Semua MACD</option><option value='naik'>MACD naik</option>"
            "<option value='baru-naik'>MACD baru naik</option><option value='turun'>MACD turun</option>"
            "<option value='baru-turun'>MACD baru turun</option></select>"
            f"<select id='f-sektor'><option value=''>Semua sektor</option>{pilihan_sektor}</select>"
            f"<select id='f-kelompok'><option value=''>Semua kelompok</option>{pilihan_kelompok}</select>"
            f"<select id='f-karakter'><option value=''>Semua karakter</option>{pilihan_karakter}</select>"
            "<select id='f-valuasi'><option value=''>Semua valuasi</option><option value='murah'>Murah</option>"
            "<option value='wajar'>Wajar</option><option value='mahal'>Mahal</option><option value='campur'>Campur</option>"
            "</select>"
            "<label>Skor minimal <input id='f-skor' type='text' inputmode='numeric' value='0'></label>"
            "<label>Potensi minimal % <input id='f-potensi' type='text' inputmode='decimal' value='0'></label>"
            "<label><input type='checkbox' id='f-lulus'> Cuma yang lulus ujian</label>"
            "<label><input type='checkbox' id='f-lot'> Cuma yang kebeli</label>"
            f"<label><input type='checkbox' id='f-rr'> U:R minimal {RR_MIN:g}</label>"
            "<button id='f-reset' type='button'>Reset</button>"
            "<div id='f-jumlah'></div></div>")

def bikin_halaman(hasil, perubahan, tgl_pembanding, ihsg, gagal, tanggal_data):
    wib = datetime.now(timezone(timedelta(hours=7)))
    b = []
    b.append("<!doctype html><html lang='id'><head><meta charset='utf-8'>")
    b.append("<meta name='viewport' content='width=device-width,initial-scale=1'>")
    b.append("<title>Ringkasan Saham Harian</title><style>" + CSS + "</style>")
    b.append("<script src='https://cdn.plot.ly/plotly-2.35.2.min.js' charset='utf-8'></script></head><body>")
    b.append("<h1>📈 Ringkasan Saham Harian</h1>")
    b.append(f"<p class='info'>Data bursa per {e(tanggal_data)} · diperbarui {wib:%d %b %Y %H:%M} WIB · {len(hasil)} saham</p>")
    if ihsg is True:
        b.append("<p>IHSG: <b>sehat</b> (di atas rata-rata 200 hari)</p>")
    elif ihsg is False:
        b.append("<p class='peringatan'>⚠️ IHSG <b>lemah</b> (di bawah rata-rata 200 hari). Semua skor teknikal dipotong 15.</p>")
    else:
        b.append("<p class='info'>Data IHSG gagal diambil, filter pasar dilewati.</p>")
    if gagal:
        b.append(f"<p class='info'>Gagal diambil: {e(', '.join(gagal))}</p>")

    b.append("<div class='modal-box'>"
             f"<label>Modal hari ini (Rp) <input id='modal' type='text' inputmode='numeric' value='{MODAL}'></label>"
             f"<label>Maks rugi per transaksi (%) <input id='risiko' type='text' inputmode='decimal' value='{RISIKO}'></label>"
             "<div id='modal-teks'></div>"
             "<div class='info'>Maks lot di seluruh halaman langsung ngikutin angka ini. Angkanya cuma kesimpen di browser lu.</div>"
             "</div>")

    # --- Top layak beli ---
    b.append("<h2>Top saham layak beli</h2>")
    top = [d for d in hasil if d["rekom"] == LABEL[0]][:JUMLAH_TOP]
    if top:
        b.append(f"<p class='info'>Layak beli = skor minimal 70, ujian gabungan gak GAGAL, dan untung banding rugi minimal {RR_MIN:g}. "
                 "Tanda ⚠️ = ada hambatan (area supply) di antara harga masuk dan target.</p>")
        b.append("<div class='kartu-wrap'>")
        for d in top:
            lemah = d["rr"] < RR_MIN or d["hambatan"] is not None
            macd_kartu = "<br>MACD " + TEKS_MACD[d["macd"]["status"]] if d["pakai_macd"] else ""
            beli = f"Area beli Rp {teks_area_beli(d)}<br>" if d["demand"] else ""
            tanda = ""
            if d["hambatan"] is not None:
                tanda = f"⚠️ Hambatan di {rp(bulatkan(d['hambatan']['bawah']))}<br>"
            b.append(f"<div class='kartu{' lemah' if lemah else ''}'><span class='skor'>{d['akhir']:.0f}</span>"
                     f"<div class='kode'><a href='#{d['kode']}'>{d['kode']}</a></div>"
                     f"<small>{e(d['f']['nama'])}</small><br>"
                     f"Harga {rp(d['harga'])}<br>{beli}{TEKS_AREA[d['posisi_area']]}<br>"
                     f"Stop loss {rp(d['stop'])}<br>Target {rp(d['target'])} (+{d['potensi'] * 100:.1f}%)<br>"
                     f"{tanda}Untung banding rugi {d['rr']:.1f} : 1<br>"
                     f"Suara strategi {d['m']['jumlah_beli']}/{d['m']['jumlah']} beli<br>"
                     f"Valuasi {TEKS_VALUASI[d['val']['label']]}<br>"
                     f"Maks <b><span {data_lot(d)}>{d['lot']}</span> lot</b>{macd_kartu}</div>")
        b.append("</div>")
    else:
        b.append("<p>Hari ini gak ada saham yang skornya 70 ke atas. Gak beli apa-apa juga keputusan yang sah.</p>")

    # --- Perubahan ---
    b.append("<h2>Perubahan dari hari sebelumnya</h2>")
    if tgl_pembanding is None:
        b.append("<p class='info'>Belum ada data pembanding. Bagian ini mulai keisi di hari bursa berikutnya.</p>")
    elif perubahan:
        b.append(f"<p class='info'>Dibanding data {e(tgl_pembanding)}</p><ul>")
        for kode, teks in perubahan:
            b.append(f"<li><a href='#{kode}'><b>{kode}</b></a>: {e(teks)}</li>")
        b.append("</ul>")
    else:
        b.append(f"<p>Gak ada sinyal yang berubah dibanding data {e(tgl_pembanding)}.</p>")

    # --- Peringkat + filter ---
    b.append("<h2>Peringkat lengkap</h2>")
    b.append(bikin_filter(hasil))
    b.append(f"<p class='info'>Klik judul kolom buat ngurutin. U:R = untung banding rugi. Potensi = % kenaikan dari harga masuk (batas atas area beli, atau harga sekarang kalau sudah di bawahnya) ke target. Ujian = strategi gabungan dites di 30% data terakhir: LULUS kalau untung dan Sharpe positif, LULUS TIPIS kalau hasilnya kurang dari separuh beli-diamkan, GAGAL kalau rugi atau Sharpe tidak positif. Sinyal = arah suara gabungan dan berapa strategi yang lagi beli. "
             f"Kolom MACD cuma keisi buat saham dengan skor di atas {MACD_MIN_SKOR}.</p>")
    b.append(f"<p class='info'>Valuasi = catatan aja, gak ngubah skor. PER (atau P/S kalau masih rugi) dan PBV "
             f"dibanding median {'saham satu sektor' if False else 'saham satu kelompok'} di daftar: di bawah {VAL_MURAH:g}x = murah, "
             f"di atas {VAL_MAHAL:g}x = mahal. Ditambah target rata-rata analis Yahoo (kalau minimal {VAL_ANALIS_MIN} analis), "
             f"dibanding rata-rata semua saham di daftar karena target analis sering telat ngikutin harga: "
             f"{VAL_ANALIS_SELISIH * 100:.0f} poin % di atas rata-rata = murah, {VAL_ANALIS_SELISIH * 100:.0f} poin di bawahnya = mahal. "
             f"Target lebih dari +{VAL_ANALIS_BASI * 100:.0f}% dianggap basi. Campur = dua cara itu bertentangan. "
             "Murah belum tentu bagus: bisa jadi murah karena bisnisnya lagi bermasalah.</p>")
    b.append("<div class='geser'><button id='tombol-kolom' type='button'>➕ Tampilkan kolom lengkap (volume, MACD, sektor, kelompok)</button><table id='tabel-peringkat' class='ringkas'><tr><th>Kode</th><th>Harga</th><th>Skor</th>"
             "<th>Rekomendasi</th><th>Sinyal</th><th>Area beli</th><th>Stop loss</th><th>Target</th><th>Potensi</th><th>U:R</th>"
             "<th>Maks lot</th><th class='ekstra'>Volume</th><th class='ekstra'>MACD</th><th class='ekstra'>Sektor</th>"
             "<th class='ekstra'>Kelompok</th><th>Valuasi</th></tr>")
    ikon_area = {"di": "✅ ", "dekat": "🟡 ", "jauh": "⏳ ", "": ""}
    for d in hasil:
        sinyal = "Beli" if d["posisi"] == 1 else "Jual"
        lulus = "1" if d["m"]["lulus"] else "0"
        sektor = e(d["f"]["sektor"])
        kode_macd = d["macd"]["status"] if d["pakai_macd"] else ""
        teks_macd = TEKS_MACD[kode_macd] if kode_macd else "-"
        b.append(f"<tr class='baris' data-kode='{d['kode']}' data-skor='{d['akhir']:.0f}' data-rekom='{e(d['rekom'])}' "
                 f"data-sinyal='{sinyal}' data-lulus='{lulus}' data-sektor='{sektor}' data-macd='{kode_macd}' "
                 f"data-area='{d['posisi_area']}' data-rr='{d['rr']:.2f}' data-potensi='{d['potensi'] * 100:.2f}' "
                 f"data-kelompok='{d['kelompok']}' data-karakter='{d['karakter']}' data-valuasi='{d['val']['label']}'>"
                 f"<td><a href='#{d['kode']}'><b>{d['kode']}</b></a></td><td>{angka(d['harga'])}</td>"
                 f"<td>{d['akhir']:.0f}</td><td>{d['rekom']}</td>"
                 f"<td title='{d['m']['jumlah_beli']} dari {d['m']['jumlah']} strategi lagi beli. Sinyal akhir ditentukan suara berbobot.'>{sinyal} <small>{d['m']['jumlah_beli']}/{d['m']['jumlah']}</small></td>"
                 f"<td>{ikon_area[d['posisi_area']]}{teks_area_beli(d)}</td>"
                 f"<td>{angka(d['stop'])}</td><td>{angka(d['target'])}</td><td data-v='{d['potensi'] * 100:.2f}'>+{d['potensi'] * 100:.1f}%</td><td>{d['rr']:.1f}</td>"
                 f"<td {data_lot(d)}>{d['lot']}</td><td class='ekstra'>{d['rasio']:.1f}x</td>"
                 f"<td class='ekstra'>{teks_macd}</td><td class='ekstra'>{sektor}</td>"
                 f"<td class='ekstra'>{e(d['kel']['nama'])} · {d['k']['nama']}</td>"
                 f"<td>{TEKS_VALUASI[d['val']['label']]}</td></tr>")
    b.append("</table></div>")

    # --- Detail ---
    b.append("<h2>Detail per saham</h2><p class='info'>Klik buat buka grafik dan penjelasannya. Pita hijau di grafik = area demand, "
             "pita merah = area supply. Bagian ini ikut filter di atas.</p>")
    for d in hasil:
        b.append(blok_detail(d, ihsg))

    b.append("<footer>Bukan saran investasi. Performa masa lalu tidak menjamin hasil ke depan. "
             "Data dari Yahoo Finance, bisa telat atau tidak lengkap.</footer>")
    data = {d["kode"]: data_grafik(d) for d in hasil}
    b.append("<script>var DATA=" + json.dumps(data, separators=(",", ":")) + ";</script>")
    b.append("<script>" + JS.replace("RR_MIN_NILAI", str(RR_MIN)) + "</script></body></html>")
    return "\n".join(b)

# ---------- JALANKAN ----------
def utama():
    os.makedirs("docs", exist_ok=True)
    if os.path.exists("docs/fundamental.json"):
        try:
            with open("docs/fundamental.json", encoding="utf-8") as fh:
                SIMPANAN_FUN.update(json.load(fh))
        except Exception:
            pass

    daftar_kode, kelompok = baca_daftar()
    ihsg = cek_ihsg()
    hasil, gagal = [], []
    for kode in daftar_kode:
        print("Analisa", kode, f"[{kelompok[kode]}]")
        d = proses(kode, ihsg, kelompok[kode])
        if d is None:
            gagal.append(kode)
        else:
            hasil.append(d)
        time.sleep(0.5)
    if not hasil:
        print("Semua saham gagal diambil. Halaman lama dibiarkan.")
        sys.exit(1)
    hasil.sort(key=lambda d: d["akhir"], reverse=True)
    nilai_valuasi(hasil, lambda d: d["kelompok"], lambda d: "kelompok " + d["kel"]["nama"].lower())
    tanggal_data = max(d["df"].index[-1] for d in hasil).strftime("%d %b %Y")

    lama = {}
    if os.path.exists("docs/data.json"):
        try:
            with open("docs/data.json", encoding="utf-8") as fh:
                lama = json.load(fh)
        except Exception:
            lama = {}
    if lama.get("tanggal") and lama["tanggal"] != tanggal_data:
        pembanding, tgl_pembanding = lama.get("saham", {}), lama["tanggal"]
    else:
        pembanding, tgl_pembanding = lama.get("sebelumnya", {}), lama.get("tanggal_sebelumnya")
    perubahan = cari_perubahan(hasil, pembanding)

    with open("docs/index.html", "w", encoding="utf-8") as fh:
        fh.write(bikin_halaman(hasil, perubahan, tgl_pembanding, ihsg, gagal, tanggal_data))
    sekarang = {d["kode"]: {"rekom": d["rekom"], "posisi": d["posisi"], "skor": round(d["akhir"]),
                            "stop": d["stop"], "target": d["target"],
                            "masuk": d["masuk"] if d["demand"] else None, "area": d["posisi_area"],
                            "kelompok": d["kelompok"], "karakter": d["karakter"], "valuasi": d["val"]["label"]}
                for d in hasil}
    with open("docs/data.json", "w", encoding="utf-8") as fh:
        json.dump({"tanggal": tanggal_data, "saham": sekarang,
                   "sebelumnya": pembanding, "tanggal_sebelumnya": tgl_pembanding}, fh, ensure_ascii=False)
    with open("docs/fundamental.json", "w", encoding="utf-8") as fh:
        json.dump(SIMPANAN_FUN, fh, ensure_ascii=False)
    print("Selesai:", len(hasil), "saham,", len(gagal), "gagal")

utama()
