import os
import secrets
import sys
import threading
from contextlib import asynccontextmanager
from itertools import chain
from typing import Literal, Optional

sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from fastapi import BackgroundTasks, Depends, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.sessions import SessionMiddleware

import spotify_service
from ai_voice import get_speech, start_speech
from auth import (
    forget_logins,
    load_session_secret,
    log_user_login,
    require_auth,
    verify_google_token,
)
from chat_service import needs_gentleness, process_turn
from crisis import crisis_reply, detect_crisis
from conversation_memory import clear_memory, get_score
from backup import Backup
from database import (
    DB_PATH,
    clear_chat_history,
    create_community_post,
    delete_user_data,
    get_analytics_data,
    get_chat_history as db_get_chat_history,
    get_community_posts,
    get_mood_logs,
    get_user_sessions,
    init_db,
    log_session,
    upsert_user,
)
from llm_response import generate_agent_response
from text_emotion import preload_text_model
from voice_emotion import SpeechServiceError, transcribe_audio

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FRONTEND_DIR = os.path.abspath(os.path.join(BASE_DIR, "..", "frontend"))

MAX_AUDIO_BYTES = 10 * 1024 * 1024

# ================= INIT =================

backup = Backup(DB_PATH, os.getenv("BACKUP_DIR"))


@asynccontextmanager
async def lifespan(app: FastAPI):
    backup.restore()
    init_db()
    backup.start()
    # Takes ~30s. Doing it in the background keeps startup fast and spares the
    # first person to chat from waiting for it.
    threading.Thread(target=preload_text_model, daemon=True).start()
    yield
    backup.stop()


app = FastAPI(lifespan=lifespan)

app.add_middleware(
    SessionMiddleware,
    secret_key=load_session_secret(),
    # Turn on wherever the site is served over HTTPS
    https_only=os.getenv("COOKIE_SECURE", "").lower() in ("1", "true", "yes"),
)


class FreshFiles(StaticFiles):
    """Browsers may keep a copy, but must ask if it changed before using it.

    Without this they guess how long to reuse it, and show old pages after a deploy.
    """

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache"
        return response


frontend = FreshFiles(directory=FRONTEND_DIR)
app.mount("/static", frontend, name="static")


# ================= AUTH =================

class GoogleLoginInput(BaseModel):
    credential: str = Field(max_length=8192)


@app.get("/api/auth/status")
def auth_status(request: Request):
    user = request.session.get("user")
    google_client_id = os.getenv("GOOGLE_CLIENT_ID", "")
    if user:
        return {"logged_in": True, "user": user, "google_client_id": google_client_id}
    return {"logged_in": False, "google_client_id": google_client_id}


@app.post("/api/auth/google")
def auth_google(data: GoogleLoginInput, request: Request, background: BackgroundTasks):
    user = verify_google_token(data.credential)
    upsert_user(user["email"], user["name"], user["picture"])
    request.session.clear()
    request.session["user"] = user
    background.add_task(log_user_login, user["email"], user["name"])
    return {"status": "success", "user": user}


@app.post("/api/auth/logout")
def auth_logout(request: Request):
    request.session.clear()
    return {"status": "success"}


@app.delete("/api/account")
def delete_account(request: Request, user: dict = Depends(require_auth)):
    """Permanently delete everything stored about the signed-in user."""
    email = user["email"]
    delete_user_data(email)
    clear_memory(email)
    forget_logins(email)
    backup.forget_deleted()
    request.session.clear()
    return {"status": "success"}


# ================= ROOT =================

@app.get("/")
async def serve_landing(request: Request):
    return await frontend.get_response("landing.html", request.scope)


@app.get("/app")
async def serve_ui(request: Request):
    return await frontend.get_response("index.html", request.scope)


@app.get("/privacy")
async def serve_privacy(request: Request):
    return await frontend.get_response("privacy.html", request.scope)


# ================= TEXT CHAT =================

class TextInput(BaseModel):
    # Generous, so that nobody who pours their heart out is turned away unread
    text: str = Field(max_length=20000)


@app.post("/analyze-text/")
def analyze_text(data: TextInput, user: dict = Depends(require_auth)):
    text = data.text.strip()
    if not text:
        return {
            "support_message": "Tell me what's on your mind.",
            "wellbeing_score": get_score(user["email"]),
            "risk_level": "LOW",
        }
    turn = process_turn(user["email"], text)
    return {
        "support_message": turn["reply"],
        "music_query": turn["music_query"],
        "command": turn["command"],
        "wellbeing_score": turn["wellbeing_score"],
        "risk_level": turn["risk_level"],
        "emotion": turn["emotion"],
    }


