/* =========================================================
   MOODIFY.ai MAIN SCRIPT
   Production Stable Version
=========================================================*/

/* ================= GLOBAL STATE ================= */

let spotifyPlayer = null
let deviceId = null
let spotifyToken = null

let trackQueue = []
let currentTrackIndex = 0
let currentMood = null

let progressInterval = null
let currentPosition = 0
let currentDuration = 0
let isPlaying = false

let searchLock = false

// Auth State
let isAuthenticated = false;
let googleClientId = "";
let isWelcomeGreeted = false;
let hasAutoPlayedInitial = false;
let isAutoPlayingWellbeing = true;

// Everything that did not come from this file goes through here before innerHTML.
function escapeHtml(value) {
    return String(value ?? "").replace(/[&<>"']/g, c => (
        { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]
    ));
}

/* =========================================================
   AUTHENTICATION & LOCK SCREEN TRANSITION
=========================================================*/

async function checkAuthStatus() {
    try {
        const res = await fetch("/api/auth/status");
        const data = await res.json();
        
        googleClientId = data.google_client_id || "";
        
        if (data.logged_in) {
            isAuthenticated = true;
            updateAuthUI(data.user);
            enterApp();
            initCompanion();
        } else {
            isAuthenticated = false;
            updateAuthUI(null);
            initGoogleAuth();
        }
    } catch (e) {
        console.error("Auth status check failed:", e);
        isAuthenticated = false;
        updateAuthUI(null);
    }
}

function enterApp() {
    document.body.classList.add("in");
    document.getElementById("landingPage").classList.add("slide-up-exit");
    setScene();
    placeMarks();
    // Ready to type, once it can be seen. Not on phones, where the keyboard would cover the page.
    if (matchMedia("(hover: hover) and (pointer: fine)").matches) setTimeout(() => input.focus({ preventScroll: true }), 80);
}

function initGoogleAuth() {
    if (!googleClientId) {
        console.warn("No GOOGLE_CLIENT_ID configured in backend.");
        const container = document.getElementById("googleBtnContainer");
        if (container) {
            container.textContent = "Google sign-in isn't set up on this server.";
        }
        return;
    }
    
    try {
        if (typeof google === "undefined" || !google.accounts) {
            setTimeout(initGoogleAuth, 500);
            return;
        }
        
        google.accounts.id.initialize({
            client_id: googleClientId,
            callback: handleCredentialResponse
        });
        
        google.accounts.id.renderButton(
            document.getElementById("googleBtnContainer"),
            {
                theme: "outline",
                size: "large",
                shape: "pill",
                text: "signin_with"
            }
        );
    } catch (err) {
        console.error("Failed to initialize Google Identity Services:", err);
    }
}

async function handleCredentialResponse(response) {
    try {
        const res = await fetch("/api/auth/google", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ credential: response.credential })
        });
        
        if (res.ok) {
            const data = await res.json();
            isAuthenticated = true;
            updateAuthUI(data.user);
            document.getElementById("letsStartBtn").focus();
            initCompanion();
        } else {
            showToast("Google sign-in didn't work. Please try again.");
        }
    } catch (err) {
        console.error("Login verification request failed:", err);
        showToast("The server didn't answer. Please try again.");
    }
}

function updateAuthUI(user) {
    const signedIn = Boolean(user);
    document.getElementById("landingPage").classList.remove("waiting");
    document.getElementById("greetName").textContent = user?.name ? ", " + String(user.name).split(" ")[0] : "";

    // The door shows either Google's button or the way in
    document.getElementById("googleBtnContainer").classList.toggle("hidden", signedIn);
    document.getElementById("letsStartBtn").classList.toggle("hidden", !signedIn);
    const signedInAs = document.getElementById("authPromptMsg");
    signedInAs.classList.toggle("hidden", !signedIn);
    signedInAs.textContent = signedIn ? `Signed in as ${user.name}` : "";

    const avatar = document.getElementById("avatarLogoutBtn");
    avatar.title = signedIn ? `Signed in as ${user.name}. Click to sign out.` : "Sign out";
    avatar.textContent = String(user?.name || "").charAt(0).toUpperCase();
    if (user?.picture) {
        const img = new Image();
        img.referrerPolicy = "no-referrer";
        img.alt = "";
        img.onload = () => avatar.replaceChildren(img);
        img.src = user.picture;
    }
}

async function logout() {
    try {
        await fetch("/api/auth/logout", { method: "POST" });
        // Start clean, so the next person on this device never sees this
        // user's chat or plays music through their Spotify account.
        window.location.reload();
    } catch (e) {
        console.error("Logout failed:", e);
    }
}

function triggerSlideUp() {
    if (!isAuthenticated) {
        showToast("Please sign in with Google first.");
        return;
    }
    enterApp();
    Light.push(innerWidth * 0.3, innerHeight * 0.6, 0, 0.2, 0.5, 1);
    if (!isWelcomeGreeted) {
        isWelcomeGreeted = true;
        // Past messages first, then the greeting below them
        historyReady.finally(welcomeUser);
    }
    checkAndAutoPlay();
}

let historyReady = Promise.resolve();

function initCompanion() {
    fetchSpotifyToken();
    historyReady = loadChatHistory();
    if (new URLSearchParams(window.location.search).get("spotify") === "failed") {
        showToast("Spotify could not be connected. Please try again.");
        window.history.replaceState(null, "", window.location.pathname);
    }
}

async function loadChatHistory() {
    try {
        const [historyRes, scoreRes] = await Promise.all([fetch("/api/history"), fetch("/current-score")]);
        const { history = [] } = await historyRes.json();
        history.slice(-50).forEach(m => addMessage(m.text, m.role === "user" ? "user" : "bot", true));
        const { score } = await scoreRes.json();
        showWellbeing(score);
        feelFrom({ wellbeing_score: score });
    } catch (e) {
        console.error("Could not load chat history:", e);
    }
}

function showWellbeing(score) {
    const el = document.getElementById("wellbeingScore");
    if (!el) return;
    el.innerText = Number.isFinite(score) ? score : "—";
    el.parentElement.classList.toggle("hidden", !Number.isFinite(score));
}

document.addEventListener("DOMContentLoaded", () => {
    checkAuthStatus();

    document.getElementById("letsStartBtn").addEventListener("click", triggerSlideUp);
    document.getElementById("avatarLogoutBtn").addEventListener("click", () => {
        if (confirm("Are you sure you want to sign out from Moodify?")) logout();
    });
    document.getElementById("clearLogsBtn").addEventListener("click", clearMoodLogs);
    document.getElementById("closeEmergencyBtn").addEventListener("click", closeEmergency);

    // The spacebar also opens the app
    window.addEventListener("keydown", (e) => {
        if (e.code !== "Space" || document.body.classList.contains("in")) return;
        if (document.activeElement?.closest("button, a, input, textarea")) return;
        e.preventDefault();
        triggerSlideUp();
    });

    document.getElementById("contactUsBtn").addEventListener("click", () => {
        navigator.clipboard.writeText("sarveshkyadav18@gmail.com")
            .then(() => showToast("Email address copied"))
            .catch(() => showToast("sarveshkyadav18@gmail.com"));
    });

    const hour = new Date().getHours();
    document.getElementById("greetPart").textContent =
        hour < 5 ? "Still up" : hour < 12 ? "Good morning" : hour < 17 ? "Good afternoon" : "Good evening";

    fitInput();
    document.fonts?.ready.then(() => { fitInput(); placeMarks(); });
});


/* =========================================================
   SCENE: what is on screen, and what the light does behind it
=========================================================*/

const REDUCED_MOTION = window.matchMedia("(prefers-reduced-motion: reduce)");
let currentView = "chat";
let ownMood = null; // the light their own words last asked for

// data: a reply from the server, or just a score
function feelFrom(data, x, y) {
    const mood = moodFor(data.emotion, data.wellbeing_score, data.risk_level);
    if (!mood) return;
    ownMood = mood;
    Light.feel(mood, x, y);
}

