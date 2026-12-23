import streamlit as st
import streamlit.components.v1 as components
import requests
import html
import re
import math
import json
import time
from datetime import datetime, timezone, timedelta
from urllib.parse import urlencode

# Streamlit Cloud Secrets 우선 사용 (로컬 테스트 시 기본값 사용)
API_KEY = st.secrets.get(
    "API_KEY",
    "9265fd4ceb6e6cd8a8ba0ca1cbec46ed9879abb3522a8716a272a295cc040a48"
)
KST = timezone(timedelta(hours=9))

st.set_page_config(page_title="버스 하차 알리미", page_icon="🚌", layout="centered")

# TAGO citycode 앞 2자리 기준 시/도 매핑
PROVINCE_PREFIX_MAP = {
    "11": "서울", "21": "부산", "22": "대구", "23": "인천",
    "24": "광주", "25": "대전", "26": "울산", "12": "세종",
    "31": "경기", "32": "강원", "33": "충북", "34": "충남",
    "35": "전북", "36": "전남", "37": "경북", "38": "경남",
    "39": "제주",
}
PROVINCE_ORDER = [
    "서울", "경기", "인천", "부산", "대구", "대전", "광주", "울산", "세종",
    "강원", "충북", "충남", "전북", "전남", "경북", "경남", "제주"
]

def haversine_m(lat1, lon1, lat2, lon2):
    R = 6371000
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlam = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlam / 2) ** 2
    return 2 * R * math.atan2(math.sqrt(a), math.sqrt(1 - a))

def safe_float(val):
    try:
        f = float(val)
        return f if f != 0 else None
    except Exception:
        return None

def get_last4(veh_no):
    digits = re.findall(r"\d+", str(veh_no))
    if digits:
        return digits[-1][-4:]
    return str(veh_no)[-4:]

def format_bus_label(veh_no, is_low=False):
    last4 = get_last4(veh_no)
    return f"{last4} 저상" if is_low else last4

def natural_sort_key(text):
    return [int(tok) if tok.isdigit() else tok for tok in re.split(r"(\d+)", str(text))]

def wrap_station_name(name, line_len=6, max_lines=3):
    text = str(name).strip()
    if len(text) <= line_len:
        return [text]

    lines = []
    while text and len(lines) < max_lines:
        if len(text) <= line_len:
            lines.append(text)
            text = ""
            break
        if len(lines) == max_lines - 1:
            if len(text) > line_len + 1:
                lines.append(text[:line_len] + "…")
            else:
                lines.append(text)
            text = ""
            break
        cut = line_len
        for sep in (".", " "):
            idx = text.rfind(sep, 2, line_len + 1)
            if idx != -1:
                cut = idx + 1
                break
        lines.append(text[:cut].strip())
        text = text[cut:].strip()
    return lines

def get_bus_theme(selected_city, route_no, route_type):
    no = str(route_no)
    rt = str(route_type)
    city = str(selected_city)

    if any(k in no for k in ["급행", "M", "G"]) or any(k in rt for k in ["급행", "광역", "직행", "좌석"]) or (city == "서울특별시" and rt == "6"):
        label = "급행" if ("급행" in no or "급행" in rt) else "광역"
        return {"main": "#E03131", "line": "#F06565", "bg": "#FFF0F0", "border": "#FFA8A8", "label": label}

    if city == "서울특별시":
        if rt == "3":
            return {"main": "#386DE8", "line": "#749BF0", "bg": "#EDF2FF", "border": "#BAC8FF", "label": "간선"}
        elif rt == "4":
            return {"main": "#53B332", "line": "#84CC6B", "bg": "#F0FAE9", "border": "#B7E4A6", "label": "지선"}
        elif rt == "2":
            return {"main": "#53B332", "line": "#84CC6B", "bg": "#F0FAE9", "border": "#B7E4A6", "label": "마을"}
        elif rt == "5":
            return {"main": "#E5A50A", "line": "#F2C94C", "bg": "#FFFBEB", "border": "#FDE68A", "label": "순환"}
        elif rt == "1":
            return {"main": "#1C7ED6", "line": "#5CACEE", "bg": "#E7F5FF", "border": "#A5D8FF", "label": "공항"}

    if "지선" in rt:
        return {"main": "#53B332", "line": "#84CC6B", "bg": "#F0FAE9", "border": "#B7E4A6", "label": "지선"}
    if "마을" in rt:
        return {"main": "#53B332", "line": "#84CC6B", "bg": "#F0FAE9", "border": "#B7E4A6", "label": "마을"}
    if "순환" in rt:
        return {"main": "#E5A50A", "line": "#F2C94C", "bg": "#FFFBEB", "border": "#FDE68A", "label": "순환"}

    if "군산" in city:
        return {"main": "#E85D22", "line": "#F28C5E", "bg": "#FFF4ED", "border": "#FDBA74", "label": "일반"}
    if "전주" in city:
        return {"main": "#7CB342", "line": "#A4CF6E", "bg": "#F4FBE8", "border": "#C5E1A5", "label": "일반"}

    return {"main": "#386DE8", "line": "#749BF0", "bg": "#EDF2FF", "border": "#BAC8FF", "label": "일반"}

def apply_theme_css(theme):
    st.markdown(f"""
    <style>
    :root {{
        --bus-main: {theme['main']};
        --bus-line: {theme['line']};
        --bus-bg: {theme['bg']};
        --bus-border: {theme['border']};
    }}
    </style>
    """, unsafe_allow_html=True)

def scroll_to_top():
    components.html("""
    <script>
        try {
            const mainSection = window.parent.document.querySelector('section.main');
            if (mainSection) mainSection.scrollTo({ top: 0, behavior: 'smooth' });
            const appView = window.parent.document.querySelector('[data-testid="stAppViewContainer"]');
            if (appView) appView.scrollTo({ top: 0, behavior: 'smooth' });
            window.parent.scrollTo({ top: 0, behavior: 'smooth' });
        } catch (e) {}
    </script>
    """, height=0)

# 최초 접속 시 자동으로 현재 위치(GPS) 요청 JS (부모 창 navigator 우선 사용)
def request_initial_location_js():
    components.html("""
    <script>
        (function() {
            try {
                const win = window.parent || window;
                const url = new URL(win.location.href);
                if (url.searchParams.has("init_lat") || url.searchParams.has("init_loc")) return;
                const geo = (win.navigator && win.navigator.geolocation) ? win.navigator.geolocation : navigator.geolocation;
                if (!geo) {
                    url.searchParams.set("init_loc", "none");
                    win.location.replace(url.toString());
                    return;
                }
                geo.getCurrentPosition(
                    function(pos) {
                        url.searchParams.set("init_lat", pos.coords.latitude.toFixed(5));
                        url.searchParams.set("init_lon", pos.coords.longitude.toFixed(5));
                        win.location.replace(url.toString());
                    },
                    function(err) {
                        url.searchParams.set("init_loc", "denied");
                        win.location.replace(url.toString());
                    },
                    { enableHighAccuracy: false, timeout: 7000, maximumAge: 300000 }
                );
            } catch (e) {}
        })();
    </script>
    """, height=0)

# 4단계 버튼 클릭 시 GPS 위치 요청 JS
def request_phone_gps():
    components.html("""
    <script>
        try {
            const win = window.parent || window;
            const geo = (win.navigator && win.navigator.geolocation) ? win.navigator.geolocation : navigator.geolocation;
            if (!geo) {
                alert("이 브라우저에서는 위치 정보를 지원하지 않습니다.");
            } else {
                geo.getCurrentPosition(
                    function(pos) {
                        const url = new URL(win.location.href);
                        url.searchParams.set("lat", pos.coords.latitude.toFixed(6));
                        url.searchParams.set("lon", pos.coords.longitude.toFixed(6));
                        url.searchParams.set("gps_auto", "1");
                        win.location.href = url.toString();
                    },
                    function(err) {
                        alert("위치 정보를 가져오지 못했습니다. 브라우저 위치 권한을 허용해 주세요.");
                    },
                    { enableHighAccuracy: true, timeout: 10000, maximumAge: 0 }
                );
            }
        } catch (e) {}
    </script>
    """, height=0)

