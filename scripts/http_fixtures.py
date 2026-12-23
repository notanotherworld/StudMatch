"""Request-local identities for tests sharing an HTTPX client across roles."""

from http.cookies import SimpleCookie


def cookie_headers(cookies, headers=None):
    # Do not persist one actor's credentials for the next actor on this client.
    cookie = SimpleCookie(cookies).output(header="", sep=";").strip()
    return {**(headers or {}), "Cookie": cookie}