# ================= VOICE =================

# A plain `def`, so FastAPI runs this slow work in a thread instead of
# freezing every other user's requests.
@app.post("/analyze-audio/")
def analyze_audio(audio: UploadFile = File(...), user: dict = Depends(require_auth)):
    data = audio.file.read(MAX_AUDIO_BYTES + 1)
    if len(data) > MAX_AUDIO_BYTES:
        raise HTTPException(status_code=413, detail="Recording is too long")

    turn = {"command": None, "music_query": None, "risk_level": "UNKNOWN", "emotion": None,
            "wellbeing_score": get_score(user["email"])}
    text = ""
    try:
        text = transcribe_audio(data)
    except SpeechServiceError as e:
        print("[Voice] Speech service failed:", e)
        turn["reply"] = "My hearing is down right now. That's on me. Please type your message instead."
    else:
        if text:
            turn = process_turn(user["email"], text)
        else:
            turn["reply"] = "I couldn't catch that, could you please repeat?"

    return {
        "text": text,
        "reply": turn["reply"],
        "speech_url": "/api/speech/" + start_speech(turn["reply"], user["email"]),
        "command": turn["command"],
        "music_query": turn["music_query"],
        "wellbeing_score": turn["wellbeing_score"],
        "risk_level": turn["risk_level"],
        "emotion": turn["emotion"],
    }


# Speech is being made from the moment the reply is ready, and is sent while it is
# still being made, so the first words can play early.
@app.get("/api/speech/{speech_id}")
def speech(speech_id: str, user: dict = Depends(require_auth)):
    found = get_speech(speech_id, user["email"])
    if not found:
        raise HTTPException(status_code=404, detail="Speech not found")
    chunks = found.chunks()
    first = next(chunks, None)
    if first is None:  # the page then uses the browser's own voice
        raise HTTPException(status_code=503, detail="Speech is unavailable")
    return StreamingResponse(chain([first], chunks), media_type="audio/mpeg",
                             headers={"Cache-Control": "no-store"})


@app.get("/stop-voice")
def stop_voice(user: dict = Depends(require_auth)):
    return {"status": "stopped"}


# ================= SCORE =================

@app.get("/current-score")
def current_score(user: dict = Depends(require_auth)):

    score = get_score(user_email=user.get("email"))

    if score is None:
        return {"score": "Start chatting to calculate"}

    return {"score": score}


@app.get("/initial-score")
def initial_score(user: dict = Depends(require_auth)):
    return {"wellbeing_score": "Start chatting to calculate"}


# ================= WELCOME =================

@app.get("/welcome")
def welcome(user: dict = Depends(require_auth)):
    name = user.get("name", "there")
    response = generate_agent_response(
        f"System directive: The user has just signed in. Their name is {name}. Greet them by name, "
        "introduce yourself as MOODIFY.ai in one line, direct but warm, and ask what is on their mind.", [],
        gentle=needs_gentleness(user["email"]),
    )
    if response["ok"]:
        return {"message": response["reply"]}
    return {"message": f"Hello {name}, I am MOODIFY.ai. What is on your mind today?"}


# ================= HEALTH =================

@app.post("/chat")
def chat(user: dict = Depends(require_auth)):
    return {"reply": "Backend working fine"}



# ================= SPOTIFY =================

@app.get("/spotify-login")
def spotify_login(request: Request, user: dict = Depends(require_auth)):
    # `state` proves that the callback belongs to a login this user started
    state = secrets.token_urlsafe(24)
    try:
        url = spotify_service.get_authorize_url(user["email"], state)
    except spotify_service.SpotifyOauthError as e:
        print("[Spotify] Not configured:", e)
        raise HTTPException(status_code=503, detail="Spotify is not configured")
    request.session["spotify_state"] = state
    return RedirectResponse(url)


@app.get("/callback")
def spotify_callback(
    request: Request, code: str = "", state: str = "", user: dict = Depends(require_auth)
):
    expected = request.session.pop("spotify_state", None)
    if not code or not expected or not secrets.compare_digest(state.encode(), expected.encode()):
        return RedirectResponse("/app?spotify=failed")
    try:
        spotify_service.connect(user["email"], code)
    except Exception as e:
        print("[Spotify] Connection failed:", e)
        return RedirectResponse("/app?spotify=failed")
    return RedirectResponse("/app")


@app.get("/spotify-token")
def spotify_token(user: dict = Depends(require_auth)):
    token = spotify_service.get_valid_token(user["email"])
    return {"token": token} if token else {"error": "Not authenticated"}