# GPS 좌표 -> 한국어 주소 역지오코딩 (BigDataCloud 우선 + Nominatim 예비)
@st.cache_data(ttl=1800)
def reverse_geocode_region(lat, lon):
    # 1순위: BigDataCloud (빠르고 무료, 클라우드 차단 없음)
    try:
        res = requests.get(
            "https://api.bigdatacloud.net/data/reverse-geocode-client",
            params={"latitude": lat, "longitude": lon, "localityLanguage": "ko"},
            timeout=5
        )
        data = res.json()
        parts = [
            data.get("city", ""),
            data.get("locality", ""),
            data.get("principalSubdivision", "")
        ]
        admin_list = data.get("localityInfo", {}).get("administrative", [])
        for a in admin_list:
            if a.get("name"):
                parts.append(a["name"])
        text = " ".join([p for p in parts if p])
        if text.strip():
            return text
    except Exception:
        pass

    # 2순위: OpenStreetMap Nominatim
    try:
        res = requests.get(
            "https://nominatim.openstreetmap.org/reverse",
            params={"format": "json", "lat": lat, "lon": lon, "accept-language": "ko"},
            headers={"User-Agent": "BusArrivalAlarmApp/1.0"},
            timeout=5
        )
        data = res.json()
        addr = data.get("address", {})
        candidates = [
            addr.get("city", ""),
            addr.get("county", ""),
            addr.get("town", ""),
            addr.get("province", ""),
            addr.get("state", ""),
            data.get("display_name", "")
        ]
        return " ".join([c for c in candidates if c])
    except Exception:
        return ""

# 실시간 인터랙티브 지도 렌더링 (OpenStreetMap 무료 타일)
def render_route_map(stations, cur_ord, target_ord, bus_lat, bus_lon, theme, user_lat=None, user_lon=None, height=280):
    pts = []
    target_pt = None
    cur_st_pt = None
    for s in stations:
        if s.get("lat") and s.get("lon"):
            pts.append([s["lat"], s["lon"], s["name"], s["ord"]])
            if s["ord"] == target_ord:
                target_pt = [s["lat"], s["lon"], s["name"]]
            if s["ord"] == cur_ord:
                cur_st_pt = [s["lat"], s["lon"], s["name"]]

    if not pts:
        st.info("이 노선은 지도 좌표 정보를 제공하지 않습니다.")
        return

    b_lat = bus_lat if bus_lat else (cur_st_pt[0] if cur_st_pt else pts[0][0])
    b_lon = bus_lon if bus_lon else (cur_st_pt[1] if cur_st_pt else pts[0][1])

    pts_json = json.dumps(pts, ensure_ascii=False)
    target_json = json.dumps(target_pt, ensure_ascii=False)
    user_json = json.dumps([user_lat, user_lon] if (user_lat and user_lon) else None)

    map_html = f"""
    <!DOCTYPE html>
    <html>
    <head>
        <meta charset="utf-8" />
        <link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" />
        <script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
        <style>
            html, body, #map {{ margin: 0; padding: 0; width: 100%; height: 100%; border-radius: 12px; }}
            .emoji-pin {{ font-size: 22px; text-align: center; line-height: 24px; filter: drop-shadow(0 2px 3px rgba(0,0,0,0.35)); }}
        </style>
    </head>
    <body>
        <div id="map"></div>
        <script>
            const pts = {pts_json};
            const targetPt = {target_json};
            const userPt = {user_json};
            const busLat = {b_lat};
            const busLon = {b_lon};

            const map = L.map('map', {{ zoomControl: true }}).setView([busLat, busLon], 14);
            L.tileLayer('https://tile.openstreetmap.org/{{z}}/{{x}}/{{y}}.png', {{
                maxZoom: 19,
                attribution: '&copy; OpenStreetMap'
            }}).addTo(map);

            const latlngs = pts.map(p => [p[0], p[1]]);
            L.polyline(latlngs, {{ color: '{theme["main"]}', weight: 5, opacity: 0.85 }}).addTo(map);

            pts.forEach(p => {{
                L.circleMarker([p[0], p[1]], {{
                    radius: 4, color: '{theme["main"]}', fillColor: '#ffffff', fillOpacity: 1, weight: 2
                }}).bindPopup(p[2]).addTo(map);
            }});

            if (targetPt) {{
                const targetIcon = L.divIcon({{ className: 'emoji-pin', html: '🔔', iconSize: [24, 24], iconAnchor: [12, 12] }});
                L.marker([targetPt[0], targetPt[1]], {{ icon: targetIcon }}).bindPopup('하차: ' + targetPt[2]).addTo(map);
            }}

            if (userPt) {{
                const userIcon = L.divIcon({{ className: 'emoji-pin', html: '📍', iconSize: [24, 24], iconAnchor: [12, 20] }});
                L.marker([userPt[0], userPt[1]], {{ icon: userIcon }}).bindPopup('내 위치').addTo(map);
            }}

            const busIcon = L.divIcon({{ className: 'emoji-pin', html: '🚌', iconSize: [26, 26], iconAnchor: [13, 13] }});
            L.marker([busLat, busLon], {{ icon: busIcon }}).bindPopup('현재 버스 위치').addTo(map);
        </script>
    </body>
    </html>
    """
    components.html(map_html, height=height)

