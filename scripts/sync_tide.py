import json
import os
import re
import subprocess
import urllib.request
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser

VN_TZ = timezone(timedelta(hours=7))
OUTPUT_FILE = "tide_data.json"

URLS = [
    "https://thegioimoicau.com/dia-danh/sai-gon/trang-1",
    "https://thegioimoicau.com/dia-danh/sai-gon/trang-2",
    "https://thegioimoicau.com/dia-danh/sai-gon/trang-3",
    "https://thegioimoicau.com/dia-danh/sai-gon/trang-4",
]

STATIONS_V712 = {
    "saigon": {
        "name": "Sài Gòn",
        "offsetMin": -12,
        "offsetCm": 0,
        "peakOffsetMin": 0,
        "troughOffsetMin": 0,
    },
    "dongnai": {
        "name": "Đồng Nai",
        "offsetMin": 23,
        "offsetCm": -6,
        "peakOffsetMin": 0,
        "troughOffsetMin": 0,
    },
    "hiepphuoc": {
        "name": "Hiệp Phước",
        "offsetMin": -11,
        "offsetCm": 6,
        "asymmetry": True,
        "peakOffsetMin": -8,
        "troughOffsetMin": 8,
    },
    "thienglieng": {
        "name": "Thiềng Liềng",
        "offsetMin": -141,
        "offsetCm": 14,
        "peakOffsetMin": 0,
        "troughOffsetMin": 0,
    },
    "cangio": {
        "name": "Cần Giờ",
        "offsetMin": -147,
        "offsetCm": 16,
        "peakOffsetMin": 0,
        "troughOffsetMin": 0,
    },
}

UA = (
    "Mozilla/5.0 (Linux; Android 14; Mobile) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Mobile Safari/537.36"
)


class TableExtractor(HTMLParser):
    """Đọc toàn bộ thẻ <table> -> danh sách dòng -> danh sách ô chữ sạch."""

    def __init__(self):
        super().__init__()
        self.tables = []
        self._in_table = 0
        self._cur_table = []
        self._in_tr = False
        self._cur_row = []
        self._in_cell = False
        self._cur_cell = []
        self._skip_depth = 0

    def handle_starttag(self, tag, attrs):
        t = tag.lower()
        if t in ("script", "style"):
            self._skip_depth += 1
            return
        if t == "table":
            self._in_table += 1
            if self._in_table == 1:
                self._cur_table = []
        elif t == "tr" and self._in_table >= 1:
            self._in_tr = True
            self._cur_row = []
        elif t in ("td", "th") and self._in_tr:
            self._in_cell = True
            self._cur_cell = []
        elif t == "br" and self._in_cell:
            self._cur_cell.append(" ")

    def handle_endtag(self, tag):
        t = tag.lower()
        if t in ("script", "style"):
            if self._skip_depth > 0:
                self._skip_depth -= 1
            return
        if t in ("td", "th") and self._in_cell:
            txt = " ".join("".join(self._cur_cell).split())
            self._cur_row.append(txt)
            self._in_cell = False
            self._cur_cell = []
        elif t == "tr" and self._in_tr:
            if any(c.strip() for c in self._cur_row):
                self._cur_table.append(self._cur_row)
            self._in_tr = False
            self._cur_row = []
        elif t == "table" and self._in_table >= 1:
            if self._in_table == 1 and self._cur_table:
                self.tables.append(self._cur_table)
                self._cur_table = []
            self._in_table -= 1

    def handle_data(self, data):
        if self._skip_depth == 0 and self._in_cell:
            self._cur_cell.append(data)


def fetch_html(url: str) -> str:
    try:
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": UA,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "vi-VN,vi;q=0.9,en-US;q=0.8",
                "Referer": "https://thegioimoicau.com/",
            },
        )
        with urllib.request.urlopen(req, timeout=25) as resp:
            html = resp.read().decode("utf-8", errors="ignore")
            if len(html) > 500:
                print(f"[FETCH] {url} -> {resp.status} ({len(html)} bytes)")
                return html
    except Exception as exc:
        print(f"[WARN urllib] {url}: {exc}")

    try:
        res = subprocess.run(
            ["curl", "-sSL", "--max-time", "25", "-A", UA, url],
            capture_output=True,
            text=True,
            check=False,
        )
        html = res.stdout or ""
        print(f"[FETCH curl] {url} -> code={res.returncode} ({len(html)} bytes)")
        return html
    except Exception as exc:
        print(f"[WARN curl] {url}: {exc}")
        return ""


