"""시연 영상 만들기: 01.png~13.png(세로 1080×1920)를 실제로 조작하듯 이어 붙인다.

장면마다 커서가 설명할 곳으로 움직이고, 그곳을 밝게 강조하고, 아래 자막으로 설명한 뒤, 버튼을 눌러 다음 화면으로 넘어간다.
좌표는 모두 화면 그림(1080×1920) 기준. python make_video.py → 영상/W07_시연영상.mp4
"""
from pathlib import Path

import imageio_ffmpeg
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
OUT = HERE / "영상" / "W07_시연영상.mp4"
FPS = 30
CW, CH = 1080, 1920                       # 영상 크기 (세로)
SC = 0.84                                  # 화면 축소 비율 → 아래에 자막 자리
SW, SH = round(1080 * SC), round(1920 * SC)
OX, OY = (CW - SW) // 2, 28
BG = (22, 30, 52)
ACC = (245, 158, 11)                       # 강조 테두리 (주황)
F = "C:/Windows/Fonts/malgun.ttf"
FB = "C:/Windows/Fonts/malgunbd.ttf"
f_cap = ImageFont.truetype(F, 36)
f_tag = ImageFont.truetype(FB, 26)
f_big = ImageFont.truetype(FB, 64)
f_mid = ImageFont.truetype(F, 34)

TAG = {"S1": ("S1 정상", (37, 99, 235)), "S2": ("S2 변경 · 마스터 정정", (109, 75, 176)),
       "S3": ("S3 정보 부족 · 건별 보류", (194, 65, 12)), "끝": ("마무리 · 지급", (22, 163, 74))}