# 기본 + 모바일 최적화 + 도착 알람 설정 팝업 CSS
st.markdown("""
<style>
:root {
    --bus-main: #386DE8;
    --bus-line: #749BF0;
    --bus-bg: #EDF2FF;
    --bus-border: #BAC8FF;
}

[data-stale="true"] {
    opacity: 1 !important;
    transition: none !important;
}
[data-testid="stStatusWidget"] {
    visibility: hidden;
}

.block-container {
    padding-top: 3.4rem !important;
    padding-bottom: 3rem !important;
}

.route-header {
    margin: 0 0 10px 0;
    line-height: 1.35;
}
.route-no {
    font-size: 1.55rem;
    font-weight: 800;
    color: var(--bus-main);
    letter-spacing: -0.02em;
}
.route-rest {
    font-size: 0.96rem;
    font-weight: 600;
    color: #334155;
}

.st-key-btn_change_target button {
    background: transparent !important;
    border: none !important;
    box-shadow: none !important;
    padding: 0 !important;
    min-height: 0 !important;
    height: auto !important;
    color: #334155 !important;
    text-decoration: underline !important;
    text-underline-offset: 4px !important;
    text-decoration-thickness: 1.5px !important;
    font-size: 0.95rem !important;
    font-weight: 700 !important;
    justify-content: flex-start !important;
}
.st-key-btn_change_target button:hover {
    color: var(--bus-main) !important;
}

.dlg-sub {
    text-align: center;
    color: #64748b;
    font-size: 0.88rem;
    margin-top: -8px;
    margin-bottom: 14px;
}
.dlg-route-bar {
    display: flex;
    align-items: center;
    gap: 8px;
    padding-bottom: 12px;
    border-bottom: 1px solid #f1f5f9;
    margin-bottom: 4px;
}
.dlg-route-badge {
    color: white;
    font-size: 0.74rem;
    font-weight: 700;
    padding: 2px 7px;
    border-radius: 5px;
    line-height: 1.3;
}
.dlg-route-no {
    font-size: 1.05rem;
    font-weight: 800;
    color: #0f172a;
}

[data-testid="stDialog"] [data-testid="stHorizontalBlock"] {
    flex-direction: row !important;
    flex-wrap: nowrap !important;
    align-items: center !important;
    gap: 6px !important;
    border-bottom: 1px solid #f1f5f9;
}
[data-testid="stDialog"] [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:first-child {
    flex: 1 1 auto !important;
    width: auto !important;
    min-width: 0 !important;
}
[data-testid="stDialog"] [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:last-child {
    flex: 0 0 42px !important;
    width: 42px !important;
    min-width: 42px !important;
    display: flex !important;
    justify-content: flex-end !important;
}
[data-testid="stDialog"] [data-testid="stVerticalBlock"] {
    gap: 0rem !important;
}

.tl-row {
    display: flex;
    align-items: center;
    min-height: 46px;
}
.tl-line-col {
    position: relative;
    width: 24px;
    height: 46px;
    display: flex;
    align-items: center;
    justify-content: center;
    flex-shrink: 0;
    margin-right: 8px;
}
.tl-vline {
    position: absolute;
    left: 50%;
    transform: translateX(-50%);
    width: 3.5px;
    background: var(--bus-line);
    z-index: 1;
}
.tl-vline-full { top: 0; bottom: 0; }
.tl-vline-first { top: 50%; bottom: 0; }
.tl-vline-last { top: 0; bottom: 50%; }
.tl-dot {
    position: relative;
    z-index: 2;
    width: 10px;
    height: 10px;
    border-radius: 50%;
    background: white;
    border: 2.5px solid var(--bus-main);
    box-sizing: border-box;
}
.tl-dot.active {
    width: 13px;
    height: 13px;
    background: #f59e0b;
    border: 2.5px solid #d97706;
}
.tl-name {
    flex: 1;
    font-size: 0.9rem;
    font-weight: 500;
    color: #1e293b;
    line-height: 1.25;
    padding-right: 6px;
    overflow: hidden;
    text-overflow: ellipsis;
}
.tl-name.active {
    font-weight: 800;
    color: #0f172a;
}
.tl-meta {
    font-size: 0.78rem;
    color: #64748b;
    white-space: nowrap;
}

[data-testid="stDialog"] [class*="st-key-chg_st_"] button {
    width: 34px !important;
    height: 34px !important;
    min-height: 34px !important;
    padding: 0 !important;
    border-radius: 50% !important;
    border: 1px solid #e2e8f0 !important;
    background: #ffffff !important;
    font-size: 0.95rem !important;
    display: flex !important;
    align-items: center !important;
    justify-content: center !important;
}
[data-testid="stDialog"] [class*="st-key-chg_st_"] button[kind="primary"] {
    background: #fef3c7 !important;
    border-color: #f59e0b !important;
}

.remain-stops {
    font-size: 2.15rem;
    font-weight: 800;
    color: #0f172a;
    line-height: 1.15;
    margin-top: 2px;
}
.remain-time {
    font-size: 1.15rem;
    font-weight: 700;
    color: #475569;
    margin-top: 2px;
}

.stop-status-box {
    background: var(--bus-bg);
    border: 1px solid var(--bus-border);
    color: #0f172a;
    text-align: center;
    font-size: 1.02rem;
    font-weight: 700;
    padding: 13px 16px;
    border-radius: 12px;
    margin: 10px 0 14px 0;
}

.passed-box {
    background: #fef3c7;
    border: 1px solid #fcd34d;
    color: #92400e;
    text-align: center;
    padding: 14px 16px;
    border-radius: 12px;
    margin: 10px 0 14px 0;
    line-height: 1.5;
}
.passed-box .passed-title { font-weight: 800; font-size: 0.98rem; }
.passed-box .passed-stop { font-weight: 700; font-size: 0.95rem; margin-top: 2px; }

.svg-desktop { display: block; }
.svg-mobile { display: none; }

@keyframes pulse-alert {
    0% { box-shadow: 0 0 0 0 rgba(255, 59, 48, 0.7); transform: scale(1); }
    50% { box-shadow: 0 0 0 14px rgba(255, 59, 48, 0); transform: scale(1.015); }
    100% { box-shadow: 0 0 0 0 rgba(255, 59, 48, 0); transform: scale(1); }
}
@keyframes slide-station {
    0% { opacity: 0.35; transform: translateX(32px); }
    100% { opacity: 1; transform: translateX(0); }
}
@keyframes pop-current {
    0% { transform: scale(0.8); opacity: 0.6; }
    50% { transform: scale(1.18); opacity: 1; }
    100% { transform: scale(1); opacity: 1; }
}
@keyframes arrow-wave {
    0%, 100% { opacity: 0.2; transform: translateX(-2px); }
    45% { opacity: 1; transform: translateX(2px); }
}
@keyframes spin-slow {
    0% { transform: rotate(0deg); }
    100% { transform: rotate(360deg); }
}

.refresh-pill-wrap {
    display: flex;
    justify-content: center;
    margin-top: 14px;
}
.refresh-pill {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    background: #f8fafc;
    border: 1px solid #e2e8f0;
    border-radius: 999px;
    padding: 5px 12px;
    font-size: 0.75rem;
    color: #64748b;
}
.refresh-pill svg {
    width: 13px;
    height: 13px;
    color: var(--bus-main);
    animation: spin-slow 4s linear infinite;
}

.track-moved { animation: slide-station 0.65s cubic-bezier(0.22, 1, 0.36, 1); }
.dot-moved { animation: pop-current 0.8s ease-out; }

.alert-banner {
    background: linear-gradient(135deg, #ff3b30, #d90429);
    color: white;
    padding: 20px;
    border-radius: 16px;
    text-align: center;
    animation: pulse-alert 1.4s infinite;
    margin: 10px 0 14px 0;
}
.alert-banner h2 { margin: 0 0 6px 0; color: white; font-size: 1.5rem; }
.alert-banner p { margin: 0; font-size: 1rem; opacity: 0.95; }

.arrive-banner {
    background: linear-gradient(135deg, #00b4d8, #0077b6);
    color: white;
    padding: 20px;
    border-radius: 16px;
    text-align: center;
    margin: 10px 0 14px 0;
}
.arrive-banner h2 { margin: 0 0 6px 0; color: white; font-size: 1.5rem; }
.arrive-banner p { margin: 0; font-size: 1rem; opacity: 0.95; }

a.st-link, a.st-link:hover, a.st-link:visited, a.st-link:active, a.st-link text, a.st-link tspan {
    cursor: pointer;
    text-decoration: none !important;
}
.st-link:hover circle.main-dot { stroke: #ef4444 !important; stroke-width: 4.5px !important; }
.st-link:hover text.st-label { fill: #ef4444 !important; font-weight: 800 !important; }

.subway-box {
    background: #f8fafc;
    border: 1px solid #e2e8f0;
    border-radius: 16px;
    padding: 18px 0;
    margin: 10px 0 16px 0;
    overflow: hidden;
}
.subway-track {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    width: 100%;
}
.st-node {
    flex: 1 1 0;
    min-width: 0;
    display: flex;
    flex-direction: column;
    align-items: center;
    text-align: center;
    box-sizing: border-box;
}
.st-ellipsis-node {
    flex: 0.45 1 0;
    min-width: 28px;
    display: flex;
    flex-direction: column;
    align-items: center;
    box-sizing: border-box;
}
.st-badge {
    height: 20px;
    line-height: 20px;
    font-size: 0.68rem;
    font-weight: 700;
    padding: 0 6px;
    border-radius: 999px;
    margin-bottom: 8px;
    white-space: nowrap;
}
.badge-cur { background: var(--bus-main); color: white; }
.badge-target { background: #f59e0b; color: white; }
.badge-alert { background: #ef4444; color: white; animation: pulse-alert 1.2s infinite; }
.badge-arrive { background: #0284c7; color: white; }
.badge-end { background: #64748b; color: white; }
.badge-empty { visibility: hidden; }

.st-dot-wrap {
    position: relative;
    width: 100%;
    height: 24px;
    display: flex;
    align-items: center;
    justify-content: center;
    margin-bottom: 8px;
}
.st-line-left, .st-line-right {
    position: absolute;
    top: 50%;
    width: 50%;
    height: 6px;
    background: var(--bus-line);
    transform: translateY(-50%);
    z-index: 1;
}
.st-line-left { left: 0; }
.st-line-right { right: 0; }
.st-line-dashed {
    position: absolute;
    top: 50%;
    left: 0;
    width: 100%;
    border-top: 5px dotted #94a3b8;
    transform: translateY(-50%);
    z-index: 1;
}

.st-dir-flow {
    position: absolute;
    right: -16px;
    top: 50%;
    transform: translateY(-50%);
    z-index: 4;
    display: flex;
    align-items: center;
    gap: 1px;
    background: var(--bus-bg);
    border: 1.5px solid var(--bus-border);
    border-radius: 999px;
    padding: 0 5px 1px 5px;
    height: 18px;
    line-height: 16px;
}
.st-dir-flow span {
    color: var(--bus-main);
    font-size: 13px;
    font-weight: 900;
    display: inline-block;
    animation: arrow-wave 1.2s infinite ease-in-out;
}
.st-dir-flow span:nth-child(1) { animation-delay: 0s; }
.st-dir-flow span:nth-child(2) { animation-delay: 0.2s; }
.st-dir-flow span:nth-child(3) { animation-delay: 0.4s; }

.st-skip-count {
    font-size: 0.72rem;
    font-weight: 700;
    color: #64748b;
    margin-top: 2px;
    white-space: nowrap;
}

.st-dot {
    position: relative;
    z-index: 2;
    width: 15px;
    height: 15px;
    border-radius: 50%;
    background: white;
    border: 4px solid var(--bus-line);
    box-sizing: border-box;
}
.dot-cur { width: 20px; height: 20px; border: 5px solid var(--bus-main); background: var(--bus-bg); }
.dot-target { width: 20px; height: 20px; border: 5px solid #f59e0b; background: #fef3c7; }
.dot-alert { width: 22px; height: 22px; border: 5px solid #ef4444; background: #fee2e2; }
.dot-arrive { width: 22px; height: 22px; border: 5px solid #0284c7; background: #e0f2fe; }
.dot-end { width: 17px; height: 17px; border: 4px solid #64748b; }

.st-name {
    width: 100%;
    font-size: 0.72rem;
    color: #334155;
    line-height: 1.25;
    padding: 0 3px;
    box-sizing: border-box;
    word-break: break-all;
    overflow-wrap: anywhere;
}
.name-bold { font-weight: 800; color: #0f172a; font-size: 0.76rem; }
.name-alert { font-weight: 800; color: #dc2626; font-size: 0.78rem; }

@media (max-width: 640px) {
    .block-container {
        padding-top: 3.6rem !important;
        padding-left: 0.85rem !important;
        padding-right: 0.85rem !important;
    }
    h1 {
        font-size: 1.55rem !important;
        margin-top: 0 !important;
        margin-bottom: 0.25rem !important;
        line-height: 1.3 !important;
    }
    .route-no { font-size: 1.35rem; }
    .route-rest { font-size: 0.88rem; }
    .remain-stops { font-size: 1.85rem; }
    .remain-time { font-size: 1.05rem; }

    .svg-desktop { display: none; }
    .svg-mobile { display: block; }

    .subway-box {
        padding: 14px 2px;
        margin: 8px 0 14px 0;
    }
    .st-badge {
        height: 18px;
        line-height: 18px;
        font-size: 0.58rem;
        padding: 0 5px;
        margin-bottom: 6px;
    }
    .st-dot-wrap {
        height: 20px;
        margin-bottom: 6px;
    }
    .st-line-left, .st-line-right { height: 5px; }
    .st-line-dashed { border-top-width: 4px; }
    .st-dot { width: 12px; height: 12px; border-width: 3px; }
    .dot-cur, .dot-target { width: 16px; height: 16px; border-width: 4px; }
    .dot-alert, .dot-arrive { width: 18px; height: 18px; border-width: 4px; }
    .dot-end { width: 14px; height: 14px; border-width: 3.5px; }

    .st-dir-flow {
        right: -11px;
        height: 14px;
        line-height: 12px;
        padding: 0 3px 1px 3px;
        border-width: 1px;
    }
    .st-dir-flow span { font-size: 10px; }

    .st-ellipsis-node { min-width: 24px; flex: 0.4 1 0; }
    .st-skip-count { font-size: 0.62rem; }
    .st-name { font-size: 0.64rem; line-height: 1.2; padding: 0 2px; }
    .name-bold { font-size: 0.67rem; }
    .name-alert { font-size: 0.69rem; }
}
</style>
""", unsafe_allow_html=True)

