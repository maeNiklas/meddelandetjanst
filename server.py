#!/usr/bin/env python3
"""
Meddelandetjänst – enkel server byggd på Pythons standardbibliotek.

- Ta emot personer + meddelanden via HTTP API (POST /api/people)
- Visa, redigera meddelanden i webb-gränssnittet
- "Godkänn & skicka" POST:ar meddelandet vidare till en konfigurerbar webhook

Kör:  python3 server.py
Öppna: http://localhost:8000
"""

import json
import os
import threading
import uuid
import urllib.request
import urllib.error
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
DATA_FILE = os.path.join(HERE, "data.json")
INDEX_FILE = os.path.join(HERE, "index.html")
PORT = int(os.environ.get("PORT", "8000"))

VALID_CHANNELS = ("email", "linkedin")
_lock = threading.Lock()


# ---------------------------------------------------------------------------
# Lagring (enkel JSON-fil)
# ---------------------------------------------------------------------------
def _now():
    return datetime.now(timezone.utc).isoformat()


def load_data():
    if not os.path.exists(DATA_FILE):
        return {"settings": {"webhook_url": os.environ.get("DISTRIBUTION_WEBHOOK_URL", "")},
                "people": []}
    with open(DATA_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


def save_data(data):
    tmp = DATA_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, DATA_FILE)


# ---------------------------------------------------------------------------
# Domänlogik
# ---------------------------------------------------------------------------
def normalize_message(raw):
    """Tillåt antingen en sträng eller ett objekt {channel, text}."""
    if isinstance(raw, str):
        channel, text = "email", raw
    elif isinstance(raw, dict):
        channel = (raw.get("channel") or "email").lower()
        text = raw.get("text", "")
    else:
        raise ValueError("Meddelande måste vara en sträng eller ett objekt")
    if channel not in VALID_CHANNELS:
        raise ValueError(f"Ogiltig kanal '{channel}'. Använd email eller linkedin.")
    if not str(text).strip():
        raise ValueError("Meddelandetext får inte vara tom")
    return {
        "id": uuid.uuid4().hex[:12],
        "channel": channel,
        "text": str(text),
        "status": "draft",          # draft | sent | failed
        "sent_at": None,
        "send_error": None,
    }


def ingest_person(raw):
    name = (raw.get("name") or "").strip()
    email = (raw.get("email") or "").strip()
    background = (raw.get("background") or "").strip()
    messages_raw = raw.get("messages") or []

    if not name:
        raise ValueError("Personen måste ha ett namn")
    if not isinstance(messages_raw, list) or not (1 <= len(messages_raw) <= 10):
        raise ValueError("Varje person måste ha mellan 1 och 10 meddelanden")

    messages = [normalize_message(m) for m in messages_raw]
    return {
        "id": uuid.uuid4().hex[:12],
        "name": name,
        "email": email,
        "background": background,
        "created_at": _now(),
        "messages": messages,
    }


def find_message(data, message_id):
    for person in data["people"]:
        for msg in person["messages"]:
            if msg["id"] == message_id:
                return person, msg
    return None, None


def post_to_webhook(url, payload):
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url, data=body, method="POST",
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        return resp.status, resp.read().decode("utf-8", "replace")[:2000]


