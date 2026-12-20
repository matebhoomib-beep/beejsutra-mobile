"""Cross-platform speech-to-text helper with low-voice gain normalization."""

import io
import math
import struct
import subprocess
import sys
import tempfile
import wave
from pathlib import Path
from typing import Dict, Optional

LANG_TO_BCP47 = {
    "en": "en-IN",
    "hi": "hi-IN",
    "gu": "gu-IN",
}

POWERSHELL_STT_SCRIPT = r"""
param([string]$WavPath)
Add-Type -AssemblyName System.Speech
$rec = $null
try {
    $rec = New-Object System.Speech.Recognition.SpeechRecognitionEngine
    $rec.LoadGrammar((New-Object System.Speech.Recognition.DictationGrammar))
    $rec.SetInputToWaveFile($WavPath)

    $parts = @()
    while ($true) {
        $res = $rec.Recognize()
        if ($null -eq $res) { break }
        if ($res.Text) { $parts += $res.Text }
    }
    Write-Output ($parts -join ' ')
} finally {
    if ($null -ne $rec) { $rec.Dispose() }
}
"""


def normalize_wav_gain(wav_bytes: bytes, target_peak: float = 0.85) -> bytes:
    """Boost quiet / low-voice 16-bit PCM WAV audio up to 20x safely without clipping."""
    try:
        with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
            n_channels = wf.getnchannels()
            sampwidth = wf.getsampwidth()
            framerate = wf.getframerate()
            frames = wf.readframes(wf.getnframes())
    except wave.Error:
        return wav_bytes

    if sampwidth != 2 or not frames:
        return wav_bytes

    total_samples = len(frames) // 2
    samples = struct.unpack(f"<{total_samples}h", frames)

    peak = max((abs(s) for s in samples), default=0)
    if peak < 60:
        return wav_bytes

    desired_peak = int(32767 * target_peak)
    gain = min(20.0, desired_peak / max(peak, 1))
    if gain <= 1.1:
        return wav_bytes

    boosted = [max(-32767, min(32767, int(math.floor(s * gain)))) for s in samples]
    out_buf = io.BytesIO()
    with wave.open(out_buf, "wb") as wf_out:
        wf_out.setnchannels(n_channels)
        wf_out.setsampwidth(2)
        wf_out.setframerate(framerate)
        wf_out.writeframes(struct.pack(f"<{total_samples}h", *boosted))
    return out_buf.getvalue()


def _transcribe_with_google_speech(wav_bytes: bytes, bcp47_lang: str) -> Dict:
    """Transcribe WAV audio via SpeechRecognition Google Web Speech API."""
    try:
        import speech_recognition as sr
    except ImportError:
        return {"transcript": "", "error": "SpeechRecognition library is not installed."}

    recognizer = sr.Recognizer()
    try:
        with sr.AudioFile(io.BytesIO(wav_bytes)) as source:
            audio = recognizer.record(source)
    except Exception as exc:
        return {"transcript": "", "error": f"Invalid audio data: {exc}"}

    languages_to_try = [bcp47_lang] if bcp47_lang == "en-IN" else [bcp47_lang, "en-IN"]
    last_error = ""
    for code in languages_to_try:
        try:
            text = (recognizer.recognize_google(audio, language=code) or "").strip()
            if text:
                short_lang = code.split("-", 1)[0]
                return {"transcript": text, "detected_language": short_lang}
        except sr.UnknownValueError:
            last_error = "No speech detected in audio."
        except sr.RequestError as exc:
            last_error = f"Speech service unreachable: {exc}"
            break
        except Exception as exc:
            last_error = f"Speech recognition error: {exc}"
    return {"transcript": "", "error": last_error or "No speech detected."}


def _transcribe_with_windows_speech(wav_bytes: bytes, lang: str) -> Dict:
    """Offline fallback on Windows hosts using System.Speech."""
    if sys.platform != "win32":
        return {"transcript": "", "error": "Offline Windows speech unavailable on this OS."}
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir)
        wav_path = tmp_path / "input.wav"
        ps1_path = tmp_path / "stt.ps1"
        wav_path.write_bytes(wav_bytes)
        ps1_path.write_text(POWERSHELL_STT_SCRIPT, encoding="utf-8")
        try:
            proc = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(ps1_path),
                    "-WavPath",
                    str(wav_path),
                ],
                capture_output=True,
                text=True,
                timeout=15,
            )
            transcript = (proc.stdout or "").strip()
            if transcript:
                return {"transcript": transcript, "detected_language": lang}
            return {"transcript": "", "error": (proc.stderr or "").strip() or "No speech recognized."}
        except Exception as exc:
            return {"transcript": "", "error": f"Speech engine error: {exc}"}


def transcribe_wav_bytes(wav_bytes: bytes, lang: Optional[str] = None) -> Dict:
    """Normalize low-voice WAV bytes and transcribe via cloud Speech API (with Windows fallback)."""
    if not wav_bytes or len(wav_bytes) < 200:
        return {"transcript": "", "error": "Audio recording was too short."}

    clean_lang = (lang or "en").strip().lower()
    if clean_lang not in LANG_TO_BCP47:
        clean_lang = "en"
    bcp47 = LANG_TO_BCP47[clean_lang]

    boosted_wav = normalize_wav_gain(wav_bytes)
    result = _transcribe_with_google_speech(boosted_wav, bcp47)
    if result.get("transcript"):
        return result

    if sys.platform == "win32":
        win_res = _transcribe_with_windows_speech(boosted_wav, clean_lang)
        if win_res.get("transcript"):
            return win_res

    return result
