import os
import json
import time
import base64
import hashlib
import secrets
import threading
import webbrowser
import urllib.parse
import urllib.request
import urllib.error
from http.server import HTTPServer, BaseHTTPRequestHandler

from PyQt6.QtCore import QObject, pyqtSignal

from ..common import CONFIG_PATH, TOKEN_PATH, REDIRECT_PORT, REDIRECT_URI, SCOPES
class SpotifyError(Exception):
    def __init__(self, code, message=""):
        super().__init__(f"{code} {message}".strip())
        self.code = code

class Spotify:
    def __init__(self):
        if not CONFIG_PATH.exists():
            CONFIG_PATH.write_text(
                json.dumps({"client_id": "", "screen_index": None}, indent=2),
                "utf-8")
        try:
            self.client_id = json.loads(CONFIG_PATH.read_text("utf-8")).get("client_id", "").strip()
        except Exception:
            self.client_id = ""
        try:
            self.tokens = json.loads(TOKEN_PATH.read_text("utf-8"))
        except Exception:
            self.tokens = {}
        self._playlist_names = {}
        self._rate_limit_until = 0.0
        self._rate_limit_lock = threading.Lock()

    def reload_config(self):
        """Rilegge config.json, così il Client ID si può incollare senza riavviare."""
        try:
            self.client_id = json.loads(CONFIG_PATH.read_text("utf-8-sig")).get("client_id", "").strip()
        except Exception:
            self.client_id = ""

    # --- autenticazione (Authorization Code + PKCE, senza client secret) ---
    def has_token(self):
        return bool(self.tokens.get("refresh_token"))

    def _save(self):
        TOKEN_PATH.write_text(json.dumps(self.tokens), "utf-8")

    def _token_request(self, form: dict):
        data = urllib.parse.urlencode(form).encode()
        req = urllib.request.Request(
            "https://accounts.spotify.com/api/token", data=data,
            headers={"Content-Type": "application/x-www-form-urlencoded"})
        with urllib.request.urlopen(req, timeout=15) as r:
            tok = json.loads(r.read())
        tok.setdefault("refresh_token", self.tokens.get("refresh_token"))
        tok["expires_at"] = time.time() + tok.get("expires_in", 3600) - 30
        self.tokens = tok
        self._save()

    def authorize(self):
        verifier = secrets.token_urlsafe(64)
        challenge = base64.urlsafe_b64encode(
            hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        state = secrets.token_urlsafe(8)
        url = "https://accounts.spotify.com/authorize?" + urllib.parse.urlencode({
            "client_id": self.client_id, "response_type": "code",
            "redirect_uri": REDIRECT_URI, "scope": SCOPES,
            "code_challenge_method": "S256", "code_challenge": challenge,
            "state": state,
        })
        result = {}

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                if "code" in q or "error" in q:
                    result.update({k: v[0] for k, v in q.items()})
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write("<html><body>Login completato. "
                                 "Puoi chiudere questa scheda.</body></html>".encode())

            def log_message(self, *a):
                pass

        server = HTTPServer(("127.0.0.1", REDIRECT_PORT), Handler)
        server.timeout = 5
        webbrowser.open(url)
        deadline = time.time() + 180
        while not result and time.time() < deadline:
            server.handle_request()
        server.server_close()
        if "code" not in result or result.get("state") != state:
            raise SpotifyError("login", result.get("error", "login non completato"))
        self._token_request({
            "grant_type": "authorization_code", "code": result["code"],
            "redirect_uri": REDIRECT_URI, "client_id": self.client_id,
            "code_verifier": verifier,
        })

    def ensure_token(self):
        if not self.has_token():
            self.authorize()
        elif time.time() >= self.tokens.get("expires_at", 0):
            try:
                self._token_request({
                    "grant_type": "refresh_token",
                    "refresh_token": self.tokens["refresh_token"],
                    "client_id": self.client_id,
                })
            except Exception:
                self.authorize()

    # --- chiamate API ---
    def api(self, method, path, params=None, body=None, retry=True):
        self.ensure_token()
        with self._rate_limit_lock:
            wait = self._rate_limit_until - time.monotonic()
        if wait > 0:
            raise SpotifyError(
                429, f"Limite Spotify: attendi {max(1, int(wait))} secondi e riprova.")
        url = "https://api.spotify.com/v1" + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method, headers={
            "Authorization": "Bearer " + self.tokens["access_token"],
            "Content-Type": "application/json",
        })
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                raw = r.read()
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as e:
            if e.code == 401 and retry:
                self.tokens["expires_at"] = 0
                return self.api(method, path, params, body, retry=False)
            detail = ""
            try:
                detail = json.loads(e.read()).get("error", {}).get("message", "")
            except Exception:
                pass
            if e.code == 429:
                try:
                    retry_after = max(1, int(float(e.headers.get("Retry-After", "30"))))
                except (TypeError, ValueError):
                    retry_after = 30
                with self._rate_limit_lock:
                    self._rate_limit_until = max(
                        self._rate_limit_until, time.monotonic() + retry_after)
                detail = (
                    f"{detail}. Attendi {retry_after} secondi prima di riprovare."
                    if detail else
                    f"Limite di richieste superato. Attendi {retry_after} secondi.")
            raise SpotifyError(e.code, detail) from e

    def playlists(self):
        out, offset = [], 0
        while True:
            page = self.api("GET", "/me/playlists", params={"limit": 50, "offset": offset})
            for it in page.get("items", []):
                if not it:
                    continue
                imgs = it.get("images") or []
                img = None
                if imgs:  # immagine più vicina a ~300 px
                    img = min(imgs, key=lambda i: abs((i.get("width") or 300) - 300)).get("url")
                out.append({"name": it.get("name") or "Senza nome",
                            "uri": it["uri"], "image": img})
            if not page.get("next"):
                break
            offset += 50
        self._playlist_names = {item["uri"]: item["name"] for item in out}
        return out

    def play_playlist(self, uri):
        body = {"context_uri": uri}
        try:
            self.api("PUT", "/me/player/play", body=body)
            return
        except SpotifyError as e:
            if e.code != 404:     # 404 = nessun dispositivo attivo
                raise
        devices = self.api("GET", "/me/player/devices").get("devices", [])
        pc = next((d for d in devices if d.get("type") == "Computer"),
                  devices[0] if devices else None)
        if not pc:
            raise SpotifyError(404, "nessun dispositivo Spotify attivo")
        self.api("PUT", "/me/player/play", params={"device_id": pc["id"]}, body=body)

    def current_playlist_name(self):
        state = self.api("GET", "/me/player")
        context = state.get("context") or {}
        uri = context.get("uri") or ""
        return self._playlist_names.get(uri, "")