def play_chime():
    chime_js = """
    <script>
        const ctx = new (window.AudioContext || window.webkitAudioContext)();
        const notes = [659.25, 880.00];
        notes.forEach((freq, i) => {
            const osc = ctx.createOscillator();
            const gain = ctx.createGain();
            osc.type = 'triangle';
            osc.frequency.setValueAtTime(freq, ctx.currentTime + i * 0.25);
            gain.gain.setValueAtTime(0.4, ctx.currentTime + i * 0.25);
            gain.gain.exponentialRampToValueAtTime(0.01, ctx.currentTime + i * 0.25 + 0.4);
            osc.connect(gain);
            gain.connect(ctx.destination);
            osc.start(ctx.currentTime + i * 0.25);
            osc.stop(ctx.currentTime + i * 0.25 + 0.45);
        });
    </script>
    """
    components.html(chime_js, height=0)

@st.dialog("정류장 도착")
def show_arrival_dialog(target_name, veh_no):
    st.markdown(f"**{target_name}**에 도착했습니다.")
    st.write("알림을 끄고 종점까지 화면을 계속 보시겠습니까, 아니면 알람을 종료할까요?")
    st.write("")
    col1, col2 = st.columns(2)
    with col1:
        if st.button("🔕 알림 끄고 종점까지 보기", use_container_width=True):
            st.session_state.arrival_action = "continue_silent"
            st.session_state.selected_bus = veh_no
            st.rerun(scope="app")
    with col2:
        if st.button("🏠 알람 종료 (처음 화면)", type="primary", use_container_width=True):
            st.session_state.monitoring = False
            st.session_state.prev_cur_ord = None
            st.session_state.arrival_action = None
            st.rerun(scope="app")

@st.dialog("도착 알람 설정")
def show_change_target_dialog(stations, cur_ord, cur_target_ord, r_no, theme):
    upcoming = [s for s in stations if s["ord"] > cur_ord]
    if not upcoming:
        st.info("변경할 수 있는 다음 정류장이 없습니다.")
        return

    st.markdown('<div class="dlg-sub">도착 1개 전, 도착 시 알려드려요.</div>', unsafe_allow_html=True)
    badge_lbl = theme.get("label", "일반")
    st.markdown(
        f'<div class="dlg-route-bar">'
        f'<span class="dlg-route-badge" style="background:{theme["main"]};">{html.escape(badge_lbl)}</span>'
        f'<span class="dlg-route-no">{html.escape(r_no)}</span>'
        f'</div>',
        unsafe_allow_html=True
    )

    total_up = len(upcoming)
    with st.container(height=380, border=False):
        for idx, s in enumerate(upcoming):
            diff_s = s["ord"] - cur_ord
            is_cur_target = (s["ord"] == cur_target_ord)

            if total_up == 1:
                vline_html = ""
            elif idx == 0:
                vline_html = '<div class="tl-vline tl-vline-first"></div>'
            elif idx == total_up - 1:
                vline_html = '<div class="tl-vline tl-vline-last"></div>'
            else:
                vline_html = '<div class="tl-vline tl-vline-full"></div>'

            dot_cls = "tl-dot active" if is_cur_target else "tl-dot"
            name_cls = "tl-name active" if is_cur_target else "tl-name"

            c_info, c_bell = st.columns([8.2, 1.8], vertical_alignment="center")
            with c_info:
                st.markdown(
                    f'<div class="tl-row">'
                    f'<div class="tl-line-col">{vline_html}<div class="{dot_cls}"></div></div>'
                    f'<div class="{name_cls}">{html.escape(s["name"])}</div>'
                    f'<div class="tl-meta">{diff_s}정거장</div>'
                    f'</div>',
                    unsafe_allow_html=True
                )
            with c_bell:
                if st.button(
                    "🔔",
                    key=f"chg_st_{s['ord']}",
                    type="primary" if is_cur_target else "secondary",
                ):
                    st.session_state.target_ord = s["ord"]
                    st.session_state.target_name = s["name"]
                    st.session_state.arrival_action = None
                    st.rerun(scope="app")

# ==========================================
# 1. 부드러운 곡선 S자 노선도 SVG
# ==========================================
def build_zigzag_svg_markup(stations, bus_at_ord, picked_ord, selected_city, bus_num, route_id, theme, per_row, dx, dy, font_scale=1.0):
    radius = dy / 2
    ext = 16
    pad_x = int(radius + ext + 20)
    pad_y = 78

    rows = (len(stations) + per_row - 1) // per_row
    width = pad_x * 2 + (per_row - 1) * dx
    height = pad_y + (rows - 1) * dy + 56

    coords = []
    for idx, s in enumerate(stations):
        r = idx // per_row
        c = idx % per_row
        if r % 2 == 1:
            c = (per_row - 1) - c
        x = pad_x + c * dx
        y = pad_y + r * dy
        coords.append((x, y, s))

    path_parts = []
    turn_arrows = []
    for i, (x, y, s) in enumerate(coords):
        if i == 0:
            path_parts.append(f"M {x} {y}")
        else:
            px, py, _ = coords[i - 1]
            if y == py:
                path_parts.append(f"L {x} {y}")
            else:
                prev_row = (i - 1) // per_row
                mid_y = (py + y) / 2
                if prev_row % 2 == 0:
                    cx_start = px + ext
                    arc_x = cx_start + radius
                    path_parts.append(f"L {cx_start} {py} A {radius} {radius} 0 0 1 {cx_start} {y} L {x} {y}")
                else:
                    cx_start = px - ext
                    arc_x = cx_start - radius
                    path_parts.append(f"L {cx_start} {py} A {radius} {radius} 0 0 0 {cx_start} {y} L {x} {y}")

                turn_arrows.append(
                    f'<g>'
                    f'<circle cx="{arc_x}" cy="{mid_y}" r="11" fill="white" stroke="{theme["line"]}" stroke-width="2.5" />'
                    f'<path d="M {arc_x-4.2} {mid_y-1.8} L {arc_x} {mid_y+2.8} L {arc_x+4.2} {mid_y-1.8}" '
                    f'fill="none" stroke="{theme["main"]}" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" />'
                    f'</g>'
                )

    path_d = " ".join(path_parts)

    nodes_svg = []
    line_h = round(14.5 * font_scale, 1)
    for x, y, s in coords:
        ord_num = s["ord"]
        lines = wrap_station_name(s["name"], line_len=6, max_lines=3)

        is_picked = (picked_ord == ord_num)
        has_bus = ord_num in bus_at_ord

        fs_pick = round(12.2 * font_scale, 1)
        fs_bus = round(11.6 * font_scale, 1)
        fs_norm = round(11.0 * font_scale, 1)
        icon_size = round(20 * font_scale)

        if is_picked:
            circle = f'<circle class="main-dot" cx="{x}" cy="{y}" r="9" fill="#fef3c7" stroke="#f59e0b" stroke-width="4" />'
            label_style = f'font-weight="800" fill="#b45309" font-size="{fs_pick}" text-decoration="none"'
            badge = f'<text x="{x}" y="{y+30}" text-anchor="middle" font-size="{icon_size}">🔔</text>'
        elif has_bus:
            circle = f'<circle class="main-dot" cx="{x}" cy="{y}" r="8" fill="{theme["bg"]}" stroke="{theme["main"]}" stroke-width="3.5" />'
            label_style = f'font-weight="700" fill="{theme["main"]}" font-size="{fs_bus}" text-decoration="none"'
            badge = f'<text x="{x}" y="{y+30}" text-anchor="middle" font-size="{icon_size}">🚌</text>'
        else:
            circle = f'<circle class="main-dot" cx="{x}" cy="{y}" r="6" fill="white" stroke="{theme["line"]}" stroke-width="3" />'
            label_style = f'font-weight="500" fill="#334155" font-size="{fs_norm}" text-decoration="none"'
            badge = ""

        base_y = y - 16
        start_y = base_y - (len(lines) - 1) * line_h
        tspans = []
        for li, line_txt in enumerate(lines):
            esc_txt = html.escape(line_txt)
            if li == 0:
                tspans.append(f'<tspan x="{x}" y="{start_y}">{esc_txt}</tspan>')
            else:
                tspans.append(f'<tspan x="{x}" dy="{line_h}">{esc_txt}</tspan>')

        hit_area = f'<circle cx="{x}" cy="{y}" r="22" fill="transparent" />'
        text_el = f'<text class="st-label" text-anchor="middle" {label_style}>{"".join(tspans)}</text>'

        qs = urlencode({
            "city": selected_city,
            "bus": bus_num,
            "route": str(route_id),
            "pick": str(ord_num)
        })
        node_group = f'<a class="st-link" style="text-decoration:none;" href="?{qs}" target="_self"><g>{hit_area}{circle}{text_el}{badge}</g></a>'
        nodes_svg.append(node_group)

    return f"""
    <svg viewBox="0 0 {width} {height}" width="100%" style="display:block; height:auto;" xmlns="http://www.w3.org/2000/svg">
        <path d="{path_d}" fill="none" stroke="{theme['line']}" stroke-width="7.5" stroke-linecap="round" stroke-linejoin="round" />
        {''.join(turn_arrows)}
        {''.join(nodes_svg)}
    </svg>
    """

