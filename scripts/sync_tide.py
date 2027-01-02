import json
import math
from datetime import datetime, timedelta, timezone

VN_TZ = timezone(timedelta(hours=7))
VN_OFFSET_MS = 7 * 3600 * 1000
J2000_UTC_MS = int(datetime(2000, 1, 1, 12, 0, 0, tzinfo=timezone.utc).timestamp() * 1000)
D2R = math.pi / 180.0
OUTPUT_FILE = "tide_data.json"


def build_east_constituents(semi_scale, diurnal_scale, lag_hours, m4_amp, ms4_amp, sa_amp, sa_phase=228, ssa_amp=0.04):
    def phase(base, speed):
        return round(((base + lag_hours * speed) % 360.0 + 360.0) % 360.0, 1)

    return [
        ("M2", round(0.79 * semi_scale, 3), phase(43, 28.9841)),
        ("S2", round(0.31 * semi_scale, 3), phase(88, 30.0)),
        ("N2", round(0.16 * semi_scale, 3), phase(22, 28.4397)),
        ("K2", round(0.09 * semi_scale, 3), phase(88, 30.0821)),
        ("K1", round(0.61 * diurnal_scale, 3), phase(315, 15.0411)),
        ("O1", round(0.45 * diurnal_scale, 3), phase(268, 13.943)),
        ("P1", round(0.19 * diurnal_scale, 3), phase(312, 14.9589)),
        ("Q1", round(0.09 * diurnal_scale, 3), phase(245, 13.3987)),
        ("M4", m4_amp, phase(86, 57.9682)),
        ("MS4", ms4_amp, phase(131, 58.9841)),
        ("Sa", sa_amp, sa_phase),
        ("Ssa", ssa_amp, 110),
    ]


# Tham chiếu Phú An (Sông Sài Gòn) theo mô hình Triều Cửu Long (Số 0 Hải đồ)
PHU_AN_Z0 = 2.48
PHU_AN_CONSTITUENTS = build_east_constituents(
    semi_scale=0.72, diurnal_scale=0.62, lag_hours=2.9,
    m4_amp=0.06, ms4_amp=0.036, sa_amp=0.20, sa_phase=230, ssa_amp=0.035,
)

# Metadata tương thích ngược với repo dieu-do-sa-lan (so với mốc chuẩn Phú An = 0p, 0cm)
STATIONS_V811 = {
    "saigon": {"name": "Sài Gòn (Phú An)", "offsetMin": 0, "offsetCm": 0, "amp": 1.0, "peakOffsetMin": 0, "troughOffsetMin": 0},
    "tanthuan": {"name": "Tân Thuận (Q.7)", "offsetMin": -15, "offsetCm": -1, "amp": 1.02, "peakOffsetMin": 0, "troughOffsetMin": 0},
    "dongnai_bennuoc": {"name": "Đồng Nai (Bến nước · Phú Thạnh)", "offsetMin": -8, "offsetCm": 0, "amp": 0.99, "peakOffsetMin": 0, "troughOffsetMin": 0},
    "dongnai": {"name": "Đồng Nai (Biên Hòa)", "offsetMin": 24, "offsetCm": 26, "amp": 0.99, "peakOffsetMin": 0, "troughOffsetMin": 0},
    "hiepphuoc": {"name": "Hiệp Phước", "offsetMin": -54, "offsetCm": -1, "amp": 1.07, "peakOffsetMin": 0, "troughOffsetMin": 0},
    "nhabe": {"name": "Nhà Bè", "offsetMin": -42, "offsetCm": -2, "amp": 1.05, "peakOffsetMin": 0, "troughOffsetMin": 0},
    "tdm": {"name": "Thủ Dầu Một", "offsetMin": 60, "offsetCm": 18, "amp": 0.90, "peakOffsetMin": 0, "troughOffsetMin": 0},
    "thienglieng": {"name": "Thiềng Liềng", "offsetMin": -132, "offsetCm": 6, "amp": 1.20, "peakOffsetMin": 0, "troughOffsetMin": 0},
    "cangio": {"name": "Cần Giờ (Lòng Tàu)", "offsetMin": -138, "offsetCm": 7, "amp": 1.22, "peakOffsetMin": 0, "troughOffsetMin": 0},
}


def astro_args(epoch_ms):
    t = (epoch_ms - J2000_UTC_MS) / 86400000.0
    T = t / 36525.0
    s = 218.3164477 + 13.17639648 * t - 0.0015786 * T * T
    h = 280.46646 + 0.98564736 * t + 0.0003032 * T * T
    p = 83.3532465 + 0.11140408 * t - 0.01032 * T * T
    tau = (((epoch_ms + VN_OFFSET_MS) / 3600000.0) % 24.0 + 24.0) % 24.0 * 15.0 + h - s
    return tau, s, h, p


def constituent_arg(name, tau, s, h, p):
    if name == "M2": return 2 * tau
    if name == "S2": return 2 * tau + 2 * s - 2 * h
    if name == "N2": return 2 * tau - s + p
    if name == "K2": return 2 * tau + 2 * s
    if name == "K1": return tau + s + 90
    if name == "O1": return tau - s - 90
    if name == "P1": return tau + s - 2 * h - 90
    if name == "Q1": return tau - 2 * s + p - 90
    if name == "M4": return 4 * tau
    if name == "MS4": return 4 * tau + 2 * s - 2 * h
    if name == "Sa": return h
    if name == "Ssa": return 2 * h
    return 0.0


def eval_phu_an(year, month, day, hour):
    day_utc_ms = int(datetime(year, month, day, 0, 0, 0, tzinfo=timezone.utc).timestamp() * 1000) - VN_OFFSET_MS
    epoch_ms = day_utc_ms + hour * 3600 * 1000
    tau, s, h, p = astro_args(epoch_ms)
    val = PHU_AN_Z0
    for cname, amp, phase in PHU_AN_CONSTITUENTS:
        val += amp * math.cos((constituent_arg(cname, tau, s, h, p) - phase) * D2R)
    return max(0.0, round(val, 2))


def main():
    now = datetime.now(VN_TZ)
    start_day = (now - timedelta(days=5)).date()
    days = {}
    for offset in range(96):  # 5 ngày quá khứ + hôm nay + 90 ngày tới
        d = start_day + timedelta(days=offset)
        iso = d.strftime("%Y-%m-%d")
        days[iso] = [eval_phu_an(d.year, d.month, d.day, hr) for hr in range(24)]

    payload = {
        "engine_version": "v8.1.1",
        "format": "hourly_24",
        "datum": "Số 0 Hải đồ (Triều Cửu Long · +2,30m từ Hòn Dấu)",
        "source": "trieucuulong.cuoilen.io.vn (12-constituent harmonic model · Phu An)",
        "updated_at": now.strftime("%Y-%m-%d %H:%M:%S +07:00"),
        "stations": STATIONS_V811,
        "days": days,
    }
    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    print(f"[OK] Đồng bộ Triều Cửu Long (Phú An) • {len(days)} ngày vào {OUTPUT_FILE}", flush=True)


if __name__ == "__main__":
    main()
