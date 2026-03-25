import os
import re
import requests
from flask import Flask, jsonify, request
from bs4 import BeautifulSoup

app = Flask(__name__)

BUK_BASE = "https://colegiumargentina.buk.mx"
BUK_EMAIL = os.environ.get("BUK_EMAIL")
BUK_PASSWORD = os.environ.get("BUK_PASSWORD")
APP_SECRET = os.environ.get("APP_SECRET", "cambia-este-secret")
JOB_ID = os.environ.get("JOB_ID", "354")


def get_csrf_token(session, url):
    """Extrae el authenticity_token de cualquier página de Buk."""
    resp = session.get(url)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    token_tag = soup.find("meta", {"name": "csrf-token"})
    if token_tag:
        return token_tag.get("content")
    # Fallback: buscar en inputs hidden
    token_input = soup.find("input", {"name": "authenticity_token"})
    if token_input:
        return token_input.get("value")
    raise ValueError("No se encontró el CSRF token en la página")


def login(session):
    """Inicia sesión en Buk y retorna True si fue exitoso."""
    login_url = f"{BUK_BASE}/users/sign_in"

    # Obtener CSRF token de la página de login
    csrf = get_csrf_token(session, login_url)

    payload = {
        "authenticity_token": csrf,
        "user[email]": BUK_EMAIL,
        "user[password]": BUK_PASSWORD,
        "user[remember_me]": "0",
        "commit": "Iniciar sesión",
    }

    headers = {
        "Content-Type": "application/x-www-form-urlencoded",
        "Referer": login_url,
        "Origin": BUK_BASE,
    }

    resp = session.post(login_url, data=payload, headers=headers, allow_redirects=True)

    # Buk redirige al portal si el login fue exitoso
    return "/portal" in resp.url or resp.url == f"{BUK_BASE}/"


def marcar(sentido="ENTRADA"):
    """Realiza el marcaje completo: login → tokens → POST."""
    session = requests.Session()
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "es-AR,es;q=0.9",
    })

    # 1. Login
    if not login(session):
        return {"ok": False, "error": "Login fallido. Verificá usuario y contraseña."}

    # 2. Obtener tokens frescos del portal
    portal_url = f"{BUK_BASE}/static_pages/portal"
    csrf = get_csrf_token(session, portal_url)

    # 3. POST de marcaje
    marcaje_url = f"{BUK_BASE}/employee_portal/web_marking/marcaje?sentido={sentido}"

    # ic-id=7 para ENTRADA, ic-id=8 para SALIDA
    ic_id = "7" if sentido == "ENTRADA" else "8"

    payload = {
        "ic-request": "true",
        "utf8": "✓",
        "authenticity_token": csrf,
        "latitude": "",
        "longitude": "",
        "job_id": JOB_ID,
        "default_job_id": JOB_ID,
        "ic-element-name": "button",
        "ic-id": ic_id,
        "ic-trigger-name": "button",
        "ic-current-url": "/static_pages/portal",
        "_method": "POST",
    }

    headers = {
        "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
        "Accept": "text/html-partial, */*; q=0.9",
        "Referer": portal_url,
        "Origin": BUK_BASE,
        "X-CSRF-Token": csrf,
        "X-HTTP-Method-Override": "POST",
        "X-IC-Request": "true",
        "X-Requested-With": "XMLHttpRequest",
    }

    resp = session.post(marcaje_url, data=payload, headers=headers)

    if resp.status_code in (200, 201, 204, 302):
        return {"ok": True, "sentido": sentido, "status": resp.status_code}
    else:
        return {
            "ok": False,
            "error": f"HTTP {resp.status_code}",
            "body": resp.text[:300],
        }


@app.route("/marcar", methods=["POST", "GET"])
def endpoint_marcar():
    # Verificar secret
    secret = request.args.get("secret") or request.json.get("secret") if request.is_json else request.args.get("secret")
    if secret != APP_SECRET:
        return jsonify({"ok": False, "error": "Unauthorized"}), 401

    sentido = request.args.get("sentido", "ENTRADA").upper()
    if sentido not in ("ENTRADA", "SALIDA"):
        return jsonify({"ok": False, "error": "sentido debe ser ENTRADA o SALIDA"}), 400

    result = marcar(sentido)
    status_code = 200 if result["ok"] else 500
    return jsonify(result), status_code


@app.route("/health")
def health():
    return jsonify({"ok": True})


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