def render_clickable_zigzag_svg(stations, bus_at_ord, picked_ord, selected_city, bus_num, route_id, theme):
    desktop_svg = build_zigzag_svg_markup(
        stations, bus_at_ord, picked_ord, selected_city, bus_num, route_id, theme,
        per_row=7, dx=102, dy=128, font_scale=1.0
    )
    mobile_svg = build_zigzag_svg_markup(
        stations, bus_at_ord, picked_ord, selected_city, bus_num, route_id, theme,
        per_row=4, dx=108, dy=136, font_scale=1.14
    )
    svg_html = f"""
    <div style="background:white; border:1px solid #e2e8f0; border-radius:14px; padding:10px; max-height:460px; overflow-y:auto; overflow-x:hidden;">
        <div class="svg-desktop">{desktop_svg}</div>
        <div class="svg-mobile">{mobile_svg}</div>
    </div>
    """
    st.markdown(svg_html, unsafe_allow_html=True)

# ==========================================
# 2. 지하철 스타일 일직선 진행 바
# ==========================================
def render_subway_progress(stations, cur_ord, target_ord, veh_no, is_low=False, moved=False):
    n = len(stations)
    ord_to_idx = {s["ord"]: i for i, s in enumerate(stations)}
    cur_idx = ord_to_idx.get(cur_ord, 0)
    target_idx = ord_to_idx.get(target_ord, n - 1)
    end_idx = n - 1
    diff = target_idx - cur_idx

    if n <= 6:
        selected_indices = list(range(n))
    else:
        left_start = max(0, cur_idx - 1)
        if diff >= 4 and target_idx < end_idx:
            selected_indices = [left_start, left_start + 1, left_start + 2, left_start + 3, target_idx, end_idx]
        elif diff == 3 and target_idx < end_idx:
            selected_indices = [left_start, left_start + 1, left_start + 2, left_start + 3, left_start + 4, end_idx]
        else:
            if left_start + 3 < end_idx - 1:
                selected_indices = [left_start, left_start + 1, left_start + 2, left_start + 3, end_idx - 1, end_idx]
            else:
                selected_indices = list(range(n - 6, n))

    selected_indices = sorted(set(i for i in selected_indices if 0 <= i < n))

    items = []
    for k, idx_val in enumerate(selected_indices):
        if k > 0 and idx_val - selected_indices[k - 1] > 1:
            skipped = idx_val - selected_indices[k - 1] - 1
            show_count = (idx_val <= target_idx)
            items.append(("dots", (skipped, show_count)))
        items.append(("st", idx_val))

    bus_label = format_bus_label(veh_no, is_low)
    html_parts = []
    total = len(items)
    moved_dot_cls = " dot-moved" if moved else ""

    for pos, (kind, val) in enumerate(items):
        if kind == "dots":
            skipped, show_count = val
            skip_html = f'<div class="st-skip-count">(+{skipped})</div>' if show_count else ""
            html_parts.append(
                '<div class="st-ellipsis-node">'
                '<div class="st-badge badge-empty">-</div>'
                '<div class="st-dot-wrap"><div class="st-line-dashed"></div></div>'
                f'{skip_html}'
                '</div>'
            )
            continue

        s_idx = val
        s_name = html.escape(stations[s_idx]["name"])

        if s_idx == cur_idx and s_idx == target_idx:
            badge = f'<div class="st-badge badge-arrive">🚌 {bus_label}</div>'
            dot = f'<div class="st-dot dot-arrive{moved_dot_cls}"></div>'
            name_cls = "st-name name-bold"
        elif s_idx == cur_idx:
            badge = f'<div class="st-badge badge-cur">🚌 {bus_label}</div>'
            dot = f'<div class="st-dot dot-cur{moved_dot_cls}"></div>'
            name_cls = "st-name name-bold"
        elif s_idx == target_idx and diff == 1:
            badge = '<div class="st-badge badge-alert">🚨 하차</div>'
            dot = '<div class="st-dot dot-alert"></div>'
            name_cls = "st-name name-alert"
        elif s_idx == target_idx:
            badge = '<div class="st-badge badge-target">🔔 하차</div>'
            dot = '<div class="st-dot dot-target"></div>'
            name_cls = "st-name name-bold"
        elif s_idx == end_idx:
            badge = '<div class="st-badge badge-end">종점</div>'
            dot = '<div class="st-dot dot-end"></div>'
            name_cls = "st-name"
        else:
            badge = '<div class="st-badge badge-empty">-</div>'
            dot = '<div class="st-dot"></div>'
            name_cls = "st-name"

        left_line = '<div class="st-line-left"></div>' if (pos > 0 or s_idx > 0) else ""
        right_line = '<div class="st-line-right"></div>' if pos < total - 1 else ""
        dir_flow = (
            '<div class="st-dir-flow"><span>›</span><span>›</span><span>›</span></div>'
            if (s_idx == cur_idx and pos < total - 1) else ""
        )

        html_parts.append(
            f'<div class="st-node">'
            f'{badge}'
            f'<div class="st-dot-wrap">{left_line}{right_line}{dot}{dir_flow}</div>'
            f'<div class="{name_cls}">{s_name}</div>'
            f'</div>'
        )

    track_cls = "subway-track track-moved" if moved else "subway-track"
    st.markdown(f'<div class="subway-box"><div class="{track_cls}">{"".join(html_parts)}</div></div>', unsafe_allow_html=True)

# ==========================================
# 3. API 호출 함수
# ==========================================
def call_tago_api(url, params, timeout=15):
    params["serviceKey"] = API_KEY
    params["_type"] = "json"
    params["numOfRows"] = 500
    for attempt in range(2):
        try:
            res = requests.get(url, params=params, timeout=timeout)
            data = res.json()
            if not isinstance(data, dict):
                continue
            response = data.get("response")
            if not isinstance(response, dict):
                continue
            body = response.get("body")
            if not isinstance(body, dict):
                continue
            items = body.get("items")
            if not isinstance(items, dict) or "item" not in items:
                return []
            item = items["item"]
            return item if isinstance(item, list) else [item]
        except Exception:
            if attempt == 0:
                time.sleep(0.35)
    return None

