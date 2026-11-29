import httpx
import pytest

from indy_kf_utils.kubeflow import (
    KubeflowLoginRejected,
    KubeflowUnreachable,
    login_to_kubeflow,
)

HOST = "http://gateway.test"
USERNAME = "user@example.com"
PASSWORD = "correct-horse-battery"
SESSION = "signed-in-session-value"
LOGIN_FORM = '<form method="post"><input name="login"><input name="password"></form>'


def _gateway(request: httpx.Request) -> httpx.Response:
    """Mimics the cluster's oauth2-proxy -> Dex local-login flow."""
    path = request.url.path
    if path == "/oauth2/start":
        return httpx.Response(
            302,
            headers={
                "location": "/dex/auth?client_id=kubeflow-oidc-authservice&state=abc",
                "set-cookie": "oauth2_proxy_kubeflow_csrf=csrf; Path=/",
            },
        )
    if path == "/dex/auth":
        return httpx.Response(302, headers={"location": "/dex/auth/local/login?back=&state=xyz"})
    if path == "/dex/auth/local/login" and request.method == "GET":
        return httpx.Response(200, text=LOGIN_FORM)
    if path == "/dex/auth/local/login" and request.method == "POST":
        form = dict(httpx.QueryParams(request.content.decode()))
        if form.get("login") == USERNAME and form.get("password") == PASSWORD:
            return httpx.Response(303, headers={"location": "/oauth2/callback?code=c&state=abc"})
        return httpx.Response(
            401, text=LOGIN_FORM + '<div id="login-error">Invalid Email Address and password.</div>'
        )
    if path == "/oauth2/callback":
        return httpx.Response(
            302, headers={"location": "/", "set-cookie": f"oauth2_proxy_kubeflow={SESSION}; Path=/"}
        )
    if path == "/":
        return httpx.Response(200, text="central dashboard")
    return httpx.Response(404)


def _http() -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(_gateway))


def test_valid_credentials_return_the_session_cookie():
    assert login_to_kubeflow(HOST, USERNAME, PASSWORD, http=_http()) == SESSION


def test_rejected_credentials_raise_without_leaking_the_password():
    with pytest.raises(KubeflowLoginRejected) as exc_info:
        login_to_kubeflow(HOST, USERNAME, "wrong-password-123", http=_http())

    assert "wrong-password-123" not in str(exc_info.value)
    assert USERNAME in str(exc_info.value)


def test_unreachable_gateway_raises_naming_the_host():
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    http = httpx.Client(transport=httpx.MockTransport(refuse))

    with pytest.raises(KubeflowUnreachable) as exc_info:
        login_to_kubeflow(HOST, USERNAME, PASSWORD, http=http)

    assert HOST in str(exc_info.value)
