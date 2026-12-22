"""Form login with a signed, stateless session cookie (so browsers and password managers can save the login).

The cookie is  <expiry>.<hmac>  with the key derived from KIEKERUN_USER/KIEKERUN_PASSWORD:
changing the password in Coolify signs everybody out. HTTP Basic stays accepted for scripts and old sessions.
"""
from __future__ import annotations

import hashlib
import hmac
import time
from html import escape

COOKIE = "kr_session"
MAX_AGE = 60 * 24 * 3600  # 60 days, renewed on every page load


def _key(user: str, pw: str) -> bytes:
    return hashlib.sha256(f"kiekerun-session\0{user}\0{pw}".encode()).digest()


def make(user: str, pw: str, now: float | None = None) -> str:
    exp = str(int((now if now is not None else time.time()) + MAX_AGE))
    return exp + "." + hmac.new(_key(user, pw), exp.encode(), hashlib.sha256).hexdigest()


def valid(token: str | None, user: str, pw: str, now: float | None = None) -> bool:
    if not (token and user and pw) or "." not in token:
        return False
    exp, sig = token.split(".", 1)
    good = hmac.new(_key(user, pw), exp.encode(), hashlib.sha256).hexdigest()
    try:
        return hmac.compare_digest(sig.encode(), good.encode()) and int(exp) > (now if now is not None else time.time())
    except ValueError:
        return False


def safe_next(nxt: str | None) -> str:
    """Only same-site paths; anything else goes to the start page."""
    if nxt and nxt.startswith("/") and not nxt.startswith("//") and "\\" not in nxt and "\n" not in nxt and "\r" not in nxt:
        return nxt
    return "/"


PAGE = """<!doctype html>
<html lang="en" data-theme="volt">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>KiekeRun · Login</title>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Barlow+Condensed:ital,wght@0,600;0,700;1,700&family=Barlow:wght@400;500;600&display=swap">
<script>try{var t=localStorage.getItem("tc_theme");if(t==="night"||t==="volt")document.documentElement.dataset.theme=t}catch(e){}</script>
<style>
:root,[data-theme="volt"]{--bg:#f4f4f0;--surface:#fff;--surface-2:#e9e9e3;--line:#d9d9d2;--ink:#0b0b0b;--muted:#64645f;--hl:#00d4ff;--alert-ink:#a83300;color-scheme:light}
[data-theme="night"]{--bg:#13151f;--surface:#1b1e2c;--surface-2:#252940;--line:#2f3450;--ink:#e8eaf6;--muted:#939ab8;--hl:#93a7ff;--alert-ink:#ffb07e;color-scheme:dark}
[data-theme="night"] button{background:#93a7ff;color:#10122a}
*{box-sizing:border-box}html,body{margin:0;min-height:100%}
body{background:var(--bg);color:var(--ink);font:500 16px/1.4 Barlow,system-ui,sans-serif;display:flex;justify-content:center;padding:max(24px,env(safe-area-inset-top)) 16px}
form{width:100%;max-width:420px;margin-top:8vh;background:var(--surface);border-radius:10px;padding:22px;display:flex;flex-direction:column;gap:14px;align-self:flex-start}
h1{margin:0;font:italic 700 34px "Barlow Condensed","Arial Narrow",sans-serif}
label{display:flex;flex-direction:column;gap:6px;color:var(--muted);font-size:14px}
input{font:inherit;font-size:18px;color:var(--ink);background:var(--surface-2);border:1px solid var(--line);border-radius:10px;padding:12px;min-height:50px;width:100%}
button{font:700 20px "Barlow Condensed","Arial Narrow",sans-serif;letter-spacing:.14em;text-transform:uppercase;background:#0b0b0b;color:var(--hl);border:0;border-radius:10px;min-height:56px;cursor:pointer}
.err{color:var(--alert-ink);font-weight:600;margin:0}
</style>
</head>
<body>
<form method="post" action="/login" autocomplete="on">
<h1>KiekeRun</h1>
@@ERR@@<input type="hidden" name="next" value="@@NEXT@@">
<label>Username<input name="username" type="text" autocomplete="username" autocapitalize="none" autocorrect="off" spellcheck="false" required autofocus></label>
<label>Password<input name="password" type="password" autocomplete="current-password" required></label>
<button type="submit">Log in</button>
</form>
</body>
</html>
"""


def page(next_url: str = "/", error: str = "") -> str:
    err = f'<p class="err">{escape(error)}</p>\n' if error else ""
    return PAGE.replace("@@ERR@@", err).replace("@@NEXT@@", escape(next_url, quote=True))
