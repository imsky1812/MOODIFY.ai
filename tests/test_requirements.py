"""Guards against 'works on my machine': every import must be installable."""
import ast
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
PACKAGE = {"cv2": "opencv-python-headless", "dotenv": "python-dotenv", "speech_recognition": "speechrecognition",
           "google": "google-auth", "edge_tts": "edge-tts", "static_ffmpeg": "static-ffmpeg"}
LEGACY_DESKTOP = {"voice_assistant.py", "live_face_emotion.py"}
OPTIONAL = {"playsound"}
LINES = [l.strip() for l in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
         if l.strip() and not l.startswith(("#", "-"))]


def test_every_backend_import_is_in_requirements():
    files = [f for f in (ROOT / "backend").glob("*.py") if f.name not in LEGACY_DESKTOP]
    local = {f.stem for f in (ROOT / "backend").glob("*.py")}
    used = set()
    for file in files:
        for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                used |= {a.name.split(".")[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom):
                used.add(node.module.split(".")[0])
    third_party = used - local - set(sys.stdlib_module_names) - OPTIONAL
    listed = {re.split(r"[=<>\[ ]", l)[0].lower() for l in LINES}
    assert {PACKAGE.get(m, m) for m in third_party} <= listed


def test_requirements_are_pinned():
    assert [l for l in LINES if "==" not in l] == []
