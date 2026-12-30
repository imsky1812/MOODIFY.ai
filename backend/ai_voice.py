import asyncio
import base64
import re
import edge_tts
import threading
import os
import tempfile

try:
    from playsound import playsound
except ImportError:
    playsound = None

# ================= ENGINE INIT =================

_voice_lock = threading.Lock()
VOICE_NAME = "en-IN-PrabhatNeural"
HINDI_VOICE_NAME = "hi-IN-MadhurNeural"

# ================= SPEAK FUNCTION =================

async def _save_audio(text, output_file):
    """Generate audio using edge-tts asynchronously."""
    voice = HINDI_VOICE_NAME if re.search(r"[\u0900-\u097F]", text) else VOICE_NAME
    await edge_tts.Communicate(text, voice).save(output_file)


def synthesize_speech(text: str) -> str:
    """Return MP3 speech as base64, or "" so the browser uses its own voice."""
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, "reply.mp3")
        for _ in range(2):  # the service drops the odd request; a retry usually works
            try:
                asyncio.run(_save_audio(text, path))
                with open(path, "rb") as f:
                    return base64.b64encode(f.read()).decode("ascii")
            except Exception as e:
                print("TTS error:", e)
    return ""


def speak(text: str):
    """
    Convert text to speech using edge-tts and play it.
    Thread-safe and interrupt-safe.
    """
    if not text:
        return

    if playsound is None:
        print("[Warning] playsound is not installed. Cannot play audio locally on the server.")
        return

    with _voice_lock:
        try:
            # Create a unique temporary file to store the audio to prevent Windows locking errors
            import uuid
            unique_id = uuid.uuid4().hex
            temp_file = os.path.join(tempfile.gettempdir(), f"moodify_voice_{unique_id}.mp3")
            
            # Generate the audio blockingly (wait for asyncio task)
            asyncio.run(_save_audio(text, temp_file))
            
            # Play the audio blockingly
            playsound(temp_file)
            
            # Clean up immediately after playback
            try:
                os.remove(temp_file)
            except OSError:
                pass
                
        except Exception as e:
            print("TTS error:", e)