@app.get("/spotify-search")
def spotify_search(query: str, user: dict = Depends(require_auth)):
    return spotify_service.search_track(user["email"], query)


@app.get("/spotify-recommend")
def spotify_recommend(mood: str, user: dict = Depends(require_auth)):
    return spotify_service.get_recommendations_by_mood(user["email"], mood)


# ================= PERSISTENT DATA API =================

class SessionInput(BaseModel):
    session_type: str = Field(max_length=50)
    duration_seconds: int = Field(ge=0, le=86400)
    wellbeing_before: Optional[int] = Field(None, ge=0, le=100)
    wellbeing_after: Optional[int] = Field(None, ge=0, le=100)

class CommunityPostInput(BaseModel):
    content: str = Field(max_length=1000)
    mood_tag: Optional[Literal["happy", "calm", "sad", "anxious", "grateful", "hopeful"]] = None


@app.get("/api/history")
def api_history(user: dict = Depends(require_auth)):
    """Retrieve full chat history for the logged-in user."""
    email = user.get("email")
    try:
        rows = db_get_chat_history(email, limit=200)
        return {"history": rows}
    except Exception as e:
        print(f"[API Error] /api/history: {e}")
        return {"history": []}


@app.get("/api/analytics")
def api_analytics(days: int = 30, user: dict = Depends(require_auth)):
    """Return aggregated wellbeing scores by day for chart rendering."""
    email = user.get("email")
    try:
        data = get_analytics_data(email, days=days)
        return {"analytics": data}
    except Exception as e:
        print(f"[API Error] /api/analytics: {e}")
        return {"analytics": []}


@app.get("/api/logs")
def api_logs(user: dict = Depends(require_auth)):
    """Return detailed mood logs for the Mood Log view."""
    email = user.get("email")
    try:
        logs = get_mood_logs(email, limit=100)
        return {"logs": logs}
    except Exception as e:
        print(f"[API Error] /api/logs: {e}")
        return {"logs": []}


@app.delete("/api/logs")
def api_clear_logs(user: dict = Depends(require_auth)):
    """Clear all chat history logs for the logged-in user."""
    email = user.get("email")
    try:
        clear_chat_history(email)
        # Also clear this user's in-memory history to reset active chat context
        clear_memory(user_email=email)
        return {"status": "success"}
    except Exception as e:
        print(f"[API Error] DELETE /api/logs: {e}")
        raise HTTPException(status_code=500, detail="Failed to clear logs")


@app.get("/api/sessions")
def api_get_sessions(user: dict = Depends(require_auth)):
    """Retrieve past meditation sessions."""
    email = user.get("email")
    try:
        sessions = get_user_sessions(email)
        return {"sessions": sessions}
    except Exception as e:
        print(f"[API Error] GET /api/sessions: {e}")
        return {"sessions": []}


@app.post("/api/sessions")
def api_log_session(data: SessionInput, user: dict = Depends(require_auth)):
    """Record a completed meditation/breathing session."""
    email = user.get("email")
    try:
        log_session(
            user_email=email,
            session_type=data.session_type,
            duration_seconds=data.duration_seconds,
            wellbeing_before=data.wellbeing_before,
            wellbeing_after=data.wellbeing_after,
        )
        return {"status": "success"}
    except Exception as e:
        print(f"[API Error] POST /api/sessions: {e}")
        raise HTTPException(status_code=500, detail="Failed to log session")


@app.get("/api/community/posts")
def api_get_community_posts():
    """Retrieve anonymous community wellness posts (public endpoint)."""
    try:
        posts = get_community_posts(limit=50)
        return {"posts": posts}
    except Exception as e:
        print(f"[API Error] GET /api/community/posts: {e}")
        return {"posts": []}


@app.post("/api/community/posts")
def api_create_community_post(data: CommunityPostInput, user: dict = Depends(require_auth)):
    """Create a new anonymous community wellness post."""
    email = user.get("email")
    content = data.content.strip()
    if not content:
        raise HTTPException(status_code=400, detail="Post content cannot be empty")
    # Nobody on the board is trained to answer this, so it goes to the helplines
    crisis_language = detect_crisis(content)
    if crisis_language:
        return {"status": "not_posted", "risk_level": "HIGH", "message": crisis_reply(crisis_language)}
    try:
        alias = create_community_post(email, content, data.mood_tag)
        return {"status": "success", "alias": alias}
    except Exception as e:
        print(f"[API Error] POST /api/community/posts: {e}")
        raise HTTPException(status_code=500, detail="Failed to create post")
