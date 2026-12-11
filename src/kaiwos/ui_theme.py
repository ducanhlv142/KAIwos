"""Phần trình bày riêng cho giao diện AWOS: header động (radar, ống gió, cảm biến, đường băng), thẻ agent, CSS.

Hình vẽ chỉ mang tính minh hoạ, không hiển thị số đo giả. Mọi con số trên giao diện lấy từ dữ liệu thật.
Chuyển động dùng CSS (không JavaScript) và tự tắt khi hệ điều hành bật "giảm chuyển động".
"""
from __future__ import annotations

import base64
from html import escape

# Chỉ hiện cho đúng dự án đã biết danh sách sân bay (mã ICAO).
PROJECT_AIRPORTS = {
    "AWOS-04": [("VVDN", "Đà Nẵng"), ("VVDL", "Liên Khương"), ("VVCT", "Cần Thơ"), ("VVVH", "Vinh")],
}

AGENT_CARDS = [
    ("agent1", "01", "Giá hợp đồng", "Gom giá trúng thầu 3 năm, dựng bảng giá bám bảng kê khối lượng.", "#22d3ee"),
    ("agent2", "02", "Chiến lược", "Đối chiếu yêu cầu với pháp luật và hồ sơ năng lực, đánh giá rủi ro.", "#34d399"),
    ("agent3", "03", "Bản chào", "Ba phương án tiết kiệm, cân bằng, kỹ thuật cao bằng công thức Excel.", "#fbbf24"),
]

CSS = """
<style>
.stApp { background-image:
    radial-gradient(1200px 500px at 85% -10%, rgba(14,116,144,.22), transparent 60%),
    linear-gradient(rgba(125,211,252,.035) 1px, transparent 1px),
    linear-gradient(90deg, rgba(125,211,252,.035) 1px, transparent 1px);
  background-size: auto, 44px 44px, 44px 44px; }

.kw-hero { display:flex; flex-wrap:wrap; align-items:stretch; gap:8px; border:1px solid #1f3a5c; border-radius:18px;
  overflow:hidden; background:linear-gradient(120deg,#08182b 0%,#0a2038 55%,#0b2b45 100%);
  box-shadow:0 18px 50px -28px rgba(34,211,238,.55); }
.kw-hero-text { flex:1 1 330px; padding:26px 28px; }
.kw-eyebrow { font-size:.74rem; letter-spacing:.22em; color:#67e8f9; text-transform:uppercase; }
.kw-title { font-size:2.9rem; line-height:1.05; font-weight:800; margin:6px 0 8px;
  background:linear-gradient(90deg,#ffffff,#7dd3fc 45%,#34d399 70%,#ffffff); background-size:250% 100%;
  -webkit-background-clip:text; background-clip:text; color:transparent; animation:kw-shine 9s linear infinite; }
.kw-sub { color:#b7cbe4; max-width:46ch; }
.kw-chips { display:flex; flex-wrap:wrap; gap:8px; margin-top:16px; }
.kw-chip { border:1px solid #24507a; border-radius:999px; padding:4px 12px; font-size:.82rem; color:#dbeafe;
  background:rgba(8,24,43,.65); }
.kw-chip b { font-family:monospace; color:#67e8f9; margin-right:7px; }
.kw-scene { flex:1 1 430px; min-height:210px; display:flex; align-items:flex-end; }
.kw-scene img { width:100%; height:auto; display:block; }

.kw-cards { display:grid; grid-template-columns:repeat(auto-fit,minmax(220px,1fr)); gap:12px; margin:4px 0 6px; }
.kw-card { position:relative; border:1px solid #1f3a5c; border-radius:14px; padding:14px 16px 12px;
  background:rgba(13,27,46,.85); transition:transform .22s ease, border-color .22s ease, box-shadow .22s ease; }
.kw-card:hover { transform:translateY(-4px); border-color:var(--c); box-shadow:0 14px 30px -18px var(--c); }
.kw-card.on { border-color:var(--c); box-shadow:inset 0 0 0 1px var(--c), 0 14px 34px -18px var(--c); }
.kw-card.on::after { content:""; position:absolute; top:14px; right:14px; width:9px; height:9px; border-radius:50%;
  background:var(--c); animation:kw-ping 1.6s ease-out infinite; }
.kw-num { font-family:monospace; color:var(--c); font-size:.8rem; letter-spacing:.14em; }
.kw-name { font-weight:700; font-size:1.05rem; margin:2px 0 4px; color:#f1f7ff; }
.kw-desc { color:#a9bfd9; font-size:.86rem; line-height:1.45; }
.kw-last { margin-top:8px; font-size:.76rem; color:#7f99b8; font-family:monospace; }

.kw-loading { display:flex; align-items:center; gap:16px; border:1px solid #1f3a5c; border-radius:14px; padding:14px 18px;
  background:rgba(8,24,43,.85); }
.kw-radar { width:54px; height:54px; border-radius:50%; border:1px solid #22d3ee; flex:none;
  background:conic-gradient(rgba(52,211,153,.85), rgba(52,211,153,0) 32%); animation:kw-turn 1.4s linear infinite; }
.kw-loading b { color:#e6f1ff; } .kw-loading span { color:#93acc9; font-size:.86rem; }

.st-key-run_button button { padding:.6rem 2.2rem; font-weight:700; letter-spacing:.03em;
  transition:transform .18s ease, box-shadow .18s ease; }
.st-key-run_button button:hover { transform:translateY(-2px); box-shadow:0 10px 26px -10px #22d3ee; }

@keyframes kw-spin { to { transform:rotate(360deg); } }
@keyframes kw-turn { to { transform:rotate(360deg); } }
@keyframes kw-shine { to { background-position:250% 0; } }
@keyframes kw-ping { 0% { box-shadow:0 0 0 0 var(--c); } 100% { box-shadow:0 0 0 11px transparent; } }
@media (prefers-reduced-motion: reduce) { .stApp *, .stApp *::after { animation:none !important; transition:none !important; } }
</style>
"""