def call_seoul_api(url, params, timeout=15):
    params["serviceKey"] = API_KEY
    params["resultType"] = "json"
    for attempt in range(2):
        try:
            res = requests.get(url, params=params, timeout=timeout)
            data = res.json()
            if not isinstance(data, dict):
                continue
            body = data.get("msgBody")
            if not isinstance(body, dict):
                continue
            items = body.get("itemList")
            if not items:
                return []
            return items if isinstance(items, list) else [items]
        except Exception:
            if attempt == 0:
                time.sleep(0.35)
    return None

@st.cache_data(ttl=3600)
def get_grouped_cities():
    grouped = {p: {} for p in PROVINCE_ORDER}
    grouped["서울"]["서울특별시"] = "SEOUL"
    city_to_prov = {"서울특별시": "서울"}

    items = call_tago_api("http://apis.data.go.kr/1613000/BusRouteInfoInqireService/getCtyCodeList", {}) or []
    for item in items:
        cname = str(item.get("cityname", "")).strip()
        ccode = str(item.get("citycode", "")).strip()
        if not cname or not ccode:
            continue
        prefix = ccode[:2]
        prov = PROVINCE_PREFIX_MAP.get(prefix, "기타")
        if prov not in grouped:
            grouped[prov] = {}
        grouped[prov][cname] = ccode
        city_to_prov[cname] = prov

    result = {}
    for p in PROVINCE_ORDER + [k for k in grouped.keys() if k not in PROVINCE_ORDER]:
        if grouped.get(p):
            result[p] = dict(sorted(grouped[p].items()))
    return result, city_to_prov

def match_region_from_text(addr_text, grouped_cities):
    if not addr_text:
        return None, None
    for prov, cmap in grouped_cities.items():
        for cname in cmap.keys():
            short = re.sub(r"(특별시|광역시|특별자치시|특별자치도|시|군)$", "", cname)
            if cname in addr_text or (len(short) >= 2 and short in addr_text):
                return prov, cname
    for prov, cmap in grouped_cities.items():
        if prov in addr_text:
            first_city = next(iter(cmap.keys()))
            return prov, first_city
    return None, None

@st.cache_data(ttl=3600)
def get_routes(city_code, bus_num):
    q = str(bus_num).strip()
    if city_code == "SEOUL":
        items = call_seoul_api("http://ws.bus.go.kr/api/rest/busRouteInfo/getBusRouteList", {"strSrch": q}) or []
        routes = [
            {
                "raw_no": str(r.get("busRouteNm", "")).strip(),
                "route_type": str(r.get("routeType", "")),
                "name": f"{r.get('busRouteNm')}번 {r.get('stStationNm')} - {r.get('edStationNm')}",
                "id": str(r.get("busRouteId"))
            }
            for r in items
        ]
    else:
        items = call_tago_api("http://apis.data.go.kr/1613000/BusRouteInfoInqireService/getRouteNoList", {"cityCode": city_code, "routeNo": q}) or []
        routes = [
            {
                "raw_no": str(r.get("routeno", "")).strip(),
                "route_type": str(r.get("routetp", "")),
                "name": f"{r.get('routeno')}번 {r.get('startnodenm')} - {r.get('endnodenm')}",
                "id": str(r.get("routeid"))
            }
            for r in items
        ]

    def route_sort_key(r):
        no = r["raw_no"]
        if no == q:
            priority = 0
        elif no.startswith(q):
            priority = 1
        else:
            priority = 2
        return (priority, natural_sort_key(no), r["name"])

    routes.sort(key=route_sort_key)
    return routes

@st.cache_data(ttl=3600)
def get_stations(city_code, route_id):
    if city_code == "SEOUL":
        items = call_seoul_api("http://ws.bus.go.kr/api/rest/busRouteInfo/getStaionByRoute", {"busRouteId": route_id}) or []
        return [
            {
                "name": s.get("stationNm"),
                "ord": int(s.get("seq", 0)),
                "st_id": str(s.get("station", "")),
                "lat": safe_float(s.get("gpsY")),
                "lon": safe_float(s.get("gpsX"))
            }
            for s in items
        ]
    else:
        items = call_tago_api("http://apis.data.go.kr/1613000/BusRouteInfoInqireService/getRouteAcctoThrghSttnList", {"cityCode": city_code, "routeId": route_id}) or []
        return [
            {
                "name": s.get("nodenm"),
                "ord": int(s.get("nodeord", 0)),
                "node_id": str(s.get("nodeid", "")),
                "lat": safe_float(s.get("gpslati")),
                "lon": safe_float(s.get("gpslong"))
            }
            for s in items
        ]

def get_bus_locations_safe(city_code, route_id, station_map):
    if city_code == "SEOUL":
        items = call_seoul_api("http://ws.bus.go.kr/api/rest/buspos/getBusPosByRtid", {"busRouteId": route_id})
        buses = [
            {
                "veh_no": str(b.get("plainNo", "차량정보없음")),
                "ord": int(b.get("sectOrd", 0)),
                "sttn_name": station_map.get(int(b.get("sectOrd", 0)), f"{b.get('sectOrd')}번째 정류장"),
                "is_low": str(b.get("busType", "")) == "1",
                "lat": safe_float(b.get("gpsY")),
                "lon": safe_float(b.get("gpsX"))
            }
            for b in items
        ] if items is not None else None
    else:
        items = call_tago_api("http://apis.data.go.kr/1613000/BusLcInfoInqireService/getRouteAcctoBusLcList", {"cityCode": city_code, "routeId": route_id})
        buses = [
            {
                "veh_no": str(b.get("vehicleno", "차량정보없음")),
                "ord": int(b.get("nodeord", 0)),
                "sttn_name": b.get("nodenm", ""),
                "is_low": "저상" in str(b.get("vehicletp", "")),
                "lat": safe_float(b.get("gpslati")),
                "lon": safe_float(b.get("gpslong"))
            }
            for b in items
        ] if items is not None else None

    cache_key = f"{city_code}_{route_id}"
    last_cache = st.session_state.setdefault("last_buses_cache", {})
    miss_count = st.session_state.setdefault("buses_miss_count", {})

    if buses:
        last_cache[cache_key] = buses
        miss_count[cache_key] = 0
        return buses
    else:
        prev_buses = last_cache.get(cache_key)
        cnt = miss_count.get(cache_key, 0) + 1
        miss_count[cache_key] = cnt
        if prev_buses and (buses is None or cnt <= 2):
            return prev_buses
        return []

def get_arrival_eta_min(city_code, route_id, target_station, veh_no, diff):
    if not target_station or diff <= 0:
        return None
    try:
        if city_code == "SEOUL":
            st_id = target_station.get("st_id", "")
            if not st_id:
                return None
            items = call_seoul_api(
                "http://ws.bus.go.kr/api/rest/arrive/getArrInfoByRoute",
                {"stId": st_id, "busRouteId": route_id, "ord": str(target_station["ord"])},
                timeout=5
            ) or []
            for item in items:
                for slot in ("1", "2"):
                    plain = str(item.get(f"plainNo{slot}", "")).strip()
                    sec_val = item.get(f"traTime{slot}")
                    if sec_val and str(sec_val).isdigit() and int(sec_val) > 0:
                        if plain and (plain == veh_no or get_last4(plain) == get_last4(veh_no)):
                            return max(1, round(int(sec_val) / 60))
        else:
            node_id = target_station.get("node_id", "")
            if not node_id:
                return None
            items = call_tago_api(
                "http://apis.data.go.kr/1613000/ArvlInfoInqireService/getSttnAcctoSpcifyRouteBusArvlPrearngeInfoList",
                {"cityCode": city_code, "nodeId": node_id, "routeId": route_id},
                timeout=5
            ) or []
            for item in items:
                prev_cnt = item.get("arrprevstationcnt")
                arr_sec = item.get("arrtime")
                if prev_cnt is not None and arr_sec is not None:
                    if int(prev_cnt) == diff and int(arr_sec) > 0:
                        return max(1, round(int(arr_sec) / 60))
    except Exception:
        return None
    return None

def start_monitoring(city_code, route_id, route_name, target_name, target_ord, selected_bus, station_map, stations, theme):
    st.session_state.city_code = city_code
    st.session_state.route_id = route_id
    st.session_state.route_name = route_name
    st.session_state.target_name = target_name
    st.session_state.target_ord = target_ord
    st.session_state.selected_bus = selected_bus
    st.session_state.station_map = station_map
    st.session_state.stations = stations
    st.session_state.theme = theme
    st.session_state.prev_cur_ord = None
    st.session_state.arrival_action = None
    st.session_state.scroll_to_top = True
    st.session_state.monitoring = True
    st.rerun(scope="app")

