"""After a deploy, returning visitors must get the new pages without refreshing."""
import pytest
from fastapi.testclient import TestClient

import main

PAGES = ["/", "/app", "/privacy"]
FILES = ["/static/script.js", "/static/light.js", "/static/moodify.css"]


@pytest.fixture
def client():
    return TestClient(main.app)


@pytest.mark.parametrize("path", PAGES + FILES)
def test_browsers_ask_before_reusing_a_saved_copy(client, path):
    response = client.get(path)
    assert response.status_code == 200
    assert response.headers.get("cache-control") == "no-cache"


@pytest.mark.parametrize("path", PAGES + FILES)
def test_an_unchanged_file_is_not_downloaded_again(client, path):
    etag = client.get(path).headers["etag"]
    again = client.get(path, headers={"If-None-Match": etag})
    assert again.status_code == 304
    assert again.content == b""
    assert again.headers.get("cache-control") == "no-cache"


def test_a_changed_file_is_downloaded(client):
    response = client.get("/app", headers={"If-None-Match": '"an-older-version"'})
    assert response.status_code == 200
    assert b'id="light"' in response.content
