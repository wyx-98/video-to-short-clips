#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""在转写结果里定位主题, 用来确定片段起止时间。

用法:
  python3 find_topic.py transcript.json --kw 关键词1,关键词2
  python3 find_topic.py transcript.json --window 55:50 57:50
  python3 find_topic.py transcript.json --seg 56:03-57:57
"""
import argparse
import json
import math


def mmss(x):
    return '%02d:%05.2f' % (int(x // 60), x % 60)


def parse_clock(s):
    """接受 秒 / 分:秒 / 时:分:秒。格式不对直接报错, 不静默算错。"""
    parts = s.strip().split(':')
    try:
        sec = float(parts[-1])
        minutes = int(parts[-2]) if len(parts) >= 2 else 0
        hours = int(parts[-3]) if len(parts) == 3 else 0
        total = hours * 3600 + minutes * 60 + sec
        if (len(parts) <= 3 and math.isfinite(total) and min(sec, minutes, hours) >= 0
                and (len(parts) == 1 or sec < 60) and (len(parts) < 3 or minutes < 60)):
            return total
    except (ValueError, OverflowError):
        raise SystemExit('时间数值无效: %r' % s)
    raise SystemExit('时间格式不对: %r, 应为 秒 / 分:秒 / 时:分:秒' % s)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('transcript')
    ap.add_argument('--kw')
    ap.add_argument('--window', nargs=2)
    ap.add_argument('--seg')
    ap.add_argument('--before', type=float, default=12.0)
    ap.add_argument('--after', type=float, default=18.0)
    ap.add_argument('--block', type=float, default=20.0)
    a = ap.parse_args()

    if not (a.kw or a.window or a.seg):
        raise SystemExit('至少给一个: --kw / --window / --seg')
    if not all(math.isfinite(x) and x >= 0 for x in (a.before, a.after, a.block)) or a.block == 0:
        raise SystemExit('上下文秒数须有限且非负，分块时长须大于零')
    with open(a.transcript, encoding='utf-8') as f:
        segs = json.load(f)

    if a.kw:
        kws = [k for k in a.kw.split(',') if k]
        hits = []
        for s in segs:
            for k in kws:
                if k.casefold() in s['text'].casefold():
                    hits.append((s['start'], k))
                    break
        print('命中 %d 处' % len(hits))
        seen = set()
        for t, k in hits:
            bucket = int(t // 45)
            if bucket in seen:
                continue
            seen.add(bucket)
            lo = max(0.0, t - a.before)
            hi = t + a.after
            txt = ''.join(x['text'].strip() for x in segs
                          if x['end'] > lo and x['start'] < hi)
            print('--- %s @%s' % (k, mmss(t)))
            print(txt[:260])

    if a.window:
        lo = parse_clock(a.window[0])
        hi = parse_clock(a.window[1])
        if hi <= lo:
            raise SystemExit('--window 结束时间要晚于开始时间')
        cur, start = [], None
        for s in segs:
            if s['end'] < lo or s['start'] > hi:
                continue
            if start is None:
                start = s['start']
            cur.append(s['text'].strip())
            if s['end'] - start >= a.block:
                print('[%s] %s' % (mmss(start), ''.join(cur)))
                cur, start = [], None
        if cur:
            print('[%s] %s' % (mmss(start), ''.join(cur)))

    if a.seg:
        if a.seg.count('-') != 1:
            raise SystemExit('--seg 格式应为 开始-结束, 例如 56:03-57:57')
        lo_s, hi_s = a.seg.split('-')
        lo = parse_clock(lo_s)
        hi = parse_clock(hi_s)
        if hi <= lo:
            raise SystemExit('--seg 结束时间要晚于开始时间')
        for s in segs:
            if s['end'] < lo or s['start'] > hi:
                continue
            print('%s -> %s  %s' % (mmss(s['start']), mmss(s['end']), s['text'].strip()))


if __name__ == '__main__':
    main()