function setScene() {
    const isOpen = id => !document.getElementById(id).classList.contains("hidden");
    const away = isOpen("voiceModal") || isOpen("breathingOverlay");
    document.body.classList.toggle("away", away);
    if (!away) Light.orb(null);
    // Dimmer and slower behind pages that are mostly for reading
    Light.calm(!away && currentView !== "chat");
}

// Slide each line under its chosen word
function placeMarks() {
    document.querySelectorAll(".marked").forEach(group => {
        const word = group.querySelector(".active"), mark = group.querySelector(".mark");
        if (word && mark) mark.style.transform = `translateX(${word.offsetLeft}px) scaleX(${word.offsetWidth / 100})`;
    });
}
window.addEventListener("resize", placeMarks);

function showToast(message) {
    const toast = document.createElement("div");
    toast.className = "toast";
    toast.textContent = message;
    document.getElementById("toastContainer").appendChild(toast);
    setTimeout(() => toast.classList.add("show"), 20);
    setTimeout(() => {
        toast.classList.remove("show");
        setTimeout(() => toast.remove(), 400);
    }, 3600);
}

// Sliders draw their filled part from --v
function setFill(slider) {
    slider.style.setProperty("--v", `${slider.value}%`);
}

document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape") return;
    if (document.getElementById("emergencyPopup").style.display === "flex") closeEmergency();
    else if (!breathingOverlay.classList.contains("hidden")) closeBreathingBtn.click();
    else if (!voiceModal.classList.contains("hidden")) closeVoiceBtn.click();
    else { openSheet(null); toggleMenu(false); }
});


/* ================= DOM ELEMENTS ================= */

const chat = document.getElementById("chat")
const input = document.getElementById("userInput")
const songSlider = document.getElementById("songSlider")
const volumeSlider = document.getElementById("volumeSlider")

/* =========================================================
   SEND BUTTON
=========================================================*/
document.getElementById("controls").addEventListener("submit", e => {
    e.preventDefault()
    sendMessage()
})

/* =========================================================
   MIC BUTTON
=========================================================*/

const voiceBtn = document.getElementById("voiceBtn");
const voiceModal = document.getElementById("voiceModal");
const startVoiceBtn = document.getElementById("startVoiceBtn");
const closeVoiceBtn = document.getElementById("closeVoiceBtn");
const voiceStatus = document.getElementById("voiceStatus");

function setVoiceStatus(text) {
    voiceStatus.textContent = text;
    voiceStatus.classList.toggle("long", text.length > 60);
}

let isVoiceActive = false;
let isProcessingAudio = false;
let mediaRecorder = null;
let audioChunks = [];
let audioContext = null;
let analyser = null;
let microphone = null;
let vadTimer = null;
let vadSilenceTimer = null;
let micStream = null;

function resetVoiceUI() {
    isVoiceActive = false;
    isProcessingAudio = false;
    setVoiceStatus("Ready when you are.");
    startVoiceBtn.classList.remove("hidden");
}

async function stopVoiceSession() {
    if (vadTimer) cancelAnimationFrame(vadTimer);
    if (vadSilenceTimer) clearTimeout(vadSilenceTimer);
    
    if (mediaRecorder && mediaRecorder.state !== "inactive") {
        mediaRecorder.stop();
    }
    
    if (micStream) {
        micStream.getTracks().forEach(t => t.stop());
        micStream = null;
    }

    // Release the AudioContext so repeated sessions don't leak contexts
    // (browsers cap the number of live AudioContexts per page).
    if (audioContext) {
        try { audioContext.close(); } catch (e) { /* already closed */ }
        audioContext = null;
        analyser = null;
        microphone = null;
    }

    resetVoiceUI();
}

let originalSpotifyVolume = 0.6;

function duckSpotifyVolume() {
    if (spotifyPlayer) {
        try {
            const volumeSlider = document.getElementById("volumeSlider");
            const currentVol = volumeSlider ? parseFloat(volumeSlider.value) / 100 : 0.6;
            originalSpotifyVolume = currentVol;
            spotifyPlayer.setVolume(0.15).catch(err => console.error("Spotify duck volume error:", err));
        } catch (err) {
            console.error("Ducking error:", err);
        }
    }
}

function restoreSpotifyVolume() {
    if (spotifyPlayer) {
        try {
            spotifyPlayer.setVolume(originalSpotifyVolume).catch(err => console.error("Spotify restore volume error:", err));
        } catch (err) {
            console.error("Restore volume error:", err);
        }
    }
}

/* Used only when the server could not make speech. Browsers list their most
   robotic voices first, so look for a natural one in the right language. */
function pickBrowserVoice(voices, text) {
    const languages = /[\u0900-\u097F]/.test(text) ? ["hi"] : ["en-IN", "en"];
    const quality = v => (/natural/i.test(v.name) ? 2 : 0) + (/google|online|siri|premium|enhanced/i.test(v.name) ? 1 : 0);
    for (const natural of [true, false]) {
        for (const lang of languages) {
            const matches = voices
                .filter(v => v.lang.replace("_", "-").startsWith(lang) && (!natural || quality(v) > 0))
                .sort((a, b) => quality(b) - quality(a));
            if (matches.length) return matches[0];
        }
    }
    return null;
}

function browserUtterance(text) {
    // Helplines are read digit by digit: "1, 4, 4, 1, 6"
    const utterance = new SpeechSynthesisUtterance(text.replace(/\b(14416|112)\b/g, n => [...n].join(", ")));
    const voice = pickBrowserVoice(window.speechSynthesis.getVoices(), text);
    if (voice) {
        utterance.voice = voice;
        utterance.lang = voice.lang;
    }
    return utterance;
}
// Chrome loads its voices in the background; asking early has them ready in time
window.speechSynthesis?.getVoices();

/* Say a reply that is already on screen. Resolves when the speech is over.
   The server is still making it, so the first words play before the last exist. */
async function speakReply(text, url) {
    // They may have closed voice mode while the reply was on its way
    if (!voiceModal.classList.contains("hidden")) {
        duckSpotifyVolume();
        // The light moves while it talks
        const talking = setInterval(() => {
            if (!voiceModal.classList.contains("hidden")) Light.orb(0.35 + Math.random() * 0.5);
        }, 240);
        const played = url && await new Promise(resolve => {
            const audio = new Audio(url);
            // Nothing within 10 seconds: stop waiting and use the browser's voice
            const giveUp = setTimeout(() => { audio.src = ""; resolve(false); }, 10000);
            audio.onplaying = () => clearTimeout(giveUp);
            audio.onended = () => resolve(true);
            audio.onerror = () => { clearTimeout(giveUp); resolve(audio.currentTime > 0); };
            audio.play().catch(() => { clearTimeout(giveUp); resolve(false); });
        });
        if (!played) {
            await new Promise(resolve => {
                const utterance = browserUtterance(text);
                utterance.onend = utterance.onerror = resolve;
                window.speechSynthesis.speak(utterance);
            });
        }
        clearInterval(talking);
        restoreSpotifyVolume();
    }
    isProcessingAudio = false;
    setVoiceStatus("I'm listening.");
}

async function processAudioRecording() {
    isProcessingAudio = true;
    isVoiceActive = false;
    const audioBlob = new Blob(audioChunks, { type: 'audio/webm' });
    audioChunks = [];
    
    const formData = new FormData();
    formData.append("audio", audioBlob, "voice.webm");

    try {
        const res = await fetch("/analyze-audio/", { method: "POST", body: formData });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data = await res.json();

        showWellbeing(data.wellbeing_score);
        feelFrom(data, innerWidth / 2);
        if (data.risk_level === "HIGH") showEmergencyPopup();

        if (data.text) {
           addMessage(data.text, "user"); 
        }
        if (data.reply) {
           addMessage(data.reply, "bot");

           if(data.command){
               handleMusicCommand(data.command)
           } else if(data.music_query){
               const musicSearchEl = document.getElementById("musicSearch")
               if(musicSearchEl){
                   musicSearchEl.value=data.music_query
               }
               searchAndPlay()
           }
           
           // Show captions of what the bot is about to say
           setVoiceStatus(data.reply);
           await speakReply(data.reply, data.speech_url);
        } else {
            isProcessingAudio = false;
            setVoiceStatus("I'm listening.");
        }
    } catch(e) {
        console.error("Audio post failed", e);
        setVoiceStatus("That didn't reach me. Please say it again. If it's urgent, call 14416 (Tele-MANAS, India) or your local emergency number.");
        isProcessingAudio = false;
    }
}