# 맨 처음으로 완전 초기화 함수
def reset_to_home():
    st.query_params.clear()
    st.session_state.monitoring = False
    st.session_state.prev_cur_ord = None
    st.session_state.arrival_action = None
    st.session_state.reset_cnt = st.session_state.get("reset_cnt", 0) + 1
    st.rerun(scope="app")

# ==========================================
# 4. 실시간 알림 부분 갱신 블록 (15초마다 갱신)
# ==========================================
@st.fragment(run_every=10)
def live_monitoring_panel():
    city_code = st.session_state.city_code
    route_id = st.session_state.route_id
    route_name = st.session_state.route_name
    target_name = st.session_state.target_name
    target_ord = st.session_state.target_ord
    selected_bus = st.session_state.selected_bus
    station_map = st.session_state.station_map
    stations = st.session_state.stations
    theme = st.session_state.theme
    silent_mode = (st.session_state.arrival_action == "continue_silent")

    apply_theme_css(theme)

    if "번 " in route_name:
        r_no, r_rest = route_name.split("번 ", 1)
        st.markdown(
            f'<div class="route-header">'
            f'<span class="route-no">{html.escape(r_no)}</span>'
            f'<span class="route-rest">번 {html.escape(r_rest)}</span>'
            f'</div>',
            unsafe_allow_html=True
        )
    else:
        r_no = route_name
        st.markdown(
            f'<div class="route-header"><span class="route-rest">{html.escape(route_name)}</span></div>',
            unsafe_allow_html=True
        )

    buses = get_bus_locations_safe(city_code, route_id, station_map)
    sorted_buses = sorted(buses, key=lambda b: (-b["ord"], b["veh_no"]))

    found_bus = None
    candidates = []
    for b in sorted_buses:
        veh_no = b["veh_no"]
        cur_ord = b["ord"]
        diff = target_ord - cur_ord
        if selected_bus != "AUTO":
            if veh_no == selected_bus:
                found_bus = (veh_no, cur_ord, b["sttn_name"], diff, b.get("is_low", False), b.get("lat"), b.get("lon"))
                break
        else:
            if diff >= 0:
                candidates.append((diff, veh_no, cur_ord, b["sttn_name"], b.get("is_low", False), b.get("lat"), b.get("lon")))

    if not found_bus and candidates:
        candidates.sort()
        diff, veh_no, cur_ord, sttn_name, is_low, b_lat, b_lon = candidates[0]
        found_bus = (veh_no, cur_ord, sttn_name, diff, is_low, b_lat, b_lon)

    def stop_alarm():
        st.session_state.monitoring = False
        st.session_state.prev_cur_ord = None
        st.session_state.arrival_action = None
        st.rerun(scope="app")

    if not found_bus:
        st.warning("현재 목적지 정류장 방면으로 다가오는 버스가 없습니다.")
        if st.button("알림 정지", use_container_width=True):
            stop_alarm()
    else:
        veh_no, cur_ord, cur_name, diff, is_low, b_lat, b_lon = found_bus

        moved = (st.session_state.prev_cur_ord is not None and st.session_state.prev_cur_ord != cur_ord)
        st.session_state.prev_cur_ord = cur_ord

        render_subway_progress(stations, cur_ord, target_ord, veh_no, is_low=is_low, moved=moved)

        target_station = next((s for s in stations if s["ord"] == target_ord), None)

        if silent_mode:
            c_left, c_right = st.columns([6.5, 3.5], vertical_alignment="center")
            with c_left:
                st.markdown(f'<div class="stop-status-box" style="margin:0;">🔕 {html.escape(cur_name)} 정차</div>', unsafe_allow_html=True)
            with c_right:
                if st.button("알림 정지", key="stop_silent", use_container_width=True):
                    stop_alarm()
        elif diff == 1:
            st.markdown(f"""
            <div class="alert-banner">
                <h2>잠시 후 도착</h2>
                <p>{html.escape(target_name)}까지 한 정거장 남았습니다.</p>
            </div>
            """, unsafe_allow_html=True)
            play_chime()
            st.markdown(f'<div class="stop-status-box">{html.escape(cur_name)} 정차</div>', unsafe_allow_html=True)
            if st.button("알림 정지", key="stop_diff1", use_container_width=True):
                stop_alarm()
        elif diff == 0:
            st.markdown(f"""
            <div class="arrive-banner">
                <h2>정류장 도착</h2>
                <p>{html.escape(target_name)}에 도착했습니다.</p>
            </div>
            """, unsafe_allow_html=True)
            play_chime()
            show_arrival_dialog(target_name, veh_no)
            if st.button("알림 정지", key="stop_diff0", use_container_width=True):
                stop_alarm()
        elif diff > 1:
            eta_min = get_arrival_eta_min(city_code, route_id, target_station, veh_no, diff)
            c_metric, c_stop = st.columns([6.5, 3.5], vertical_alignment="center")
            with c_metric:
                if st.button(f"{target_name}까지", key="btn_change_target"):
                    show_change_target_dialog(stations, cur_ord, target_ord, r_no, theme)
                eta_html = f'<div class="remain-time">{eta_min}분 후</div>' if eta_min is not None else ""
                st.markdown(
                    f'<div class="remain-stops">{diff} 정거장 전</div>{eta_html}',
                    unsafe_allow_html=True
                )
            with c_stop:
                if st.button("알림 정지", key="stop_main", use_container_width=True):
                    stop_alarm()
            st.markdown(f'<div class="stop-status-box">{html.escape(cur_name)} 정차</div>', unsafe_allow_html=True)
        else:
            st.markdown(
                f'<div class="passed-box">'
                f'<div class="passed-title">{html.escape(r_no)}번 버스가 목적지를 이미 통과했습니다.</div>'
                f'<div class="passed-stop">{html.escape(cur_name)} 정차</div>'
                f'</div>',
                unsafe_allow_html=True
            )
            if st.button("알림 정지", key="stop_passed", use_container_width=True):
                stop_alarm()

        cur_bus_idx = next((i for i, b in enumerate(sorted_buses) if b["veh_no"] == veh_no), None)
        prev_bus = sorted_buses[cur_bus_idx - 1] if (cur_bus_idx is not None and cur_bus_idx > 0) else None
        next_bus = sorted_buses[cur_bus_idx + 1] if (cur_bus_idx is not None and cur_bus_idx < len(sorted_buses) - 1) else None

        col_next, col_prev = st.columns(2)
        with col_next:
            next_label = f"◀ 다음 버스 ({format_bus_label(next_bus['veh_no'], next_bus.get('is_low', False))})" if next_bus else "◀ 다음 버스 없음"
            if st.button(next_label, key="btn_next_bus", disabled=(next_bus is None), use_container_width=True):
                st.session_state.selected_bus = next_bus["veh_no"]
                st.session_state.prev_cur_ord = None
                st.session_state.arrival_action = None
                st.rerun()
        with col_prev:
            prev_label = f"이전 버스 ({format_bus_label(prev_bus['veh_no'], prev_bus.get('is_low', False))}) ▶" if prev_bus else "이전 버스 없음 ▶"
            if st.button(prev_label, key="btn_prev_bus", disabled=(prev_bus is None), use_container_width=True):
                st.session_state.selected_bus = prev_bus["veh_no"]
                st.session_state.prev_cur_ord = None
                st.session_state.arrival_action = None
                st.rerun()

        if st.toggle("🗺️ 실시간 지도 보기", key="show_live_map"):
            render_route_map(
                stations, cur_ord, target_ord, b_lat, b_lon, theme,
                user_lat=st.session_state.get("user_lat"),
                user_lon=st.session_state.get("user_lon"),
                height=290
            )

    now_str = datetime.now(KST).strftime('%H:%M:%S')
    st.markdown(f"""
    <div class="refresh-pill-wrap">
        <div class="refresh-pill">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round">
                <path d="M21 12a9 9 0 1 1-2.64-6.36" />
                <polyline points="21 3 21 9 15 9" />
            </svg>
            <span>최근 갱신 {now_str} (10초 마다 갱신)</span>
        </div>
    </div>
    """, unsafe_allow_html=True)