def normalize_num(s: str) -> str:
    return re.sub(r"(\d),(\d)", r"\1.\2", s.replace("\r", " "))


def resolve_year(month: int, explicit_year, now_vn: datetime) -> int:
    if explicit_year:
        y = int(explicit_year)
        return y if y >= 100 else 2000 + y
    y = now_vn.year
    if now_vn.month == 12 and month == 1:
        y += 1
    elif now_vn.month == 1 and month == 12:
        y -= 1
    return y


def find_date_in_text(text: str, now_vn: datetime):
    # YYYY-MM-DD
    m = re.search(r"\b(20\d{2})[-/](\d{1,2})[-/](\d{1,2})\b", text)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 1 <= d <= 31 and 1 <= mo <= 12:
            return f"{y:04d}-{mo:02d}-{d:02d}"

    # DD/MM/YYYY hoặc DD-MM-YYYY hoặc DD.MM.YYYY hoặc DD/MM
    m = re.search(r"\b(\d{1,2})[/.-](\d{1,2})(?:[/.-](\d{2,4}))?\b", text)
    if m:
        d, mo, y_raw = int(m.group(1)), int(m.group(2)), m.group(3)
        if 1 <= d <= 31 and 1 <= mo <= 12:
            y = resolve_year(mo, y_raw, now_vn)
            return f"{y:04d}-{mo:02d}-{d:02d}"

    # Ngày DD tháng MM
    m = re.search(
        r"ngày\s+(\d{1,2})\s+tháng\s+(\d{1,2})(?:\s+năm\s+(\d{4}))?",
        text,
        flags=re.IGNORECASE,
    )
    if m:
        d, mo, y_raw = int(m.group(1)), int(m.group(2)), m.group(3)
        if 1 <= d <= 31 and 1 <= mo <= 12:
            y = resolve_year(mo, y_raw, now_vn)
            return f"{y:04d}-{mo:02d}-{d:02d}"
    return None


def parse_times(text: str) -> list:
    times = []
    for m in re.finditer(
        r"\b([0-2]?\d)\s*[:hg]\s*([0-5]\d)(?:\s*(AM|PM|SA|CH))?\b",
        text,
        flags=re.IGNORECASE,
    ):
        hh, mm = int(m.group(1)), int(m.group(2))
        ampm = (m.group(3) or "").upper()
        if ampm in ("PM", "CH") and 1 <= hh <= 11:
            hh += 12
        elif ampm in ("AM", "SA") and hh == 12:
            hh = 0
        if 0 <= hh <= 23:
            times.append(f"{hh:02d}:{mm:02d}")
    return times


def parse_heights(text: str, is_cm_table: bool = False) -> list:
    s = normalize_num(text)
    # Xóa ngày và giờ trước để tránh bắt nhầm số
    s = re.sub(r"\b20\d{2}[-/]\d{1,2}[-/]\d{1,2}\b", " ", s)
    s = re.sub(r"\b\d{1,2}[/.-]\d{1,2}(?:[/.-]\d{2,4})?\b", " ", s)
    s = re.sub(r"\b[0-2]?\d\s*[:hg]\s*[0-5]\d(?:\s*(?:AM|PM|SA|CH))?\b", " ", s, flags=re.I)

    heights = []
    # Ưu tiên số có đơn vị m
    for m in re.finditer(r"(-?\d(?:\.\d{1,2})?)\s*m\b", s, flags=re.IGNORECASE):
        v = round(float(m.group(1)), 2)
        if -0.5 <= v <= 6.5:
            heights.append(v)
    if heights:
        return heights

    # Số có đơn vị cm
    for m in re.finditer(r"(-?\d{2,3}(?:\.\d+)?)\s*cm\b", s, flags=re.IGNORECASE):
        v = round(float(m.group(1)) / 100.0, 2)
        if -0.5 <= v <= 6.5:
            heights.append(v)
    if heights:
        return heights

    # Số thập phân không ghi đơn vị (VD: 3.85, 2.18)
    for m in re.finditer(r"(?<![\d.])(-?[0-5]\.\d{1,2})(?![\d.])", s):
        v = round(float(m.group(1)), 2)
        if -0.5 <= v <= 6.5:
            heights.append(v)
    if heights:
        return heights

    # Số nguyên 3 chữ số nếu bảng dùng cm (VD: 385, 218)
    if is_cm_table:
        for m in re.finditer(r"\b(\d{2,3})\b", s):
            v = round(int(m.group(1)) / 100.0, 2)
            if 0.3 <= v <= 6.0:
                heights.append(v)
    return heights


