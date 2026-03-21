import yfinance as yf
import pandas as pd
import numpy as np
from openpyxl.styles import PatternFill, Font, Alignment
import sys
import time
from datetime import datetime
import requests
import mplfinance as mpf
import os

# ==========================================
# 🔧 TELEGRAM AYARLARI (GİTHUB KASASINDAN ÇEKİLİR)
# ==========================================
TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID")
TELEGRAM_AKTIF = True 

# === TELEGRAM FOTOĞRAF GÖNDERME ===
def telegrama_foto_gonder(mesaj, resim_yolu):
    if not TELEGRAM_AKTIF or not TELEGRAM_TOKEN: return
    try:
        url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendPhoto"
        with open(resim_yolu, 'rb') as photo:
            payload = {"chat_id": TELEGRAM_CHAT_ID, "caption": mesaj, "parse_mode": "HTML"}
            files = {"photo": photo}
            requests.post(url, data=payload, files=files)
        print("✅ Grafik gönderildi.")
    except Exception as e:
        print(f"⚠️ Telegram resim hatası: {e}")

# === GRAFİK ÇİZME FONKSİYONU ===
def grafik_olustur(df, hisse_adi, periyot, sinyal_yonu):
    filename = "sinyal_grafigi.png"
    ema20 = df['Close'].ewm(span=20, adjust=False).mean()
    ema50 = df['Close'].ewm(span=50, adjust=False).mean()
    ema100 = df['Close'].ewm(span=100, adjust=False).mean()
    ema200 = df['Close'].ewm(span=200, adjust=False).mean()
    
    subset_df = df.tail(150).copy()
    subset_ema20 = ema20.tail(150)
    subset_ema50 = ema50.tail(150)
    subset_ema100 = ema100.tail(150)
    subset_ema200 = ema200.tail(150)

    yon_tr = "YUKSELIS (AL)" if sinyal_yonu == "LONG" else "DUSUS (SAT)"
    baslik = f"{hisse_adi.replace('.IS','')} - {periyot} - Sinyal: {yon_tr}"
    mc = mpf.make_marketcolors(up='green', down='red', inherit=True)
    s  = mpf.make_mpf_style(marketcolors=mc, gridstyle=':', y_on_right=True)

    plots = [
        mpf.make_addplot(subset_ema20, color='black', width=1.5),
        mpf.make_addplot(subset_ema50, color='orange', width=1.5),
        mpf.make_addplot(subset_ema100, color='purple', width=1.5),
        mpf.make_addplot(subset_ema200, color='blue', width=1.5)
    ]

    mpf.plot(subset_df, type='candle', style=s, title=baslik, ylabel='Fiyat',
             ylabel_lower='Hacim', volume=True, addplot=plots,
             savefig=dict(fname=filename, dpi=100, bbox_inches='tight'), block=False)
    return filename

# === İNDİKATÖR HESAPLAMALARI ===
def calculate_td_sequential(df):
    if df.empty or len(df) < 5: return pd.DataFrame()
    df = df.copy()
    try:
        close_vals = df['Close'].fillna(0).values 
        up_vals = np.zeros(len(df), dtype=int); down_vals = np.zeros(len(df), dtype=int)
        for i in range(4, len(df)):
            current = close_vals[i]; prev_4 = close_vals[i - 4]
            if current > prev_4: up_vals[i] = up_vals[i-1] + 1; down_vals[i] = 0
            elif current < prev_4: down_vals[i] = down_vals[i-1] + 1; up_vals[i] = 0
            else: up_vals[i] = 0; down_vals[i] = 0
        df['TD_Count_Up'] = up_vals; df['TD_Count_Down'] = down_vals
        return df[['TD_Count_Up', 'TD_Count_Down']]
    except: return pd.DataFrame()