if(voiceBtn){
    voiceBtn.addEventListener("click", () => {
        voiceModal.classList.remove("hidden");
        setScene();
        Light.orb(0.3);
        setTimeout(() => startVoiceBtn.focus(), 60);
    });
}

if(closeVoiceBtn){
    closeVoiceBtn.addEventListener("click", async () => {
        await stopVoiceSession();
        voiceModal.classList.add("hidden");
        setScene();
        voiceBtn.focus();
    });
}

if(startVoiceBtn){
    startVoiceBtn.addEventListener("click", async () => {
        setVoiceStatus("Asking for your microphone.");
        startVoiceBtn.disabled = true;

        try {
            micStream = await navigator.mediaDevices.getUserMedia({ audio: true });
            
            audioContext = new (window.AudioContext || window.webkitAudioContext)();
            analyser = audioContext.createAnalyser();
            microphone = audioContext.createMediaStreamSource(micStream);
            microphone.connect(analyser);
            analyser.fftSize = 512;
            
            const bufferLength = analyser.frequencyBinCount;
            const dataArray = new Uint8Array(bufferLength);
            
            let isUserSpeaking = false;
            
            function detectSilence() {
                if(voiceModal.classList.contains("hidden")) return;
                vadTimer = requestAnimationFrame(detectSilence);
                
                if (isProcessingAudio) return;

                analyser.getByteFrequencyData(dataArray);
                let sum = 0;
                for(let i=0; i<bufferLength; i++) sum += dataArray[i];
                let average = sum / bufferLength;
                Light.orb(0.22 + Math.min(1, average / 55) * 0.78);
                
                if (average > 15) {
                    if (!isUserSpeaking) {
                        isUserSpeaking = true;
                        setVoiceStatus("Go on.");
                        
                        if(!isVoiceActive || (mediaRecorder && mediaRecorder.state === "inactive")) {
                            audioChunks = [];
                            mediaRecorder = new MediaRecorder(micStream, { mimeType: 'audio/webm' });
                            mediaRecorder.ondataavailable = (e) => { if(e.data.size > 0) audioChunks.push(e.data); };
                            mediaRecorder.onstop = processAudioRecording;
                            mediaRecorder.start();
                            isVoiceActive = true;
                        }
                    }
                    if(vadSilenceTimer) {
                        clearTimeout(vadSilenceTimer);
                        vadSilenceTimer = null;
                    }
                } else {
                    if (isUserSpeaking) {
                        if(!vadSilenceTimer) {
                            vadSilenceTimer = setTimeout(() => {
                                isUserSpeaking = false;
                                setVoiceStatus("Let me think.");
                                Light.orb(0.12);
                                
                                if(isVoiceActive && mediaRecorder && mediaRecorder.state !== "inactive") {
                                    mediaRecorder.stop();
                                }
                            }, 1500);
                        }
                    }
                }
            }
            
            startVoiceBtn.classList.add("hidden");
            setVoiceStatus("I'm listening.");
            detectSilence();
            
        } catch(err) {
            console.error("Mic denied", err);
            setVoiceStatus("The microphone is blocked. Allow it in your browser's site settings, then try again.");
            startVoiceBtn.classList.remove("hidden");
        } finally {
            startVoiceBtn.disabled = false;
        }
    });
}

/* =========================================================
   SPOTIFY SDK INIT & TOKEN FETCHING
=========================================================*/

// Access tokens last an hour. The server refreshes them; ask it for the current one.
async function refreshSpotifyToken() {
    const data = await fetch("/spotify-token").then(res => res.json());
    if (data.token) spotifyToken = data.token;
    return data.token || null;
}

function fetchSpotifyToken() {
    fetch("/spotify-token")
        .then(res => {
            if (res.status === 401) {
                console.warn("Spotify token unauthorized");
                return { error: "unauthorized" };
            }
            return res.json();
        })
        .then(data => {
            if (!data || !data.token || data.error) {
                console.warn("Spotify not authenticated");
                showSpotifyFallback();
                return;
            }

            spotifyToken = data.token;

            // Spotify's own script may still be loading; it calls back when it is ready
            if (!spotifyPlayer && window.Spotify) {
                spotifyPlayer = new Spotify.Player({
                    name: "MOODIFY Player",
                    getOAuthToken: cb => refreshSpotifyToken()
                        .then(token => { if (token) cb(token); else showSpotifyFallback(); })
                        .catch(err => console.error("Spotify token refresh failed:", err)),
                    volume: 0.6
                });

                spotifyPlayer.addListener("ready", ({ device_id }) => {
                    deviceId = device_id;

                    const fallback = document.getElementById("spotifyFallback");
                    const connectedBadge = document.getElementById("spotifyConnectedBadge");

                    if (fallback) fallback.classList.add("hidden");
                    if (connectedBadge) connectedBadge.classList.remove("hidden");

                    fetch("https://api.spotify.com/v1/me/player", {
                        method: "PUT",
                        headers: {
                            "Content-Type": "application/json",
                            "Authorization": `Bearer ${spotifyToken}`
                        },
                        body: JSON.stringify({
                            device_ids: [deviceId],
                            play: false
                        })
                    }).then(() => {
                        checkAndAutoPlay();
                    }).catch(e => {
                        console.error("Error setting active Spotify device:", e);
                        checkAndAutoPlay();
                    });
                });

                spotifyPlayer.addListener("player_state_changed", handlePlayerState);
                spotifyPlayer.connect();
            }
        }).catch(err => {
            console.error("Error fetching Spotify token:", err);
            showSpotifyFallback();
        });
}

window.onSpotifyWebPlaybackSDKReady = function () {
    console.log("Spotify SDK Ready");
    if (isAuthenticated) {
        fetchSpotifyToken();
    }
};

/* =========================================================
   PLAYER STATE
=========================================================*/

function handlePlayerState(state){

    if(!state) return

    const album = document.getElementById("trackImage")

    // ── Extract track info from SDK state ──
    const currentTrack = state.track_window && state.track_window.current_track
    if (currentTrack) {
        const title = document.getElementById("trackTitle")
        const artist = document.getElementById("trackArtist")

        if (album && currentTrack.album && currentTrack.album.images && currentTrack.album.images.length > 0) {
            album.src = currentTrack.album.images[0].url
        }
        if (title) title.innerText = currentTrack.name || "Nothing playing"
        if (artist) artist.innerText = (currentTrack.artists && currentTrack.artists[0]) ? currentTrack.artists[0].name : ""
    }

    currentPosition = state.position
    currentDuration = state.duration

    updateProgressBar()

    if(progressInterval !== null){
        clearInterval(progressInterval)
        progressInterval = null
    }

    if(!state.paused){

        progressInterval = setInterval(()=>{

            currentPosition += 500

            if(currentPosition >= currentDuration){
                clearInterval(progressInterval)
                progressInterval = null
                return
            }

            updateProgressBar()

        },500)

    }

    isPlaying = !state.paused

    document.body.classList.toggle("playing", isPlaying)
    document.getElementById("musicLabel").textContent = isPlaying && currentTrack ? currentTrack.name : "Music"

    /* AUTO NEXT */

    if(state.paused && state.position === 0 && state.track_window && state.track_window.current_track){
        const trackId = state.track_window.current_track.id || state.track_window.current_track.uri;
        if (trackId && window.lastHandledEndedTrackId !== trackId) {
            window.lastHandledEndedTrackId = trackId;

            if (isAutoPlayingWellbeing) {
                playWellbeingSong();
            } else {
                currentTrackIndex++
                if(currentTrackIndex >= trackQueue.length - 2){
                    extendQueue()
                }
                if(currentTrackIndex >= trackQueue.length){
                    isAutoPlayingWellbeing = true;
                    playWellbeingSong();
                } else {
                    playTrack(trackQueue[currentTrackIndex])
                }
            }
        }
    }

}

