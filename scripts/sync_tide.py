import json, os, re, subprocess, urllib.request
from datetime import datetime, timedelta, timezone

VN_TZ = timezone(timedelta(hours=7))
OUTPUT_FILE = "tide_data.json"
URLS = [f"https://thegioimoicau.com/dia-danh/sai-gon/trang-{i}" for i in range(1, 5)]
UA = "Mozilla/5.0 (Linux; Android 14; Mobile) AppleWebKit/537.36 Chrome/124.0.0.0 Mobile Safari/537.36"

STATIONS_V800 = {
    "saigon": {"name": "Sài Gòn", "offsetMin": -12, "offsetCm": 0, "amp": 1.0, "peakOffsetMin": 0, "troughOffsetMin": 0},
    "dongnai": {"name": "Đồng Nai", "offsetMin": 14, "offsetCm": -6, "amp": 1.0, "peakOffsetMin": 0, "troughOffsetMin": 0},
    "hiepphuoc": {"name": "Hiệp Phước", "offsetMin": -11, "offsetCm": 6, "amp": 1.0, "asymmetry": True, "asymBiasMin": 1.5, "asymScaleMin": -5.26, "asymMidM": 2.5, "asymWidthM": 1.1, "peakOffsetMin": -3, "troughOffsetMin": 6},
    "tdm": {"name": "Thủ Dầu Một", "offsetMin": 78, "offsetCm": -10, "amp": 1.0, "peakOffsetMin": 0, "troughOffsetMin": 0},
    "thienglieng": {"name": "Thiềng Liềng", "offsetMin": -141, "offsetCm": 14, "amp": 1.0, "peakOffsetMin": 0, "troughOffsetMin": 0},
    "cangio": {"name": "Cần Giờ", "offsetMin": -147, "offsetCm": 16, "amp": 1.0, "peakOffsetMin": 0, "troughOffsetMin": 0},
}

def fetch(url):
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "vi-VN,vi;q=0.9"})
        with urllib.request.urlopen(req, timeout=20) as r:
            h = r.read().decode("utf-8", "ignore")
            if len(h) > 500: return h
    except Exception:
        pass
    return subprocess.run(["curl", "-sSL", "--max-time", "20", "-A", UA, url], capture_output=True, text=True).stdout or ""

def parse_hourly(html):
    txt = re.sub(r"(?is)<(script|style).*?</\1>", " ", html)
    txt = " ".join(re.sub(r"<[^>]+>", " ", txt).replace("&nbsp;", " ").split())
    matches = list(re.finditer(r"Dương\s*lịch\s*(\d{1,2})/(\d{1,2})/(\d{4})", txt, re.I))
    days = {}
    for i, m in enumerate(matches):
        iso = f"{int(m[3]):04d}-{int(m[2]):02d}-{int(m[1]):02d}"
        end = matches[i + 1].start() if i + 1 < len(matches) else len(txt)
        chunk = txt[m.end() : min(end, m.end() + 900)]
        hrs = {}
        for h_s, v_s in re.findall(r"\b(\d{1,2})h\s+(-?\d+(?:[.,]\d+)?)\s*m\b", chunk, re.I):
            hr = int(h_s)
            if 0 <= hr <= 23:
                hrs[hr] = round(float(v_s.replace(",", ".")), 2)
        if len(hrs) == 24:
            days[iso] = [hrs[h] for h in range(24)]
    return days

def main():
    now = datetime.now(VN_TZ)
    try:
        merged = json.load(open(OUTPUT_FILE, encoding="utf-8")).get("days", {}) if os.path.exists(OUTPUT_FILE) else {}
        merged = {k: v for k, v in merged.items() if isinstance(v, list) and len(v) == 24}
    except Exception:
        merged = {}
    added = 0
    for i, url in enumerate(URLS):
        found = parse_hourly(fetch(url))
        print(f"[PARSE] trang-{i+1}: {len(found)} ngày", flush=True)
        merged.update(found); added += len(found)
    min_d = (now - timedelta(days=5)).strftime("%Y-%m-%d")
    pruned = {k: v for k, v in sorted(merged.items()) if k >= min_d}
    if not pruned and merged:
        pruned = dict(sorted(merged.items()))
    payload = {
        "engine_version": "v8.0.0",
        "format": "hourly_24",
        "source": "thegioimoicau.com/dia-danh/sai-gon",
        "updated_at": now.strftime("%Y-%m-%d %H:%M:%S +07:00"),
        "stations": STATIONS_V800,
        "days": pruned,
    }
    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    print(f"[OK] Đồng bộ {added} ngày • Tổng {len(pruned)} ngày trong {OUTPUT_FILE}", flush=True)

if __name__ == "__main__":
    main()

    
