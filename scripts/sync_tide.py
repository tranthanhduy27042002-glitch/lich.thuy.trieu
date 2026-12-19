import json
import os
import re
import urllib.request
from datetime import datetime, timedelta, timezone

VN_TZ = timezone(timedelta(hours=7))
OUTPUT_FILE = "tide_data.json"

URLS = [
    "https://thegioimoicau.com/dia-danh/sai-gon/trang-1",
    "https://thegioimoicau.com/dia-danh/sai-gon/trang-2",
]

# Bộ thông số hiệu chỉnh chuẩn v7.1.2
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


def fetch_html(url: str) -> str:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": (
                "Mozilla/5.0 (Linux; Android 14; Mobile) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Mobile Safari/537.36"
            ),
            "Accept-Language": "vi-VN,vi;q=0.9,en;q=0.8",
        },
    )
    with urllib.request.urlopen(req, timeout=25) as resp:
        return resp.read().decode("utf-8", errors="ignore")


def clean_html_to_text(html: str) -> str:
    html = re.sub(r"(?is)<script.*?>.*?</script>", " ", html)
    html = re.sub(r"(?is)<style.*?>.*?</style>", " ", html)
    html = re.sub(r"(?i)</(tr|div|p|li|h[1-6]|br|td|th)>", "\n", html)
    text = re.sub(r"<[^>]+>", " ", html)
    text = text.replace("&nbsp;", " ").replace(",", ".")
    return re.sub(r"[ \t]+", " ", text)


def classify_extrema(points: list) -> list:
    """Tự động gắn nhãn high (Nước Lớn) / low (Nước Ròng) theo đỉnh và đáy."""
    if not points:
        return points
    # Sắp xếp tăng dần theo giờ trong ngày và loại trùng giờ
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


def parse_days_from_html(html: str, current_year: int) -> dict:
    text = clean_html_to_text(html)
    # Tách theo các mốc ngày dd/mm/yyyy hoặc dd/mm
    date_pattern = re.compile(r"\b(\d{1,2})/(\d{1,2})(?:/(\d{4}))?\b")
    matches = list(date_pattern.finditer(text))
    parsed = {}

    for idx, m in enumerate(matches):
        day = int(m.group(1))
        month = int(m.group(2))
        year = int(m.group(3)) if m.group(3) else current_year

        if not (1 <= day <= 31 and 1 <= month <= 12):
            continue

        start = m.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
        block = text[start:end]

        # Tìm các cặp Giờ (HH:MM) và Mực nước (X.XX m hoặc XXX cm)
        pairs = re.findall(
            r"\b([0-2]?\d:[0-5]\d)\b[^\d\n]{0,40}?(\d(?:\.\d{1,2})?)\s*m\b",
            block,
            flags=re.IGNORECASE,
        )
        if not pairs:
            # Dự phòng trường hợp trang hiển thị theo cm
            cm_pairs = re.findall(
                r"\b([0-2]?\d:[0-5]\d)\b[^\d\n]{0,40}?(\d{2,3})\s*cm\b",
                block,
                flags=re.IGNORECASE,
            )
            pairs = [(t, f"{int(cm)/100:.2f}") for t, cm in cm_pairs]

        if len(pairs) < 2:
            continue

        iso_date = f"{year:04d}-{month:02d}-{day:02d}"
        pts = []
        for t_str, h_str in pairs:
            hh, mm = t_str.split(":")
            h_val = round(float(h_str), 2)
            if 0.0 <= h_val <= 6.0:
                pts.append({"t": f"{int(hh):02d}:{int(mm):02d}", "h": h_val})

        if len(pts) >= 2:
            parsed[iso_date] = classify_extrema(pts)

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
        try:
            html = fetch_html(url)
            new_days = parse_days_from_html(html, now_vn.year)
            for k, v in new_days.items():
                merged_days[k] = v
                fetched_count += 1
        except Exception as exc:
            print(f"[WARN] Không đọc được {url}: {exc}")

    # Giữ lại dữ liệu từ 3 ngày trước đến 30 ngày tới (tự dọn ngày quá cũ)
    min_date = (now_vn - timedelta(days=3)).strftime("%Y-%m-%d")
    pruned_days = {
        k: v for k, v in sorted(merged_days.items()) if k >= min_date
    }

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
        f"[OK] Đã đồng bộ {fetched_count} ngày mới • Tổng cộng {len(pruned_days)} ngày trong {OUTPUT_FILE}"
    )


if __name__ == "__main__":
    main()
  