def classify_extrema(points: list) -> list:
    if not points:
        return points
    seen = {}
    for p in points:
        seen[p["t"]] = p
    ordered = sorted(seen.values(), key=lambda x: x["t"])
    n = len(ordered)
    if n == 1:
        ordered[0]["type"] = "high" if ordered[0]["h"] >= 2.5 else "low"
        return ordered
    for i, item in enumerate(ordered):
        if i == 0:
            item["type"] = "high" if item["h"] > ordered[1]["h"] else "low"
        elif i == n - 1:
            item["type"] = "high" if item["h"] > ordered[n - 2]["h"] else "low"
        else:
            prev_h, next_h = ordered[i - 1]["h"], ordered[i + 1]["h"]
            if item["h"] >= prev_h and item["h"] >= next_h:
                item["type"] = "high"
            elif item["h"] <= prev_h and item["h"] <= next_h:
                item["type"] = "low"
            else:
                item["type"] = "high" if item["h"] > prev_h else "low"
    return ordered


def parse_from_tables(html: str, now_vn: datetime) -> tuple:
    parser = TableExtractor()
    parser.feed(html)
    day_points = {}

    for tbl in parser.tables:
        header_text = " ".join(tbl[0]).lower() if tbl else ""
        is_cm = "cm" in header_text
        current_date = None

        for row in tbl:
            row_joined = " | ".join(row)
            found_date = None
            for cell in row[:2]:
                found_date = find_date_in_text(cell, now_vn)
                if found_date:
                    break
            if not found_date:
                found_date = find_date_in_text(row_joined, now_vn)
            if found_date:
                current_date = found_date
            if not current_date:
                continue

            pts = []
            # Cách A: Từng ô tự chứa cả giờ lẫn mực nước
            for cell in row:
                ct = parse_times(cell)
                ch = parse_heights(cell, is_cm)
                if ct and ch and len(ct) == len(ch):
                    for t_val, h_val in zip(ct, ch):
                        pts.append({"t": t_val, "h": h_val})

            # Cách B: Ô giờ và ô mực nước nằm tách nhau trong cùng dòng
            if not pts:
                all_t = []
                all_h = []
                for cell in row:
                    all_t.extend(parse_times(cell))
                    all_h.extend(parse_heights(cell, is_cm))
                if all_t and all_h:
                    for t_val, h_val in zip(all_t, all_h):
                        pts.append({"t": t_val, "h": h_val})

            if pts:
                day_points.setdefault(current_date, []).extend(pts)

    result = {}
    for iso_date, pts in day_points.items():
        if len(pts) >= 2:
            result[iso_date] = classify_extrema(pts)
    return result, parser.tables


def parse_from_blocks(html: str, now_vn: datetime) -> dict:
    clean = re.sub(r"(?is)<script.*?>.*?</script>", " ", html)
    clean = re.sub(r"(?is)<style.*?>.*?</style>", " ", clean)
    clean = re.sub(r"(?i)</(tr|div|p|li|h[1-6]|br|td|th)>", "\n", clean)
    clean = re.sub(r"<[^>]+>", " ", clean)
    clean = normalize_num(clean.replace("&nbsp;", " "))
    