/* =========================================================
   PROGRESS BAR
=========================================================*/

function updateProgressBar(){

    const currentTime = document.getElementById("currentTime")
    const totalTime = document.getElementById("totalTime")

    if(!songSlider || !currentDuration) return

    const progress = (currentPosition / currentDuration) * 100

    songSlider.value = progress

    setFill(songSlider)

    if(currentTime) currentTime.innerText = formatTime(currentPosition)
    if(totalTime) totalTime.innerText = formatTime(currentDuration)

}

function formatTime(ms){

    const minutes = Math.floor(ms / 60000)
    const seconds = Math.floor((ms % 60000) / 1000)

    return minutes + ":" + (seconds < 10 ? "0" : "") + seconds

}

/* =========================================================
   SEEK
=========================================================*/

if(songSlider){

    songSlider.addEventListener("input", ()=>{

        if(!spotifyPlayer) return

        spotifyPlayer.getCurrentState().then(state=>{

            if(!state) return

            const position = (songSlider.value / 100) * state.duration

            spotifyPlayer.seek(position)

            currentPosition = position
            currentDuration = state.duration

            updateProgressBar()

        })

    })

}

/* =========================================================
   SEARCH SONG
=========================================================*/

async function searchAndPlay(){

    
    if(searchLock) return

    const searchInput = document.getElementById("musicSearch")
    if(!searchInput) return

    if(!spotifyToken) {
        showSpotifyFallback();
        openSheet(miniPlayer);
        return;
    }

    const query = searchInput.value.trim()

    if(!query){
        showToast("Type a song or an artist first")
        return
    }

    try{

        searchLock = true

        const res = await fetch(`/spotify-search?query=${encodeURIComponent(query)}`)
        const tracks = await res.json()

        if(!tracks || tracks.length === 0) return

        isAutoPlayingWellbeing = false;

        trackQueue = tracks
        currentTrackIndex = 0

        playTrack(trackQueue[currentTrackIndex])

        searchInput.value = ""

    }catch(err){

        console.error("Spotify search error", err)

    }finally{
        searchLock = false
    }

}

const musicSearch = document.getElementById("musicSearch")
const searchBtn = document.getElementById("searchPlayBtn");

if(searchBtn){

    searchBtn.addEventListener("click", () => {

        searchAndPlay();

    });

}

if (musicSearch) {

    musicSearch.addEventListener("keypress", function(e){

        if (e.key === "Enter") {

            e.preventDefault();

            searchAndPlay();

        }

    });

}

/* =========================================================
   PLAY TRACK
=========================================================*/

function playTrack(track){

    if(!track || !deviceId) return

    const requestPlay = () => fetch(`https://api.spotify.com/v1/me/player/play?device_id=${deviceId}`,{
        method:"PUT",
        headers:{
            "Content-Type":"application/json",
            "Authorization":`Bearer ${spotifyToken}`
        },
        body:JSON.stringify({ uris:[track.uri] })
    })

    requestPlay()
        .then(async res => (res.status === 401 && await refreshSpotifyToken()) ? requestPlay() : res)
        .then(res => { if (!res.ok) showToast("Spotify couldn't play that track.") })
        .catch(err => console.error("Spotify play error", err))

    const album = document.getElementById("trackImage")
    const title = document.getElementById("trackTitle")
    const artist = document.getElementById("trackArtist")

    if(album){
        album.src = track.image || "/static/album-default.svg";
    }

    if(title) title.innerText = track.name
    if(artist) artist.innerText = track.artist

}

/* =========================================================
   SPOTIFY AUTO-PLAY & WELLBEING ALIGNMENT
=========================================================*/

function checkAndAutoPlay() {
    if (hasAutoPlayedInitial) return;
    if (!isAuthenticated) return;
    if (!deviceId || !spotifyToken) return;

    // Only once they are inside the app
    if (document.body.classList.contains("in")) {
        hasAutoPlayedInitial = true;
        playInitialAutoSong();
    }
}

async function playInitialAutoSong() {
    isAutoPlayingWellbeing = true;
    try {
        const query = "calm acoustic instrumental";
        const res = await fetch(`/spotify-search?query=${encodeURIComponent(query)}`);
        const tracks = await res.json();
        if (tracks && tracks.length > 0) {
            // Pick a random track from the search results
            const randomTrack = tracks[Math.floor(Math.random() * tracks.length)];
            
            // Set the queue to contain just this track initially
            trackQueue = [randomTrack];
            currentTrackIndex = 0;
            
            playTrack(randomTrack);
            showToast("Playing something calm");
        } else {
            console.warn("No calm acoustic tracks found on search.");
        }
    } catch (err) {
        console.error("Error playing initial auto song:", err);
    }
}

async function playWellbeingSong() {
    // Get current wellbeing score
    let score = 50;
    const scoreEl = document.getElementById("wellbeingScore");
    if (scoreEl) {
        const val = parseInt(scoreEl.textContent);
        if (!isNaN(val)) {
            score = val;
        }
    }
    
    // Never sad music on our own initiative: it can deepen a low mood
    const mood = score > 75 ? "happy" : "calm";
    const query = `${mood} acoustic instrumental`;
    
    try {
        const res = await fetch(`/spotify-search?query=${encodeURIComponent(query)}`);
        const tracks = await res.json();
        if (tracks && tracks.length > 0) {
            // Pick a random track from the search results
            const randomTrack = tracks[Math.floor(Math.random() * tracks.length)];
            
            trackQueue = [randomTrack];
            currentTrackIndex = 0;
            
            playTrack(randomTrack);
            showToast(`Playing something ${mood}`);
        }
    } catch (err) {
        console.error("Error playing wellbeing song:", err);
    }
}

/* =========================================================
   INFINITE RADIO
=========================================================*/

async function extendQueue(){

    if(trackQueue.length === 0) return

    const lastTrack = trackQueue[trackQueue.length-1]

    try{

        const res = await fetch(`/spotify-search?query=${encodeURIComponent(lastTrack.artist)}`)
        const newTracks = await res.json()

        if(!newTracks) return

        const existing = new Set(trackQueue.map(t=>t.uri))

        newTracks.forEach(track=>{
            if(!existing.has(track.uri)){
                trackQueue.push(track)
            }
        })

    }catch(err){
        console.log("Queue extension error",err)
    }

}

/* =========================================================
   PLAYER BUTTONS
=========================================================*/

const playBtn=document.getElementById("playPauseBtn")

if(playBtn){

    playBtn.addEventListener("click",()=>{

        if(spotifyPlayer){
            spotifyPlayer.togglePlay()
        }

    })

}

const nextBtn=document.getElementById("nextBtn")

if(nextBtn){

    nextBtn.addEventListener("click",()=>{

        if (isAutoPlayingWellbeing) {
            playWellbeingSong();
            return;
        }

        if(trackQueue.length===0) {
            if(spotifyPlayer) spotifyPlayer.nextTrack()
            return
        }

        currentTrackIndex++

        if(currentTrackIndex>=trackQueue.length){
            isAutoPlayingWellbeing = true;
            playWellbeingSong();
        } else {
            playTrack(trackQueue[currentTrackIndex])
        }

    })

}

const prevBtn=document.getElementById("prevBtn")

if(prevBtn){

    prevBtn.addEventListener("click",()=>{

        if (isAutoPlayingWellbeing) {
            if(spotifyPlayer) spotifyPlayer.seek(0)
            return
        }

        if(trackQueue.length===0) {
            if(spotifyPlayer) spotifyPlayer.previousTrack()
            return
        }

        currentTrackIndex--

        if(currentTrackIndex<0){
            currentTrackIndex=trackQueue.length-1
        }

        playTrack(trackQueue[currentTrackIndex])

    })

}

