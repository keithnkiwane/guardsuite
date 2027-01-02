from __future__ import annotations

import json
import os
import time
from collections import defaultdict, deque
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.datastructures import Headers, UploadFile
from starlette.formparsers import FormParser, MultiPartException, MultiPartParser

from . import audit, auth, correlation, db, engines, pilot, privacy, seed, visitors, workspace
from .mcp_http import router as mcp_router
from .paths import STATIC

_hits: dict[str, deque] = defaultdict(deque)
UPLOAD_OVERHEAD = 65_536
SIGNUP_UNAVAILABLE = "Could not create an account with those details."


class UploadTooLarge(Exception):
    def __init__(self, limit: int):
        super().__init__(f"upload too large (max {limit} bytes)")
        self.limit = limit


def _trusted_proxies() -> set[str]:
    raw = os.environ.get("GUARDSUITE_TRUSTED_PROXIES", "")
    return {item.strip() for item in raw.split(",") if item.strip()}


def _client_ip(request: Request) -> str:
    peer = request.client.host if request.client else "-"
    if peer not in _trusted_proxies():
        return peer
    forwarded = request.headers.get("x-forwarded-for", "")
    candidate = forwarded.split(",")[0].strip() if forwarded else ""
    return candidate or peer


async def read_body_limited(request: Request, limit: int) -> bytes:
    declared = request.headers.get("content-length", "").strip()
    if declared:
        try:
            if int(declared) > limit:
                raise UploadTooLarge(limit)
        except ValueError:
            pass
    chunks: list[bytes] = []
    total = 0
    async for chunk in request.stream():
        if not chunk:
            continue
        total += len(chunk)
        if total > limit:
            raise UploadTooLarge(limit)
        chunks.append(chunk)
    return b"".join(chunks)


