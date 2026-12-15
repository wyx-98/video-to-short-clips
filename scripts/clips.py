#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""按 clips.json 切横屏片段, 并生成重定时到片段起点的字幕。

用法:
  python3 clips.py --src full.mp4 --transcript transcript.json --spec clips.json \
      [--fixes fixes.json] [--out-dir clips] [--no-video]

clips.json: [{"name": "clip1_主带货", "start": 3363.4, "end": 3476.6}, ...]
fixes.json: {"错字": "正确写法", ...}  转写纠错表, 应用到所有字幕
"""
import argparse
import json
import math
import os
import re
import subprocess
from pathlib import Path


def ts(x):
    seconds, ms = divmod(round(x * 1000), 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return '%02d:%02d:%02d,%03d' % (hours, minutes, seconds, ms)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--src', required=True)
    ap.add_argument('--transcript', required=True)
    ap.add_argument('--spec', required=True)
    ap.add_argument('--fixes')
    ap.add_argument('--out-dir', default='clips')
    ap.add_argument('--no-video', action='store_true')
    ap.add_argument('--min-overlap', type=float, default=0.25)
    a = ap.parse_args()

    for pth in (a.transcript, a.spec) + ((a.fixes,) if a.fixes else ()) + ((a.src,) if not a.no_video else ()):
        if not os.path.exists(pth):
            raise SystemExit('找不到文件: %s' % pth)
    with open(a.transcript, encoding='utf-8') as f:
        segs = json.load(f)
    with open(a.spec, encoding='utf-8') as f:
        clips = json.load(f)
    if not isinstance(clips, list) or not clips:
        raise SystemExit('clips.json 必须是非空列表')
    fixes = {}
    if a.fixes:
        with open(a.fixes, encoding='utf-8') as f:
            fixes = json.load(f)
    out_dir = Path(a.out_dir).resolve()
    dur = None
    if not a.no_video:
        try:
            dur = float(subprocess.check_output(
                ['ffprobe', '-v', 'error', '-show_entries', 'format=duration',
                 '-of', 'csv=p=0', a.src]))
        except (ValueError, subprocess.CalledProcessError):
            raise SystemExit('无法读取源片时长')
        if not math.isfinite(dur) or dur <= 0:
            raise SystemExit('源片时长无效')
    errs, names = [], set()
    for i, c in enumerate(clips, 1):
        if not isinstance(c, dict) or not {'name', 'start', 'end'} <= c.keys():
            errs.append('第 %d 条须包含 name / start / end' % i)
            continue
        name = c['name']
        if (not isinstance(name, str) or not name.strip() or '..' in name
                or name.endswith(('.', ' ')) or re.search(r'[/\\:*?"<>|\x00-\x1f\x7f-\x9f]', name)
                or re.match(r'(?i)^(con|prn|aux|nul|com[1-9]|lpt[1-9])(\.|$)', name)):
            errs.append('第 %d 条片段名无效，须为纯文件名' % i)
            continue
        if name.casefold() in names:
            errs.append('片段名重复: %s' % name)
        names.add(name.casefold())
        for ext in ('.mp4', '.srt'):
            target = out_dir / (name + ext)
            if target.is_symlink() or target.resolve().parent != out_dir:
                errs.append('输出路径越界或为符号链接: %s' % target)
        try:
            st, en = float(c['start']), float(c['end'])
        except (ValueError, TypeError, OverflowError):
            errs.append('%s: start 和 end 必须为秒数' % name)
            continue
        if not math.isfinite(st) or not math.isfinite(en) or st < 0 or en <= st:
            errs.append('%s: 要求有限秒数且 0 <= start < end' % name)
        elif dur is not None:
            if st >= dur or en > dur + 0.5:
                errs.append('%s: start=%s end=%s 超出源片时长 %.3f' % (name, st, en, dur))
            elif en > dur:
                c['end'] = dur
    if errs:
        raise SystemExit('clips.json 有问题, 未切片:\n  ' + '\n  '.join(errs))
    out_dir.mkdir(parents=True, exist_ok=True)

    def fix(text):
        for k, v in fixes.items():
            text = text.replace(k, v)
        return text

    for c in clips:
        name = c['name']
        start = float(c['start'])
        end = float(c['end'])
        if not a.no_video:
            out = out_dir / (name + '.mp4')
            subprocess.run(['ffmpeg', '-y', '-loglevel', 'error',
                            '-ss', str(start), '-i', a.src, '-t', str(end - start),
                            '-c:v', 'libx264', '-crf', '18', '-preset', 'medium',
                            '-c:a', 'aac', '-b:a', '160k', out], check=True)
        n = 0
        with open(out_dir / (name + '.srt'), 'w', encoding='utf-8') as f:
            for s in segs:
                if min(end, s['end']) - max(start, s['start']) < a.min_overlap:
                    continue
                n += 1
                f.write('%d\n%s --> %s\n%s\n\n' % (
                    n,
                    ts(max(0.0, s['start'] - start)),
                    ts(min(end - start, s['end'] - start)),
                    fix(s['text'].strip())))
        print('%-30s %7.1fs  %d 行字幕' % (name, end - start, n))


if __name__ == '__main__':
    main()