/* =========================================================
   MUSIC AND ABOUT SHEETS, PHONE MENU
=========================================================*/

const miniPlayer = document.getElementById("miniPlayer")
const aboutPanel = document.getElementById("aboutPanel")
const spotifyIcon = document.getElementById("spotifyIcon")
const navAboutBtn = document.getElementById("navAboutBtn")
const menuToggleBtn = document.getElementById("menuToggleBtn")

// Show one sheet, or none
function openSheet(sheet) {
    for (const s of [miniPlayer, aboutPanel]) s.classList.toggle("active", s === sheet)
}

function toggleMenu(open) {
    document.body.classList.toggle("menu", open)
    menuToggleBtn.setAttribute("aria-expanded", open)
}

spotifyIcon.addEventListener("click", () => openSheet(miniPlayer.classList.contains("active") ? null : miniPlayer))
navAboutBtn.addEventListener("click", () => openSheet(aboutPanel))
document.getElementById("closePlayerBtn").addEventListener("click", () => openSheet(null))
document.getElementById("closeAboutBtn").addEventListener("click", () => openSheet(null))
menuToggleBtn.addEventListener("click", () => toggleMenu(!document.body.classList.contains("menu")))

// A click anywhere else puts the sheet away
document.addEventListener("click", (e) => {
    if (!e.target.closest(".sheet, #spotifyIcon, #navAboutBtn")) openSheet(null)
})

/* =========================================================
   VOLUME
=========================================================*/

if(volumeSlider){

    volumeSlider.addEventListener("input",()=>{

        const volume = volumeSlider.value/100

        if(spotifyPlayer){
            spotifyPlayer.setVolume(volume)
        }

        setFill(volumeSlider)

    })

}

/* =========================================================
   CHAT
=========================================================*/

const chatView = document.getElementById("chatView")
const field = document.querySelector(".field")
const mirror = document.querySelector(".mirror")

// The mirror holds the same words as the box and gives it its size
function fitInput() {
    const ink = document.createElement("span")
    ink.textContent = input.value || input.placeholder
    mirror.replaceChildren(ink, "\u200b")
    field.classList.toggle("long", input.value.length > 46)
    field.classList.toggle("longer", input.value.length > 200)
    chatView.classList.toggle("typed", Boolean(input.value.trim()))
}

// Before the first message, the question fills the screen
function setFresh(fresh) {
    chatView.classList.toggle("fresh", fresh)
    input.placeholder = fresh ? "How are you feeling?" : "Say more"
    fitInput()
}

function caretPoint() {
    const text = mirror.firstChild.firstChild
    const range = document.createRange()
    range.setStart(text, Math.max(0, text.length - 1))
    range.setEnd(text, text.length)
    const box = range.getBoundingClientRect()
    return [box.right, box.top + box.height / 2]
}

// Words come into focus one after another, and each one stirs the light a little.
// In a reply with helplines, the numbers can be tapped and nothing is delayed.
function writeReply(div, text, instant) {
    const help = text.includes("14416")
    const words = []
    text.split(/(\s+)/).forEach(part => {
        if (!part.trim()) return div.append(part)
        const word = document.createElement("span")
        const line = help && part.match(/^(\W*)(14416|112|(?:https?:\/\/)?findahelpline\.com)(\W*)$/)
        if (line) {
            const link = document.createElement("a")
            link.textContent = line[2]
            if (/^\d/.test(line[2])) link.href = `tel:${line[2]}`
            else Object.assign(link, { href: "https://findahelpline.com", target: "_blank", rel: "noopener" })
            word.append(line[1], link, line[3])
        } else word.textContent = part
        div.append(word)
        words.push(word)
    })
    if (instant || help) return
    const still = REDUCED_MOTION.matches
    const gap = still ? 0 : Math.min(62, 2400 / words.length)
    words.forEach((word, i) => {
        word.animate(
            [{ opacity: 0, filter: "blur(9px)", transform: still ? "none" : "translateY(.22em)" }, { opacity: 1, filter: "blur(0)", transform: "none" }],
            { duration: still ? 250 : 620, delay: i * gap, easing: "cubic-bezier(.23,1,.32,1)", fill: "backwards" })
        if (still || i % 2) return
        setTimeout(() => {
            const box = word.getBoundingClientRect()
            if (box.top > 0 && box.bottom < innerHeight) Light.push(box.left + box.width / 2, box.top + box.height / 2, 0.05, 0.1, 0.2, 0.16)
        }, i * gap)
    })
}

function addMessage(text, cls, instant = false) {
    if (!chat || !text) return
    if (chatView.classList.contains("fresh")) setFresh(false)

    const div = document.createElement("div")
    div.className = cls
    if (cls === "bot") {
        div.classList.toggle("long", text.length > 150)
        writeReply(div, text, instant)
    } else div.textContent = text
    chat.appendChild(div)

    const glide = cls === "bot" && !instant && !REDUCED_MOTION.matches
    chat.scrollTo({ top: chat.scrollHeight, behavior: glide ? "smooth" : "instant" })
    return div
}

// What the words suggest while they are still being typed. The reply then decides.
const FEELING_WORDS = {
    heavy: /\b(sad|low|heavy|tired|exhaust\w*|alone|lonely|cry\w*|empty|numb|down|hurt\w*|miss|udaas|akela|dukhi|thak\w*)\b|उदास|अकेला|दुखी|थक/gi,
    anxious: /\b(anxious|anxiety|worr\w*|nervous|panic\w*|scared|afraid|stress\w*|overthink\w*|tension|dar|ghabra\w*|pareshan)\b|डर|चिंता|घबरा|परेशान/gi,
    restless: /\b(restless|angry|anger|annoy\w*|bored|stuck|frustrat\w*|irritat\w*|furious|hate|gussa|bore)\b|गुस्सा|बोर/gi,
    steady: /\b(okay|ok|fine|calm|steady|alright|normal|peace\w*|relaxed|theek|thik|shaant)\b|ठीक|शांत/gi,
    hopeful: /\b(happy|hope\w*|excited|proud|great|good|better|love\w*|grateful|khush|accha|acha|mast)\b|खुश|अच्छा/gi,
}

let feelTimer = null
input.addEventListener("input", () => {
    fitInput()
    const [x, y] = caretPoint()
    Light.push(x, y, 0.1, (Math.random() - 0.5) * 0.24, 0.13, 0.1)
    clearTimeout(feelTimer)
    feelTimer = setTimeout(() => {
        let latest = -1, mood = null
        for (const [name, words] of Object.entries(FEELING_WORDS)) {
            const found = [...input.value.matchAll(words)].pop()
            if (found && found.index > latest) { latest = found.index; mood = name }
        }
        if (mood) Light.feel(mood, ...caretPoint())
    }, 260)
})

document.querySelectorAll(".moods button").forEach(button => {
    button.addEventListener("click", e => {
        Light.feel(button.dataset.mood, e.clientX || undefined, e.clientY ? e.clientY - innerHeight * 0.12 : undefined)
        input.value = button.dataset.say
        fitInput()
        sendMessage()
    })
})

/* =========================================================
   SEND MESSAGE
=========================================================*/