# ==========================================
# 5. 설정 화면 부분 갱신 블록
# ==========================================
@st.fragment
def setup_panel():
    qp_city = st.query_params.get("city", None)
    qp_bus = st.query_params.get("bus", "")
    qp_route = st.query_params.get("route", None)
    qp_pick = st.query_params.get("pick", None)
    qp_lat = safe_float(st.query_params.get("lat", None))
    qp_lon = safe_float(st.query_params.get("lon", None))
    qp_gps_auto = st.query_params.get("gps_auto", None)
    qp_init_lat = safe_float(st.query_params.get("init_lat", None))
    qp_init_lon = safe_float(st.query_params.get("init_lon", None))
    qp_init_loc = st.query_params.get("init_loc", None)

    grouped_cities, city_to_prov = get_grouped_cities()
    prov_list = list(grouped_cities.keys())

    # 최초 접속 시 자동 위치 감지 -> session_state 강제 반영
    if qp_init_lat and qp_init_lon:
        st.session_state.user_lat = qp_init_lat
        st.session_state.user_lon = qp_init_lon
        addr_txt = reverse_geocode_region(qp_init_lat, qp_init_lon)
        m_prov, m_city = match_region_from_text(addr_txt, grouped_cities)
        if m_prov and m_city:
            st.session_state["sel_prov"] = m_prov
            st.session_state["sel_city"] = m_city
            st.session_state["auto_prov"] = m_prov
            st.session_state["auto_city"] = m_city
        st.session_state.auto_loc_done = True
        st.query_params.pop("init_lat", None)
        st.query_params.pop("init_lon", None)
    elif qp_init_loc:
        st.session_state.auto_loc_done = True
        st.query_params.pop("init_loc", None)
    elif not st.session_state.get("auto_loc_done", False) and not qp_city:
        request_initial_location_js()

    if qp_lat and qp_lon:
        st.session_state.user_lat = qp_lat
        st.session_state.user_lon = qp_lon

    # URL 파라미터(노선도 클릭 복귀 시)로 들어온 지역이 있으면 동기화
    if qp_city and qp_city in city_to_prov:
        p_from_qp = city_to_prov[qp_city]
        if st.session_state.get("last_qp_city") != qp_city:
            st.session_state["sel_prov"] = p_from_qp
            st.session_state["sel_city"] = qp_city
            st.session_state["last_qp_city"] = qp_city

    # session_state 기본값 보정
    if st.session_state.get("sel_prov") not in prov_list:
        st.session_state["sel_prov"] = st.session_state.get("auto_prov", "서울")
        if st.session_state["sel_prov"] not in prov_list:
            st.session_state["sel_prov"] = prov_list[0]

    col_p, col_c = st.columns(2)
    with col_p:
        selected_prov = st.selectbox("1. 시/도 선택", prov_list, key="sel_prov")
    sub_cities = list(grouped_cities[selected_prov].keys())

    if st.session_state.get("sel_city") not in sub_cities:
        st.session_state["sel_city"] = sub_cities[0]

    with col_c:
        if len(sub_cities) == 1:
            selected_city = sub_cities[0]
            st.selectbox("세부 지역", sub_cities, index=0, disabled=True)
        else:
            selected_city = st.selectbox("세부 지역 (시/군)", sub_cities, key="sel_city")

    city_code = grouped_cities[selected_prov][selected_city]

    rcnt = st.session_state.get("reset_cnt", 0)
    bus_num = st.text_input("2. 버스 번호", value=qp_bus, placeholder="예: 143, 340, 급행05", key=f"bus_input_{rcnt}")

    if bus_num:
        routes = get_routes(city_code, bus_num)
        if not routes:
            st.warning("해당 번호의 버스를 찾을 수 없습니다.")
        else:
            route_map = {r["name"]: r for r in routes}
            route_names = [r["name"] for r in routes]
            route_ids = [r["id"] for r in routes]
            route_idx = route_ids.index(qp_route) if qp_route in route_ids else 0

            route_name = st.selectbox("노선명 선택", route_names, index=route_idx)
            route_obj = route_map[route_name]
            route_id = route_obj["id"]

            theme = get_bus_theme(selected_city, route_obj["raw_no"], route_obj["route_type"])
            apply_theme_css(theme)

            stations = get_stations(city_code, route_id)
            if stations:
                station_map = {s["ord"]: s["name"] for s in stations}
                st_coord_map = {s["ord"]: (s.get("lat"), s.get("lon")) for s in stations}
                cur_buses = get_bus_locations_safe(city_code, route_id, station_map)

                bus_at_ord = {}
                for b in cur_buses:
                    bus_at_ord.setdefault(b["ord"], []).append(b["veh_no"])

                picked_ord = None
                if qp_pick and qp_pick.isdigit() and qp_route == route_id:
                    cand_ord = int(qp_pick)
                    if cand_ord in station_map:
                        picked_ord = cand_ord

                # 하차 정류장이 선택되었으면 3번 노선도 바로 위에 '내가 탄 버스 선택' 표시
                if picked_ord is not None:
                    target_ord = picked_ord
                    target_name = station_map[target_ord]
                    st.success(f"🔔 선택된 하차 정류장: **{target_name}**")

                    approaching_buses = [b for b in cur_buses if b["ord"] <= target_ord]
                    approaching_buses.sort(key=lambda b: target_ord - b["ord"])

                    if qp_gps_auto == "1" and qp_lat and qp_lon and approaching_buses:
                        st.query_params.pop("gps_auto", None)
                        best_bus = None
                        best_dist = float("inf")
                        for b in approaching_buses:
                            b_lat = b.get("lat") or st_coord_map.get(b["ord"], (None, None))[0]
                            b_lon = b.get("lon") or st_coord_map.get(b["ord"], (None, None))[1]
                            if b_lat and b_lon:
                                d = haversine_m(qp_lat, qp_lon, b_lat, b_lon)
                                if d < best_dist:
                                    best_dist = d
                                    best_bus = b
                        chosen_veh = best_bus["veh_no"] if best_bus else "AUTO"
                        start_monitoring(city_code, route_id, route_name, target_name, target_ord, chosen_veh, station_map, stations, theme)

                    st.subheader(f"내가 탄 버스 선택 ({len(approaching_buses)}대 운행중)")
                    st.caption("👇 버스를 클릭하면 바로 하차 알림이 시작됩니다.")

                    if not approaching_buses:
                        st.warning("현재 이 정류장 이전 구간에 운행 중인 버스가 없습니다.")
                        if st.button("✨ 자동 감시로 알림 시작하기", type="primary", use_container_width=True):
                            start_monitoring(city_code, route_id, route_name, target_name, target_ord, "AUTO", station_map, stations, theme)
                    else:
                        c_gps, c_auto = st.columns(2)
                        with c_gps:
                            if st.button("📍 내 위치로 자동 선택", type="primary", use_container_width=True):
                                request_phone_gps()
                        with c_auto:
                            if st.button("✨ 목적지 가장 가까운 버스", use_container_width=True):
                                start_monitoring(city_code, route_id, route_name, target_name, target_ord, "AUTO", station_map, stations, theme)

                        box_height = min(210, ((len(approaching_buses) + 1) // 2) * 52 + 24)
                        with st.container(height=box_height):
                            for i in range(0, len(approaching_buses), 2):
                                cols = st.columns(2)
                                for j in range(2):
                                    if i + j >= len(approaching_buses):
                                        break
                                    b = approaching_buses[i + j]
                                    veh_no = b["veh_no"]
                                    bus_lbl = format_bus_label(veh_no, b.get("is_low", False))
                                    diff_b = target_ord - b["ord"]
                                    diff_lbl = "도착" if diff_b == 0 else f"{diff_b}전"
                                    st_short = b["sttn_name"] if len(b["sttn_name"]) <= 9 else b["sttn_name"][:8] + "…"

                                    with cols[j]:
                                        if st.button(
                                            f"🚌 {bus_lbl} ({diff_lbl}) · {st_short}",
                                            key=f"btn_bus_{i+j}_{veh_no}",
                                            use_container_width=True
                                        ):
                                            start_monitoring(city_code, route_id, route_name, target_name, target_ord, veh_no, station_map, stations, theme)

                st.subheader("3. 노선도에서 하차 정류장 선택")
                st.caption("👇 노선도에서 내릴 정류장(동그라미 또는 이름)을 직접 클릭하세요.")
                render_clickable_zigzag_svg(stations, bus_at_ord, picked_ord, selected_city, bus_num, route_id, theme)

                if picked_ord is None:
                    st.info("👆 위 노선도에서 하차할 정류장을 클릭해 주세요.")

# 상태 저장 변수 초기화
if "monitoring" not in st.session_state:
    st.session_state.monitoring = False
if "prev_cur_ord" not in st.session_state:
    st.session_state.prev_cur_ord = None
if "scroll_to_top" not in st.session_state:
    st.session_state.scroll_to_top = False
if "arrival_action" not in st.session_state:
    st.session_state.arrival_action = None

# 상단 제목 + 초기화 버튼
c_title, c_reset = st.columns([7.4, 2.6], vertical_alignment="center")
with c_title:
    st.title("버스 하차 알리미")
with c_reset:
    if st.button("🔄 초기화", use_container_width=True):
        reset_to_home()

if st.session_state.monitoring:
    if st.session_state.scroll_to_top:
        scroll_to_top()
        st.session_state.scroll_to_top = False
    live_monitoring_panel()
else:
    setup_panel()