# (그림, 장면 태그, [(강조 사각형 or None, 자막, 초, 클릭?)])  마지막 클릭이 다음 화면으로 가는 버튼
SCENES = [
    ("01.png", "S1", [(None, "6월에 대리점 40곳에 줄 판매장려금이 들어왔습니다. 지급 요청, 대리점 정보, 밀린 외상값(매출채권) 파일 3개를 불러옵니다.", 0, False),
                      ((847, 270, 1017, 362), "'규칙 판정 실행'을 누르면, 회사 규칙대로 지급해도 되는지 프로그램이 먼저 따져 봅니다.", 0, True),
                      ((38, 463, 1042, 751), "40건 중 19건은 문제가 없어 한꺼번에 승인하면 되고, 21건은 하나씩 살펴봐야 합니다.", 0, False),
                      ((38, 776, 1042, 1706), "같은 사람이 대표인 대리점들은 금액을 합쳐서 보고, 규칙이 놓친 위험은 AI가 빨간 글씨로 알려 줍니다.", 0, False),
                      ((878, 1750, 1019, 1796), "'결재 생성'을 누르면 검토 결과대로 부서별 할 일이 만들어집니다.", 0, True)]),
    ("02.png", "S1", [((38, 112, 1042, 205), "40건이 4가지 업무로 나뉘어 담당 부서에 배정됐습니다.", 0, False),
                      ((38, 246, 1042, 1097), "문제없는 건은 한꺼번에 승인, 밀린 외상값이 있는 곳은 채권관리팀과 협의, 서로 관련된 대리점은 윗선(영업임원) 결재로 갑니다.", 0, False),
                      ((409, 346, 1015, 463), "영업지원팀의 첫 업무, 문제없는 19건 승인부터 시작합니다.", 0, True)]),
    ("03.png", "S1", [((38, 212, 1042, 512), "규칙상 문제없는 19건이라도, AI가 한 번 더 살펴봅니다.", 0, False),
                      ((66, 650, 1014, 1400), "AI가 '규칙은 통과했지만 아슬아슬한' 5곳을 찾았습니다. 돈이 나가는 날이면 외상값이 90일 넘게 밀리는 곳, 다른 대리점과 대표 이름이 같은 곳 등입니다.", 0, False),
                      ((846, 554, 1014, 596), "AI의 추천을 가지고 결재 화면으로 넘어갑니다.", 0, True)]),
    ("04.png", "S1", [((38, 212, 1042, 462), "회사 규칙만 보면 '그냥 승인'이지만, AI는 '몇 곳은 따로 처리하자'고 추천합니다.", 0, False),
                      ((66, 592, 1014, 1342), "AI 추천이 미리 채워져 있습니다. 외상값이 걱정되는 3곳은 '회수 계획을 확인하면 지급'하는 조건부 승인, 2곳은 담당자가 확인했다는 체크를 남깁니다.", 0, False),
                      ((66, 1358, 1014, 1434), "걱정할 점이 없는 나머지 14곳은 한 번에 승인합니다.", 0, False),
                      ((820, 1612, 1014, 1664), "AI는 추천만 합니다. 최종 결정은 담당자가 버튼을 눌러야 확정됩니다.", 0, True)]),
    ("05.png", "S1", [((38, 212, 1042, 296), "누가, 언제, 어떻게 결정했는지 그대로 기록됩니다.", 0, False),
                      ((38, 320, 1042, 620), "16곳은 바로 지급 대기, 3곳은 조건이 확인되면 지급 대기로 넘어갑니다.", 0, False),
                      ((38, 644, 1042, 1074), "'회수 계획 확인' 업무는 채권관리팀에 자동으로 전달됩니다. 따로 연락할 필요가 없습니다.", 0, False),
                      ((239, 22, 313, 66), "다음은 이 프로그램의 핵심, 서로 관련된 대리점 3곳의 결재입니다.", 0, True)]),
    ("06.png", "S1", [((38, 108, 1042, 357), "3곳은 각각 120~140만원이라 혼자 보면 담당 팀이 승인할 수 있는 200만원 안입니다. 하지만 합치면 389만원입니다.", 0, False),
                      ((38, 381, 1042, 731), "이름은 다르지만 대표가 같은 사람이고, 주소와 정산 통장도 겹칩니다. 사실상 한 회사로 봐야 합니다.", 0, False),
                      ((38, 755, 1042, 1115), "1~5월에도 매달 합치면 200만원을 넘었는데 따로따로 승인됐습니다. 지난 지급은 사후검토로 따로 확인합니다.", 0, False),
                      ((38, 1369, 1042, 1654), "AI가 윗선에 올릴 보고 문구를 미리 써 주고, 담당자가 읽고 확인합니다.", 0, False),
                      ((788, 1579, 1015, 1630), "금액이 커서 영업임원에게 결재를 올립니다.", 0, True)]),
    ("07.png", "S1", [(None, "이제 영업임원의 화면입니다. 합친 금액이 커서 결재 권한이 위로 올라왔습니다.", 0, False),
                      ((38, 212, 1042, 462), "AI는 '대리점의 해명(소명)을 받는 조건으로 승인'하자고 추천합니다.", 0, False),
                      ((66, 1098, 1014, 1256), "영업임원은 성일상사24 한 곳만 보류했습니다. AI와 다르게 결정할 때는 이유를 꼭 적어야 합니다.", 0, False),
                      ((820, 1446, 1014, 1498), "보류한 한 곳만 멈추고, 나머지는 그대로 진행됩니다.", 0, True)]),
    ("08.png", "S1", [((38, 320, 1042, 620), "2곳은 조건부 승인, 1곳은 보류로 기록됐습니다.", 0, False),
                      ((38, 644, 1042, 1074), "3곳에 질문을 한 번에 보내 해명을 요청합니다. 답변 기한은 7월 9일, 기한을 넘기면 윗선에 자동으로 알립니다.", 0, False)]),
    ("09.png", "S2", [(None, "그런데 다음 날, 대리점 정보 담당자가 대륙상사37의 정산 통장을 바꿉니다.", 0, False),
                      ((38, 212, 1042, 442), "화면에 '이 대리점은 결재가 진행 중'이라는 경고가 뜹니다.", 0, False),
                      ((600, 578, 930, 626), "통장이 바뀌면, 이 대리점은 금강상사11과 겹치는 정보가 하나 줄어듭니다.", 0, False),
                      ((784, 1196, 1014, 1246), "저장하면 프로그램이 관련 판정을 자동으로 다시 계산합니다.", 0, True)]),
    ("10.png", "S2", [((38, 212, 1042, 296), "통장을 바꾸자마자 3곳을 다시 판정했습니다.", 0, False),
                      ((38, 320, 1042, 680), "겹치는 정보가 2개에서 1개로 줄어, 규칙대로라면 한 그룹에서 빠질 수 있습니다.", 0, False),
                      ((38, 704, 1042, 1034), "하지만 결재 도중에 정보를 바꿔 그룹에서 빠져나가는 것은 막습니다. 그룹은 그대로 두고, 이유를 확인할 때까지 지급을 멈춥니다.", 0, False),
                      ((38, 1058, 1042, 1528), "AI는 여러 부서의 정보를 한꺼번에 봅니다. 통장 변경, 밀린 외상값, 진행 중 결재, 다른 곳에서 들어온 입금이 한 그룹에 몰려 있습니다.", 0, False),
                      ((740, 1350, 992, 1400), "AI 추천대로 '통장을 왜 바꿨는지' 질문을 해명 요청에 추가합니다.", 0, True)]),
    ("11.png", "S3", [((38, 212, 1042, 462), "대리점이 기한 안에 답과 서류를 보냈습니다. AI가 서류를 질문별로 맞춰 봅니다.", 0, False),
                      ((66, 938, 1014, 1056), "3개는 서류와 일치했지만, 바꾼 통장 번호가 보내온 통장 사본과 다릅니다.", 0, False),
                      ((38, 1210, 1042, 1610), "AI는 '3개는 인정, 통장 건만 서류를 다시 받자'고 추천하고, 담당자가 확인해 확정합니다. 다르다고 바로 부정으로 보지는 않습니다.", 0, False),
                      ((820, 1500, 1014, 1552), "추가 서류를 요청합니다.", 0, True)]),
    ("12.png", "S3", [((38, 212, 1042, 296), "추가 서류 기한이 지났습니다. 이 일은 영업임원에게 자동으로 올라왔습니다.", 0, False),
                      ((38, 320, 1042, 650), "답이 없으니, 이 대리점의 장려금은 계속 지급하지 않고 멈춰 둡니다.", 0, False),
                      ((66, 732, 532, 844), "영업임원은 기한 연장, 독촉, 늦은 답 받기, 지급 거절 중에 고릅니다. AI는 '처음 늦은 것이니 연장하고 독촉하자'고 추천합니다.", 0, False),
                      ((820, 1160, 1014, 1212), "결정은 영업임원이 내립니다.", 0, True)]),
    ("13.png", "끝", [((38, 212, 1042, 296), "8월 4일, 실제로 돈을 보내는 날입니다. 회계팀이 은행 결과를 입력합니다.", 0, False),
                      ((38, 594, 1042, 864), "승인, 조건 확인, 지급 대기, 송금, 완료까지 모든 단계와 담당 부서가 한눈에 보입니다.", 0, False),
                      ((38, 888, 1042, 1528), "문제없던 19곳은 모두 장려금을 받았습니다.", 0, False),
                      ((38, 1552, 1042, 1772), "해명이 끝나지 않은 3곳은 이번에 보내지 않고, 확인이 끝나면 다음 달에 보냅니다.", 0, False)]),
]