async function sendMessage(){

    if(!input) return

    const text=input.value.trim()

    if(!text) return

    clearTimeout(feelTimer)
    const from = mirror.firstChild.getBoundingClientRect()
    const fromSize = parseFloat(getComputedStyle(field).fontSize)
    Light.push(...caretPoint(), 0, 0, 0.5, 1)

    const bubble=addMessage(text,"user")
    input.value=""
    fitInput()

    // While it thinks, the light stirs where the reply will be
    const typing=document.createElement("div")
    typing.className="bot-typing"
    typing.innerHTML=`<span class="sr">MOODIFY is thinking</span>`
    chat.appendChild(typing)
    chat.scrollTop = chat.scrollHeight
    const thinking = setInterval(() => {
        const box = typing.getBoundingClientRect()
        if (box.height) Light.push(box.left + 40 + Math.random() * 260, box.top + box.height / 2, 0.12, (Math.random() - 0.5) * 0.3, 0.14, 0.2)
    }, 320)

    // Their words travel from the box to their place in the conversation
    if (!REDUCED_MOTION.matches) {
        const to = bubble.getBoundingClientRect(), k = fromSize / parseFloat(getComputedStyle(bubble).fontSize)
        bubble.animate([{ transform: `translate(${from.left - to.left}px, ${from.top - to.top}px) scale(${k})` }, { transform: "none" }],
            { duration: 620, easing: "cubic-bezier(.65,0,.2,1)" })
    }

    try{

        const res=await fetch("/analyze-text/",{
            method:"POST",
            headers:{"Content-Type":"application/json"},
            body:JSON.stringify({text})
        })

        if(!res.ok) throw Object.assign(new Error(`HTTP ${res.status}`), {status:res.status})

        const data=await res.json()

        typing.remove()
        feelFrom(data)

        if(data.support_message){
            addMessage(data.support_message,"bot")
        }

        if(data.command){
            handleMusicCommand(data.command)
        } else if(data.music_query){
            const musicSearchEl = document.getElementById("musicSearch")
            if(musicSearchEl){
                musicSearchEl.value=data.music_query
            }
            searchAndPlay()
            if(!data.support_message){
                addMessage("Playing music for you.","bot")
            }
        }

        showWellbeing(data.wellbeing_score)

        if(data.risk_level==="HIGH"){
            showEmergencyPopup()
        }

    }catch(err){

        console.error("Message not sent:", err)
        typing.remove()

        // Give their words back, unless they have already started a new message
        if(!input.value){
            input.value=text
            if(bubble) bubble.remove()
            fitInput()
        }

        // We could not read the message, so we cannot know how urgent it was
        addMessage(
            (err.status===401
                ? "You've been signed out, so that didn't send. Copy your message, then refresh the page and sign in again."
                : "That didn't send. It's a problem on my side, and your message is back in the box. Please try again.")
            + " If this is urgent, call 14416 (Tele-MANAS, India, free, 24 hours) or your local emergency number.",
            "bot")

    }finally{
        clearInterval(thinking)
    }

}

/* =========================================================
   MUSIC COMMAND HANDLER
=========================================================*/

function handleMusicCommand(command){

    if(!command) return

    const parts = command.split(":")
    const value = parts[1] ? parts[1].trim() : ""

    switch(true){

        case command.startsWith("play_song"):

            document.getElementById("musicSearch").value=value
            searchAndPlay()

        break

        case command.startsWith("play_artist"):

            document.getElementById("musicSearch").value=value
            searchAndPlay()

        break

        case command.startsWith("play_mood"):

            playMoodMusic(value)

        break

        case command==="pause":

            if(spotifyPlayer) spotifyPlayer.pause()

        break

        case command==="next":

            document.getElementById("nextBtn").click()

        break

        case command==="previous":

            document.getElementById("prevBtn").click()

        break

        case command==="stop":

            if(spotifyPlayer) spotifyPlayer.pause()

        break

        case command==="volume_up":

            if(volumeSlider && spotifyPlayer){

                volumeSlider.value=Math.min(100,Number(volumeSlider.value)+10)
                setFill(volumeSlider)
                spotifyPlayer.setVolume(volumeSlider.value/100)

            }

        break

        case command==="volume_down":

            if(volumeSlider && spotifyPlayer){

                volumeSlider.value=Math.max(0,Number(volumeSlider.value)-10)
                setFill(volumeSlider)
                spotifyPlayer.setVolume(volumeSlider.value/100)

            }

        break

    }

}

/* =========================================================
   MOOD MUSIC
=========================================================*/

function playMoodMusic(mood){

    isAutoPlayingWellbeing = false;

    fetch(`/spotify-recommend?mood=${encodeURIComponent(mood)}`)
    .then(res=>res.json())
    .then(tracks=>{

        if(!tracks || tracks.length===0) return

        trackQueue=tracks
        currentTrackIndex=0

        playTrack(trackQueue[0])

    })

}

/* =========================================================
   ENTER KEY
=========================================================*/

if(input){

    // Enter sends; Shift+Enter starts a new line
    input.addEventListener("keydown",e=>{

        if(e.key==="Enter" && !e.shiftKey && !e.isComposing){
            e.preventDefault()
            sendMessage()
        }

    })

}

/* =========================================================
   EMERGENCY
=========================================================*/

function showEmergencyPopup(){

    const popup=document.getElementById("emergencyPopup")
    popup.style.display="flex"
    popup.querySelector("a").focus()

}

function closeEmergency(){

    const popup=document.getElementById("emergencyPopup")
    if(popup) popup.style.display="none"

}

/* =========================================================
   WELCOME
=========================================================*/

async function welcomeUser() {
    try {
        const res = await fetch("/welcome");
        const data = await res.json();

        if (data.message) {
            addMessage(data.message, "bot");
        }
    } catch {
        addMessage("Hello! I'm Moodify. How are you feeling today?", "bot");
    }
}

function showSpotifyFallback() {
    const fallback = document.getElementById("spotifyFallback");
    if(fallback) fallback.classList.remove("hidden");
}


/* =========================================================
   SIDEBAR TAB SWITCHING
=========================================================*/

document.querySelectorAll(".nav-tab").forEach(tab => {
    tab.addEventListener("click", () => {
        const targetView = tab.dataset.tab;
        if (!targetView) return;

        document.querySelectorAll(".nav-tab").forEach(t => {
            t.classList.toggle("active", t === tab);
            t.toggleAttribute("aria-current", t === tab);
        });
        document.querySelectorAll(".view-panel").forEach(panel => {
            panel.classList.toggle("hidden", panel.dataset.view !== targetView);
        });
        currentView = targetView;
        toggleMenu(false);
        placeMarks();
        setScene();
        if (ownMood) Light.feel(ownMood);
        const box = tab.getBoundingClientRect();
        Light.push(box.left + box.width / 2, box.bottom + 60, 0, -0.3, 0.34, 0.5);

        // Load data for the active view
        if (targetView === "logs") loadMoodLogs();
        if (targetView === "analytics") loadAnalytics(Number(document.querySelector(".analytics-range-btn.active").dataset.days));
        if (targetView === "library") renderLibrary();
        if (targetView === "community") loadCommunityPosts();
    });
});


/* =========================================================
   MOOD LOG VIEW
=========================================================*/

async function loadMoodLogs() {
    const container = document.getElementById("logsContent");
    if (!container) return;

    try {
        const res = await fetch("/api/logs");
        const data = await res.json();
        const logs = data.logs || [];

        if (logs.length === 0) {
            container.innerHTML = `<p class="empty">Start talking to build your mood history.</p>`;
            return;
        }

        const html = logs.map(log => {
            const date = log.timestamp ? new Date(log.timestamp + "Z").toLocaleDateString("en-IN", { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }) : "";
            const score = log.wellbeing_score;
            const text = log.text || "";
            return `<div class="mood-log-row" style="--v:${Number(score) || 0}%">
                <b>${score == null ? "–" : Number(score)}</b>
                <p>${escapeHtml(text.length > 140 ? text.substring(0, 140) + "…" : text)}</p>
                <small>${escapeHtml([log.detected_emotion, date].filter(Boolean).join(", "))}</small>
            </div>`;
        }).join("");
        container.innerHTML = html;
    } catch (e) {
        console.error("Failed to load mood logs:", e);
        container.innerHTML = `<p class="empty">Your mood log didn't load. Please try again.</p>`;
    }
}

async function clearMoodLogs() {
    if (!confirm("Are you sure you want to clear your entire chat history and mood logs? This action is permanent and cannot be undone.")) {
        return;
    }

    try {
        const res = await fetch("/api/logs", {
            method: "DELETE"
        });
        const data = await res.json();
        if (data.status === "success") {
            showToast("Mood log and chats cleared");
            
            // Clear chat display list in UI if present
            chat.replaceChildren();
            setFresh(true);
            showWellbeing(null);
            
            // Reload logs view to show empty state
            loadMoodLogs();
        } else {
            showToast("That didn't work. Nothing was cleared.");
        }
    } catch (e) {
        console.error("Failed to clear logs:", e);
        showToast("That didn't work. Please try again.");
    }
}