SCENE_CSS = """
.kw-sweep { transform-origin:430px 92px; animation:kw-spin 4.5s linear infinite; }
.kw-blip { animation:kw-blink 4.5s ease-in-out infinite; }
.kw-cups { transform-origin:196px 62px; animation:kw-spin 1.1s linear infinite; }
.kw-sock { transform-origin:92px 72px; animation:kw-sway 2.6s ease-in-out infinite; }
.kw-beam { stroke-dasharray:5 9; animation:kw-rise 1.2s linear infinite; }
.kw-cloud { animation:kw-drift 16s ease-in-out infinite alternate; }
.kw-light { animation:kw-chase 1.6s ease-in-out infinite; }
.kw-center { stroke-dasharray:22 18; animation:kw-roll 2s linear infinite; }
@keyframes kw-spin { to { transform:rotate(360deg); } }
@keyframes kw-blink { 0%,100% { opacity:.15; } 40% { opacity:1; } }
@keyframes kw-sway { 0%,100% { transform:rotate(0deg); } 50% { transform:rotate(7deg); } }
@keyframes kw-rise { to { stroke-dashoffset:-28; } }
@keyframes kw-roll { to { stroke-dashoffset:-40; } }
@keyframes kw-drift { from { transform:translateX(-14px); } to { transform:translateX(26px); } }
@keyframes kw-chase { 0%,100% { opacity:.2; } 35% { opacity:1; } }
@media (prefers-reduced-motion: reduce) { * { animation:none !important; } }
"""


def _runway_lights() -> str:
    return "".join(f'<circle class="kw-light" cx="{14 + i * 33}" cy="198" r="2.6" fill="#fbbf24" '
                   f'style="animation-delay:{i * 0.1:.1f}s"/>' for i in range(16))


