"""Capture a bounded original-audio interval and validate its duration."""
import subprocess
import time
import wave
from pathlib import Path
from urllib.parse import urljoin, urlsplit

RATE = 16000


def build_parts(sources, begin_ms, end_ms, origin):
    parts, cursor = [], begin_ms
    for item in sorted(sources, key=lambda item: int(item["startTimestamp"])):
        begin, end = int(item["startTimestamp"]), int(item["endTimestamp"])
        if end <= cursor or begin >= end_ms:
            continue
        start, finish = max(cursor, begin), min(end_ms, end)
        url = urljoin(origin, item["url"])
        if urlsplit(url).scheme not in {"http", "https"}:
            raise RuntimeError("平台原声地址格式无效。")
        parts.append((url, (start-begin)/1000, (finish-start)/1000, (start-cursor)/1000))
        cursor = finish
        if cursor >= end_ms:
            break
    if not parts:
        raise RuntimeError("平台没有提供覆盖设定时段的完整原声，文字已保留。")
    return parts


def capture_audio(sources, begin_ms, end_ms, origin, destination, cancelled=lambda: False):
    from imageio_ffmpeg import get_ffmpeg_exe
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    parts = build_parts(sources, begin_ms, end_ms, origin)
    temporary = destination.with_suffix(".part.wav")
    checks, timeline, warnings = [], [], []
    source_cursor = 0.0
    audio_cursor = 0.0
    try:
        with wave.open(str(temporary), "wb") as out:
            out.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
            for index, (url, offset, seconds, gap) in enumerate(parts):
                if cancelled():
                    raise RuntimeError("录音采集已停止。")
                chunk = destination.with_name(f"audio-part-{index}.wav")
                try:
                    command = [get_ffmpeg_exe(), "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
                               "-rw_timeout", "15000000", "-i", url, "-ss", str(offset),
                               "-t", str(seconds), "-vn", "-ac", "1", "-ar", str(RATE),
                               "-c:a", "pcm_s16le", str(chunk)]
                    with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                          stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW) as process:
                        deadline = time.monotonic() + 180
                        while process.poll() is None:
                            if cancelled() or time.monotonic() > deadline:
                                process.kill()
                                process.wait()
                                raise RuntimeError("原声采集已停止或超时，已保留平台文字。")
                            time.sleep(.2)
                        if process.returncode:
                            raise RuntimeError("原声解码失败，可能已过期或地址不可访问；未生成可复核录音。")
                    with wave.open(str(chunk), "rb") as audio:
                        actual = audio.getnframes()/audio.getframerate()
                        checks.append({"part": index, "offset": offset, "requested": seconds, "actual": actual, "gap": gap})
                        from audit import write_json
                        write_json(destination.with_name("音频校验.json"), {"expected": (end_ms-begin_ms)/1000, "parts": checks})
                        source_start = source_cursor + gap
                        source_cursor = source_start + seconds
                        frames = audio.readframes(audio.getnframes())
                        if not frames:
                            warnings.append(f"第 {index+1} 个原声分片未取得声音")
                            continue
                        used = len(frames)/2/RATE
                        if gap > .1 or abs(actual-seconds) > .1:
                            warnings.append(f"第 {index+1} 个分片：标注 {seconds:.3f} 秒，实际 {actual:.3f} 秒，片前间隔 {gap:.3f} 秒")
                        timeline.append({"source_start": source_start, "source_end": source_start + min(used, seconds),
                                         "audio_start": audio_cursor, "audio_end": audio_cursor+used})
                        out.writeframes(frames)
                        audio_cursor += used
                finally:
                    chunk.unlink(missing_ok=True)
        with wave.open(str(temporary), "rb") as audio:
            duration = audio.getnframes()/audio.getframerate()
        if duration <= 0:
            raise RuntimeError("没有取得可播放原声，平台文字已保留。")
        temporary.replace(destination)
        return {"path": str(destination), "seconds": duration, "source": "platform_original",
                "requested_seconds": (end_ms-begin_ms)/1000, "padding_seconds": 0,
                "timeline": timeline, "warnings": warnings,
                "timing_note": "保留实际原声，不按设定时长补静音；文字跳转依据分片时间映射"}
    finally:
        temporary.unlink(missing_ok=True)