/* =========================================================
   ANALYTICS VIEW — Chart.js
=========================================================*/

let wellbeingChart = null;

async function loadAnalytics(days = 30) {
    try {
        const res = await fetch(`/api/analytics?days=${days}`);
        const data = await res.json();
        const analytics = data.analytics || [];

        const labels = analytics.map(d => {
            const dt = new Date(d.day);
            return dt.toLocaleDateString("en-IN", { month: "short", day: "numeric" });
        });
        const scores = analytics.map(d => d.avg_score);
        const msgCounts = analytics.map(d => d.msg_count);

        // Update stats
        const avgEl = document.getElementById("statAvgScore");
        const msgsEl = document.getElementById("statTotalMsgs");
        const trendEl = document.getElementById("statTrend");

        if (scores.length > 0) {
            const avg = Math.round(scores.reduce((a, b) => a + b, 0) / scores.length);
            const totalMsgs = msgCounts.reduce((a, b) => a + b, 0);
            if (avgEl) avgEl.textContent = avg;
            if (msgsEl) msgsEl.textContent = totalMsgs;

            if (scores.length >= 2) {
                const diff = scores[scores.length - 1] - scores[0];
                if (trendEl) trendEl.textContent = (diff > 0 ? "+" : diff < 0 ? "−" : "") + Math.abs(Math.round(diff));
            } else if (trendEl) trendEl.textContent = "—";
        } else {
            if (avgEl) avgEl.textContent = "—";
            if (msgsEl) msgsEl.textContent = "—";
            if (trendEl) trendEl.textContent = "—";
        }

        // Toggle empty state overlay when there is no wellbeing data yet
        const hasData = scores.length > 0;
        const emptyEl = document.getElementById("analyticsEmpty");
        if (emptyEl) emptyEl.classList.toggle("hidden", hasData);

        // Render Chart
        const canvas = document.getElementById("wellbeingChart");
        if (!canvas) return;
        // Hide the empty axis/gridlines so the empty-state message reads clean
        canvas.style.opacity = hasData ? "1" : "0";
        const ctx = canvas.getContext("2d");

        if (wellbeingChart) {
            wellbeingChart.destroy();
        }

        if (window.Chart && Chart.defaults && Chart.defaults.font) {
            Chart.defaults.font.family = '"Anek Latin", system-ui, sans-serif';
        }

        wellbeingChart = new Chart(ctx, {
            type: "line",
            data: {
                labels: labels,
                datasets: [{
                    label: "Wellbeing Score",
                    data: scores,
                    borderColor: "#fff",
                    backgroundColor: (c) => {
                        const a = c.chart.chartArea;
                        if (!a) return "transparent";
                        const g = c.chart.ctx.createLinearGradient(0, a.top, 0, a.bottom);
                        g.addColorStop(0, "rgba(255, 255, 255, 0.24)"); g.addColorStop(1, "rgba(255, 255, 255, 0)");
                        return g;
                    },
                    borderWidth: 3,
                    fill: true,
                    cubicInterpolationMode: "monotone",
                    pointBackgroundColor: "#fff",
                    pointBorderWidth: 0,
                    pointRadius: 4,
                    pointHoverRadius: 6,
                }]
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                plugins: {
                    legend: { display: false },
                    tooltip: {
                        backgroundColor: "#fff",
                        titleColor: "#0b0b10",
                        bodyColor: "#0b0b10",
                        titleFont: { size: 16, weight: 600 },
                        bodyFont: { size: 16 },
                        displayColors: false,
                        cornerRadius: 8,
                        padding: 12,
                    }
                },
                scales: {
                    x: {
                        grid: { color: "rgba(255,255,255,0.18)" },
                        ticks: { color: "#fff", font: { size: 15 } },
                    },
                    y: {
                        min: 0,
                        max: 100,
                        grid: { color: "rgba(255,255,255,0.18)" },
                        ticks: { color: "#fff", font: { size: 15 }, stepSize: 25 },
                    }
                },
                interaction: { intersect: false, mode: "index" },
            }
        });

    } catch (e) {
        console.error("Failed to load analytics:", e);
    }
}

// Analytics range buttons
document.querySelectorAll(".analytics-range-btn").forEach(btn => {
    btn.addEventListener("click", () => {
        document.querySelectorAll(".analytics-range-btn").forEach(b => {
            b.classList.toggle("active", b === btn);
            b.setAttribute("aria-pressed", b === btn);
        });
        placeMarks();
        loadAnalytics(parseInt(btn.dataset.days) || 30);
    });
});


/* =========================================================
   LIBRARY VIEW
=========================================================*/

// light: the colour a room brings while you point at it
const LIBRARY_CATEGORIES = [
    { name: "Focus Acoustic", light: "steady", query: "focus acoustic instrumental", desc: "Gentle instrumentals to keep your mind on one thing" },
    { name: "Deep Calm", light: "heavy", query: "deep calm ambient instrumental", desc: "Slow ambient sound for when you're wound up" },
    { name: "Restful Ambient", light: "heavy", query: "sleep ambient instrumental relaxing", desc: "Soft textures to fall asleep to" },
    { name: "Nature Sounds", light: "steady", query: "nature sounds rain forest instrumental", desc: "Rain, forest and moving water" },
    { name: "Lo-Fi Study", light: "anxious", query: "lofi study beats instrumental", desc: "Easy beats for long study sessions" },
    { name: "Meditation", light: "hopeful", query: "meditation music tibetan bowls", desc: "Tibetan bowls and long, still notes" },
    { name: "Piano Therapy", light: "heavy", query: "peaceful piano solo classical", desc: "Solo piano for heavy days" },
    { name: "Uplifting Energy", light: "restless", query: "uplifting happy instrumental acoustic", desc: "Bright acoustic music to lift you" },
];

function renderLibrary() {
    const grid = document.getElementById("libraryGrid");
    if (!grid || grid.children.length) return;

    LIBRARY_CATEGORIES.forEach(room => {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "library-card";
        button.innerHTML = `<strong>${room.name}</strong><span>${room.desc}</span>`;
        button.addEventListener("click", () => playLibraryCategory(room.query, room.name));
        button.addEventListener("pointerenter", e => Light.feel(room.light, e.clientX, e.clientY));
        button.addEventListener("focus", () => Light.feel(room.light));
        grid.appendChild(button);
    });
    grid.addEventListener("pointerleave", () => { if (ownMood) Light.feel(ownMood); });
}

async function playLibraryCategory(query, categoryName) {
    if (!spotifyToken || !deviceId) {
        showToast("Connect Spotify first");
        setTimeout(() => openSheet(miniPlayer)); // after this click has closed any open sheet
        return;
    }

    try {
        const res = await fetch(`/spotify-search?query=${encodeURIComponent(query)}`);
        const tracks = await res.json();
        if (tracks && tracks.length > 0) {
            isAutoPlayingWellbeing = false;
            trackQueue = tracks;
            currentTrackIndex = 0;
            playTrack(trackQueue[0]);
            showToast(`Playing: ${categoryName}`);

            // Switch to chat view to see player
            document.querySelector('[data-tab="chat"]').click();
        } else {
            showToast("Spotify found nothing for this one");
        }
    } catch (e) {
        console.error("Library play error:", e);
        showToast("Spotify didn't answer. Please try again.");
    }
}

// Initialize library on first render
renderLibrary();


/* =========================================================
   COMMUNITY VIEW
=========================================================*/

