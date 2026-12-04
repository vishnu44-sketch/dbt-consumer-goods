"""FastAPI app: log in, check a file, then send it to the pipeline folder.

One server for everything: the API lives under /api/..., and the exported web page
(upload_app\\frontend\\out, made by `npm run build`) is served at / on the same address.

Run:  upload_app\\start_app.ps1   (builds the page if needed, then http://localhost:8010)
"""

from __future__ import annotations

import json
import logging
import secrets
import sys
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import APIRouter, Depends, FastAPI, File, Form, HTTPException, Query, Request, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

APP_DIR = Path(__file__).resolve().parent.parent   # upload_app\ (makes "validators" importable)
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

import validators  # noqa: E402
from validators.common import file_sha256  # noqa: E402

from pydantic import BaseModel  # noqa: E402

from .admin_users import router as admin_router  # noqa: E402
from .auth import (LoginRequest, User, check_credentials, clear_session_cookie, current_user,  # noqa: E402
                   load_user, make_token, require_uploader, set_session_cookie)
from .log_store import MemoryLogStore, OracleLogStore  # noqa: E402
from .mail_admin import make_mail_store, router as mail_router  # noqa: E402
from .passwords import hash_password, password_problem, verify_password  # noqa: E402
from .user_store import MemoryUserStore, OracleUserStore  # noqa: E402
from .auto_sources import make_auto_sources  # noqa: E402
from .catalog import make_catalog, router as catalog_router  # noqa: E402
from .rules import make_rule_runner, router as rules_router  # noqa: E402
from .settings import ROOT, Settings  # noqa: E402
from .sources import SourcesUnavailable, make_registry, public_source  # noqa: E402
from .templates import XLSX_MEDIA_TYPE, template_xlsx  # noqa: E402
from .storage import Staging, TooBig, do_send, plan_send, send_lock  # noqa: E402

log = logging.getLogger("upload_app")
if not logging.getLogger().handlers:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

DB_DOWN = "Could not reach the database ({}). Please try again in a minute."


def _short(exc: Exception) -> str:
    return (str(exc).splitlines() or [type(exc).__name__])[0][:200]


class PasswordChange(BaseModel):
    current_password: str = ""
    new_password: str = ""


