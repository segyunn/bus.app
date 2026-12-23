import streamlit as st
import streamlit.components.v1 as components
import requests
import html
import re
import math
import json
from datetime import datetime, timezone, timedelta
from urllib.parse import urlencode

# Streamlit Cloud Secrets 우선 사용 (로컬 테스트 시 기본값 사용)
API_KEY = st.secrets.get(
    "API_KEY",
    "9265fd4ceb6e6cd8a8ba0ca1cbec46ed9879abb3522a8716a272a295cc040a48"
)
KST = timezone(timedelta(hours=9))

st.set_page_config(page_title="버스 하차 알리미", page_icon="🚌", layout="centered")

# 두 GPS 좌표 간 거리 계산 (미터 단위, Haversine)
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

# 차량번호 뒤 4자리 추출 함수
def get_last4(veh_no):
    digits = re.findall(r"\d+", str(veh_no))
    if digits:
        return digits[-1][-4:]
    return str(veh_no)[-4:]

# 저상버스 여부에 따라 차량 라벨 생성
def format_bus_label(veh_no, is_low=False):
    last4 = get_last4(veh_no)
    return f"{last4} 저상" if is_low else last4

# 노선 번호 자연 정렬용 키
def natural_sort_key(text):
    return [int(tok) if tok.isdigit() else tok for tok in re.split(r"(\d+)", str(text))]

# 긴 정류장 이름을 SVG에서 안 잘리게 여러 줄로 나누는 함수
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

# 지역 + 노선 유형별 실제 버스 테마 색상 및 배지 라벨 반환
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

# 휴대폰 GPS 위치 요청 JS (현재 URL 파라미터에 lat, lon 추가 후 자동 선택)
def request_phone_gps():
    components.html("""
    <script>
        if (!navigator.geolocation) {
            alert("이 브라우저에서는 위치 정보를 지원하지 않습니다.");
        } else {
            navigator.geolocation.getCurrentPosition(
                function(pos) {
                    const url = new URL(window.parent.location.href);
                    url.searchParams.set("lat", pos.coords.latitude.toFixed(6));
                    url.searchParams.set("lon", pos.coords.longitude.toFixed(6));
                    url.searchParams.set("gps_auto", "1");
                    window.parent.location.href = url.toString();
                },
                function(err) {
                    alert("위치 정보를 가져오지 못했습니다. 브라우저 위치 권한을 허용해 주세요.");
                },
                { enableHighAccuracy: true, timeout: 10000, maximumAge: 0 }
            );
        }
    </script>
    """, height=0)

# 실시간 인터랙티브 지도 렌더링 (Leaflet.js, 추가 패키지 불필요)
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
            L.tileLayer('https://{{s}}.basemaps.cartocdn.com/rastertiles/voyager/{{z}}/{{x}}/{{y}}{{r}}.png', {{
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

/* 도착 알람 설정 팝업 (모바일에서도 무조건 가로 1줄 유지!) */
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

/* 팝업 내부 컬럼 강제 가로 배치 (모바일 줄바꿈 방지) */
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
.name-bold { font-weight: 800; color: #0
