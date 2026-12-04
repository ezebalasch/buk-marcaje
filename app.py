import hmac
import os
import re
from urllib.parse import urljoin

import requests
from flask import Flask, jsonify, request
from bs4 import BeautifulSoup

app = Flask(__name__)

BUK_BASE = "https://colegiumargentina.buk.mx"


def _clean_env(value):
    value = (value or "").strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        value = value[1:-1].strip()
    return value


BUK_EMAIL = _clean_env(os.environ.get("BUK_EMAIL"))
BUK_PASSWORD = _clean_env(os.environ.get("BUK_PASSWORD"))
APP_SECRET = os.environ.get("APP_SECRET", "cambia-este-secret")
JOB_ID = os.environ.get("JOB_ID", "354")


def _csrf_from_html(html):
    soup = BeautifulSoup(html, "html.parser")
    token_input = soup.find("input", {"name": "authenticity_token"})
    if token_input and token_input.get("value"):
        return token_input.get("value")
    token_tag = soup.find("meta", {"name": "csrf-token"})
    if token_tag:
        return token_tag.get("content")
    raise ValueError("No se encontró el CSRF token en la página")


def get_csrf_token(session, url):
    """Extrae el authenticity_token de cualquier página de Buk."""
    resp = session.get(url)
    resp.raise_for_status()
    return _csrf_from_html(resp.text)


def _login_headers(referer):
    return {
        "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
        "Referer": referer,
        "Origin": BUK_BASE,
    }


def _visible_alerts(html):
    soup = BeautifulSoup(html, "html.parser")
    messages = []
    for alert in soup.select('[role="alert"], .alert, .help-block'):
        if alert.find_parent(class_="d-none"):
            continue
        text = " ".join(alert.get_text(" ", strip=True).split())
        text = text.replace("close", "").strip()
        if text and text not in messages:
            messages.append(text[:240])
    return messages


def _submit_form(session, html, page_url, overrides):
    soup = BeautifulSoup(html, "html.parser")
    form = soup.find("form", id="new_user") or soup.find("form", id="login-form") or soup.find("form")
    if not form:
        raise ValueError("No se encontró el formulario de login")

    payload = {}
    for inp in form.find_all("input"):
        name = inp.get("name")
        if not name:
            continue
        itype = (inp.get("type") or "text").lower()
        if itype in ("submit", "button", "image"):
            continue
        payload[name] = inp.get("value") or ""

    submit = form.find("input", {"type": "submit"})
    if submit and submit.get("name"):
        payload[submit["name"]] = submit.get("value") or ""

    payload.update(overrides)
    action = urljoin(page_url, form.get("action") or page_url)
    resp = session.post(
        action,
        data=payload,
        headers=_login_headers(page_url),
        allow_redirects=True,
    )
    return resp


def _session_abierta(session):
    portal = session.get(f"{BUK_BASE}/static_pages/portal", allow_redirects=True)
    return "/sign_in" not in portal.url and "/users/login" not in portal.url, portal.url


def login(session):
    """Login en dos pasos: email y después contraseña, usando el form que sirve Buk."""
    if not BUK_EMAIL or not BUK_PASSWORD:
        return False, "Faltan BUK_EMAIL o BUK_PASSWORD en las variables de entorno del servidor."

    sign_in_url = f"{BUK_BASE}/users/sign_in"
    resp = session.get(sign_in_url)
    resp.raise_for_status()

    resp = _submit_form(session, resp.text, resp.url, {"user[email]": BUK_EMAIL})
    resp.raise_for_status()

    soup = BeautifulSoup(resp.text, "html.parser")
    if not soup.find("input", {"name": "user[password]"}):
        alerts = _visible_alerts(resp.text)
        extra = f" Mensaje de Buk: {alerts[0]}" if alerts else ""
        return False, f"Buk no mostró el paso de contraseña (URL: {resp.url}).{extra}"

    resp = _submit_form(
        session,
        resp.text,
        resp.url,
        {
            "user[email]": BUK_EMAIL,
            "login_email": BUK_EMAIL,
            "user[password]": BUK_PASSWORD,
        },
    )

    ok, portal_url = _session_abierta(session)
    if ok:
        return True, None

    alerts = _visible_alerts(resp.text)
    extra = f" Mensaje de Buk: {alerts[0]}" if alerts else (
        " Revisá BUK_EMAIL y BUK_PASSWORD en el servidor (sin comillas) y que coincidan con el login en el navegador."
    )
    return False, f"Login rechazado (URL: {resp.url}, portal: {portal_url}).{extra}"