def to_canvas(x, y):
    return OX + x * SC, OY + y * SC


def wrap(text, font, width):
    lines, cur = [], ""
    for word in text.split(" "):
        test = (cur + " " + word).strip()
        if font.getlength(test) <= width or not cur:
            cur = test
        else:
            lines.append(cur)
            cur = word
    return lines + [cur]


def base_frame(screen, tag, cap, rect, strength=1.0):
    """화면 + (강조) + 자막 한 장. strength 0~1 = 강조 진하기."""
    im = Image.new("RGB", (CW, CH), BG)
    im.paste(screen, (OX, OY))
    if rect and strength > 0:
        x0, y0 = to_canvas(rect[0] - 8, rect[1] - 8)
        x1, y1 = to_canvas(rect[2] + 8, rect[3] + 8)
        dim = Image.new("RGBA", (SW, SH), (10, 15, 30, int(120 * strength)))
        hole = Image.new("L", (SW, SH), 255)
        ImageDraw.Draw(hole).rounded_rectangle((x0 - OX, y0 - OY, x1 - OX, y1 - OY), 14, fill=0)
        dim.putalpha(Image.composite(dim.getchannel("A"), Image.new("L", (SW, SH), 0), hole))
        im.paste(dim, (OX, OY), dim)
        ImageDraw.Draw(im).rounded_rectangle((x0, y0, x1, y1), 14, outline=ACC + (0,) if False else ACC,
                                             width=max(1, int(5 * strength)))
    d = ImageDraw.Draw(im)
    # 자막 칸
    top = OY + SH + 22
    label, col = TAG[tag]
    tw = f_tag.getlength(label) + 36
    d.rounded_rectangle((OX, top, OX + tw, top + 44), 22, fill=col)
    d.text((OX + 18, top + 7), label, font=f_tag, fill="white")
    y = top + 58
    for line in wrap(cap, f_cap, SW)[:4]:
        d.text((OX, y), line, font=f_cap, fill="white")
        y += 48
    return im


