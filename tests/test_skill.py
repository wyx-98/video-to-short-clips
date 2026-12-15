"""用本地测试素材验证剪辑命令及其边界。"""

import codecs
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import wave
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch


ENTRY = Path(__file__).resolve().parents[1] / "scripts" / "clip.py"
BILI_URL = "https://www.bilibili.com/video/BV1234567890?p=2"
OTHER_URL = "https://video.example.invalid/watch/demo"
FAKE_COOKIE = "offline-cookie-fixture"


class SkillTestCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="video-clips-test-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.work = self.root / "work"
        self.home = self.root / "home"
        self.scratch = self.root / "temp"
        self.empty_path = self.root / "empty-path"
        self.mocks = self.root / "mocks"
        for directory in (self.work, self.home, self.scratch, self.empty_path, self.mocks):
            directory.mkdir()
        self.config = self.root / "settings" / "config.json"
        self.env = os.environ | {
            "HOME": str(self.home),
            "USERPROFILE": str(self.home),
            "XDG_CONFIG_HOME": str(self.home / ".config"),
            "XDG_CACHE_HOME": str(self.home / ".cache"),
            "APPDATA": str(self.home / "appdata"),
            "LOCALAPPDATA": str(self.home / "localappdata"),
            "TEMP": str(self.scratch),
            "TMP": str(self.scratch),
            "TMPDIR": str(self.scratch),
            "VIDEO_CLIPS_CONFIG": str(self.config),
            "PYTHONPATH": str(self.mocks),
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONIOENCODING": "utf-8",
        }
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(self.work)

    def run_command(self, *args, ok=True, env=None):
        result = subprocess.run(
            [str(arg) for arg in args], cwd=self.work, env=self.env if env is None else env,
            stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8",
            errors="replace", timeout=60,
        )
        detail = f"{result.args}\n{result.stdout}\n{result.stderr}"
        if ok:
            self.assertEqual(result.returncode, 0, detail)
        else:
            self.assertGreater(result.returncode, 0, detail)
        return result

    def cli(self, *args, ok=True, env=None):
        return self.run_command(sys.executable, "-B", ENTRY, *args, ok=ok, env=env)

    def write_json(self, path, data):
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return path

    def write_transcript(self):
        return self.write_json(self.work / "transcript.json", [
            {"start": 0.25, "end": 1.25, "text": "The Interview starts here."},
        ])

    def configure_bilibili_cookie(self):
        cookie = self.root / "cookies-bilibili.txt"
        cookie.write_text("# Netscape HTTP Cookie File\n"
                          f".bilibili.com\tTRUE\t/\tTRUE\t0\tSESSDATA\t{FAKE_COOKIE}\n",
                          encoding="utf-8")
        self.cli("config", "set", "cookies_path", cookie)
        return cookie

    def mock_transcription(self, segments):
        self.write_json(self.mocks / "segments.json", segments)
        (self.mocks / "faster_whisper.py").write_text(
            """import json
import wave
from pathlib import Path
from types import SimpleNamespace


class WhisperModel:
    def __init__(self, model, **options):
        pass

    def transcribe(self, audio, **options):
        with wave.open(audio, "rb") as wav:
            if (wav.getframerate(), wav.getnchannels()) != (16000, 1) or not wav.getnframes():
                raise ValueError("Expected non-empty 16 kHz mono WAV")
        fixture = Path(__file__).with_name("segments.json")
        segments = json.loads(fixture.read_text(encoding="utf-8"))
        return iter(SimpleNamespace(**segment, words=[]) for segment in segments), None
""",
            encoding="utf-8",
        )


