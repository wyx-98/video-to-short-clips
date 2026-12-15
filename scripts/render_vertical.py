#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把横屏片段渲染成 1080x1920 竖屏成片: 横屏居中 + 上下模糊背景 + 顶部标题 + 底部大字幕。

用法:
  python3 render_vertical.py --clip clips/clip1.mp4 --srt clips/clip1.srt \
      --title "标题第一行|标题第二行" --out vertical/clip1.mp4 --tag clip1

字幕与标题用 Pillow 渲染成透明层再 overlay, 因为很多机器的 ffmpeg 没有 libass 和 drawtext。
默认布局: 画面区 1080x810 放在 y=480, 标题中心 y=300, 字幕区 y=1320 起高 280。
"""
import argparse
import os
import re
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

W, H = 1080, 1920


def parse_srt(path):
    items = []
    with open(path, encoding='utf-8-sig') as f:
        blocks = re.split(r'\r?\n\s*\r?\n', f.read().strip())
    clock = r'(\d+):(\d+):(\d+(?:[,.]\d+)?)'
    for b in blocks:
        lines = [line.strip() for line in b.splitlines() if line.strip()]
        if len(lines) < 3:
            continue
        m = re.match(clock + r'\s*-->\s*' + clock, lines[1])
        if not m:
            continue
        g = [float(x.replace(',', '.')) for x in m.groups()]
        items.append((g[0] * 3600 + g[1] * 60 + g[2],
                      g[3] * 3600 + g[4] * 60 + g[5],
                      ' '.join(lines[2:])))
    return sorted(items, key=lambda item: item[0])


def wrap(draw, text, fnt, max_w):
    lines, cur = [], ''
    for ch in text:
        if cur and draw.textlength(cur + ch, font=fnt) > max_w:
            lines.append(cur)
            cur = ch
        else:
            cur += ch
    if cur:
        lines.append(cur)
    return lines


def draw_block(image, parts, font, size, center_y, max_w, max_h, stroke, label):
    draw = ImageDraw.Draw(image)
    minimum = min(size, 24)
    while True:
        fnt = font(size)
        lines = [line for part in parts for line in wrap(draw, part, fnt, max_w)]
        boxes = [draw.textbbox((0, 0), line, font=fnt, stroke_width=stroke) for line in lines]
        gap = max(4, size // 6)
        height = sum(b - t for _, t, _, b in boxes) + max(0, len(lines) - 1) * gap
        if height <= max_h:
            break
        if size == minimum:
            print('警告: %s已缩至 %dpx，仍高于可用区域 %dpx，请缩短文字或调整布局' %
                  (label, size, max_h))
            break
        size = max(minimum, size - 2)
    y = center_y - height / 2
    for line, (left, top, right, bottom) in zip(lines, boxes):
        draw.text(((W - right - left) / 2, y - top), line, font=fnt,
                  fill='white', stroke_width=stroke, stroke_fill='black')
        y += bottom - top + gap


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--clip', required=True)
    ap.add_argument('--srt', required=True)
    ap.add_argument('--title', required=True, help='多行用 | 分隔')
    ap.add_argument('--out', required=True)
    ap.add_argument('--tag', default='v')
    ap.add_argument('--font', default='/System/Library/Fonts/Hiragino Sans GB.ttc')
    ap.add_argument('--font-index', type=int, default=None)
    ap.add_argument('--title-size', type=int, default=80)
    ap.add_argument('--sub-size', type=int, default=56)
    ap.add_argument('--title-y', type=int, default=300)
    ap.add_argument('--pic-y', type=int, default=480)
    ap.add_argument('--sub-y', type=int, default=1320)
    ap.add_argument('--sub-h', type=int, default=280)
    ap.add_argument('--src-crop', default=None,
                    help='从源画面取画面区 w:h:x:y。不给时按源分辨率自动换算'
                         '(1920x1080 时等于 1080:810:420:105), 再缩放到 1080x810')
    ap.add_argument('--fps', type=int, default=25)
    ap.add_argument('--crf', type=int, default=20)
    ap.add_argument('--keep-temp', action='store_true')
    a = ap.parse_args()

    def font(size):
        return ImageFont.truetype(a.font, size, index=a.font_index)

    for pth in (a.clip, a.srt):
        if not os.path.exists(pth):
            raise SystemExit('找不到文件: %s' % pth)
    items = parse_srt(a.srt)
    dur = float(subprocess.check_output(
        ['ffprobe', '-v', 'error', '-show_entries', 'format=duration',
         '-of', 'csv=p=0', a.clip]).decode().strip())

    if not os.path.exists(a.font) and a.font != ap.get_default('font'):
        raise SystemExit('找不到 --font 指定的字体: %s' % a.font)
    if not os.path.exists(a.font):
        cands = ['/System/Library/Fonts/Hiragino Sans GB.ttc',
                 '/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc',
                 '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc',
                 '/usr/share/fonts/truetype/wqy/wqy-microhei.ttc',
                 'C:\\Windows\\Fonts\\msyhbd.ttc']
        found = next((c for c in cands if os.path.exists(c)), None)
        if not found:
            raise SystemExit('找不到中文字体: %s。用 --font 指定一个中文字体文件。' % a.font)
        print('默认字体 %s 不存在, 改用 %s' % (a.font, found))
        a.font = found
    if a.font_index is None:
        a.font_index = 2 if 'hiragino' in Path(a.font).name.lower() else 0
    print('font=%s index=%d' % (a.font, a.font_index))
    if min(a.fps, a.sub_h, a.title_size, a.sub_size) <= 0:
        raise SystemExit('帧率、字幕高度和字号须为正数')
    if re.search(r'[/\\:*?"<>|\x00-\x1f]', a.tag):
        raise SystemExit('--tag 不能含路径分隔符或非法文件名字符')
    if not items:
        print('注意: %s 里没有解析到字幕, 成片将没有字幕' % a.srt)

    if a.src_crop is None:
        wh = subprocess.check_output(
            ['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries',
             'stream=width,height', '-of', 'csv=p=0', a.clip]).decode().strip()
        sw, sh = [int(x) for x in wh.split(',')[:2]]
        ch = int(round(sh * 810 / 1080.0)) // 2 * 2
        cw = min(sw, int(round(ch * 4 / 3.0)) // 2 * 2)
        cx = (sw - cw) // 2
        cy = min(sh - ch, int(round(sh * 105 / 1080.0)))
        a.src_crop = '%d:%d:%d:%d' % (cw, ch, cx, cy)
    print('src_crop=%s' % a.src_crop)

    out_dir = os.path.dirname(os.path.abspath(a.out))
    os.makedirs(out_dir, exist_ok=True)
    prefix = 'v_%s_%d_' % (a.tag, os.getpid())
    title_png = Path(out_dir, prefix + 'title.png')
    sub_mov = Path(out_dir, prefix + 'sub.mov')
    try:
        img = Image.new('RGBA', (W, H))
        draw_block(img, a.title.split('|'), font, a.title_size, a.title_y, 960,
                   2 * min(a.title_y, a.pic_y - a.title_y), 7, '标题')
        img.save(title_png)
        img.close()

        blank = Image.new('RGBA', (W, a.sub_h)).tobytes()
        pos, active, frame = 0, None, blank
        # stderr 写临时文件，避免管道填满时阻塞 stdin。
        with tempfile.TemporaryFile() as errors:
            p = subprocess.Popen(
                ['ffmpeg', '-y', '-loglevel', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgba',
                 '-s', '%dx%d' % (W, a.sub_h), '-r', str(a.fps), '-i', '-',
                 '-c:v', 'qtrle', '-pix_fmt', 'argb', sub_mov],
                stdin=subprocess.PIPE, stderr=errors)
            broken = False
            try:
                with p.stdin:
                    for i in range(int(dur * a.fps) + 1):
                        t = i / a.fps
                        while pos < len(items) and items[pos][1] <= t:
                            pos += 1
                        text = items[pos][2] if pos < len(items) and items[pos][0] <= t else None
                        if text != active:
                            active = text
                            frame = blank
                            if text:
                                with Image.new('RGBA', (W, a.sub_h)) as sub:
                                    draw_block(sub, [text], font, a.sub_size, a.sub_h / 2,
                                               880, a.sub_h, 6, '字幕 %.2fs' % t)
                                    frame = sub.tobytes()
                        p.stdin.write(frame)
            except BrokenPipeError:
                broken = True
            finally:
                code = p.wait()
            if code != 0 or broken:
                errors.seek(0)
                detail = errors.read().decode('utf-8', 'replace').strip()
                raise SystemExit('字幕透明轨生成失败 (退出码 %d): %s' %
                                 (code, detail or 'ffmpeg 管道提前关闭'))

        fc = ('[0:v]scale=-2:1920,crop=1080:1920,scale=270:480,gblur=sigma=10,'
              'scale=1080:1920,eq=brightness=-0.22:saturation=0.7[bg];'
              '[0:v]crop=%s,scale=1080:810[fg];'
              '[bg][fg]overlay=0:%d[v1];'
              '[v1][1:v]overlay=0:0[v2];'
              '[v2][2:v]overlay=0:%d[v3]' % (a.src_crop, a.pic_y, a.sub_y))
        r = subprocess.run(
            ['ffmpeg', '-y', '-loglevel', 'error', '-i', a.clip,
             '-loop', '1', '-framerate', str(a.fps), '-i', title_png, '-i', sub_mov,
             '-filter_complex', fc, '-map', '[v3]', '-map', '0:a',
             '-c:v', 'libx264', '-crf', str(a.crf), '-preset', 'medium',
             '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '160k', '-shortest',
             '-t', str(dur), a.out])
        if r.returncode != 0:
            raise SystemExit('ffmpeg 合成失败 (退出码 %d), 输出 %s 不可用'
                             % (r.returncode, a.out))

    finally:
        if not a.keep_temp:
            title_png.unlink(missing_ok=True)
            sub_mov.unlink(missing_ok=True)
    print('done', a.out)


if __name__ == '__main__':
    main()