async function loadCommunityPosts() {
    const container = document.getElementById("communityPosts");
    if (!container) return;

    // Show a loading placeholder immediately so the panel is never blank
    // while the request is in flight.
    if (!container.dataset.loaded) {
        container.innerHTML = `<p class="empty">Loading posts…</p>`;
    }

    try {
        const res = await fetch("/api/community/posts");
        const data = await res.json();
        const posts = data.posts || [];
        container.dataset.loaded = "1";

        if (posts.length === 0) {
            container.innerHTML = `<p class="empty">Nobody has posted in the last 15 minutes. Say what's on your mind.</p>`;
            return;
        }

        container.innerHTML = posts.map(post => {
            const time = post.timestamp ? new Date(post.timestamp + "Z").toLocaleDateString("en-IN", { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }) : "";
            const by = [post.alias || "Anonymous", post.mood_tag && `feeling ${post.mood_tag}`, time].filter(Boolean).join(", ");
            return `<article class="community-card"><p>${escapeHtml(post.content)}</p><footer>${escapeHtml(by)}</footer></article>`;
        }).join("");

        // Scroll to bottom
        container.scrollTop = container.scrollHeight;
    } catch (e) {
        console.error("Failed to load community posts:", e);
        // Never leave the panel blank — show a recoverable error state
        if (!container.dataset.loaded) {
            container.innerHTML = `<p class="empty">The posts didn't load. Please try again.</p>`;
        }
    }
}

// Community post submission
const communityPostBtn = document.getElementById("communityPostBtn");
const communityInput = document.getElementById("communityInput");
const communityMoodTag = document.getElementById("communityMoodTag");

if (communityPostBtn && communityInput) {
    communityPostBtn.addEventListener("click", submitCommunityPost);
    communityInput.addEventListener("keypress", (e) => {
        if (e.key === "Enter") {
            e.preventDefault();
            submitCommunityPost();
        }
    });
}

async function submitCommunityPost() {
    const content = communityInput.value.trim();
    if (!content) return;

    const moodTag = communityMoodTag ? communityMoodTag.value : "";

    try {
        const res = await fetch("/api/community/posts", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ content, mood_tag: moodTag || null })
        });
        const data = await res.json();
        if (data.status === "success") {
            communityInput.value = "";
            if (communityMoodTag) communityMoodTag.value = "";
            showToast(`Posted as ${data.alias}`);
            loadCommunityPosts();
        } else if (data.status === "not_posted") {
            // Their words stay in the box; the helplines come first
            showEmergencyPopup();
            showToast("Not posted. This needs more care than the board can give.");
        } else {
            showToast("That didn't post. Please try again.");
        }
    } catch (e) {
        console.error("Community post failed:", e);
        showToast("That didn't post. Please try again.");
    }
}


/* =========================================================
   BREATHING SESSION
=========================================================*/

const startSessionBtn = document.getElementById("startSessionBtn");
const breathingOverlay = document.getElementById("breathingOverlay");
const closeBreathingBtn = document.getElementById("closeBreathingBtn");
const startBreathingBtn = document.getElementById("startBreathingBtn");
const breathingPhase = document.getElementById("breathingPhase");
const breathingTimer = document.getElementById("breathingTimer");

let breathingInterval = null;
let breathId = 0;

// The light swells and shrinks with the breath
function breatheTo(from, to, ms) {
    const id = ++breathId, start = performance.now();
    (function grow() {
        if (id !== breathId) return;
        const k = Math.min(1, (performance.now() - start) / ms);
        Light.orb(from + (to - from) * (0.5 - 0.5 * Math.cos(k * Math.PI)));
        if (k < 1) requestAnimationFrame(grow);
    })();
}
let breathingActive = false;

// How the user feels, asked directly before and after. (The chat score cannot
// change during a session, so comparing it with itself said nothing.)
const breathingRating = document.getElementById("breathingRating");
const breathingRatingLabel = document.getElementById("breathingRatingLabel");
const breathingRatingInput = document.getElementById("breathingRatingInput");
const saveBreathingBtn = document.getElementById("saveBreathingBtn");
if (breathingRatingInput) breathingRatingInput.addEventListener("input", () => setFill(breathingRatingInput));
let finishedSession = null;

function askBreathingRating(question) {
    if (breathingRatingLabel) breathingRatingLabel.textContent = question;
    if (breathingRating) breathingRating.classList.remove("hidden");
}

function logBreathingSession(ratingAfter) {
    if (!finishedSession) return;
    const session = finishedSession;
    finishedSession = null;
    fetch("/api/sessions", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ session_type: "Breathing", ...session, wellbeing_after: ratingAfter })
    }).then(res => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        showToast("Breathing session saved.");
    }).catch(e => {
        console.error("Session log failed:", e);
        showToast("Your session could not be saved.");
    });
}

if (saveBreathingBtn) {
    saveBreathingBtn.addEventListener("click", () => {
        logBreathingSession(Number(breathingRatingInput.value));
        breathingOverlay.classList.add("hidden");
        resetBreathing();
        setScene();
    });
}

if (startSessionBtn) {
    startSessionBtn.addEventListener("click", () => {
        toggleMenu(false);
        breathingOverlay.classList.remove("hidden");
        setScene();
        resetBreathing();
        setTimeout(() => startBreathingBtn.focus(), 60);
    });
}

if (closeBreathingBtn) {
    closeBreathingBtn.addEventListener("click", () => {
        logBreathingSession(null); // finished, but left without rating
        stopBreathing();
        breathingOverlay.classList.add("hidden");
        setScene();
    });
}

if (startBreathingBtn) {
    startBreathingBtn.addEventListener("click", () => {
        if (breathingActive) return;
        startBreathingBtn.classList.add("hidden");
        runBreathingSession();
    });
}

function resetBreathing() {
    breathingActive = false;
    if (breathingInterval) clearTimeout(breathingInterval);
    breathId++;
    Light.orb(0.35);
    if (breathingPhase) breathingPhase.textContent = "Breathe with the light";
    if (breathingTimer) breathingTimer.textContent = "Three rounds, 36 seconds";
    if (startBreathingBtn) startBreathingBtn.classList.remove("hidden");
    if (saveBreathingBtn) saveBreathingBtn.classList.add("hidden");
    if (breathingRatingInput) {
        breathingRatingInput.value = 50;
        setFill(breathingRatingInput);
    }
    askBreathingRating("How do you feel right now?");
}

function stopBreathing() {
    breathingActive = false;
    if (breathingInterval) clearTimeout(breathingInterval);
    resetBreathing();
}

async function runBreathingSession() {
    breathingActive = true;
    const totalCycles = 3;
    const phaseDuration = 4000; // 4 seconds per phase
    let currentCycle = 0;

    const ratingBefore = breathingRatingInput ? Number(breathingRatingInput.value) : null;
    if (breathingRating) breathingRating.classList.add("hidden");
    const startTime = Date.now();

    function runCycle() {
        if (!breathingActive || currentCycle >= totalCycles) {
            // Session complete
            breathingActive = false;
            breatheTo(0.1, 0.35, 2500);
            if (breathingPhase) breathingPhase.textContent = "That's three rounds";
            if (breathingTimer) breathingTimer.textContent = "Take a moment before you go.";

            finishedSession = {
                duration_seconds: Math.round((Date.now() - startTime) / 1000),
                wellbeing_before: ratingBefore,
            };
            askBreathingRating("And how do you feel now?");
            if (saveBreathingBtn) saveBreathingBtn.classList.remove("hidden");
            return;
        }

        currentCycle++;

        // Phase 1: Inhale
        breatheTo(currentCycle === 1 ? 0.35 : 0.1, 1, phaseDuration);
        if (breathingPhase) breathingPhase.textContent = "Breathe in";
        if (breathingTimer) breathingTimer.textContent = `Round ${currentCycle} of ${totalCycles}`;

        breathingInterval = setTimeout(() => {
            // Phase 2: Hold
            if (!breathingActive) return;
            if (breathingPhase) breathingPhase.textContent = "Hold";

            breathingInterval = setTimeout(() => {
                // Phase 3: Exhale
                if (!breathingActive) return;
                breatheTo(1, 0.1, phaseDuration);
                if (breathingPhase) breathingPhase.textContent = "Breathe out";

                breathingInterval = setTimeout(() => {
                    if (!breathingActive) return;
                    runCycle();
                }, phaseDuration);

            }, phaseDuration);

        }, phaseDuration);
    }

    runCycle();
}
