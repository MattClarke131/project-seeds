#!/usr/bin/env python3
"""Sign in to Google read-only and store the result as a Kubernetes Secret, printing no credentials.

Usage: python3 -I google-oauth.py <desktop-client.json>
"""
import base64, hashlib, http.server, json, secrets, subprocess, sys, urllib.parse, urllib.request, webbrowser

SCOPES = [
    f"https://www.googleapis.com/auth/calendar.{s}"
    for s in ("calendarlist.readonly", "events.freebusy", "events.readonly")
]
SECRET = "google-calendar-mcp-credentials"

with open(sys.argv[1]) as f:
    client = json.load(f)["installed"]
state = secrets.token_urlsafe(24)
verifier = secrets.token_urlsafe(64)
challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
result = {}


class Callback(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        query = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(self.path).query))
        if query.get("state") == state:
            result.update(query)
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"Done. Return to the terminal.")

    def log_message(self, *args):
        pass  # The request line holds the authorization code.


server = http.server.HTTPServer(("127.0.0.1", 0), Callback)
redirect = f"http://127.0.0.1:{server.server_port}"
url = "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode({
    "client_id": client["client_id"], "redirect_uri": redirect, "response_type": "code",
    "scope": " ".join(SCOPES), "state": state, "access_type": "offline", "prompt": "consent",
    "code_challenge": challenge, "code_challenge_method": "S256",
})
print(f"Opening your browser. If it stays closed, visit:\n{url}", file=sys.stderr)
webbrowser.open(url)
while not result:
    server.handle_request()
if "code" not in result:
    sys.exit(f"Sign-in failed: {result.get('error', 'no code returned')}")

body = urllib.parse.urlencode({
    "client_id": client["client_id"], "client_secret": client["client_secret"], "code": result["code"],
    "code_verifier": verifier, "redirect_uri": redirect, "grant_type": "authorization_code",
}).encode()
with urllib.request.urlopen("https://oauth2.googleapis.com/token", body) as response:
    token = json.load(response)
granted = set(token.get("scope", "").split())
if granted != set(SCOPES):
    sys.exit(f"Expected exactly the three read-only scopes, got: {sorted(granted)}")

credential = json.dumps({
    "type": "authorized_user", "client_id": client["client_id"],
    "client_secret": client["client_secret"], "refresh_token": token["refresh_token"],
})
subprocess.run(
    ["kubectl", "-n", "agents", "create", "secret", "generic", SECRET, "--from-file=credentials.json=/dev/stdin"],
    input=credential, text=True, check=True,
)