IC_ATTRS = (
    "ic-get-from",
    "ic-post-to",
    "ic-put-to",
    "ic-patch-to",
    "ic-delete-from",
    "ic-src",
    "data-ic-post-to",
    "data-ic-get-from",
)


def _job_id_from_form(form):
    """Lee el trabajo del form de marcaje. Buk usa job[job_id] (antes job_id); puede ser input o select."""
    if not form:
        return None
    for name in ("job[job_id]", "job_id"):
        el = form.find(["input", "select"], {"name": name})
        if not el:
            continue
        if el.name == "select":
            opt = el.find("option", selected=True) or el.find("option")
            if opt and opt.get("value"):
                return opt.get("value")
        elif el.get("value"):
            return el.get("value")
    return None


def _find_marking_form(soup):
    """Busca el form de marcaje aunque Buk cambie su id: por id conocido, por el form que
    contiene los botones de marcaje (o el que referencian con ic-include) o por el campo job[job_id]."""
    form = soup.find("form", id="web-marking-form")
    if form is not None:
        return form
    for el in soup.find_all(True):
        attrs = el.attrs or {}
        blob = " ".join(str(v) for k, v in attrs.items() if k in IC_ATTRS)
        if "web_marking/marcaje" not in blob:
            continue
        parent = el.find_parent("form")
        if parent is not None:
            return parent
        selector = str(attrs.get("ic-include") or "").strip()
        if selector[:1] in ("#", ".") or selector == "form":
            try:
                target = soup.select_one(selector)
            except Exception:
                target = None
            if target is not None:
                found = target if target.name == "form" else (target.find("form") or target.find_parent("form"))
                if found is not None:
                    return found
    job = soup.find(["input", "select"], {"name": "job[job_id]"})
    if job is not None:
        return job.find_parent("form")
    return None


def _marking_csrf_and_job(html):
    soup = BeautifulSoup(html, "html.parser")
    form = _find_marking_form(soup)
    csrf = None
    if form is not None:
        token = form.find("input", {"name": "authenticity_token"})
        if token and token.get("value"):
            csrf = token.get("value")
    job_from_page = _job_id_from_form(form) or _job_id_from_form(soup)
    job_id = job_from_page or JOB_ID
    if not csrf:
        csrf = _csrf_from_html(html)
    return csrf, job_id, bool(job_from_page), soup


def _intercooler_id(soup, sentido):
    """Intercooler numera ic-id en orden de aparición (1, 2, …). En el browser Salida era 9."""
    indexed = []
    for el in soup.find_all(True):
        if any(attr in (el.attrs or {}) for attr in IC_ATTRS):
            indexed.append(el)
    needle = f"sentido={sentido}"
    for i, el in enumerate(indexed, start=1):
        blob = " ".join(
            str(v) for k, v in (el.attrs or {}).items() if k in IC_ATTRS
        )
        if needle in blob:
            return str(i), True
    return ("9" if sentido == "SALIDA" else "8"), False


def _new_session():
    session = requests.Session()
    session.headers.update({
        # Mismo user-agent y client hints que el navegador que marca bien (Chrome móvil en Android).
        "User-Agent": "Mozilla/5.0 (Linux; Android 16; Pixel 10) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Mobile Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "es-US,es;q=0.9,en-US;q=0.8,en;q=0.7,es-419;q=0.6",
        "sec-ch-ua": '"Chromium";v="158", "Not.A/Brand";v="24", "Google Chrome";v="158"',
        "sec-ch-ua-mobile": "?1",
        "sec-ch-ua-platform": '"Android"',
    })
    return session


