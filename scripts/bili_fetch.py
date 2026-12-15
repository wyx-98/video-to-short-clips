#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""取 B 站视频元信息并下载音视频。

用法:
  python3 bili_fetch.py --url "https://www.bilibili.com/video/BVxxxxxxxxxx?p=2" \
      [--cookies cookies.txt] [--out-dir .] [--qn 80]

cookies 接受浏览器导出的 JSON 或 Netscape cookies.txt。JSON 会先转成 Netscape
临时文件, 退出时清理。只有 --keep-cookies 才保留转换结果。
"""
import argparse
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
from urllib.parse import parse_qs, urlsplit

UA = ('Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36')
API = 'https://api.bilibili.com'


def curl(url, out=None, cookie_file=None, referer=None):
    cmd = ['curl', '-s', '-L', '--fail', '--compressed', '-A', UA]
    if cookie_file:
        cmd += ['-b', cookie_file]
    if referer:
        cmd += ['-H', 'Referer: ' + referer]
    if out:
        cmd += ['-o', out]
    cmd.append(url)
    r = subprocess.run(cmd, capture_output=True)
    if r.returncode != 0:
        raise SystemExit('curl 失败 (退出码 %d, 22 通常是 HTTP 4xx/5xx, 例如 412 风控): %s'
                         % (r.returncode, r.stderr.decode('utf-8', 'ignore')[:300]))
    return r.stdout


def curl_json(url, cookie_file=None, referer=None):
    raw = curl(url, None, cookie_file, referer)
    try:
        return json.loads(raw.decode('utf-8'))
    except ValueError:
        raise SystemExit('接口没有返回 JSON, 可能被风控拦截或需要登录态: ' + url.split('?')[0])


def json_to_netscape(src, dst):
    with open(src, encoding='utf-8-sig') as f:
        data = json.load(f)
    if isinstance(data, dict):
        data = data.get('cookies')
    if not isinstance(data, list):
        raise SystemExit('JSON Cookie 需要数组或包含 cookies 数组的对象')
    rows = []
    for c in data:
        dom = c.get('domain', '').lower()
        host = dom.lstrip('.')
        if host != 'bilibili.com' and not host.endswith('.bilibili.com'):
            continue
        if any(re.search(r'[\r\n\t\x00]', field) for field in
               (dom, c.get('path', '/'), c['name'], c['value'])):
            raise SystemExit('Cookie 含非法分隔符')
        exp = 0 if c.get('session') else int(c.get('expirationDate', 0) or 0)
        flag = 'TRUE' if dom.startswith('.') else 'FALSE'
        secure = 'TRUE' if c.get('secure') else 'FALSE'
        rows.append('\t'.join([dom, flag, c.get('path', '/'), secure,
                               str(exp), c['name'], c['value']]))
    fd = os.open(dst, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as f:
        f.write('# Netscape HTTP Cookie File\n')
        f.write('\n'.join(rows) + '\n')
    return len(rows)


def stream_url(s):
    backups = s.get('backupUrl') or []
    if isinstance(backups, str):
        backups = [backups]
    for url in [s.get('baseUrl'), *backups]:
        if isinstance(url, str) and url.strip():
            return url.strip()
    raise SystemExit('流 %s 的下载地址为空' % s.get('id'))


def check_track(path, kind, expected):
    with open(path, 'rb') as f:
        if b'ftyp' not in f.read(64):
            raise SystemExit('%s 不是 MP4 音视频文件，可能是错误页' % path)
    probe = subprocess.run(
        ['ffprobe', '-v', 'error', '-select_streams', kind + ':0',
         '-show_entries', 'stream=duration:format=duration', '-of', 'json', path],
        capture_output=True, text=True)
    if probe.returncode:
        raise SystemExit('ffprobe 检查 %s 失败: %s' % (path, probe.stderr.strip()))
    try:
        info = json.loads(probe.stdout)
        track = info['streams'][0]
        duration = float(track.get('duration') or info['format']['duration'])
    except (ValueError, KeyError, IndexError, TypeError):
        raise SystemExit('%s 缺少指定轨道 %s 或有效时长' % (path, kind))
    tol = max(3.0, expected * 0.02)
    if not math.isfinite(duration) or duration <= 0 or abs(duration - expected) > tol:
        raise SystemExit('%s 时长异常: %.3fs，分 P 标注 %ss' % (path, duration, expected))
    return duration


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--url', required=True)
    ap.add_argument('--cookies')
    ap.add_argument('--out-dir', default='.')
    ap.add_argument('--qn', type=int, default=80)
    ap.add_argument('--keep-cookies', action='store_true')
    a = ap.parse_args()

    m = re.search(r'BV[0-9A-Za-z]{10}', a.url)
    if not m:
        raise SystemExit('没有从链接里解析出 BV 号')
    bvid = m.group(0)
    referer = 'https://www.bilibili.com/video/' + bvid + '/'
    os.makedirs(a.out_dir, exist_ok=True)

    cookie_file = a.cookies
    temp_dir = None
    try:
        if a.cookies:
            with open(a.cookies, encoding='utf-8-sig') as f:
                head = next((line.lstrip() for line in f if line.strip()), '')
            if head.startswith(('[', '{')):
                temp_dir = tempfile.TemporaryDirectory(dir=a.out_dir if a.keep_cookies else None)
                cookie_file = os.path.join(temp_dir.name, '.cookies_netscape.txt')
                n = json_to_netscape(a.cookies, cookie_file)
                if a.keep_cookies:
                    kept = os.path.join(a.out_dir, '.cookies_netscape.txt')
                    if os.path.realpath(kept) == os.path.realpath(a.cookies):
                        raise SystemExit('保留路径与原始 Cookie 相同，请更换输出目录')
                    os.replace(cookie_file, kept)
                    cookie_file = kept
                print('cookies: JSON 转 Netscape, %d 条' % n)
        fetch(a, bvid, referer, cookie_file)
    finally:
        if temp_dir is not None:
            temp_dir.cleanup()


def fetch(a, bvid, referer, cookie_file):
    view = curl_json(API + '/x/web-interface/view?bvid=' + bvid, cookie_file, referer)
    if view.get('code') != 0:
        raise SystemExit('取元信息失败: ' + str(view.get('message')))
    v = view['data']
    pages = v.get('pages') or []
    params = parse_qs(urlsplit(a.url).query, keep_blank_values=True)
    page = 1
    if 'p' in params:
        raw = params['p'][0]
        if not raw.isdecimal() or not 1 <= int(raw) <= len(pages):
            raise SystemExit('分 P 参数 p=%s 无效，可选范围 1..%d' % (raw, len(pages)))
        page = int(raw)
    elif len(pages) > 1:
        print('注意: 这是 %d P 的视频, 链接没写 ?p=, 取的是 P1' % len(pages))
    part = pages[page - 1] if pages else v
    cid = part['cid']
    duration = part['duration']
    expected = float(duration)
    if not math.isfinite(expected) or expected <= 0:
        raise SystemExit('分 P 时长无效')

    play = curl_json('%s/x/player/playurl?bvid=%s&cid=%s&qn=%d&fnval=16&fourk=1'
                     % (API, bvid, cid, a.qn), cookie_file, referer)
    if play.get('code') != 0:
        raise SystemExit('取播放地址失败: ' + str(play.get('message')))
    dash = play['data'].get('dash') or {}
    videos = dash.get('video') or []
    audios = dash.get('audio') or []
    if not videos or not audios:
        raise SystemExit('没有 dash 流, 可能需要登录态或该视频不支持')

    pool = [x for x in videos if 'avc1' in x.get('codecs', '')] or videos
    exact = [x for x in pool if x.get('id') == a.qn]
    vs = exact[0] if exact else max(pool, key=lambda x: x.get('id', 0))
    au = next((x for x in audios if x.get('id') == 30280), None)
    if au is None:
        au = max(audios, key=lambda x: x.get('id', 0))
    video_url, audio_url = stream_url(vs), stream_url(au)

    video_out = os.path.join(a.out_dir, 'full.mp4')
    audio_out = os.path.join(a.out_dir, 'audio.m4s')
    with tempfile.TemporaryDirectory(dir=a.out_dir) as tmp:
        video = os.path.join(tmp, 'video.m4s')
        audio = os.path.join(tmp, 'audio.m4s')
        full = os.path.join(tmp, 'full.mp4')
        curl(video_url, video, cookie_file, referer)
        curl(audio_url, audio, cookie_file, referer)
        vd = check_track(video, 'v', expected)
        ad = check_track(audio, 'a', expected)
        if abs(vd - ad) > max(2.0, expected * 0.01):
            raise SystemExit('音视频时长不一致: %.3fs / %.3fs' % (vd, ad))
        merge = subprocess.run(
            ['ffmpeg', '-y', '-loglevel', 'error', '-i', video, '-i', audio,
             '-map', '0:v:0', '-map', '1:a:0', '-c', 'copy', '-movflags', '+faststart', full])
        if merge.returncode:
            raise SystemExit('ffmpeg 合并音视频失败 (退出码 %d)' % merge.returncode)
        check_track(full, 'v', expected)
        check_track(full, 'a', expected)

        # 两次替换不能组成单次原子操作，第二次失败时恢复旧音轨。
        backup = os.path.join(tmp, 'previous.m4s')
        if os.path.exists(audio_out):
            try:
                os.link(audio_out, backup)
            except OSError:
                shutil.copy2(audio_out, backup)
        os.replace(audio, audio_out)
        try:
            os.replace(full, video_out)
        except BaseException:
            if os.path.exists(backup):
                os.replace(backup, audio_out)
            else:
                os.remove(audio_out)
            raise

    print(json.dumps({
        'bvid': bvid,
        'page': page,
        'title': v.get('title'),
        'owner': (v.get('owner') or {}).get('name'),
        'duration': duration,
        'cid': cid,
        'copyright': v.get('copyright'),
        'quality': vs.get('id'),
        'requested_qn': a.qn,
        'size': '%sx%s' % (vs.get('width'), vs.get('height')),
        'codecs': vs.get('codecs'),
        'video_bytes': os.path.getsize(video_out),
        'audio_bytes': os.path.getsize(audio_out),
    }, ensure_ascii=False, indent=1))
    if vs.get('id') != a.qn:
        print('注意: 实际清晰度 %s 与请求的 %s 不同' % (vs.get('id'), a.qn))


if __name__ == '__main__':
    main()
