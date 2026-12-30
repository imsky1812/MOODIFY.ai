"""Speech-to-text for uploaded recordings (words only, not tone of voice)."""
import os
import shutil
import subprocess
import tempfile

import speech_recognition as sr


class SpeechServiceError(Exception):
    """Transcription is broken on our side, as opposed to unclear speech."""


def _ffmpeg_path():
    system = shutil.which("ffmpeg")  # already present in the Docker image
    if system:
        return system
    from static_ffmpeg import run  # downloads a copy on first use
    return run.get_or_fetch_platform_executables_else_raise()[0]


def transcribe_audio(data: bytes) -> str:
    """Return the spoken words, or "" if nothing intelligible was said."""
    with tempfile.TemporaryDirectory() as folder:
        source, wav = os.path.join(folder, "in.webm"), os.path.join(folder, "out.wav")
        with open(source, "wb") as f:
            f.write(data)
        try:
            ffmpeg = _ffmpeg_path()
            # Recognition needs PCM WAV; browsers record WebM.
            result = subprocess.run(
                [ffmpeg, "-y", "-i", source, "-ac", "1", "-ar", "16000", wav],
                capture_output=True, timeout=30,
            )
        except Exception as e:
            raise SpeechServiceError(f"ffmpeg unavailable: {e}") from e
        if result.returncode != 0:
            print("[Voice] Unreadable recording:", result.stderr.decode("utf-8", "ignore")[-300:])
            return ""

        recognizer = sr.Recognizer()
        with sr.AudioFile(wav) as audio_file:
            audio = recognizer.record(audio_file)
        try:
            return recognizer.recognize_google(audio, language="en-IN").strip()
        except sr.UnknownValueError:
            return ""
        except sr.RequestError as e:
            raise SpeechServiceError(str(e)) from e
