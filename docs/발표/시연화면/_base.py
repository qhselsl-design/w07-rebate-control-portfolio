"""시연 화면 공통 틀: 세로 1080×1920 (가로 19cm), px 좌표로 그린다. 모든 도형은 PPT에서 고칠 수 있다."""
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Emu, Pt

FONT = "맑은 고딕"
W, H = 1080, 1920
SLIDE_W = Emu(int(19 / 2.54 * 914400))
PX = SLIDE_W / W
PT = 7.48 * 72 / 1080

NAVY, BLUE, BG, CARD, LINE = "1E3A8A", "2563EB", "F3F5F9", "FFFFFF", "E3E7EE"
INK, GRAY, LGRAY = "1F2937", "6B7280", "9CA3AF"
GREEN, RED, ORANGE, TEAL = "16A34A", "DC2626", "EA8A0C", "0F7C80"
AI_LVL = {"확인 표시": "C2700A", "건별 조건": "C2410C", "건별 보류": "B91C1C"}
KIND = {"시점 위험": ("FFF1E6", "C2410C"), "관계 위험": ("F3EEFC", "6D4BB0"), "규모 위험": ("FEF6DC", "A16207")}
L, C, R = PP_ALIGN.LEFT, PP_ALIGN.CENTER, PP_ALIGN.RIGHT
TOP, MID = MSO_ANCHOR.TOP, MSO_ANCHOR.MIDDLE


def rgb(h):
    return RGBColor.from_string(h)


def E(v):
    return Emu(int(v * PX))