class SpotifyWorker(QObject):
    status = pyqtSignal(str)
    loaded = pyqtSignal(list)
    cover = pyqtSignal(int, bytes)
    playlist_name = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self.sp = Spotify()
        self._busy = False

    def load(self):
        if self._busy:
            return
        self._busy = True
        threading.Thread(target=self._load, daemon=True).start()

    def _load(self):
        try:
            self.sp.reload_config()
            if not self.sp.client_id:
                self.status.emit(
                    "Manca il Client ID. Crea un'app su developer.spotify.com/dashboard "
                    f"(Redirect URI: {REDIRECT_URI}) e incolla il Client ID in config.json, "
                    "poi tocca ↻.")
                return
            if not self.sp.has_token():
                self.status.emit("Login Spotify: completa l'accesso nel browser sul PC...")
            items = self.sp.playlists()
            self.loaded.emit(items)
            self.status.emit(f"{len(items)} playlist")
            for i, it in enumerate(items):
                if it["image"]:
                    try:
                        with urllib.request.urlopen(it["image"], timeout=15) as r:
                            self.cover.emit(i, r.read())
                    except Exception:
                        pass
        except Exception as e:
            self.status.emit(f"Errore: {e}")
        finally:
            self._busy = False

    def play(self, name, uri):
        def run():
            try:
                self.sp.play_playlist(uri)
                self.playlist_name.emit(name)
                self.status.emit(f"In riproduzione: {name}")
            except Exception as e:
                try:  # ripiego: apre la playlist nell'app desktop
                    os.startfile(uri)
                    self.playlist_name.emit(name)
                    self.status.emit(f"Aperta {name} (premi play) - API: {e}")
                except Exception:
                    self.status.emit(f"Errore: {e}")
        threading.Thread(target=run, daemon=True).start()

    def poll_playlist_name(self):
        def run():
            try:
                name = self.sp.current_playlist_name()
                self.playlist_name.emit(name)
            except Exception as e:
                self.status.emit(f"Errore aggiornamento playlist: {e}")
        threading.Thread(target=run, daemon=True).start()

