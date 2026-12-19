import json
import os
import re
import subprocess
import urllib.request
from datetime import datetime, timedelta, timezone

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


def fetch_html(url: str) -> str:
    # Cách 1: urllib kèm header trình duyệt đầy đủ
    try:
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": UA,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "vi-VN,vi;q=0.9,en-US;q=0.8,en;q=0.7",
                "Referer": "https://thegioimoicau.com/",
            },
        )
        with urllib.request.urlopen(req, timeout=25) as resp:
            html = resp.read().decode("utf-8", errors="ignore")
            if len(html) > 500:
                print(f"[FETCH urllib] {url} -> {resp.status} ({len(html)} bytes)")
                return html
    except Exception as exc:
        print(f"[WARN urllib] {url}: {exc}")

    # Cách 2: Dự phòng bằng curl (vượt tường lửa TLS cơ bản tốt hơn)
    try:
        res = subprocess.run(
            [
                "curl", "-sSL", "--max-time", "25",
                "-A", UA,
                "-H", "Accept-Language: vi-VN,vi;q=0.9",
                "-H", "Referer: https://thegioimoicau.com/",
                url,
            ],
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


def clean_html_to_text(html: str) -> str:
    html = re.sub(r"(?is)<script.*?>.*?</script>", " ", html)
    html = re.sub(r"(?is)<style.*?>.*?</style>", " ", html)
    html = re.sub(r"(?i)</(tr|div|p|li|h[1-6]|br)>", "\n", html)
    html = re.sub(r"(?i)</(td|th|span)>", " | ", html)
    text = re.sub(r"<[^>]+>", " ", html)
    text = text.replace("&nbsp;", " ")
    text = re.sub(r"(\d),(\d)", r"\1.\2", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{2,}", "\n", text)
    return text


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
            prev_h = ordered[i - 1]["h"]
            next_h = ordered[i + 1]["h"]
            if item["h"] >= prev_h and item["h"] >= next_h:
                item["type"] = "high"
            elif item["h"] <= prev_h and item["h"] <= next_h:
                item["type"] = "low"
            else:
                item["type"] = "high" if item["h"] > prev_h else "low"
    return ordered


def extract_pairs(block: str) -> list:
    # Giới hạn tối đa 1500 ký tự cho mỗi khối ngày để tránh dính sang phần khác
    chunk = block[:1500]
    no_next_time = r"(?:(?![0-2]?\d[:h][0-5]\d)[\s\S]){0,65}?"

    # 1) Giờ -> Mực nước (đơn vị m)
    raw = re.findall(
        rf"\b([0-2]?\d)[:h]([0-5]\d)\b{no_next_time}(\d(?:\.\d{{1,2}})?)\s*m\b",
        chunk,
        flags=re.IGNORECASE,
    )
    pts = []
    for hh, mm, h_str in raw:
        h_val = round(float(h_str), 2)
        if 0 <= int(hh) <= 23 and 0.0 <= h_val <= 6.0:
            pts.append({"t": f"{int(hh):02d}:{int(mm):02d}", "h": h_val})

    # 2) Dự phòng: Giờ -> Mực nước (đơn vị cm)
    if len(pts) < 2:
        raw_cm = re.findall(
            rf"\b([0-2]?\d)[:h]([0-5]\d)\b{no_next_time}(\d{{2,3}})\s*cm\b",
            chunk,
            flags=re.IGNORECASE,
        )
        for hh, mm, cm_str in raw_cm:
            h_val = round(int(cm_str) / 100.0, 2)
            if 0 <= int(hh) <= 23 and 0.0 <= h_val <= 6.0:
                pts.append({"t": f"{int(hh):02d}:{int(mm):02d}", "h": h_val})

    # 3) Dự phòng: Mực nước (m) đứng trước Giờ
    if len(pts) < 2:
        raw_rev = re.findall(
            r"\b(\d(?:\.\d{1,2})?)\s*m\b(?:(?!\d(?:\.\d{1,2})?\s*m)[\s\S]){0,65}?\b([0-2]?\d)[:h]([0-5]\d)\b",
            chunk,
            flags=re.IGNORECASE,
        )
        for h_str, hh, mm in raw_rev:
            h_val = round(float(h_str), 2)
            if 0 <= int(hh) <= 23 and 0.0 <= h_val <= 6.0:
                pts.append({"t": f"{int(hh):02d}:{int(mm):02d}", "h": h_val})

    # 4) Dự phòng: Giờ -> Số thập phân (không ghi chữ m)
    if len(pts) < 2:
        raw_num = re.findall(
            rf"\b([0-2]?\d)[:h]([0-5]\d)\b{no_next_time}\b([0-5]\.\d{{1,2}})\b",
            chunk,
            flags=re.IGNORECASE,
        )
        for hh, mm, h_str in raw_num:
            h_val = round(float(h_str), 2)
            if 0 <= int(hh) <= 23 and 0.0 <= h_val <= 6.0:
                pts.append({"t": f"{int(hh):02d}:{int(mm):02d}", "h": h_val})

    return pts


def resolve_year(day: int, month: int, explicit_year, now_vn: datetime) -> int:
    if explicit_year:
        return int(explicit_year)
    year = now_vn.year
    if now_vn.month == 12 and month == 1:
        year += 1
    elif now_vn.month == 1 and month == 12:
        year -= 1
    return year


def parse_days_from_html(html: str, now_vn: datetime) -> dict:
    text = clean_html_to_text(html)
    date_pattern = re.compile(
        r"(?:\b(\d{1,2})[/-](\d{1,2})(?:[/-](\d{4}))?\b)"
        r"|(?:ngày\s+(\d{1,2})\s+tháng\s+(\d{1,2})(?:\s+năm\s+(\d{4}))?)",
        flags=re.IGNORECASE,
    )
    matches = list(date_pattern.finditer(text))
    print(f"[PARSE] Tìm thấy {len(matches)} mốc ngày tiềm năng")
    parsed = {}

    for idx, m in enumerate(matches):
        day = int(m.group(1) or m.group(4))
        month = int(m.group(2) or m.group(5))
        explicit_year = m.group(3) or m.group(6)

        if not (1 <= day <= 31 and 1 <= month <= 12):
            continue

        year = resolve_year(day, month, explicit_year, now_vn)
        start = m.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
        block = text[start:end]

        pts = extract_pairs(block)
        if len(pts) >= 2:
            iso_date = f"{year:04d}-{month:02d}-{day:02d}"
            parsed[iso_date] = classify_extrema(pts)

    if not parsed:
        # In đoạn mẫu ra log Actions để biết ngay HTML đang trả về gì
        sample = text[:500].replace("\n", " // ")
        print(f"[DEBUG TEXT SAMPLE] {sample}")

    return parsed


def load_existing() -> dict:
    if os.path.exists(OUTPUT_FILE):
        try:
            with open(OUTPUT_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}
    return {}


def main():
    now_vn = datetime.now(VN_TZ)
    existing = load_existing()
    merged_days = dict(existing.get("days", {}))

    fetched_count = 0
    for url in URLS:
        html = fetch_html(url)
        if not html:
            continue
        new_days = parse_days_from_html(html, now_vn)
        for k, v in new_days.items():
            merged_days[k] = v
            fetched_count += 1

    min_date = (now_vn - timedelta(days=3)).strftime("%Y-%m-%d")
    pruned_days = {k: v for k, v in sorted(merged_days.items()) if k >= min_date}

    payload = {
        "engine_version": "v7.1.2",
        "source": "thegioimoicau.com/dia-danh/sai-gon",
        "updated_at": now_vn.strftime("%Y-%m-%d %H:%M:%S +07:00"),
        "stations": STATIONS_V712,
        "days": pruned_days,
    }

    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

    print(
        f"[OK] Đồng bộ {fetched_count} ngày mới • Tổng {len(pruned_days)} ngày trong {OUTPUT_FILE}"
    )


if __name__ == "__main__":
    main()
    