class CommandTests(SkillTestCase):
    def test_doctor_json_and_strict_missing_tools(self):
        env = self.env | {"PATH": str(self.empty_path)}
        report = json.loads(self.cli("doctor", "--json", env=env).stdout)
        self.assertFalse(report["ready"])
        self.assertEqual(report["config_path"], str(self.config))
        self.assertIsNone(report["tools"]["ffmpeg"])
        self.assertIsNone(report["tools"]["ffprobe"])
        self.assertIn("ffmpeg", report["missing_core"])
        self.assertIn("ffprobe", report["missing_core"])
        self.assertEqual(set(report["transcribe_backends"]), {"mlx_whisper", "faster_whisper"})
        strict = json.loads(self.cli("doctor", "--json", "--strict", ok=False, env=env).stdout)
        self.assertEqual(strict["missing_core"], report["missing_core"])

    def test_config_set_show_unset_reset(self):
        self.cli("config", "set", "transcribe_backend", "faster")
        self.cli("config", "set", "font_index", "3")
        report = json.loads(self.cli("config", "show", "--json").stdout)
        self.assertEqual(report["config_path"], str(self.config))
        self.assertEqual(report["config"]["transcribe_backend"], "faster")
        self.assertEqual(report["config"]["font_index"], 3)
        self.cli("config", "unset", "transcribe_backend")
        shown = json.loads(self.cli("config", "show", "--json").stdout)["config"]
        self.assertEqual(shown["transcribe_backend"], "auto")
        self.assertEqual(shown["font_index"], 3)
        self.cli("config", "reset")
        self.assertEqual(json.loads(self.config.read_text(encoding="utf-8")), {})
        shown = json.loads(self.cli("config", "show", "--json").stdout)["config"]
        self.assertIsNone(shown["font_index"])

    def test_config_rejects_unknown_key_and_raw_cookies(self):
        self.cli("config", "set", "language", "en")
        before = self.config.read_bytes()
        invalid = self.cli("config", "set", "nonexistent_key", "example", ok=False)
        self.assertIn("nonexistent_key", invalid.stderr)
        for raw in (f"SESSDATA={FAKE_COOKIE}", f"Cookie: abc={FAKE_COOKIE}"):
            with self.subTest(raw=raw):
                result = self.cli("config", "set", "cookies_path", raw, ok=False)
                self.assertIn("只接受文件路径", result.stderr)
                self.assertNotIn(FAKE_COOKIE, result.stdout + result.stderr)
        self.assertEqual(self.config.read_bytes(), before)

    def test_config_preset_save_list_delete_and_invalid_name(self):
        self.cli("config", "preset-save", "interview", "--sub-size", "64", "--title-y", "280")
        presets = self.config.parent / "presets"
        stored = json.loads((presets / "interview.json").read_text(encoding="utf-8"))
        self.assertEqual(stored, {"sub_size": 64, "title_y": 280})
        self.assertEqual(self.cli("config", "preset-list").stdout.splitlines(), ["interview"])
        for name in ("../escaped", "CON"):
            with self.subTest(name=name):
                result = self.cli("config", "preset-save", name, ok=False)
                self.assertIn("纯文件名", result.stderr)
        self.assertFalse((self.config.parent / "escaped.json").exists())
        self.cli("config", "preset-delete", "interview")
        self.assertEqual(self.cli("config", "preset-list").stdout.strip(), "无预设")
        self.assertEqual(list(presets.iterdir()), [])

    def test_status_empty_directory_and_work_root(self):
        other = self.root / "configured-work-root"
        other.mkdir()
        self.write_json(other / "project.json", {"source": {"type": "other"}})
        self.cli("config", "set", "work_root", other)
        report = json.loads(self.cli("status", "--json").stdout)
        self.assertEqual(report["work_dir"], str(self.work))
        self.assertEqual(report["project_path"], str(self.work / "project.json"))
        self.assertFalse(report["project_exists"])
        self.assertIsNone(report["source"])
        self.assertEqual(report["publications"], [])
        self.assertTrue(report["artifacts"])
        self.assertEqual(set(report["artifacts"].values()), {0})
        self.assertEqual({entry["state"] for entry in report["steps"].values()}, {"pending"})
        self.assertFalse((self.work / "project.json").exists())

    def test_status_saves_steps_and_updates_publication(self):
        self.cli("status", "--set-step", "find", "--state", "done", "--note", "已确认")
        self.cli("config", "set", "default_platform", "local-test")
        record = ("status", "--record-pub", "--file", "sample.mp4",
                  "--title", "访谈摘要", "--account", "test-account")
        self.cli(*record, "--status", "draft")
        updated = self.cli(*record, "--status", "published", "--json")
        report = json.loads(updated.stdout)
        self.assertTrue(report["project_exists"])
        self.assertEqual(report["steps"]["find"]["state"], "done")
        self.assertEqual(report["steps"]["find"]["note"], "已确认")
        self.assertEqual(len(report["publications"]), 1)
        publication, = report["publications"]
        self.assertEqual(publication["status"], "published")
        self.assertEqual(publication["platform"], "local-test")
        self.assertEqual(publication["title"], "访谈摘要")
        self.assertEqual(publication["account"], "test-account")
        project = json.loads((self.work / "project.json").read_text(encoding="utf-8"))
        self.assertEqual(project["publications"], report["publications"])

    def test_fetch_without_ytdlp(self):
        env = self.env | {"PATH": str(self.empty_path)}
        result = self.cli("fetch", "--source", OTHER_URL, ok=False, env=env)
        self.assertIn("未找到 yt-dlp", result.stderr)
        self.assertEqual(list(self.work.iterdir()), [])

    def test_transcribe_empty_result_preserves_existing_files(self):
        with wave.open(str(self.work / "input.wav"), "wb") as audio:
            audio.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            audio.writeframes(bytes(3200))
        self.mock_transcription([])
        previous = {
            self.work / "transcript.json": b"[]\n",
            self.work / "transcript.txt": b"old transcript\n",
            self.work / "transcript.srt": b"old subtitles\n",
        }
        for path, data in previous.items():
            path.write_bytes(data)
        result = self.cli("transcribe", "input.wav", "--backend", "faster", ok=False)
        self.assertIn("转写结果为空", result.stderr)
        self.assertEqual({path: path.read_bytes() for path in previous}, previous)
        self.assertFalse((self.work / "project.json").exists())

    def test_find_matches_english_case_insensitively(self):
        report = self.cli("find", self.write_transcript(), "--kw", "INTERVIEW")
        self.assertIn("命中 1 处", report.stdout)
        self.assertIn("The Interview starts here.", report.stdout)

    def test_find_rejects_invalid_times(self):
        transcript = self.write_transcript()
        for time in ("1:75", "nan"):
            with self.subTest(time=time):
                result = self.cli("find", transcript, "--window", time, "2:00", ok=False)
                self.assertIn("时间", result.stderr)
                self.assertIn(time, result.stderr)
                self.assertNotIn("Traceback", result.stderr)

    def test_cover_rejects_path_traversal(self):
        result = self.cli("cover", "--video", "unused.mp4", "--time", "0",
                          "--name", "../escaped", ok=False)
        self.assertIn("纯文件名", result.stderr)
        self.assertEqual(list(self.work.iterdir()), [])


