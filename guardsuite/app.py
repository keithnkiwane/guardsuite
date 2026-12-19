from __future__ import annotations

import json
import os
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from . import audit, auth, db, engines, seed, workspace
from .paths import STATIC

_hits: dict[str, deque] = defaultdict(deque)


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "-"


def _limited(key: str, limit: int = 20) -> bool:
    now = time.time()
    q = _hits[key]
    while q and now - q[0] > 60:
        q.popleft()
    if len(q) >= limit:
        return True
    q.append(now)
    return False


def _engine_limit(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return max(1, int(raw))
    except ValueError:
        return default


def _engine_limited(request: Request, company_id: str) -> bool:
    ip = _client_ip(request)
    ip_limit = _engine_limit("GUARDSUITE_ENGINE_IP_LIMIT", 12)
    company_limit = _engine_limit("GUARDSUITE_ENGINE_COMPANY_LIMIT", 8)
    return _limited(f"engine-ip:{ip}", ip_limit) or _limited(f"engine-company:{company_id}", company_limit)


def _cross_site(request: Request) -> bool:
    if request.method in {"GET", "HEAD", "OPTIONS"}:
        return False
    site = request.headers.get("sec-fetch-site")
    if site:
        return site not in {"same-origin", "none"}
    origin = request.headers.get("origin")
    return origin in {None, "", "null"}


def _json(status: int, payload: dict) -> JSONResponse:
    return JSONResponse(payload, status_code=status, headers={"Cache-Control": "private, no-store"})


def _company(request: Request) -> dict | None:
    return auth.company_from_token(request.cookies.get(auth.SESSION_COOKIE))


def _require(request: Request) -> dict | JSONResponse:
    company = _company(request)
    if not company:
        return _json(401, {"error": "Sign in to open this workspace."})
    return company


def _set_session(response: Response, token: str, request: Request) -> None:
    response.set_cookie(
        auth.SESSION_COOKIE,
        token,
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
        max_age=auth.SESSION_DAYS * 86400,
        path="/",
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.connect()
    if not app.state.skip_seed:
        seed.prepare_sample_template()
    yield


def create_app(*, skip_seed: bool = False) -> FastAPI:
    app = FastAPI(title="GuardSuite", lifespan=lifespan)
    app.state.skip_seed = skip_seed

    @app.middleware("http")
    async def guard(request: Request, call_next):
        if _cross_site(request):
            return _json(403, {"error": "Cross-site request refused."})
        return await call_next(request)

    @app.get("/api/health")
    def health():
        return {"status": "ok", "service": "GuardSuite"}

    @app.get("/api/mcp/tools")
    def mcp_tools():
        from .mcp.tools import catalog

        return catalog()

    @app.get("/api/session")
    def session_state(request: Request):
        return {"signed_in": _company(request) is not None}

    @app.get("/favicon.ico")
    def favicon():
        return Response(status_code=204)

    @app.get("/api/me")
    def me(request: Request):
        company = _company(request)
        if not company:
            return _json(401, {"error": "signed out"})
        return {"company": company}

    @app.post("/api/signup")
    async def signup(request: Request):
        if _limited(f"auth:{_client_ip(request)}", 10):
            return _json(429, {"error": "Too many attempts. Wait a minute and try again."})
        body = await request.json()
        error = auth.validate_signup(body.get("company_name", ""), body.get("email", ""), body.get("password", ""))
        if error:
            return _json(400, {"error": error})
        if auth.get_company_by_email(body.get("email", "")):
            return _json(409, {"error": "An account with that email already exists."})
        company = auth.create_company(body["company_name"], body["email"], body["password"])
        audit.append(company["id"], company["email"], "COMPANY_CREATED", {"name": company["name"]})
        token = auth.create_session(company["id"])
        response = _json(200, {"company": company})
        _set_session(response, token, request)
        return response

    @app.post("/api/login")
    async def login(request: Request):
        if _limited(f"auth:{_client_ip(request)}", 10):
            return _json(429, {"error": "Too many attempts. Wait a minute and try again."})
        body = await request.json()
        row = auth.get_company_by_email(body.get("email", ""))
        if not row or not auth.verify_password(body.get("password", ""), row["password_hash"]):
            return _json(401, {"error": "Email or password is incorrect."})
        company = auth.get_company(row["id"])
        audit.append(company["id"], company["email"], "SIGNED_IN", {})
        token = auth.create_session(company["id"])
        response = _json(200, {"company": company})
        _set_session(response, token, request)
        return response

    @app.post("/api/sample-workspace")
    def sample_workspace(request: Request):
        if _limited(f"sample:{_client_ip(request)}", 8):
            return _json(429, {"error": "Too many attempts. Wait a minute and try again."})
        company = seed.open_sample_workspace()
        audit.append(company["id"], "sample-workspace", "SAMPLE_WORKSPACE_OPENED", {})
        token = auth.create_session(company["id"])
        response = _json(200, {"company": company})
        _set_session(response, token, request)
        return response

    @app.post("/api/logout")
    def logout(request: Request):
        auth.destroy_session(request.cookies.get(auth.SESSION_COOKIE))
        response = _json(200, {"ok": True})
        response.delete_cookie(auth.SESSION_COOKIE, path="/")
        return response

    @app.get("/api/overview")
    def overview(request: Request):
        company = _require(request)
        if isinstance(company, JSONResponse):
            return company
        return workspace.overview(company)

    @app.get("/api/packs")
    def packs(request: Request):
        company = _require(request)
        if isinstance(company, JSONResponse):
            return company
        return engines.leak_packs()

    @app.post("/api/leakguard/run")
    async def leak_run(request: Request):
        company = _require(request)
        if isinstance(company, JSONResponse):
            return company
        if _engine_limited(request, company["id"]):
            return _json(429, {"error": "Too many engine runs. Wait a minute and try again."})
        form = await request.form()
        pack = str(form.get("pack") or engines.LEAK_DEFAULT_PACK)
        sample = str(form.get("sample") or "") in {"1", "true", "on"}
        files = {}
        if not sample:
            for table in ("agreements", "events", "charges", "settlements", "approvers"):
                upload = form.get(table)
                if upload is not None and hasattr(upload, "read"):
                    data = await upload.read()
                    if data:
                        files[table] = data
        try:
            payload = engines.run_leakguard(pack=pack, sample=sample, files=files or None, as_of=form.get("as_of") or None)
        except engines.EngineError as exc:
            return _json(exc.status, {"error": exc.message})
        saved = workspace.save_run(company["id"], "leakguard", "sample" if sample else "upload", payload)
        return saved

    @app.post("/api/kycguard/run")
    async def kyc_run(request: Request):
        company = _require(request)
        if isinstance(company, JSONResponse):
            return company
        if _engine_limited(request, company["id"]):
            return _json(429, {"error": "Too many engine runs. Wait a minute and try again."})
        content_type = request.headers.get("content-type", "")
        try:
            if "application/json" in content_type:
                body = await request.json()
                mode = body.get("mode", "sample")
                if mode == "sample":
                    payload = engines.run_kycguard_sample()
                    source = "sample"
                elif mode == "form":
                    payload = engines.run_kycguard_form(body.get("applicant") or {})
                    source = "form"
                else:
                    return _json(400, {"error": "Unknown KYCGuard mode."})
            else:
                form = await request.form()
                upload = form.get("file")
                if upload is None or not hasattr(upload, "read"):
                    return _json(400, {"error": "Upload a CSV batch of applicants."})
                data = await upload.read()
                payload = engines.run_kycguard_csv(data, "text/csv")
                source = "upload"
        except engines.EngineError as exc:
            return _json(exc.status, {"error": exc.message})
        saved = workspace.save_run(company["id"], "kycguard", source, payload)
        return saved

    @app.post("/api/amlguard/run")
    async def aml_run(request: Request):
        company = _require(request)
        if isinstance(company, JSONResponse):
            return company
        if _engine_limited(request, company["id"]):
            return _json(429, {"error": "Too many engine runs. Wait a minute and try again."})
        form = await request.form()
        sample = str(form.get("sample") or "") in {"1", "true", "on"}
        try:
            if sample:
                payload = engines.run_amlguard_sample()
                source = "sample"
            else:
                customers = form.get("customers")
                transactions = form.get("transactions")
                if customers is None or transactions is None or not hasattr(customers, "read"):
                    return _json(400, {"error": "Upload customers.csv and transactions.csv."})
                payload = engines.run_amlguard_upload(await customers.read(), await transactions.read())
                source = "upload"
        except engines.EngineError as exc:
            return _json(exc.status, {"error": exc.message})
        except Exception as exc:
            return _json(400, {"error": "AMLGuard could not process that file: " + str(exc).splitlines()[0][:240]})
        saved = workspace.save_run(company["id"], "amlguard", source, payload)
        return saved

    @app.get("/api/runs")
    def runs(request: Request, module: str | None = None):
        company = _require(request)
        if isinstance(company, JSONResponse):
            return company
        return {"runs": workspace.list_runs(company["id"], module)}

    @app.get("/api/runs/{run_id}")
    def run_detail(request: Request, run_id: str):
        company = _require(request)
        if isinstance(company, JSONResponse):
            return company
        run = workspace.get_run(company["id"], run_id)
        if not run:
            return _json(404, {"error": "Run not found in this company workspace."})
        return run

    @app.post("/api/runs/{run_id}/review")
    async def review(request: Request, run_id: str):
        company = _require(request)
        if isinstance(company, JSONResponse):
            return company
        run = workspace.get_run(company["id"], run_id)
        if not run:
            return _json(404, {"error": "Run not found in this company workspace."})
        body = await request.json()
        item_id = str(body.get("item_id") or "").strip()
        decision = str(body.get("decision") or "").strip()
        note = str(body.get("note") or "").strip()
        analyst = str(body.get("analyst") or company["name"]).strip()
        if not item_id or not decision:
            return _json(400, {"error": "Choose an item and a decision."})
        allowed = {
            "leakguard": {"REVIEWED", "REOPENED"},
            "kycguard": {"APPROVE", "ESCALATE", "REJECT"},
            "amlguard": {"CONFIRM", "DISMISS", "ESCALATE_TO_MLRO", "REOPEN"},
        }
        if decision not in allowed[run["module"]]:
            return _json(400, {"error": "That decision is not valid for this module."})
        if run["module"] == "kycguard" and decision == "REJECT":
            applicant = next((r for r in run["result"].get("results", []) if r["applicant_id"] == item_id), None)
            checks = [f["check"] for f in (applicant or {}).get("findings", [])]
            if "sanctions_match" in checks:
                return _json(400, {"error": "A sanctions match can only be escalated, not rejected, so the applicant is not tipped off."})
        if run["module"] == "amlguard" and decision != "REOPEN" and not note:
            return _json(400, {"error": "A written note is required for an AML disposition."})
        if decision == "REOPEN":
            decision = "REVIEW"
            note = note or "Returned to the queue."
        saved = workspace.save_review(company["id"], run, item_id, decision, note, analyst or company["name"])
        return saved

    @app.get("/api/runs/{run_id}/report")
    def report(request: Request, run_id: str, format: str = "json"):
        company = _require(request)
        if isinstance(company, JSONResponse):
            return company
        run = workspace.get_run(company["id"], run_id)
        if not run:
            return _json(404, {"error": "Run not found in this company workspace."})
        if format == "csv":
            data, media, name = workspace.report_csv(run), "text/csv", f"{run['module']}-{run_id[:8]}.csv"
        elif format == "html":
            data, media, name = workspace.report_html(run), "text/html; charset=utf-8", f"{run['module']}-{run_id[:8]}.html"
        else:
            data, media, name = workspace.report_json(run), "application/json", f"{run['module']}-{run_id[:8]}.json"
        return Response(data, media_type=media, headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "private, no-store"})

    @app.get("/api/runs/{run_id}/sar/{alert_id}")
    def sar(request: Request, run_id: str, alert_id: int):
        company = _require(request)
        if isinstance(company, JSONResponse):
            return company
        run = workspace.get_run(company["id"], run_id)
        if not run or run["module"] != "amlguard":
            return _json(404, {"error": "AML run not found in this company workspace."})
        alert = next((row for row in run["result"].get("queue", []) if int(row["alert_id"]) == alert_id), None)
        if not alert:
            return _json(404, {"error": "Alert not found."})
        text = engines.sar_text(alert)
        stamped = "DRAFT\n" + text if not text.startswith("DRAFT") else text
        return Response(
            stamped.encode(),
            media_type="text/plain; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="DRAFT-SAR-{alert_id}.txt"', "Cache-Control": "private, no-store"},
        )

    @app.get("/api/audit")
    def audit_list(request: Request):
        company = _require(request)
        if isinstance(company, JSONResponse):
            return company
        return {"entries": audit.list_entries(company["id"]), "verification": audit.verify(company["id"])}

    @app.get("/")
    def landing():
        return FileResponse(STATIC / "index.html")

    @app.get("/app")
    @app.get("/app/{path:path}")
    def workspace_page(path: str = ""):
        return FileResponse(STATIC / "app.html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app


app = create_app()
