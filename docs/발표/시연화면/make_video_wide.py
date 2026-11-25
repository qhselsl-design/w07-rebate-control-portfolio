"""가로(노트북 1920×1080) 시연 영상: 왼쪽 전체 화면(커서·강조) + 오른쪽 위 강조 부분 확대 + 단계 표시 + 쉬운 말 자막.

장면·자막은 make_video.py의 SCENES를 그대로 쓴다. python make_video_wide.py → 영상/W07_시연영상_가로.mp4
"""
from pathlib import Path

import imageio_ffmpeg
from PIL import Image, ImageDraw, ImageFont

from make_video import SCENES, TAG, cursor, ease, wrap

HERE = Path(__file__).resolve().parent
OUT = HERE / "영상" / "W07_시연영상_가로.mp4"
FPS = 30
CW, CH = 1920, 1080
BG = (22, 30, 52)
ACC = (245, 158, 11)
S = 1020 / 1920                      # 왼쪽 화면 축소 비율
SW, SH = round(1080 * S), 1020
LX, LY = 80, 30
RX = LX + SW + 70                     # 오른쪽 칸 시작
RW = CW - RX - 80
ZY, ZH = 70, 560                      # 확대 칸 위치·최대 높이
F, FB = "C:/Windows/Fonts/malgun.ttf", "C:/Windows/Fonts/malgunbd.ttf"
f_cap, f_tag, f_cnt = ImageFont.truetype(F, 40), ImageFont.truetype(FB, 30), ImageFont.truetype(F, 26)
f_big, f_mid = ImageFont.truetype(FB, 70), ImageFont.truetype(F, 36)


def lc(x, y):
    return LX + x * S, LY + y * S


def compose(full, small, tag, cap, rect, idx):
    im = Image.new("RGB", (CW, CH), BG)
    im.paste(small, (LX, LY))
    d = ImageDraw.Draw(im)
    if rect:
        x0, y0 = lc(rect[0] - 8, rect[1] - 8)
        x1, y1 = lc(rect[2] + 8, rect[3] + 8)
        dim = Image.new("RGBA", (SW, SH), (10, 15, 30, 120))
        hole = Image.new("L", (SW, SH), 255)
        ImageDraw.Draw(hole).rounded_rectangle((x0 - LX, y0 - LY, x1 - LX, y1 - LY), 8, fill=0)
        dim.putalpha(Image.composite(dim.getchannel("A"), Image.new("L", (SW, SH), 0), hole))
        im.paste(dim, (LX, LY), dim)
        d.rounded_rectangle((x0, y0, x1, y1), 8, outline=ACC, width=4)
    # 오른쪽 위: 확대 (강조가 없으면 화면 윗부분)
    box = (rect[0] - 12, rect[1] - 12, rect[2] + 12, rect[3] + 12) if rect else (0, 88, 1080, 640)
    crop = full.crop((max(0, box[0]), max(0, box[1]), min(1080, box[2]), min(1920, box[3])))
    k = min(RW / crop.width, ZH / crop.height, 1.9)   # 작은 버튼이 너무 커져 흐려지지 않게
    z = crop.resize((round(crop.width * k), round(crop.height * k)), Image.LANCZOS)
    zx, zy = RX + (RW - z.width) // 2, ZY + (ZH - z.height) // 2
    im.paste(z, (zx, zy))
    if rect:
        d.rounded_rectangle((zx - 5, zy - 5, zx + z.width + 5, zy + z.height + 5), 10, outline=ACC, width=4)
    # 단계 표시 + 진행 위치 + 자막
    y = ZY + ZH + 50
    label, col = TAG[tag]
    tw = f_tag.getlength(label) + 40
    d.rounded_rectangle((RX, y, RX + tw, y + 54), 27, fill=col)
    d.text((RX + 20, y + 8), label, font=f_tag, fill="white")
    d.text((RX + tw + 20, y + 12), f"{idx} / {len(SCENES)}", font=f_cnt, fill=(150, 170, 205))
    y += 82
    for line in wrap(cap, f_cap, RW)[:4]:
        d.text((RX, y), line, font=f_cap, fill="white")
        y += 58
    return im


def title_card(lines, sub):
    im = Image.new("RGB", (CW, CH), BG)
    d = ImageDraw.Draw(im)
    y = CH / 2 - 60 * len(lines)
    for ln in lines:
        d.text((CW / 2, y), ln, font=f_big, fill="white", anchor="mm")
        y += 100
    d.text((CW / 2, y + 30), sub, font=f_mid, fill=(175, 195, 224), anchor="mm")
    return im


def main():
    OUT.parent.mkdir(exist_ok=True)
    w = imageio_ffmpeg.write_frames(str(OUT), (CW, CH), fps=FPS, codec="libx264", pix_fmt_out="yuv420p",
                                    macro_block_size=8, quality=8)
    w.send(None)

    def put(im, n=1):
        b = im.tobytes()
        for _ in range(n):
            w.send(b)

    def fade(a, b, sec=0.5):
        n = int(FPS * sec)
        for i in range(n):
            put(Image.blend(a, b, ease((i + 1) / n)))

    start = title_card(["판매장려금 지급통제 시연"], "S1 정상 · S2 변경(마스터 정정) · S3 정보 부족·건별 보류")
    put(start, int(FPS * 2.4))
    prev = start
    cx, cy = LX + SW / 2, LY + SH * 0.6
    for si, (img, tag, beats) in enumerate(SCENES, 1):
        full = Image.open(HERE / img).convert("RGB")
        small = full.resize((SW, SH), Image.LANCZOS)
        first = compose(full, small, tag, beats[0][1], None, si)
        fade(prev, first, 0.55)
        prev_frame = first
        for rect, cap, _sec, click in beats:
            target = compose(full, small, tag, cap, rect, si)
            if rect:
                tx, ty = lc((rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2) if click else lc(rect[0] + 40, rect[1] + 30)
            else:
                tx, ty = cx, cy
            n = int(FPS * 0.6)
            for i in range(n):
                k = ease((i + 1) / n)
                fr = Image.blend(prev_frame, target, k)
                cursor(fr, cx + (tx - cx) * k, cy + (ty - cy) * k)
                put(fr)
            cx, cy = tx, ty
            if click:
                m = int(FPS * 0.35)
                for i in range(m):
                    fr = target.copy()
                    cursor(fr, cx, cy, (i + 1) / m)
                    put(fr)
            hold = target.copy()
            cursor(hold, cx, cy)
            put(hold, int(FPS * max(1.6, len(cap) / 8.5)))
            prev_frame = target
        prev = hold
    end = title_card(["코드가 판정하고 · AI가 찾고 추천하고", "결정은 권한 있는 사람이"], "W07 판매장려금 지급통제")
    fade(prev, end, 0.7)
    put(end, int(FPS * 2.8))
    w.close()
    print(OUT)


if __name__ == "__main__":
    main()
