#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""转写音频, 输出 json / txt / srt 三份。

用法:
  python3 transcribe.py audio16k.wav --prompt "以下是普通话访谈对话，主持人X，嘉宾Y。" --out-prefix transcript
  python3 transcribe.py audio16k.wav --backend faster --fw-model medium   # 没有 mlx_whisper 的机器

--prompt 里写清主持人与嘉宾姓名, 有助于校对人名。
--backend auto(默认): 有 mlx_whisper 就用它, 否则用 faster-whisper; 两个都没有就报缺哪个依赖并退出, 不自动安装。
两种后端输出的 json 结构一致: [{"start", "end", "text", "words"}, ...]。
"""
import argparse
import json
import time
from pathlib import Path


def ts(x):
    seconds, ms = divmod(round(x * 1000), 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return '%02d:%02d:%02d,%03d' % (hours, minutes, seconds, ms)


def mmss(x):
    return '%02d:%02d' % (int(x // 60), int(x % 60))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('audio')
    ap.add_argument('--prompt', default='以下是普通话的访谈对话。')
    ap.add_argument('--out-prefix', default='transcript')
    ap.add_argument('--model', default='mlx-community/whisper-large-v3-turbo')
    ap.add_argument('--language', default='zh')
    ap.add_argument('--backend', choices=['auto', 'mlx', 'faster'], default='auto')
    ap.add_argument('--fw-model', default='medium', help='faster-whisper 模型名, 默认 medium')
    a = ap.parse_args()

    backend = a.backend
    if backend == 'auto':
        try:
            import mlx_whisper  # noqa: F401
            backend = 'mlx'
        except ImportError:
            backend = 'faster'
    try:
        if backend == 'mlx':
            import mlx_whisper  # noqa: F401
        else:
            import faster_whisper  # noqa: F401
    except ImportError:
        raise SystemExit('缺少转写依赖: %s。告诉用户缺什么, 不要自动安装。'
                         % ('mlx_whisper' if backend == 'mlx' else 'faster-whisper'))
    print('backend=%s' % backend, flush=True)

    t0 = time.time()
    if backend == 'mlx':
        import mlx_whisper
        res = mlx_whisper.transcribe(
            a.audio,
            path_or_hf_repo=a.model,
            language=a.language,
            word_timestamps=True,
            condition_on_previous_text=False,
            initial_prompt=a.prompt,
            verbose=True,
        )
        segs = res['segments']
    else:
        from faster_whisper import WhisperModel
        m = WhisperModel(a.fw_model, device='cpu', compute_type='int8')
        it, _info = m.transcribe(
            a.audio, language=a.language, beam_size=5, vad_filter=False,
            word_timestamps=True, condition_on_previous_text=False,
            initial_prompt=a.prompt)
        segs = [{'start': x.start, 'end': x.end, 'text': x.text,
                 'words': [{'start': w.start, 'end': w.end, 'word': w.word}
                           for w in (x.words or [])]} for x in it]

    if not segs:
        raise SystemExit('转写结果为空 (0 段), 不要继续选片。先检查音频是否有声音、模型是否正确。')
    Path(a.out_prefix).parent.mkdir(parents=True, exist_ok=True)

    with open(a.out_prefix + '.json', 'w', encoding='utf-8') as f:
        json.dump(segs, f, ensure_ascii=False, indent=1)

    with open(a.out_prefix + '.txt', 'w', encoding='utf-8') as f:
        for s in segs:
            f.write('[%s-%s] %s\n' % (mmss(s['start']), mmss(s['end']), s['text'].strip()))

    with open(a.out_prefix + '.srt', 'w', encoding='utf-8') as f:
        for i, s in enumerate(segs, 1):
            f.write('%d\n%s --> %s\n%s\n\n' % (i, ts(s['start']), ts(s['end']), s['text'].strip()))

    print('DONE segments=%d elapsed=%.1fs' % (len(segs), time.time() - t0), flush=True)


if __name__ == '__main__':
    main()