def _scene() -> str:
    return f"""
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 520 220" width="520" height="220">
  <style>{SCENE_CSS}</style>
  <g class="kw-cloud" fill="#1d4468" opacity=".9">
    <ellipse cx="285" cy="38" rx="38" ry="13"/><ellipse cx="305" cy="29" rx="23" ry="14"/>
    <ellipse cx="262" cy="35" rx="20" ry="10"/>
  </g>
  <line class="kw-beam" x1="287" y1="162" x2="287" y2="50" stroke="#34d399" stroke-width="2.4"/>
  <rect x="274" y="162" width="26" height="22" rx="4" fill="#cfe3f7"/>
  <rect x="280" y="158" width="14" height="6" rx="2" fill="#0e7490"/>

  <line x1="92" y1="184" x2="92" y2="68" stroke="#7f99b8" stroke-width="3"/>
  <g class="kw-sock">
    <polygon points="92,62 116,65 116,81 92,84" fill="#f97316"/>
    <polygon points="116,65 138,68 138,79 116,81" fill="#f8fafc"/>
    <polygon points="138,68 160,71 160,77 138,79" fill="#f97316"/>
  </g>

  <line x1="196" y1="184" x2="196" y2="62" stroke="#7f99b8" stroke-width="3"/>
  <line x1="182" y1="100" x2="210" y2="100" stroke="#7f99b8" stroke-width="2"/>
  <rect x="204" y="92" width="12" height="16" rx="3" fill="#cfe3f7"/>
  <g class="kw-cups" stroke="#cfe3f7" stroke-width="2" fill="#22d3ee">
    <line x1="196" y1="62" x2="196" y2="42"/><circle cx="196" cy="42" r="6"/>
    <line x1="196" y1="62" x2="213" y2="72"/><circle cx="213" cy="72" r="6"/>
    <line x1="196" y1="62" x2="179" y2="72"/><circle cx="179" cy="72" r="6"/>
  </g>

  <g fill="none" stroke="#1f6f8b">
    <circle cx="430" cy="92" r="72"/><circle cx="430" cy="92" r="48"/><circle cx="430" cy="92" r="24"/>
    <line x1="358" y1="92" x2="502" y2="92"/><line x1="430" y1="20" x2="430" y2="164"/>
  </g>
  <g class="kw-sweep">
    <path d="M430 92 L430 20 A72 72 0 0 1 492 56 Z" fill="#34d399" opacity=".28"/>
    <line x1="430" y1="92" x2="492" y2="56" stroke="#34d399" stroke-width="2"/>
  </g>
  <circle class="kw-blip" cx="462" cy="70" r="3.5" fill="#a7f3d0" style="animation-delay:.7s"/>
  <circle class="kw-blip" cx="404" cy="124" r="3" fill="#a7f3d0" style="animation-delay:2.7s"/>

  <rect x="0" y="184" width="520" height="36" fill="#0b1626"/>
  <line class="kw-center" x1="0" y1="209" x2="520" y2="209" stroke="#e2e8f0" stroke-width="3" opacity=".7"/>
  {_runway_lights()}
</svg>"""


SCENE_ALT = "Minh hoạ trạm khí tượng sân bay: ống gió, cảm biến gió, thiết bị đo chân mây, radar và đường băng"


def _scene_img() -> str:
    """st.html lọc bỏ SVG chèn trực tiếp, nên nhúng thành ảnh data URI (chuyển động CSS vẫn chạy trong ảnh)."""
    data = base64.b64encode(_scene().strip().encode("utf-8")).decode("ascii")
    return f'<img alt="{SCENE_ALT}" src="data:image/svg+xml;base64,{data}">'


def hero_html(project: str) -> str:
    chips = "".join(f'<span class="kw-chip"><b>{code}</b>{escape(name)}</span>'
                    for code, name in PROJECT_AIRPORTS.get(project.strip().upper(), []))
    return f"""{CSS}
<div class="kw-hero">
  <div class="kw-hero-text">
    <div class="kw-eyebrow">VTD · Khí tượng hàng không · {escape(project.strip() or "chưa đặt tên dự án")}</div>
    <div class="kw-title">KAIwos</div>
    <div class="kw-sub">Trợ lý đấu thầu hệ thống quan trắc khí tượng tự động (AWOS) tại cảng hàng không.</div>
    <div class="kw-chips">{chips}</div>
  </div>
  <div class="kw-scene">{_scene_img()}</div>
</div>"""


def agent_cards_html(active: str | None, last_runs: dict[str, str]) -> str:
    cards = "".join(
        f'<div class="kw-card{" on" if active in (key, "all") else ""}" style="--c:{color}">'
        f'<div class="kw-num">AGENT {num}</div><div class="kw-name">{name}</div><div class="kw-desc">{desc}</div>'
        f'<div class="kw-last">{"Lần chạy gần nhất: " + escape(last_runs[key]) if key in last_runs else "Chưa chạy"}'
        "</div></div>"
        for key, num, name, desc, color in AGENT_CARDS)
    return f'<div class="kw-cards">{cards}</div>'


def loading_html(title: str) -> str:
    return (f'<div class="kw-loading" role="status"><div class="kw-radar"></div><div><b>{escape(title)}</b><br>'
            "<span>Đang quét dữ liệu và hỏi Claude, thường mất vài phút. Đừng đóng trang.</span></div></div>")


def last_runs(output_dirs: list[str]) -> dict[str, str]:
    """Tên thư mục 'YYYY-MM-DD_HHMM_agentN' -> {agentN: 'DD/MM HH:MM'} của lần mới nhất."""
    latest: dict[str, str] = {}
    for name in sorted(output_dirs):
        parts = name.split("_")
        if len(parts) == 3 and len(parts[0]) == 10 and len(parts[1]) == 4:
            _, month, day = parts[0].split("-")
            latest[parts[2]] = f"{day}/{month} {parts[1][:2]}:{parts[1][2:]}"
    return latest