class Screen:
    def __init__(self):
        self.prs = Presentation()
        self.prs.slide_width, self.prs.slide_height = SLIDE_W, Emu(int(PX * H))
        self.s = self.prs.slides.add_slide(self.prs.slide_layouts[6])

    def rect(self, x, y, w, h, fill, line=None, r=None, shape=None, name=None):
        shp = self.s.shapes.add_shape(shape or (MSO_SHAPE.ROUNDED_RECTANGLE if r else MSO_SHAPE.RECTANGLE),
                                      E(x), E(y), E(w), E(h))
        if r:
            shp.adjustments[0] = r
        if fill:
            shp.fill.solid()
            shp.fill.fore_color.rgb = rgb(fill)
        else:
            shp.fill.background()
        if line:
            shp.line.color.rgb = rgb(line)
            shp.line.width = Pt(0.75)
        else:
            shp.line.fill.background()
        shp.shadow.inherit = False
        if name:
            shp.name = name
        return shp

    def txt(self, x, y, w, h, runs, size=14, color=INK, bold=False, align=L, anchor=TOP, shp=None):
        if shp is None:
            shp = self.s.shapes.add_textbox(E(x), E(y), E(w), E(h))
        tf = shp.text_frame
        tf.word_wrap = True
        tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
        tf.vertical_anchor = anchor
        if isinstance(runs, str):
            runs = [[(runs, {})]]
        elif runs and isinstance(runs[0], tuple):
            runs = [runs]
        for i, line in enumerate(runs):
            p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
            p.alignment = align
            for t, o in line:
                r = p.add_run()
                r.text = t
                r.font.name = FONT
                r.font.size = Pt(o.get("size", size) * PT)
                r.font.bold = o.get("bold", bold)
                r.font.color.rgb = rgb(o.get("color", color))
        return shp

    def pill(self, x, y, w, h, t, fill, color, size=13, bold=True, line=None):
        b = self.rect(x, y, w, h, fill, line=line, r=0.3)
        self.txt(0, 0, 0, 0, t, size=size, color=color, bold=bold, align=C, anchor=MID, shp=b)
        return b

    def circle(self, x, y, d, fill, t, color="FFFFFF", size=15):
        o = self.rect(x, y, d, d, fill, shape=MSO_SHAPE.OVAL)
        self.txt(0, 0, 0, 0, t, size=size, color=color, bold=True, align=C, anchor=MID, shp=o)

    def frame(self, crumb, title, step=None, menu="결재", date="07-01 (수)", role="영업지원팀", rename=None):
        """배경 · 위쪽 메뉴(menu가 켜짐) · 날짜·접속 부서 · 제목 · 단계(step 없으면 안 그림)."""
        self.rect(0, 0, W, H, BG, name="배경")
        self.rect(0, 0, W, 88, NAVY, name="메뉴 띠")
        self.rect(32, 26, 36, 36, "3B82F6", r=0.25)
        for m, mx, w in [("업무 요약", 100, 80), ("결재", 251, 38), ("소명", 360, 38), ("채권 협의", 469, 80), ("사후검토", 620, 70), ("이력", 761, 38)]:
            lb = (rename or {}).get(m, m)  # 11/27: 화면 이름 바꾼 시안용 (예: 채권 협의 → 채권 검토)
            if m == menu:
                self.pill(mx - 12, 22, w + 24, 44, lb, BLUE, "FFFFFF", size=17)
            else:
                self.txt(mx, 22, w, 44, lb, size=17, color="C7D2FE", anchor=MID)
        self.txt(830, 22, 110, 44, date, size=15, color="DBEAFE", anchor=MID)
        self.circle(952, 24, 40, "93C5FD", {"영업임원": "임"}.get(role, role[0]), color=NAVY)
        self.txt(1000, 22, 80, 44, role, size=14 if len(role) < 6 else 11, color="FFFFFF", anchor=MID)
        self.txt(38, 116, 500, 24, crumb, size=14, color=GRAY)
        self.txt(38, 142, 560, 50, title, size=34, bold=True)
        if step is None:
            return
        sx = 640
        for i, lb in enumerate(["규칙 판정", "AI 확인", "결재"]):
            n = i + 1
            done, now = n < step, n == step
            col = BLUE if (done or now) else "D1D5DB"
            self.circle(sx, 138, 32, col, "✓" if done else str(n), color="FFFFFF" if (done or now) else GRAY)
            self.txt(sx + 40, 138, 90, 32, lb, size=15, color=BLUE if (done or now) else LGRAY, bold=now, anchor=MID)
            if i < 2:
                self.rect(sx + 40 + len(lb) * 16 + 6, 153, 24, 2, "D1D5DB")
            sx += 40 + len(lb) * 16 + 38

    def card(self, y, h, title, right=None):
        self.rect(38, y, 1004, h, CARD, line=LINE, r=min(0.04, 12 / h))
        self.txt(66, y + 24, 600, 30, title, size=19, bold=True, color=NAVY)
        if right:
            self.txt(560, y + 26, 454, 30, right, size=14, color=GRAY, align=R)

    def banner(self, y, title, sub, right="", tone="ok"):
        fill, line, ic, tc = {"ok": ("EAF6EE", "BFE3CA", GREEN, "166534"), "info": ("EEF4FF", "C7D7FB", BLUE, NAVY),
                              "warn": ("FFF6E8", "F5D7A8", "D97706", "92400E"), "bad": ("FDECEC", "F3B4B4", RED, "991B1B")}[tone]
        self.rect(38, y, 1004, 84, fill, line=line, r=0.15)
        self.circle(64, y + 22, 40, ic, {"ok": "✓", "info": "✓", "warn": "!", "bad": "!"}[tone], size=18)
        self.txt(122, y, 660, 84, [[(title, {"bold": True, "size": 19, "color": tc})], [(sub, {"color": GRAY})]], size=14, anchor=MID)
        if right:
            self.txt(780, y, 240, 84, right, size=13, color=GRAY, align=R, anchor=MID)

    def tile(self, x, y, w, h, col, label, num, amt="", cap="", top=True, num_size=36):
        self.rect(x, y, w, h, "FBFCFE", line=LINE, r=0.06)
        if top:
            self.rect(x, y, w, 6, col)
        self.txt(x + 20, y + 22, w - 30, 24, label, size=14, color=col if top else GRAY, bold=top)
        self.txt(x + 20, y + 50, w - 30, 52, num, size=num_size, bold=True, color=col)
        if amt:
            self.txt(x + 20, y + 108, w - 30, 24, amt, size=15, color=INK)
        if cap:
            self.txt(x + 20, y + 138, w - 30, 44, cap, size=13, color=GRAY)

    def head(self, y, cols):
        """표 머리줄: cols = [(x, w, 글자), ...]"""
        self.rect(66, y, 948, 40, "EEF1F6")
        for x, w, t in cols:
            self.txt(x, y, w, 40, t, size=14, bold=True, anchor=MID)

    def ag(self, x, y, w, h, name, code, size=16, anchor=MID):
        """대리점 이름 + 작은 회색 번호"""
        self.txt(x, y, w, h, [(name, {}), ("  " + code, {"size": 12, "color": GRAY})], size=size, anchor=anchor)

    def save(self, path):
        self.prs.save(path)
        print(path)
