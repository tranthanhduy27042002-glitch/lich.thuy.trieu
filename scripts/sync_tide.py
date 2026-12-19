import json, os, re, subprocess, urllib.request
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser

VN_TZ = timezone(timedelta(hours=7))
OUTPUT_FILE = "tide_data.json"
URLS = [f"https://thegioimoicau.com/dia-danh/sai-gon/trang-{i}" for i in range(1, 5)]
UA = "Mozilla/5.0 (Linux; Android 14; Mobile) AppleWebKit/537.36 Chrome/124.0.0.0 Mobile Safari/537.36"

STATIONS_V712 = {
    "saigon": {"name": "Sài Gòn", "offsetMin": -12, "offsetCm": 0, "peakOffsetMin": 0, "troughOffsetMin": 0},
    "dongnai": {"name": "Đồng Nai", "offsetMin": 23, "offsetCm": -6, "peakOffsetMin": 0, "troughOffsetMin": 0},
    "hiepphuoc": {"name": "Hiệp Phước", "offsetMin": -11, "offsetCm": 6, "asymmetry": True, "peakOffsetMin": -8, "troughOffsetMin": 8},
    "thienglieng": {"name": "Thiềng Liềng", "offsetMin": -141, "offsetCm": 14, "peakOffsetMin": 0, "troughOffsetMin": 0},
    "cangio": {"name": "Cần Giờ", "offsetMin": -147, "offsetCm": 16, "peakOffsetMin": 0, "troughOffsetMin": 0},
}

class TableParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tables, self._tbl, self._row, self._cell = [], [], [], []
        self._in_t = self._skip = 0
        self._in_r = self._in_c = False
    def handle_starttag(self, tag, attrs):
        t = tag.lower()
        if t in ("script", "style"): self._skip += 1
        elif t == "table":
            self._in_t += 1
            if self._in_t == 1: self._tbl = []
        elif t == "tr" and self._in_t >= 1: self._in_r, self._row = True, []
        elif t in ("td", "th") and self._in_r: self._in_c, self._cell = True, []
        elif t == "br" and self._in_c: self._cell.append(" ")
    def handle_endtag(self, tag):
        t = tag.lower()
        if t in ("script", "style") and self._skip > 0: self._skip -= 1
        elif t in ("td", "th") and self._in_c:
            self._row.append(" ".join("".join(self._cell).split()))
            self._in_c = False
        elif t == "tr" and self._in_r:
            if any(self._row): self._tbl.append(self._row)
            self._in_r = False
        elif t == "table" and self._in_t >= 1:
            if self._in_t == 1 and self._tbl: self.tables.append(self._tbl)
            self._in_t -= 1
    def handle_data(self, d):
        if not self._skip and self._in_c: self._cell.append(d)

def fetch(url):
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "vi-VN,vi;q=0.9"})
        with urllib.request.urlopen(req, timeout=20) as r:
            h = r.read().decode("utf-8", "ignore")
            if len(h) > 500:
                print(f"[FETCH] {url} -> {len(h)}B", flush=True)
                return h
    except Exception as e:
        print(f"[WARN urllib] {e}", flush=True)
    res = subprocess.run(["curl", "-sSL", "--max-time", "20", "-A", UA, url], capture_output=True, text=True)
    print(f"[FETCH curl] {url} -> {len(res.stdout)}B", flush=True)
    return res.stdout or ""

def find_date(s, now):
    m = re.search(r"\b(20\d{2})[-/](\d{1,2})[-/](\d{1,2})\b", s)
    if m: return f"{int(m[1]):04d}-{int(m[2]):02d}-{int(m[3]):02d}"
    m = re.search(r"\b(\d{1,2})[/.-](\d{1,2})(?:[/.-](\d{2,4}))?\b", s)
    if m:
        d, mo, yr = int(m[1]), int(m[2]), m[3]
        if 1 <= d <= 31 and 1 <= mo <= 12:
            if yr: y = int(yr) if len(yr) == 4 else 2000 + int(yr)
            else: y = now.year + (1 if now.month == 12 and mo == 1 else (-1 if now.month == 1 and mo == 12 else 0))
            return f"{y:04d}-{mo:02d}-{d:02d}"
    return None

def get_times(s):
    out = []
    for hh, mm, ap in re.findall(r"\b([0-2]?\d)\s*[:hg]\s*([0-5]\d)(?:\s*(AM|PM|SA|CH))?\b", s, re.I):
        h = int(hh)
        if ap.upper() in ("PM", "CH") and 1 <= h <= 11: h += 12
        elif ap.upper() in ("AM", "SA") and h == 12: h = 0
        if 0 <= h <= 23: out.append(f"{h:02d}:{int(mm):02d}")
    return out

