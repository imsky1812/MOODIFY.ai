"""The camera feature was removed. Nothing may ask for, receive or analyse video."""
import os
import re

import pytest

import main
from conftest import ROOT

SOURCES = [
    os.path.join(folder, name)
    for part in ("backend", "frontend")
    for folder, _, names in os.walk(os.path.join(ROOT, part))
    for name in names if name.endswith((".py", ".js", ".html", ".css"))
] + [os.path.join(ROOT, name) for name in ("requirements.txt", "Dockerfile", "README.md")]


@pytest.mark.parametrize("path", ["/analyze-frame/", "/face-support/", "/camera-state", "/stop-camera"])
def test_camera_routes_are_gone(path):
    assert path not in {getattr(route, "path", None) for route in main.app.routes}


def test_no_camera_code_text_or_packages_are_left():
    pattern = re.compile(
        r"camera|webcam|deepface|facial|(?<!Hugging )\bface\b|video\s*:|<video|\bcv2\b|opencv|tensorflow|tf-keras|retina-face|mtcnn", re.I)
    left = []
    for path in SOURCES:
        with open(path, encoding="utf-8") as f:
            left += [f"{os.path.relpath(path, ROOT)}:{n}: {line.strip()[:80]}"
                     for n, line in enumerate(f, 1) if pattern.search(line)]
    assert not left, "\n".join(left)
