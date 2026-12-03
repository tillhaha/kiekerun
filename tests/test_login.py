import pytest
from fastapi.testclient import TestClient

from server import app as appmod
from server import login as loginmod
from tests.test_server import AUTH

HTML = {"Accept": "text/html,application/xhtml+xml"}


@pytest.fixture
def c(monkeypatch):
    monkeypatch.setenv("KIEKERUN_USER", "tito")
    monkeypatch.setenv("KIEKERUN_PASSWORD", "secret")
    monkeypatch.setattr(appmod, "FAILS", appmod.FailLimiter(5, 900, 900))
    return TestClient(appmod.app, follow_redirects=False)


def post(c, user="tito", pw="secret", nxt="/", headers=None):
    return c.post("/login", data={"username": user, "password": pw, "next": nxt}, headers=headers or {})


def test_login_form_has_fields_password_managers_recognise(c):
    r = c.get("/login")
    assert r.status_code == 200
    assert 'autocomplete="username"' in r.text and 'autocomplete="current-password"' in r.text and 'method="post"' in r.text


def test_good_login_sets_cookie_and_opens_page_and_api(c):
    r = post(c, nxt="/mat")
    assert r.status_code == 303 and r.headers["location"] == "/mat"
    cookie = r.headers["set-cookie"].lower()
    assert "kr_session=" in cookie and "httponly" in cookie and "samesite=lax" in cookie and "max-age=5184000" in cookie
    assert c.get("/mat").status_code == 200 and c.get("/").status_code == 200  # cookie jar of the test client
    assert c.get("/api/health").status_code != 401


def test_cookie_is_secure_behind_https_proxy(c):
    r = post(c, headers={"X-Forwarded-Proto": "https"})
    assert "secure" in r.headers["set-cookie"].lower()


def test_wrong_login_is_401_and_sets_no_cookie(c):
    r = post(c, pw="nope")
    assert r.status_code == 401 and "Wrong username or password" in r.text and "set-cookie" not in r.headers
    assert c.get("/").status_code == 401


def test_browser_navigation_is_sent_to_the_login_form(c):
    r = c.get("/", headers=HTML)
    assert r.status_code == 303 and r.headers["location"] == "/login?next=/"
    assert c.get("/mat", headers=HTML).headers["location"] == "/login?next=/mat"


def test_scripts_keep_the_basic_challenge_but_page_fetches_do_not(c):
    r = c.get("/api/health")
    assert r.status_code == 401 and "Basic" in r.headers["www-authenticate"]
    r = c.get("/api/health", headers={"X-KR": "1"})
    assert r.status_code == 401 and "www-authenticate" not in r.headers  # no browser popup when the session lapsed
    assert c.get("/api/health", headers=AUTH).status_code != 401  # Basic still works for scripts


def test_forged_expired_or_old_password_cookies_are_rejected(c):
    good = loginmod.make("tito", "secret")
    assert loginmod.valid(good, "tito", "secret")
    assert not loginmod.valid(good, "tito", "changed")  # a new password signs everybody out
    assert not loginmod.valid(good[:-2] + "00", "tito", "secret")
    assert not loginmod.valid(loginmod.make("tito", "secret", now=0), "tito", "secret")  # expired
    assert not loginmod.valid("garbage", "tito", "secret") and not loginmod.valid(None, "tito", "secret")
    c.cookies.set("kr_session", good[:-2] + "00")
    assert c.get("/api/health").status_code == 401


def test_next_cannot_redirect_off_site(c):
    for bad in ("//evil.example", "https://evil.example", "/\\evil.example", "evil", ""):
        assert post(c, nxt=bad).headers["location"] == "/"
    assert post(c, nxt="/mat?x=2").headers["location"] == "/mat?x=2"


def test_login_attempts_are_rate_limited(c):
    for _ in range(5):
        assert post(c, pw="nope").status_code == 401
    r = post(c)  # right password, but locked out
    assert r.status_code == 429


def test_logout_clears_the_cookie(c):
    post(c)
    r = c.get("/logout")
    assert r.status_code == 303 and r.headers["location"] == "/login"
    assert 'kr_session=""' in r.headers["set-cookie"] or "max-age=0" in r.headers["set-cookie"].lower()


def test_login_disabled_without_configuration(monkeypatch):
    monkeypatch.delenv("KIEKERUN_USER", raising=False)
    monkeypatch.delenv("KIEKERUN_PASSWORD", raising=False)
    assert TestClient(appmod.app).get("/login").status_code == 503