def cursor(im, x, y, click=0.0):
    d = ImageDraw.Draw(im)
    if click > 0:
        r = 14 + 46 * click
        d.ellipse((x - r, y - r, x + r, y + r), outline=(255, 255, 255), width=max(1, int(6 * (1 - click))))
    pts = [(x, y), (x, y + 40), (x + 11, y + 30), (x + 20, y + 48), (x + 28, y + 44), (x + 19, y + 27), (x + 33, y + 27)]
    d.polygon(pts, fill="white", outline="black")
    d.line(pts + [pts[0]], fill="black", width=2)


def ease(t):
    return t * t * (3 - 2 * t)


def title_card(lines, sub):
    im = Image.new("RGB", (CW, CH), BG)
    d = ImageDraw.Draw(im)
    y = 760
    for ln in lines:
        d.text((CW / 2, y), ln, font=f_big, fill="white", anchor="mm")
        y += 90
    d.text((CW / 2, y + 30), sub, font=f_mid, fill=(175, 195, 224), anchor="mm")
    return im


def main():
    OUT.parent.mkdir(exist_ok=True)
    w = imageio_ffmpeg.write_frames(str(OUT), (CW, CH), fps=FPS, codec="libx264", pix_fmt_out="yuv420p",
                                    macro_block_size=8, quality=8)
    w.send(None)
    put = lambda im, n=1: [w.send(im.tobytes()) for _ in range(n)]

    def fade(a, b, sec=0.5):
        n = int(FPS * sec)
        for i in range(n):
            put(Image.blend(a, b, ease((i + 1) / n)))

    start = title_card(["판매장려금", "지급통제 시연"], "S1 정상 · S2 변경 · S3 정보 부족·건별 보류")
    put(start, int(FPS * 2.2))
    prev = start
    cx, cy = CW / 2, CH * 0.6
    for si, (img, tag, beats) in enumerate(SCENES):
        screen = Image.open(HERE / img).convert("RGB").resize((SW, SH), Image.LANCZOS)
        plain = base_frame(screen, tag, beats[0][1], None)
        fade(prev, plain, 0.55)
        last = plain
        for rect, cap, sec, click in beats:
            target = base_frame(screen, tag, cap, rect)
            if rect:
                tx, ty = to_canvas((rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2) if click else \
                    to_canvas(rect[0] + 40, rect[1] + 30)
            else:
                tx, ty = cx, cy
            # 커서 이동 + 강조 서서히
            n = int(FPS * 0.6)
            for i in range(n):
                k = ease((i + 1) / n)
                fr = base_frame(screen, tag, cap, rect, k) if rect else target.copy()
                cursor(fr, cx + (tx - cx) * k, cy + (ty - cy) * k)
                put(fr)
            cx, cy = tx, ty
            if click:
                for i in range(int(FPS * 0.35)):
                    fr = target.copy()
                    cursor(fr, cx, cy, (i + 1) / (FPS * 0.35))
                    put(fr)
            hold = target.copy()
            cursor(hold, cx, cy)
            put(hold, int(FPS * max(1.6, len(cap) / 8.5)))
            last = hold
        prev = last
    end = title_card(["코드가 판정하고", "AI가 찾고 추천하고", "결정은 권한 있는 사람이"], "W07 판매장려금 지급통제")
    fade(prev, end, 0.7)
    put(end, int(FPS * 2.6))
    w.close()
    print(OUT)


if __name__ == "__main__":
    main()