def create_app(settings: Settings | None = None, log_store=None, user_store=None,
               source_registry=None, mail_store=None) -> FastAPI:
    settings = settings or Settings()
    if not settings.jwt_secret:
        settings.jwt_secret = secrets.token_urlsafe(48)
        log.warning("UPLOAD_JWT_SECRET is not set - using a random secret. "
                    "Everyone has to log in again after a backend restart.")
    if log_store is None:
        if settings.log_store == "memory":
            log.warning("UPLOAD_LOG_STORE=memory - the upload log is NOT saved to Oracle.")
            log_store = MemoryLogStore()
        else:
            log_store = OracleLogStore(env_file=ROOT / ".env")
    if user_store is None:
        if settings.log_store == "memory":
            log.warning("UPLOAD_LOG_STORE=memory - users are kept in memory only (no users yet, "
                        "so nobody can log in).")
            user_store = MemoryUserStore()
        else:
            user_store = OracleUserStore(env_file=ROOT / ".env")
    if source_registry is None:
        # the upload sources are the BRZ_ tables in Oracle (cached about a minute)
        source_registry = make_registry(settings, env_file=ROOT / ".env")
    if mail_store is None:
        # mail recipients + mail server (tables are made by scripts\mailer.py on first use)
        mail_store = make_mail_store(settings, env_file=ROOT / ".env")
    staging = Staging(settings)

    def init_log_store():
        try:
            log_store.init()
            log.info("Upload log ready (%s)", type(log_store).__name__)
        except Exception as exc:   # the next request will try again
            log.error("Upload log not ready yet: %s", _short(exc))
        try:
            user_store.init()
            log.info("Users ready (%s)", type(user_store).__name__)
        except Exception as exc:   # the next request will try again
            log.error("Users not ready yet: %s", _short(exc))

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        Path(settings.staging_dir).mkdir(parents=True, exist_ok=True)
        staging.cleanup()
        # Oracle (AWS) can be slow: connect in the background so the server starts right away.
        threading.Thread(target=init_log_store, daemon=True).start()
        yield

    app = FastAPI(title="Upload app backend", version="1.0", lifespan=lifespan)
    app.state.settings = settings
    app.state.log_store = log_store
    app.state.user_store = user_store
    app.state.mail_store = mail_store
    app.state.staging = staging
    app.state.sources = source_registry
    # read-only data catalog (also lists BRZ_ tables that dbt does not know yet)
    app.state.catalog = make_catalog(settings, env_file=ROOT / ".env", source_registry=source_registry)
    # new BRZ_ tables are registered as dbt sources (models\bronze\_auto_sources.yml)
    app.state.auto_sources = make_auto_sources(settings, source_registry)
    # business rules page: runs the preview SELECT of a new rule (read-only)
    app.state.rule_runner = make_rule_runner(settings, env_file=ROOT / ".env")

    @app.middleware("http")
    async def unexpected_errors(request: Request, call_next):
        # inside the CORS middleware, so the browser can read the {detail} of a 500 too
        try:
            return await call_next(request)
        except Exception as exc:
            log.exception("Unexpected error on %s %s", request.method, request.url.path)
            return JSONResponse({"detail": f"Unexpected server error: {_short(exc)}"}, status_code=500)

    @app.middleware("http")
    async def reject_huge_uploads(request: Request, call_next):
        # Refuse before reading the body; the endpoint checks the real size again while streaming.
        if request.url.path == "/api/uploads/check":
            try:
                length = int(request.headers.get("content-length", "0"))
            except ValueError:
                length = 0
            if length > settings.max_upload_bytes + 1024 * 1024:   # + room for the multipart framing
                return JSONResponse({"detail": too_big_message()}, status_code=413)
        return await call_next(request)

    # added last = outermost, so error responses (401/413/...) also carry the CORS headers
    app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_credentials=True,
                       allow_methods=["*"], allow_headers=["*"])

    def too_big_message() -> str:
        return f"File too big (max {settings.max_upload_bytes // (1024 * 1024)} MB)"

    # every API route starts with /api, so it can never clash with a page URL
    api = APIRouter(prefix="/api")

    # ------------------------------------------------------------ auth

    @api.post("/auth/login", response_model=User)
    def login(body: LoginRequest, response: Response):
        user = check_credentials(user_store, body.username, body.password)   # 401 / 403 / 503
        try:
            user_store.touch_login(user.username)
        except Exception as exc:   # not worth refusing the login for
            log.error("Could not save LAST_LOGIN for %s: %s", user.username, _short(exc))
        set_session_cookie(response, settings, make_token(settings, user))
        log.info("%s logged in", user.username)
        return user

    @api.post("/auth/logout", status_code=204)
    def logout():
        response = Response(status_code=204)
        clear_session_cookie(response, settings)
        return response

    @api.get("/auth/me", response_model=User)
    def me(user: User = Depends(current_user)):
        return user

    @api.post("/auth/change-password", status_code=204)
    def change_password(body: PasswordChange, user: User = Depends(current_user)):
        row = load_user(user_store, user.username)
        if row is None or not verify_password(body.current_password, row["password_hash"]):
            raise HTTPException(400, "The current password is wrong.")
        problem = password_problem(body.new_password)
        if problem:
            raise HTTPException(400, problem)
        try:
            user_store.set_password(user.username, hash_password(body.new_password))
        except Exception as exc:
            log.error("Changing the password failed: %s", _short(exc))
            raise HTTPException(503, DB_DOWN.format(_short(exc)))
        log.info("%s changed their password", user.username)
        return Response(status_code=204)

    # ------------------------------------------------------------ sources

    def all_sources(refresh: bool = False) -> list[dict]:
        try:
            return source_registry.sources(refresh=refresh)
        except SourcesUnavailable as exc:
            raise HTTPException(503, str(exc))

    def find_source(source_id: str) -> dict | None:
        try:
            return source_registry.get(source_id)
        except SourcesUnavailable as exc:
            raise HTTPException(503, str(exc))

    @api.get("/sources")
    def sources(refresh: bool = Query(False, description="true = read Oracle again, skip the cache"),
                user: User = Depends(current_user)):
        return [public_source(s) for s in all_sources(refresh)]

    @api.get("/sources/{source_id}/template")
    def source_template(source_id: str, user: User = Depends(current_user)):
        source = find_source(source_id)
        if source is None:
            raise HTTPException(404, f"Unknown source '{source_id}'")
        return Response(template_xlsx(source), media_type=XLSX_MEDIA_TYPE,
                        headers={"Content-Disposition": f'attachment; filename="{source["id"]}_template.xlsx"'})

    # ------------------------------------------------------------ check

    @api.post("/uploads/check")
    def check(source: str = Form(...), file: UploadFile = File(...),
              user: User = Depends(require_uploader)):
        source_def = find_source(source)
        if source_def is None:
            raise HTTPException(400, f"Unknown source '{source}'")
        staging.cleanup()
        original_name = Path((file.filename or "upload").replace("\\", "/")).name or "upload"
        try:
            check_id, staged, size = staging.new_check(file.file, original_name)
        except TooBig:
            raise HTTPException(413, too_big_message())

        file_hash = file_sha256(staged)   # stored in UPLOAD_LOG.FILE_HASH
        result = validators.validate(source_def, staged)

        # duplicate_of stays in the answer for API compatibility, but a file that was uploaded
        # before is no longer flagged: the pipeline simply reloads it.
        body = {"check_id": check_id, "source": source, "file_name": original_name, "size_bytes": size,
                "status": result["status"], "errors": result["errors"], "warnings": result["warnings"],
                "columns": result["columns"], "summary": result["summary"], "duplicate_of": None}
        meta = {"check_id": check_id, "source": source, "file_name": original_name,
                "ext": staged.suffix, "size_bytes": size, "file_hash": file_hash,
                "status": result["status"], "row_count": result["summary"]["rows"],
                "checked_by": user.username, "created_at": time.time(), "result": body}

        if result["status"] == "REFUSED":
            # the refused file is not kept on disk: UPLOAD_LOG (STATUS=REFUSED, RESULT_JSON) is the record
            staged.unlink(missing_ok=True)
            try:
                log_store.add(source=source, original_name=original_name,
                              stored_name=None, archived_as=None,
                              uploaded_by=user.username, row_count=result["summary"]["rows"],
                              status="REFUSED", file_hash=file_hash,
                              result_json=json.dumps(body, ensure_ascii=False))
            except Exception as exc:
                log.error("Could not log the refused file %s: %s", original_name, _short(exc))
        staging.save_meta(check_id, meta)   # a refused check keeps only this, so Send can say why
        return body

    # ------------------------------------------------------------ send

    @api.post("/uploads/{check_id}/send")
    def send(check_id: str, user: User = Depends(require_uploader)):
        meta = staging.load_meta(check_id)
        if meta is None:
            raise HTTPException(404, "This check has expired. Please check the file again.")
        if meta["status"] == "REFUSED":
            raise HTTPException(400, "This file was refused by the check and cannot be sent. "
                                     "Fix the errors and check it again.")
        staged = staging.file_path(meta)
        if not staged.exists():
            raise HTTPException(404, "This check has expired. Please check the file again.")

        with send_lock:
            target, archived_as = plan_send(settings, meta["source"])
            # Log first: if the database is down nothing has changed and the user can simply retry.
            try:
                log_id = log_store.add(
                    source=meta["source"], original_name=meta["file_name"], stored_name=target.name,
                    archived_as=archived_as, uploaded_by=user.username, row_count=meta["row_count"],
                    status=meta["status"], file_hash=meta["file_hash"],
                    result_json=json.dumps(meta["result"], ensure_ascii=False))
            except Exception as exc:
                log.error("Upload log write failed: %s", _short(exc))
                raise HTTPException(503, DB_DOWN.format(_short(exc)) + " The file was NOT sent.")
            do_send(settings, staged, target, archived_as)
        staging.delete(check_id)
        log.info("%s sent %s -> %s (archived: %s, log id %s)", user.username, meta["file_name"],
                 target, archived_as, log_id)
        return {"stored_name": target.name, "stored_path": str(target.resolve()),
                "archived_as": archived_as, "log_id": log_id}

    # ------------------------------------------------------------ log

    @api.get("/uploads/log")
    def upload_log(limit: int = Query(50, ge=1, le=1000), user: User = Depends(current_user)):
        try:
            return log_store.recent(limit)
        except Exception as exc:
            log.error("Reading the upload log failed: %s", _short(exc))
            raise HTTPException(503, DB_DOWN.format(_short(exc)))

    # ------------------------------------------------------------ data catalog (read-only)

    api.include_router(catalog_router)
    api.include_router(rules_router)

    # ------------------------------------------------------------ users (admins only)

    api.include_router(admin_router)

    # ------------------------------------------------------------ mail notifications (admins only)

    api.include_router(mail_router)

    @api.api_route("/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
                   include_in_schema=False)
    def api_not_found(path: str):
        # an unknown /api/... URL gets a JSON 404, not the web page's 404 page
        raise HTTPException(404, "Not Found")

    app.include_router(api)

    # ------------------------------------------------------------ web page (after the API routes)

    ui_dir = Path(settings.ui_dir)
    if (ui_dir / "index.html").is_file():
        @app.get("/", include_in_schema=False)
        def home():
            # the exported / only redirects with JavaScript; do it here right away
            return RedirectResponse("/upload/")

        # html=True: /upload/ serves upload/index.html, /upload redirects to /upload/,
        # unknown paths get the exported 404.html
        app.mount("/", StaticFiles(directory=ui_dir, html=True), name="ui")
    else:
        log.warning("Web page not built yet (%s missing) - run `npm run build` in "
                    "upload_app\\frontend, or start with upload_app\\start_app.ps1.", ui_dir)

        @app.get("/", include_in_schema=False)
        def ui_missing():
            return HTMLResponse(
                "<h1>Upload app</h1><p>The web page is not built yet. "
                "Run <code>npm run build</code> in <code>upload_app\\frontend</code> "
                "(or start with <code>upload_app\\start_app.ps1 -Build</code>) "
                "and restart the server.</p><p>The API is running at <code>/api</code>.</p>")

    return app


app = create_app()