def trend_signal(df, ma_len=20):
    if df.empty or len(df) < ma_len: return df
    df = df.copy()
    try:
        df['SRC1'] = (df['Open'] + df['High'] + df['Low'] + df['Close']) / 4
        df['MA'] = df['SRC1'].ewm(span=ma_len, adjust=False).mean()
        df['MA_High'] = df['MA'].rolling(ma_len).max(); df['MA_Low'] = df['MA'].rolling(ma_len).min()
        src2 = df['SRC1'].values; ma_high = df['MA_High'].shift(1).fillna(0).values; ma_low = df['MA_Low'].shift(1).fillna(0).values
        trend = np.zeros(len(df), dtype=int); signal = np.array([""] * len(df), dtype=object)
        current_trend_val = 0
        for i in range(1, len(df)):
            if np.isnan(src2[i]): continue
            if src2[i] > ma_high[i]: current_trend_val = 1
            elif src2[i] < ma_low[i]: current_trend_val = -1
            trend[i] = current_trend_val; prev_trend = trend[i-1]
            if prev_trend != 1 and current_trend_val == 1 and src2[i] > ma_high[i]: signal[i] = "LONG"
            elif prev_trend != -1 and current_trend_val == -1 and src2[i] < ma_low[i]: signal[i] = "SHORT"
        df['Trend'] = trend; df['Signal'] = signal
        return df[['Trend', 'Signal', 'MA']]
    except: return df

# === ANA KOD (DÖNGÜSÜZ - SADECE 1 KERE ÇALIŞIR) ===
simdi = datetime.now().strftime("%d.%m.%Y %H:%M:%S")
print(f"[{simdi}] ⚡ GitHub Actions Botu Tetiklendi. Tarama Başlıyor...")

try:
    with open("takipettiklerim.txt", "r") as f: hisseler = [line.strip() + ".IS" for line in f if line.strip()]
except FileNotFoundError: 
    print("❌ Dosya yok"); sys.exit(1)

periyotlar_download = {"15D": "15m", "1S": "1h", "4S": "4h", "1G": "1d", "1H": "1wk"}
zaman_sutunlari = ["15D", "1S", "4S", "1G", "1H"]
interval_period_map = {"15m": "60d", "1h": "730d", "4h": "730d", "1d": "5y", "1wk": "10y"}
veri_dict = {h: {} for h in hisseler}

# Veri İndirme
for isim, interval in periyotlar_download.items():
    try:
        bulk_data = yf.download(hisseler, interval=interval, period=interval_period_map.get(interval, "1y"), group_by='ticker', threads=True, progress=False)
        if bulk_data.empty: continue
        for hisse in hisseler:
            try:
                if len(hisseler) == 1: df = bulk_data.copy()
                else:
                    if hisse in bulk_data.columns.levels[0]: df = bulk_data[hisse].copy()
                    else: continue 
                cols_to_fix = ['Open', 'High', 'Low', 'Close', 'Volume']
                for col in cols_to_fix: 
                    if col in df.columns: df[col] = pd.to_numeric(df[col], errors='coerce')
                df.dropna(subset=['Close'], inplace=True)
                if not df.empty: veri_dict[hisse][isim] = df
            except: pass
    except: pass

# Hesapla ve Gönder
for hisse in hisseler:
    if hisse not in veri_dict: continue
    for isim in zaman_sutunlari:
        df = pd.DataFrame()
        if isim in veri_dict[hisse]: df = veri_dict[hisse][isim].copy()
        else: continue

        if not df.empty and len(df) >= 200: 
            td = calculate_td_sequential(df)
            trend = trend_signal(df)
            try:
                son_sinyal = trend['Signal'].iloc[-1]
                son_fiyat = df['Close'].iloc[-1]
                son_tarih = df.index[-1].strftime('%d.%m.%Y %H:%M')
                
                if son_sinyal in ["LONG", "SHORT"]:
                    temiz_hisse = hisse.replace(".IS", "")
                    emoji = "🟢" if son_sinyal == "LONG" else "🔴"
                    yon = "AL" if son_sinyal == "LONG" else "SAT"
                    
                    print(f"🎨 Grafik hazırlanıyor: {temiz_hisse} ({isim})")
                    grafik_yolu = grafik_olustur(df, hisse, isim, son_sinyal)
                    caption_msg = f"🚨 <b>SİNYAL</b> 🚨\n{emoji} <b>{temiz_hisse}</b> ({isim})\nSinyal: <b>{yon}</b>\n💰 {son_fiyat:.2f}\n📅 {son_tarih}"
                    
                    telegrama_foto_gonder(caption_msg, grafik_yolu)
                    if os.path.exists(grafik_yolu): os.remove(grafik_yolu)
            except Exception as e: pass

print("✅ İşlem tamamlandı. Sunucu kapatılıyor.")