class MediaTests(SkillTestCase):
    def setUp(self):
        super().setUp()
        for tool in ("ffmpeg", "ffprobe"):
            self.assertIsNotNone(shutil.which(tool), f"媒体测试需要本机的 {tool}")
        self.source = self.root / "source.mp4"
        self.ffmpeg(
            "-f", "lavfi", "-i", "color=c=0x294761:s=320x240:r=8",
            "-f", "lavfi", "-i", "sine=f=440:r=48000",
            "-t", "1.5", "-c:v", "libx264", "-c:a", "aac", self.source,
        )

    def ffmpeg(self, *args):
        return self.run_command("ffmpeg", "-nostdin", "-v", "error", *args)

    def probe(self, path):
        return json.loads(self.run_command(
            "ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", path,
        ).stdout)

    def assert_video_and_audio(self, path, size, video_codec="h264"):
        streams = {stream["codec_type"]: stream for stream in self.probe(path)["streams"]}
        self.assertEqual(set(streams), {"video", "audio"})
        video = streams["video"]
        self.assertEqual((video["width"], video["height"]), size)
        self.assertEqual(video["codec_name"], video_codec)
        self.assertEqual(streams["audio"]["codec_name"], "aac")

    def load_entry(self):
        spec = importlib.util.spec_from_file_location("clip_entry_for_test", ENTRY)
        entry = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(entry)
        return entry

    def test_fetch_copies_mp4_and_remuxes_mkv(self):
        mkv = self.root / "source.mkv"
        self.ffmpeg("-i", self.source, "-map", "0", "-c", "copy", mkv)
        for source in (self.source, mkv):
            with self.subTest(source=source.name):
                output = self.work / source.suffix[1:]
                self.cli("fetch", "--source", source, "--out-dir", output)
                video = output / "full.mp4"
                self.assert_video_and_audio(video, (320, 240))
                self.assertIn("mp4", self.probe(video)["format"]["format_name"].split(","))
                if source == self.source:
                    self.assertEqual(video.read_bytes(), source.read_bytes())
                project = json.loads((output / "project.json").read_text(encoding="utf-8"))
                self.assertEqual(project["source"]["type"], "local")
                self.assertEqual(project["source"]["path"], str(source))
                self.assertEqual(project["steps"]["fetch"]["state"], "done")

    def test_fetch_rejects_video_without_audio(self):
        silent = self.root / "silent.mp4"
        self.ffmpeg("-i", self.source, "-an", "-c:v", "copy", silent)
        result = self.cli("fetch", "--source", silent, ok=False)
        self.assertIn("缺少音轨", result.stderr)
        self.assertEqual(list(self.work.iterdir()), [])

    def test_fetch_bilibili_uses_configured_cookie_and_records_source(self):
        cookie = self.configure_bilibili_cookie()
        audio = self.root / "fixture.m4s"
        self.ffmpeg("-i", self.source, "-vn", "-c:a", "copy", "-f", "mp4", audio)
        entry = self.load_entry()

        def mock_adapter(command, **kwargs):
            self.assertEqual(Path(command[1]).name, "bili_fetch.py")
            self.assertIn(f"--cookies={cookie}", command)
            self.assertIn(f"--url={BILI_URL}", command)
            output = next(arg.split("=", 1)[1] for arg in command if arg.startswith("--out-dir="))
            staging = Path(output)
            shutil.copyfile(self.source, staging / "full.mp4")
            shutil.copyfile(audio, staging / "audio.m4s")
            info = {"bvid": "BV1234567890", "page": 2, "cid": 42, "title": "离线访谈",
                    "owner": "测试账号", "duration": 1.5, "quality": 80, "size": "320x240"}
            return subprocess.CompletedProcess(command, 0, stdout=json.dumps(info))

        with patch.dict(os.environ, self.env, clear=True), \
                patch.object(sys, "argv", [str(ENTRY), "fetch", "--source", BILI_URL]), \
                patch.object(entry.subprocess, "run", side_effect=mock_adapter) as downloader, \
                redirect_stdout(io.StringIO()):
            self.assertEqual(entry.main(), 0)
        downloader.assert_called_once()
        record = (self.work / "project.json").read_text(encoding="utf-8")
        project = json.loads(record)
        self.assertEqual(project["source"]["type"], "bilibili")
        self.assertEqual(project["source"]["bvid"], "BV1234567890")
        self.assertEqual(project["source"]["page"], 2)
        self.assertEqual(project["source"]["cid"], 42)
        self.assertEqual(project["steps"]["fetch"]["state"], "done")
        self.assertNotIn(FAKE_COOKIE, record)
        self.assert_video_and_audio(self.work / "full.mp4", (320, 240))
        self.assertEqual((self.work / "audio.m4s").read_bytes(), audio.read_bytes())

    def test_fetch_ytdlp_never_uses_configured_bilibili_cookie(self):
        cookie = self.configure_bilibili_cookie()
        entry = self.load_entry()
        executable = str(self.mocks / "yt-dlp")
        real_run, real_which = subprocess.run, shutil.which
        downloads = []

        def mock_run(command, **kwargs):
            if command[0] == "ffprobe":
                return real_run(command, **kwargs)
            self.assertEqual(command[0], executable)
            self.assertIn("--ignore-config", command)
            self.assertNotIn(str(cookie), " ".join(command))
            self.assertFalse(any(arg.startswith("--cookies") for arg in command))
            if "--version" in command:
                return subprocess.CompletedProcess(command, 0, stdout="offline version")
            self.assertEqual(command[-1], OTHER_URL)
            downloads.append(command)
            staging = Path(kwargs["cwd"])
            shutil.copyfile(self.source, staging / "source.mp4")
            self.write_json(staging / "source.info.json", {
                "extractor": "example", "id": "offline-demo", "title": "离线播客",
                "uploader": "测试账号", "duration": 1.5,
            })
            return subprocess.CompletedProcess(command, 0)

        with patch.dict(os.environ, self.env, clear=True), \
                patch.object(sys, "argv", [str(ENTRY), "fetch", "--source", OTHER_URL]), \
                patch.object(entry.shutil, "which",
                             side_effect=lambda tool: executable if tool == "yt-dlp" else real_which(tool)), \
                patch.object(entry.subprocess, "run", side_effect=mock_run), \
                redirect_stdout(io.StringIO()):
            self.assertEqual(entry.main(), 0)
        self.assertEqual(len(downloads), 1)
        project = json.loads((self.work / "project.json").read_text(encoding="utf-8"))
        self.assertEqual(project["source"]["type"], "yt-dlp")
        self.assertEqual(project["source"]["id"], "offline-demo")
        self.assert_video_and_audio(self.work / "full.mp4", (320, 240))

    def test_transcribe_extracts_wav_and_rounds_srt_across_minute(self):
        source = self.work / "input.m4a"
        self.ffmpeg("-f", "lavfi", "-i", "sine=f=440:r=48000:d=62", "-c:a", "aac", source)
        self.mock_transcription([{"start": 59.9996, "end": 61.25, "text": "进位检查"}])
        self.cli("transcribe", source, "--backend", "faster", "--work-dir", ".")
        with wave.open(str(self.work / "audio16k.wav"), "rb") as audio:
            self.assertEqual((audio.getframerate(), audio.getnchannels()), (16000, 1))
            self.assertGreater(audio.getnframes(), 0)
        srt = (self.work / "transcript.srt").read_text(encoding="utf-8")
        self.assertEqual(srt, "1\n00:01:00,000 --> 00:01:01,250\n进位检查\n\n")
        project = json.loads((self.work / "project.json").read_text(encoding="utf-8"))
        self.assertEqual(project["steps"]["transcribe"]["state"], "done")

    def test_cut_rejects_path_traversal_and_end_outside_source(self):
        transcript = self.write_transcript()
        tests = (("../escaped", 1.25, "纯文件名"), ("too-long", 5, "超出源片时长"))
        for name, end, message in tests:
            with self.subTest(name=name):
                spec = self.write_json(self.work / "clips.json", [
                    {"name": name, "start": 0.25, "end": end},
                ])
                result = self.cli("cut", "--src", self.source, "--transcript", transcript,
                                  "--spec", spec, ok=False)
                self.assertIn(message, result.stderr)
                self.assertFalse((self.work / "clips").exists())
                self.assertFalse((self.work / "escaped.mp4").exists())
                self.assertFalse((self.work / "escaped.srt").exists())

    def test_cut_produces_audio_and_comma_srt(self):
        transcript = self.write_transcript()
        spec = self.write_json(self.work / "clips.json", [
            {"name": "excerpt", "start": 0.125, "end": 1},
        ])
        self.cli("cut", "--src", self.source, "--transcript", transcript, "--spec", spec)
        clip = self.work / "clips" / "excerpt.mp4"
        self.assert_video_and_audio(clip, (320, 240))
        self.assertAlmostEqual(float(self.probe(clip)["format"]["duration"]), 0.875, delta=0.1)
        srt = clip.with_suffix(".srt").read_text(encoding="utf-8")
        self.assertEqual(srt, "1\n00:00:00,125 --> 00:00:00,875\nThe Interview starts here.\n\n")

    def test_render_cover_and_frames(self):
        from PIL import Image

        report = json.loads(self.cli("doctor", "--json").stdout)
        self.assertTrue(report["fonts"], "渲染测试需要可用的中文字体")
        original_font = Path(report["fonts"][0])
        font = self.work / f"test-{original_font.name}"
        shutil.copyfile(original_font, font)
        default_index = 2 if "hiragino" in font.name.lower() else 0
        self.cli("config", "set", "font", original_font)
        self.cli("config", "set", "font_index", "99999")
        self.cli("config", "preset-save", "deleted", "--fps", "8")
        self.cli("config", "set", "preset", "deleted")
        self.cli("config", "preset-delete", "deleted")
        self.cli("config", "preset-save", "alternate", "--font", font, "--fps", "8")
        srt = self.work / "subtitles.srt"
        srt.write_bytes(codecs.BOM_UTF8 + b"1\r\n00:00:00,375 --> 00:00:01,125\r\n"
                        b"OFFLINE SUBTITLE\r\n\r\n")

        video = self.work / "vertical" / "finished.mp4"
        rendered = self.cli("render", "--clip", self.source, "--srt", srt,
                            "--title", "Offline title", "--out", video, "--preset", "alternate")
        self.assertIn(f"font={font} index={default_index}", rendered.stdout)
        self.assertNotIn("没有解析到字幕", rendered.stdout)
        self.assert_video_and_audio(video, (1080, 1920))
        self.ffmpeg("-xerror", "-i", video, "-map", "0:v:0", "-map", "0:a:0", "-f", "null", "-")
        self.assertEqual(list(video.parent.iterdir()), [video])

        self.cli("cover", "--video", video, "--time", "00:00.5", "--name", "sample")
        for name, height in (("sample.jpg", 1920), ("sample_竖封面3x4.jpg", 1440),
                             ("sample_横封面4x3.jpg", 810)):
            with self.subTest(cover=name), Image.open(self.work / "covers" / name) as image:
                image.load()
                self.assertEqual(image.size, (1080, height))

        self.cli("frames", "--video", video, "--times", "0.125,00:00.5,00:00:00.75")
        frames = self.work / "frames"
        expected = {"f_0000.125s.jpg", "f_0000.50s.jpg", "f_0000.75s.jpg"}
        self.assertEqual({path.name for path in frames.iterdir()}, expected)
        for name in expected:
            with self.subTest(frame=name), Image.open(frames / name) as image:
                image.load()
                self.assertEqual(image.size, (1080, 1920))
                max_brightness = image.crop((260, 1320, 820, 1600)).convert("L").getextrema()[1]
                if name == "f_0000.125s.jpg":
                    self.assertLess(max_brightness, 160)
                else:
                    self.assertGreater(max_brightness, 220)

    def test_frames_rejects_time_past_end_without_partial_output(self):
        result = self.cli("frames", "--video", self.source, "--times", "0.5,00:00:02",
                          ok=False)
        self.assertIn("超过视频时长", result.stderr)
        self.assertFalse((self.work / "frames").exists())


if __name__ == "__main__":
    unittest.main()
