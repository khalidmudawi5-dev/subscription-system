"""Audio input: MP3 / WAV / M4A / anything ffmpeg reads.

The voice recording is never edited (no cuts, no time-stretch, no denoise).
The only change is a single linear gain so the loudness matches the
reference (-16 LUFS integrated, true peak <= -1.5 dBTP) - ffmpeg loudnorm in
two-pass *linear* mode, which applies one constant gain when possible.
"""
import json
import re
import subprocess

import numpy as np

TARGET_LUFS = -16.0
TARGET_TP = -1.5


def probe_duration(path: str) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "csv=p=0", path], capture_output=True, text=True, check=True).stdout
    return float(out.strip())


def load_mono16k(path: str) -> np.ndarray:
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-ac", "1", "-ar", "16000",
                          "-f", "f32le", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32).copy()


def measure_loudness(path: str) -> dict:
    err = subprocess.run(["ffmpeg", "-hide_banner", "-i", path, "-af",
                          f"loudnorm=I={TARGET_LUFS}:TP={TARGET_TP}:LRA=11:print_format=json",
                          "-f", "null", "-"], capture_output=True, text=True).stderr
    js = json.loads(re.findall(r"\{[^{}]+\}", err, re.S)[-1])
    return js


def prepare_master(src: str, dst_wav: str) -> dict:
    """Write the voice track used for the final mux (48 kHz stereo WAV, loudness-matched)."""
    m = measure_loudness(src)
    af = (f"loudnorm=I={TARGET_LUFS}:TP={TARGET_TP}:LRA=11:linear=true:"
          f"measured_I={m['input_i']}:measured_TP={m['input_tp']}:measured_LRA={m['input_lra']}:"
          f"measured_thresh={m['input_thresh']}:offset={m['target_offset']}")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", src, "-af", af, "-ar", "48000", "-ac", "2",
                    dst_wav], check=True)
    after = measure_loudness(dst_wav)
    return {"input_lufs": float(m["input_i"]), "output_lufs": float(after["input_i"]),
            "output_true_peak": float(after["input_tp"]), "duration": probe_duration(dst_wav)}