def marcar(sentido="ENTRADA"):
    """POST alineado al cURL del navegador (form duplicado + ic-id de Intercooler)."""
    session = _new_session()

    ok, error = login(session)
    if not ok:
        return {"ok": False, "error": error}

    portal_url = f"{BUK_BASE}/static_pages/portal"
    portal = session.get(portal_url, allow_redirects=True)
    portal.raise_for_status()
    csrf, job_id, job_from_page, soup = _marking_csrf_and_job(portal.text)
    ic_id, ic_from_page = _intercooler_id(soup, sentido)
    marcaje_url = f"{BUK_BASE}/employee_portal/web_marking/marcaje?sentido={sentido}"

    form_fields = [
        ("utf8", "✓"),
        ("authenticity_token", csrf),
        ("latitude", ""),
        ("longitude", ""),
        ("job[job_id]", job_id),
    ]
    # El browser manda el form, los attrs de Intercooler, y el form otra vez.
    payload = (
        [("ic-request", "true")]
        + form_fields
        + [
            ("ic-element-name", "button"),
            ("ic-id", ic_id),
            ("ic-trigger-name", "button"),
        ]
        + form_fields
        + [
            ("ic-current-url", "/static_pages/portal"),
            ("_method", "POST"),
        ]
    )

    headers = {
        "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
        "Accept": "text/html-partial, */*; q=0.9",
        "Referer": portal_url,
        "Origin": BUK_BASE,
        "X-CSRF-Token": csrf,
        "X-HTTP-Method-Override": "POST",
        "X-IC-Request": "true",
        "X-Requested-With": "XMLHttpRequest",
        "Sec-Fetch-Dest": "empty",
        "Sec-Fetch-Mode": "cors",
        "Sec-Fetch-Site": "same-origin",
        "Priority": "u=1, i",
    }

    resp = session.post(marcaje_url, data=payload, headers=headers)

    if resp.status_code in (200, 201, 204, 302):
        return {"ok": True, "sentido": sentido, "status": resp.status_code, "ic-id": ic_id}

    err_soup = BeautifulSoup(resp.text, "html.parser")
    title = err_soup.find("title")
    summary = title.get_text(strip=True) if title else ""
    # Texto visible de la respuesta de Buk, para ver por qué rechazó el marcaje.
    body_text = " ".join(err_soup.get_text(" ", strip=True).split())[:400] or resp.text[:400]
    return {
        "ok": False,
        "error": f"HTTP {resp.status_code}: {summary or 'Buk'}",
        "sentido": sentido,
        "ic-id": ic_id,
        "ic-id-from-page": ic_from_page,
        "job_id": job_id,
        "job_id-from-page": job_from_page,
        "form-found": _find_marking_form(soup) is not None,
        "body": body_text,
    }


def _secret_ok():
    secret = request.args.get("secret")
    if not secret and request.is_json:
        body = request.get_json(silent=True)
        if isinstance(body, dict):
            secret = body.get("secret")
    return isinstance(secret, str) and hmac.compare_digest(secret.encode(), APP_SECRET.encode())


def _mask_tokens(text):
    return re.sub(r"[A-Za-z0-9_\-+/=]{40,}", "<token>", text)


def _portal_debug(html, final_url, needle):
    """Resumen de la estructura del portal tal como lo recibe el servidor (sin tokens ni cookies)."""
    soup = BeautifulSoup(html, "html.parser")
    title = soup.find("title")

    forms = []
    for f in soup.find_all("form"):
        fields = []
        for el in f.find_all(["input", "select", "textarea", "button"]):
            name = el.get("name")
            value = el.get("value") or ""
            if name == "authenticity_token" or len(value) > 40:
                value = "<oculto>"
            fields.append({"tag": el.name, "name": name, "type": el.get("type"), "value": value})
        forms.append({
            "id": f.get("id"),
            "action": f.get("action"),
            "method": f.get("method"),
            "fields": fields[:30],
        })

    ic_elements = []
    for el in soup.find_all(True):
        attrs = el.attrs or {}
        if not any(a in attrs for a in IC_ATTRS):
            continue
        parent = el.find_parent("form")
        ic_elements.append({
            "tag": el.name,
            "id": attrs.get("id"),
            "in_form": parent is not None,
            "form_id": parent.get("id") if parent is not None else None,
            "ic": {k: str(v)[:140] for k, v in attrs.items() if k.startswith(("ic-", "data-ic"))},
        })

    contexts = []
    if needle:
        for m in list(re.finditer(re.escape(needle), html))[:6]:
            snippet = " ".join(html[max(0, m.start() - 120): m.end() + 120].split())
            contexts.append(_mask_tokens(snippet))

    return {
        "final_url": final_url,
        "title": title.get_text(strip=True) if title else None,
        "length": len(html),
        "has_meta_csrf": soup.find("meta", {"name": "csrf-token"}) is not None,
        "marking_form_found": _find_marking_form(soup) is not None,
        "forms": forms[:10],
        "ic_elements": ic_elements[:25],
        "needle": needle,
        "needle_contexts": contexts,
    }


@app.route("/debug", methods=["GET"])
def endpoint_debug():
    """Hace login y devuelve la estructura del portal que ve el servidor. No marca nada."""
    if not _secret_ok():
        return jsonify({"ok": False, "error": "Unauthorized"}), 401
    session = _new_session()
    ok, error = login(session)
    if not ok:
        return jsonify({"ok": False, "error": error}), 500
    portal = session.get(f"{BUK_BASE}/static_pages/portal", allow_redirects=True)
    needle = request.args.get("buscar") or JOB_ID
    info = _portal_debug(portal.text, portal.url, needle)
    info.update({"ok": True, "status": portal.status_code})
    return jsonify(info)


@app.route("/marcar", methods=["POST", "GET"])
def endpoint_marcar():
    if not _secret_ok():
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