# ---------------------------------------------------------------------------
# HTTP-hantering
# ---------------------------------------------------------------------------
class Handler(BaseHTTPRequestHandler):
    server_version = "Meddelandetjanst/1.0"

    def log_message(self, fmt, *args):
        print("%s - %s" % (self.address_string(), fmt % args))

    # -- hjälpare --
    def _send_json(self, obj, status=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_error(self, message, status=400):
        self._send_json({"error": message}, status)

    def _read_json(self):
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length == 0:
            return None
        raw = self.rfile.read(length)
        return json.loads(raw.decode("utf-8"))

    def _serve_index(self):
        try:
            with open(INDEX_FILE, "rb") as f:
                body = f.read()
        except FileNotFoundError:
            self._send_error("index.html saknas", 500)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    # -- routing --
    def do_GET(self):
        if self.path in ("/", "/index.html"):
            return self._serve_index()
        if self.path == "/api/people":
            with _lock:
                data = load_data()
            return self._send_json({"people": data["people"]})
        if self.path == "/api/settings":
            with _lock:
                data = load_data()
            return self._send_json(data["settings"])
        return self._send_error("Hittades inte", 404)

    def do_POST(self):
        try:
            if self.path == "/api/people":
                return self._handle_ingest()
            if self.path == "/api/settings":
                return self._handle_settings()
            # /api/messages/<id>/send
            parts = self.path.strip("/").split("/")
            if len(parts) == 4 and parts[:2] == ["api", "messages"] and parts[3] == "send":
                return self._handle_send(parts[2])
            return self._send_error("Hittades inte", 404)
        except ValueError as e:
            return self._send_error(str(e), 400)
        except json.JSONDecodeError:
            return self._send_error("Ogiltig JSON i förfrågan", 400)
        except Exception as e:  # noqa
            return self._send_error("Internt fel: %s" % e, 500)

    def do_PUT(self):
        try:
            parts = self.path.strip("/").split("/")
            if len(parts) == 3 and parts[:2] == ["api", "messages"]:
                return self._handle_edit(parts[2])
            return self._send_error("Hittades inte", 404)
        except ValueError as e:
            return self._send_error(str(e), 400)
        except json.JSONDecodeError:
            return self._send_error("Ogiltig JSON i förfrågan", 400)

    # -- handlers --
    def _handle_ingest(self):
        payload = self._read_json()
        if payload is None:
            raise ValueError("Tom förfrågan")
        # Tillåt ett enskilt objekt eller en lista
        items = payload if isinstance(payload, list) else payload.get("people", [payload])
        if not isinstance(items, list):
            items = [items]
        new_people = [ingest_person(p) for p in items]
        with _lock:
            data = load_data()
            data["people"].extend(new_people)
            save_data(data)
        return self._send_json(
            {"added": len(new_people), "people": new_people}, status=201
        )

    def _handle_edit(self, message_id):
        payload = self._read_json() or {}
        with _lock:
            data = load_data()
            person, msg = find_message(data, message_id)
            if not msg:
                return self._send_error("Meddelandet hittades inte", 404)
            if "text" in payload:
                if not str(payload["text"]).strip():
                    raise ValueError("Meddelandetext får inte vara tom")
                msg["text"] = str(payload["text"])
            if "channel" in payload:
                ch = str(payload["channel"]).lower()
                if ch not in VALID_CHANNELS:
                    raise ValueError("Ogiltig kanal")
                msg["channel"] = ch
            # En redigering återställer status till draft
            msg["status"] = "draft"
            msg["send_error"] = None
            save_data(data)
        return self._send_json(msg)

    def _handle_send(self, message_id):
        with _lock:
            data = load_data()
            person, msg = find_message(data, message_id)
            if not msg:
                return self._send_error("Meddelandet hittades inte", 404)
            webhook = (data["settings"].get("webhook_url") or "").strip()
            person_snapshot = {
                "id": person["id"],
                "name": person["name"],
                "email": person["email"],
                "background": person["background"],
            }
            msg_snapshot = {"channel": msg["channel"], "text": msg["text"]}

        payload = {
            "message_id": message_id,
            "person": person_snapshot,
            "message": msg_snapshot,
            "approved_at": _now(),
        }

        if not webhook:
            # Ingen webhook konfigurerad – markera ändå som skickad (mock)
            sent_status, result = "draft", "Ingen webhook konfigurerad"
            self._update_message_status(message_id, "failed",
                                        "Ingen webhook-URL är inställd. Ange den i gränssnittet.")
            return self._send_error(
                "Ingen webhook-URL är konfigurerad. Ställ in den först.", 400
            )

        try:
            status_code, body = post_to_webhook(webhook, payload)
            if 200 <= status_code < 300:
                self._update_message_status(message_id, "sent", None)
                return self._send_json(
                    {"status": "sent", "webhook_status": status_code,
                     "webhook_response": body}
                )
            else:
                err = "Webhook svarade med status %s: %s" % (status_code, body)
                self._update_message_status(message_id, "failed", err)
                return self._send_error(err, 502)
        except urllib.error.URLError as e:
            err = "Kunde inte nå webhook: %s" % (getattr(e, "reason", e))
            self._update_message_status(message_id, "failed", err)
            return self._send_error(err, 502)

    def _update_message_status(self, message_id, status, error):
        with _lock:
            data = load_data()
            _, msg = find_message(data, message_id)
            if msg:
                msg["status"] = status
                msg["send_error"] = error
                msg["sent_at"] = _now() if status == "sent" else None
                save_data(data)

    def _handle_settings(self):
        payload = self._read_json() or {}
        with _lock:
            data = load_data()
            if "webhook_url" in payload:
                data["settings"]["webhook_url"] = str(payload["webhook_url"]).strip()
            save_data(data)
            settings = data["settings"]
        return self._send_json(settings)


def main():
    # Säkerställ att datafilen finns
    if not os.path.exists(DATA_FILE):
        save_data(load_data())
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    print(f"Meddelandetjänst kör på http://localhost:{PORT}")
    print(f"Data lagras i {DATA_FILE}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStänger av.")
        server.shutdown()


if __name__ == "__main__":
    main()
