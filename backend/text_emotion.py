from transformers import pipeline
import threading
import torch

# ================= GLOBAL MODEL =================

_model_lock = threading.Lock()
_emotion_model = None


# ================= DEVICE DETECTION =================

def _get_device():
    """Use GPU if available, otherwise CPU."""
    try:
        return 0 if torch.cuda.is_available() else -1
    except Exception:
        return -1


# ================= LOAD MODEL =================

def _load_model():
    """
    Load emotion model once during server startup.
    Uses thread-safe lazy initialization.
    """

    global _emotion_model

    if _emotion_model is None:

        with _model_lock:

            if _emotion_model is None:

                print("[INFO] Loading emotion detection model...")

                _emotion_model = pipeline(
                    task="text-classification",
                    model="j-hartmann/emotion-english-distilroberta-base",
                    device=_get_device(),
                    truncation=True
                )

                print("[OK] Emotion model loaded")


def preload_text_model():
    """Load the model ahead of the first message. Safe to call from a thread."""
    try:
        _load_model()
    except Exception as e:
        # detect_text_emotion() tries again, and the app works without it
        print("[WARN] Emotion model not preloaded:", e)


# ================= EMOTION DETECTION =================

def detect_text_emotion(text: str):
    """
    Detect the dominant emotion in ENGLISH text (the model knows no other language).

    Returns:
        str: emotion label, or None if it could not be determined
    """

    if not text or not isinstance(text, str):
        return None

    text = text.strip()

    # Avoid extremely long prompts
    if len(text) > 500:
        text = text[:500]

    try:

        _load_model()  # Lazy load on first request

        return _emotion_model(text)[0]["label"].lower()

    except Exception as e:

        print("Emotion detection error:", e)

        return None