async def read_upload_limited(upload: UploadFile, limit: int, used: int = 0) -> tuple[bytes, int]:
    chunks: list[bytes] = []
    total = used
    while True:
        chunk = await upload.read(64 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > limit:
            raise UploadTooLarge(limit)
        chunks.append(chunk)
    return b"".join(chunks), total


async def read_form_limited(request: Request, limit: int):
    body = await read_body_limited(request, limit)
    content_type = request.headers.get("content-type", "")
    headers = Headers({"content-type": content_type})

    async def stream():
        yield body

    try:
        if content_type.startswith("multipart/"):
            return await MultiPartParser(headers, stream(), max_part_size=limit).parse()
        return await FormParser(headers, stream()).parse()
    except MultiPartException as exc:
        raise ValueError(str(exc)) from exc


def _limited(key: str, limit: int = 20) -> bool:
    now = time.time()
    window_start = now - 60
    db.execute("DELETE FROM rate_hits WHERE hit_at < ?", (window_start,))
    row = db.query_one("SELECT COUNT(*) AS n FROM rate_hits WHERE key = ? AND hit_at >= ?", (key, window_start))
    if row and int(row["n"]) >= limit:
        return True
    db.execute("INSERT INTO rate_hits (key, hit_at) VALUES (?, ?)", (key, now))
    q = _hits[key]
    while q and now - q[0] > 60:
        q.popleft()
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
    company = auth.company_from_token(request.cookies.get(auth.SESSION_COOKIE))
    if company:
        visitors.touch(company["email"])
    return company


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
        threading.Thread(target=seed.warm_sample_template, name="guardsuite-sample-warm", daemon=True).start()
    yield


def create_app(*, skip_seed: bool = False) -> FastAPI:
    app = FastAPI(title="GuardSuite", lifespan=lifespan)
    app.state.skip_seed = skip_seed

    @app.middleware("http")
    async def guard(request: Request, call_next):
        if request.url.path.startswith("/mcp/"):
            response = await call_next(request)
            response.headers["Cache-Control"] = "private, no-store"
            return response
        if _cross_site(request):
            return _json(403, {"error": "Cross-site request refused."})
        response = await call_next(request)
        path = request.url.path
        if path.startswith("/app") or path.startswith("/mcp/") or (
            path.startswith("/api/") and path not in {"/api/health", "/api/mcp/tools"}
        ):
            response.headers["Cache-Control"] = "private, no-store"
        return response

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
        public_company = {k: company[k] for k in ("id", "name", "email", "is_sample", "created_at")}
        return {
            "company": public_company,
            "owner": visitors.is_owner(company),
            "owner_unlocked": visitors.owner_pages_open(company),
        }

    @app.post("/api/signup")
    async def signup(request: Request):
        if _limited(f"auth:{_client_ip(request)}", 10):
            return _json(429, {"error": "Too many attempts. Wait a minute and try again."})
        body = await request.json()
        error = auth.validate_signup(body.get("company_name", ""), body.get("email", ""), body.get("password", ""))
        if error:
            return _json(400, {"error": error})
        if auth.get_company_by_email(body.get("email", "")):
            auth.hash_password(body.get("password", ""))
            return _json(400, {"error": SIGNUP_UNAVAILABLE})
        try:
            company = auth.create_company(body["company_name"], body["email"], body["password"])
        except Exception:
            if auth.get_company_by_email(body.get("email", "")):
                return _json(400, {"error": SIGNUP_UNAVAILABLE})
            raise
        audit.append(company["id"], company["email"], "COMPANY_CREATED", {"name": company["name"]})
        visitors.record_sign_in(company["email"], company["name"])
        try:
            seed.preload_company_samples(company["id"])
        except seed.SampleTemplateUnavailable:
            return _json(503, {"error": "Sample workspace is temporarily unavailable."})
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
        visitors.record_sign_in(company["email"], company["name"])
        try:
            seed.preload_company_samples(company["id"])
        except seed.SampleTemplateUnavailable:
            return _json(503, {"error": "Sample workspace is temporarily unavailable."})
        token = auth.create_session(company["id"])
        response = _json(200, {"company": company})
        _set_session(response, token, request)
        return response

    @app.post("/api/sample-workspace")
    def sample_workspace(request: Request):
        return _json(401, {"error": "Sign in with your email to open GuardSuite."})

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
        try:
            form = await read_form_limited(request, engines.LEAK_UPLOAD_BYTES + UPLOAD_OVERHEAD)
        except UploadTooLarge:
            return _json(413, {"error": "Upload is too large."})
        except ValueError:
            return _json(400, {"error": "Could not read that upload."})
        pack = str(form.get("pack") or engines.LEAK_DEFAULT_PACK)
        sample = str(form.get("sample") or "") in {"1", "true", "on"}
        files = {}
        try:
            if not sample:
                used = 0
                for table in ("agreements", "events", "charges", "settlements", "approvers"):
                    upload = form.get(table)
                    if isinstance(upload, UploadFile):
                        data, used = await read_upload_limited(upload, engines.LEAK_UPLOAD_BYTES, used)
                        if data:
                            files[table] = data
            payload = engines.run_leakguard(pack=pack, sample=sample, files=files or None, as_of=form.get("as_of") or None)
        except UploadTooLarge:
            return _json(413, {"error": "Upload is too large."})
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
                raw = await read_body_limited(request, engines.KYC_UPLOAD_BYTES)
                body = json.loads(raw.decode("utf-8"))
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
                form = await read_form_limited(request, engines.KYC_UPLOAD_BYTES + UPLOAD_OVERHEAD)
                upload = form.get("file")
                if not isinstance(upload, UploadFile):
                    return _json(400, {"error": "Upload a CSV batch of applicants."})
                data, _used = await read_upload_limited(upload, engines.KYC_UPLOAD_BYTES)
                payload = engines.run_kycguard_csv(data, "text/csv")
                source = "upload"
        except UploadTooLarge:
            return _json(413, {"error": "Upload is too large."})
        except (ValueError, json.JSONDecodeError, UnicodeDecodeError):
            return _json(400, {"error": "Could not read that upload."})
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
        try:
            form = await read_form_limited(request, engines.AML_UPLOAD_BYTES + UPLOAD_OVERHEAD)
        except UploadTooLarge:
            return _json(413, {"error": "Upload is too large."})
        except ValueError:
            return _json(400, {"error": "Could not read that upload."})
        sample = str(form.get("sample") or "") in {"1", "true", "on"}
        try:
            if sample:
                payload = engines.run_amlguard_sample()
                source = "sample"
            else:
                customers = form.get("customers")
                transactions = form.get("transactions")
                if not isinstance(customers, UploadFile) or not isinstance(transactions, UploadFile):
                    return _json(400, {"error": "Upload customers.csv and transactions.csv."})
                customer_bytes, used = await read_upload_limited(customers, engines.AML_UPLOAD_BYTES)
                transaction_bytes, _used = await read_upload_limited(transactions, engines.AML_UPLOAD_BYTES, used)
                payload = engines.run_amlguard_upload(customer_bytes, transaction_bytes)
                source = "upload"
        except UploadTooLarge:
            return _json(413, {"error": "Upload is too large."})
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

    @app.get("/api/correlation")
    def correlation_view(request: Request):
        company = _require(request)
        if isinstance(company, JSONResponse):
            return company
        latest = {}
        for run in workspace.list_runs(company["id"]):
            latest.setdefault(run["module"], run["id"])
        loaded = {module: workspace.get_run(company["id"], run_id) for module, run_id in latest.items()}
        synthetic = bool(company.get("is_sample")) or any(run and run.get("synthetic") for run in loaded.values())
        payload = correlation.correlate_runs(
            (loaded.get("leakguard") or {}).get("result"),
            (loaded.get("kycguard") or {}).get("result"),
            (loaded.get("amlguard") or {}).get("result"),
            synthetic=synthetic,
        )
        payload["runs"] = {module: latest.get(module) for module in ("leakguard", "kycguard", "amlguard")}
        return payload

    @app.get("/api/pilot/offer")
    def pilot_offer(request: Request):
        company = _require(request)
        if isinstance(company, JSONResponse):
            return company
        return pilot.offer()

    @app.get("/api/pilot/requests")
    def pilot_requests(request: Request):
        company = _require(request)
        if isinstance(company, JSONResponse):
            return company
        return {"requests": pilot.list_requests(company["id"])}

    @app.post("/api/pilot/requests")
    async def create_pilot_request(request: Request):
        company = _require(request)
        if isinstance(company, JSONResponse):
            return company
        if _limited(f"pilot:{_client_ip(request)}", 8):
            return _json(429, {"error": "Too many attempts. Wait a minute and try again."})
        body = await request.json()
        error = pilot.validate_request(body)
        if error:
            return _json(400, {"error": error})
        saved = pilot.create_request(company["id"], body)
        audit.append(
            company["id"],
            company["email"],
            "PILOT_REQUESTED",
            {"invoice_number": saved["invoice_number"], "tier": saved["tier"], "amount_usd": saved["amount_usd"]},
        )
        return saved

    @app.get("/api/pilot/requests/{request_id}")
    def pilot_request_detail(request: Request, request_id: str):
        company = _require(request)
        if isinstance(company, JSONResponse):
            return company
        saved = pilot.get_request(company["id"], request_id)
        if not saved:
            return _json(404, {"error": "Pilot request not found in this company workspace."})
        return saved

    @app.get("/api/pilot/requests/{request_id}/invoice")
    def pilot_invoice(request: Request, request_id: str, format: str = "html"):
        company = _require(request)
        if isinstance(company, JSONResponse):
            return company
        saved = pilot.get_request(company["id"], request_id)
        if not saved:
            return _json(404, {"error": "Pilot request not found in this company workspace."})
        if format == "json":
            return saved
        data = pilot.invoice_html(saved)
        filename = f"invoice-{saved['invoice_number']}.html"
        disposition = "inline" if format == "print" else "attachment"
        return Response(
            data,
            media_type="text/html; charset=utf-8",
            headers={"Content-Disposition": f'{disposition}; filename="{filename}"', "Cache-Control": "private, no-store"},
        )

    @app.get("/api/visitors")
    def visitor_list(request: Request):
        company = _require(request)
        if isinstance(company, JSONResponse):
            return company
        if not visitors.owner_pages_open(company):
            return _json(403, {"error": "Enter the owner password to open this page."})
        return {"visitors": visitors.list_visitors()}

    @app.post("/api/privacy/requests")
    async def create_privacy_request(request: Request):
        if _limited(f"privacy:{_client_ip(request)}", 8):
            return _json(429, {"error": "Too many attempts. Wait a minute and try again."})
        body = await request.json()
        error = privacy.validate_request(body)
        if error:
            return _json(400, {"error": error})
        company = _company(request)
        saved = privacy.create_request(body, company["id"] if company else None)
        return {
            "ok": True,
            "id": saved["id"],
            "request_type": saved["request_type"],
            "status": saved["status"],
        }

    @app.get("/api/privacy/requests")
    def privacy_request_list(request: Request):
        company = _require(request)
        if isinstance(company, JSONResponse):
            return company
        if not visitors.owner_pages_open(company):
            return _json(403, {"error": "Enter the owner password to open this page."})
        return {"requests": privacy.list_requests()}

    @app.post("/api/owner/unlock")
    async def owner_unlock(request: Request):
        company = _require(request)
        if isinstance(company, JSONResponse):
            return company
        if _limited(f"owner-unlock:{_client_ip(request)}", 8):
            return _json(429, {"error": "Too many attempts. Wait a minute and try again."})
        if not visitors.is_owner(company):
            return _json(403, {"error": "Only the GuardSuite owner can open this page."})
        body = await request.json()
        if not visitors.owner_password_matches(str(body.get("password") or "")):
            return _json(403, {"error": "Owner password is incorrect."})
        auth.unlock_owner(request.cookies.get(auth.SESSION_COOKIE))
        return {"ok": True, "owner_unlocked": True}

    @app.get("/api/privacy/export")
    def privacy_export(request: Request):
        company = _require(request)
        if isinstance(company, JSONResponse):
            return company
        payload = privacy.export_workspace(company)
        data = json.dumps(payload, indent=2).encode()
        return Response(
            data,
            media_type="application/json",
            headers={
                "Content-Disposition": 'attachment; filename="guardsuite-workspace-export.json"',
                "Cache-Control": "private, no-store",
            },
        )

    @app.post("/api/privacy/delete")
    async def privacy_delete(request: Request):
        company = _require(request)
        if isinstance(company, JSONResponse):
            return company
        if _limited(f"privacy-delete:{_client_ip(request)}", 6):
            return _json(429, {"error": "Too many attempts. Wait a minute and try again."})
        body = await request.json()
        error = privacy.delete_workspace(company, str(body.get("password") or ""))
        if error:
            return _json(400, {"error": error})
        response = _json(200, {"ok": True})
        response.delete_cookie(auth.SESSION_COOKIE, path="/")
        return response

    @app.get("/api/audit")
    def audit_list(request: Request):
        company = _require(request)
        if isinstance(company, JSONResponse):
            return company
        return {"entries": audit.list_entries(company["id"]), "verification": audit.verify(company["id"])}

    app.include_router(mcp_router)

    @app.get("/")
    def landing():
        return FileResponse(STATIC / "index.html")

    @app.get("/privacy")
    def privacy_page():
        return FileResponse(STATIC / "privacy.html")

    @app.get("/cookies")
    def cookies_page():
        return FileResponse(STATIC / "cookies.html")

    @app.get("/terms")
    def terms_page():
        return FileResponse(STATIC / "terms.html")

    @app.get("/disclaimer")
    def disclaimer_page():
        return FileResponse(STATIC / "disclaimer.html")

    @app.get("/privacy-request")
    def privacy_request_page():
        return FileResponse(STATIC / "privacy-request.html")

    @app.get("/app")
    @app.get("/app/{path:path}")
    def workspace_page(request: Request, path: str = ""):
        if not auth.company_from_token(request.cookies.get(auth.SESSION_COOKIE)):
            return RedirectResponse("/", status_code=302)
        return FileResponse(STATIC / "app.html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app


app = create_app()