def get_heights(s, is_cm=False):
    s = re.sub(r"(\d),(\d)", r"\1.\2", s)
    s = re.sub(r"\b\d{1,4}[/.-]\d{1,2}(?:[/.-]\d{2,4})?\b|\b[0-2]?\d\s*[:hg]\s*[0-5]\d\b", " ", s, flags=re.I)
    hs = [round(float(x), 2) for x in re.findall(r"(-?\d(?:\.\d{1,2})?)\s*m\b", s, re.I) if -0.5 <= float(x) <= 6.5]
    if hs: return hs
    hs = [round(float(x) / 100, 2) for x in re.findall(r"(-?\d{2,3}(?:\.\d+)?)\s*cm\b", s, re.I) if -50 <= float(x) <= 650]
    if hs: return hs
    hs = [round(float(x), 2) for x in re.findall(r"(?<![\d.])(-?[0-5]\.\d{1,2})(?![\d.])", s) if -0.5 <= float(x) <= 6.5]
    if hs or not is_cm: return hs
    return [round(int(x) / 100, 2) for x in re.findall(r"\b(\d{2,3})\b", s) if 30 <= int(x) <= 600]

def classify(pts):
    ordered = sorted({p["t"]: p for p in pts}.values(), key=lambda x: x["t"])
    n = len(ordered)
    for i, it in enumerate(ordered):
        if n == 1: it["type"] = "high" if it["h"] >= 2.5 else "low"
        elif i == 0: it["type"] = "high" if it["h"] > ordered[1]["h"] else "low"
        elif i == n - 1: it["type"] = "high" if it["h"] > ordered[-2]["h"] else "low"
        else:
            p, nx = ordered[i - 1]["h"], ordered[i + 1]["h"]
            it["type"] = "high" if it["h"] >= p and it["h"] >= nx else ("low" if it["h"] <= p and it["h"] <= nx else ("high" if it["h"] > p else "low"))
    return ordered

def parse_html(html, now):
    tp = TableParser(); tp.feed(html)
    days = {}
    for tbl in tp.tables:
        is_cm = "cm" in " ".join(tbl[0]).lower() if tbl else False
        cur = None
        for row in tbl:
            found_d = None
            for c in row[:2]:
                found_d = find_date(c, now)
                if found_d: break
            cur = found_d or find_date(" ".join(row), now) or cur
            if not cur: continue
            pts = []
            for c in row:
                ts, hs = get_times(c), get_heights(c, is_cm)
                if ts and len(ts) == len(hs):
                    pts.extend({"t": t, "h": h} for t, h in zip(ts, hs))
            if not pts:
                ts = [t for c in row for t in get_times(c)]
                hs = [h for c in row for h in get_heights(c, is_cm)]
                pts = [{"t": t, "h": h} for t, h in zip(ts, hs)]
            if pts: days.setdefault(cur, []).extend(pts)
    return {k: classify(v) for k, v in days.items() if len(v) >= 2}, tp.tables

def main():
    now = datetime.now(VN_TZ)
    try:
        merged = json.load(open(OUTPUT_FILE, encoding="utf-8")).get("days", {}) if os.path.exists(OUTPUT_FILE) else {}
    except Exception:
        merged = {}
    added = 0
    for i, url in enumerate(URLS):
        html = fetch(url)
        if not html: continue
        found, tables = parse_html(html, now)
        print(f"[PARSE] trang-{i+1}: {len(found)} ngày (tables={len(tables)})", flush=True)
        if not found and i == 0:
            if tables:
                big = max(tables, key=len)
                print(f"[DIAG TABLE] rows={len(big)} sample={big[:4]}", flush=True)
            txt = " ".join(re.sub(r"(?is)<(script|style).*?</\1>|<[^>]+>", " ", html).split())
            for kw in ("19/12", "20/12", "Nước lớn", "Triều", "00:", "06:", "12:"):
                p = txt.lower().find(kw.lower())
                if p != -1:
                    print(f"[DIAG '{kw}'] {txt[max(0,p-60):p+260]}", flush=True)
                    break
            for idx, sc in enumerate(re.findall(r"(?is)<script[^>]*>(.*?)</script>", html)):
                if any(k in sc.lower() for k in ("trieu", "tide", "datasets", "series", "2026-12")):
                    print(f"[DIAG SCRIPT #{idx}] {' '.join(sc.split())[:260]}", flush=True)
                    break
        merged.update(found); added += len(found)
    min_d = (now - timedelta(days=3)).strftime("%Y-%m-%d")
    pruned = {k: v for k, v in sorted(merged.items()) if k >= min_d}
    payload = {"engine_version": "v7.1.2", "source": "thegioimoicau.com/dia-danh/sai-gon", "updated_at": now.strftime("%Y-%m-%d %H:%M:%S +07:00"), "stations": STATIONS_V712, "days": pruned}
    with open(OUTPUT_FILE, "w", encoding="utf-8") as f: json.dump(payload, f, ensure_ascii=False, indent=2)
    print(f"[OK] Đồng bộ {added} ngày mới • Tổng {len(pruned)} ngày", flush=True)

if __name__ == "__main__":
    main()
    
