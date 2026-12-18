import json
from pathlib import Path
from typing import Any, Dict, Optional, Union

from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse

from backend_core.schemas import (
    AdminOverrideRequest,
    AdminOverrideResponse,
    GenericStatusResponse,
    HealthResponse,
    PublicationStateResponse,
    PublishResponse,
)
from backend_core.services.admin_service import (
    publish_public_snapshot,
    save_drainage_override,
)
from backend_core.legacy_core import load_admin_history_state
from backend_core.drainage_logic import load_admin_overrides_state
from backend_core.services.auth_service import (
    get_admin_access_state,
    is_same_origin_admin_referer,
    validate_basic_auth,
)
from backend_core.services.prediction_service import (
    get_admin_live_preview_payload,
    get_geojson_payload,
    get_live_prediction_payload,
    get_public_prediction_payload,
)
from backend_core.services.prediction_history_service import (
    get_public_district_prediction_history,
    get_prediction_run_by_id,
    get_prediction_run_history,
)
from backend_core.services.publication_service import get_publication_summary
from backend_core.services.refresh_service import (
    get_admin_refresh_status as get_admin_refresh_status_payload,
    queue_admin_refresh,
    run_admin_refresh_job,
)
from backend_core.services.runtime_service import (
    get_application_name,
    get_cors_origins,
    get_runtime_health_payload,
)


app = FastAPI(
    title=f"{get_application_name()} FastAPI",
    version="0.1.0",
    description="FastAPI backend FloodGIS yang memakai service layer bersama di atas logika inti backend.",
)

ROOT = Path(__file__).resolve().parent.parent
BUNDLED_PUBLIC_PREDICTIONS_PATH = ROOT / "frontend-public" / "data" / "east-jakarta-predictions.json"
TEMPLATE_PREDICTIONS_PATH = ROOT / "data" / "east-jakarta-template.json"


def get_static_cache_headers(asset_path: str) -> Dict[str, str]:
    normalized_path = asset_path.strip().lstrip("/").lower()
    suffix = Path(normalized_path).suffix

    if normalized_path in {"index.html", "admin.html", "data/east-jakarta-predictions.json"}:
        return {"Cache-Control": "no-cache"}
    if suffix == ".geojson":
        return {"Cache-Control": "public, max-age=86400"}
    if suffix in {".png", ".jpg", ".jpeg", ".webp", ".svg", ".ico", ".woff", ".woff2"}:
        return {"Cache-Control": "public, max-age=604800"}
    if normalized_path.startswith("react-assets/") or suffix in {".js", ".css"}:
        return {"Cache-Control": "public, max-age=300, must-revalidate"}
    return {"Cache-Control": "no-cache"}


app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=5)

allowed_origins = get_cors_origins()
if allowed_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins if "*" not in allowed_origins else ["*"],
        allow_credentials="*" not in allowed_origins,
        allow_methods=["*"],
        allow_headers=["*"],
    )


def enforce_admin_api_access(
    authorization: Optional[str] = Header(default=None),
    referer: Optional[str] = Header(default=None),
    host: Optional[str] = Header(default=None),
) -> None:
    access_state = get_admin_access_state()

    if access_state["isLocked"]:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "API admin dinonaktifkan sampai proteksi admin dikonfigurasi. "
                "Atur ADMIN_USERNAME dan ADMIN_PASSWORD di environment deployment."
            ),
        )

    if not access_state["isConfigured"]:
        return

    if validate_basic_auth(authorization):
        return

    if is_same_origin_admin_referer(referer, host):
        return

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Autentikasi admin diperlukan untuk mengakses API admin.",
        headers={"WWW-Authenticate": 'Basic realm="FloodGIS Admin"'},
    )


def build_admin_html_response(authorization: Optional[str]) -> Union[FileResponse, PlainTextResponse]:
    access_state = get_admin_access_state()

    if access_state["isLocked"]:
        return PlainTextResponse(
            (
                "Halaman admin dinonaktifkan sampai proteksi admin dikonfigurasi. "
                "Atur ADMIN_USERNAME dan ADMIN_PASSWORD di environment deployment."
            ),
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        )

    if access_state["isConfigured"] and not validate_basic_auth(authorization):
        return PlainTextResponse(
            "Autentikasi admin diperlukan untuk membuka halaman ini.\n",
            status_code=status.HTTP_401_UNAUTHORIZED,
            headers={"WWW-Authenticate": 'Basic realm="FloodGIS Admin"'},
        )

    return FileResponse(ROOT / "admin.html", headers=get_static_cache_headers("admin.html"))


def _serialize_admin_overrides_for_client() -> Dict[str, Dict[str, Any]]:
    try:
        overrides_state = load_admin_overrides_state()
    except Exception:
        return {}

    return {
        entry.get("districtName"): {
            "districtName": entry.get("districtName"),
            "drainageCondition": entry.get("drainageCondition"),
            "updatedAt": entry.get("updatedAt"),
        }
        for entry in overrides_state.get("districts", {}).values()
        if entry.get("districtName")
    }


def _safe_load_json_file(path: Path) -> Optional[Dict[str, Any]]:
    try:
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    return None


def _build_minimal_admin_payload() -> Dict[str, Any]:
    bundled_payload = _safe_load_json_file(BUNDLED_PUBLIC_PREDICTIONS_PATH)
    if isinstance(bundled_payload, dict):
        bundled_payload.setdefault("meta", {})
        return bundled_payload

    template_payload = _safe_load_json_file(TEMPLATE_PREDICTIONS_PATH)
    if isinstance(template_payload, dict):
        template_payload.setdefault("meta", {})
        template_payload.setdefault("forecastDays", [])
        template_payload.setdefault("districts", [])
        return template_payload

    return {
        "meta": {
            "appName": get_application_name(),
            "adminPreviewMode": "minimal_fallback",
            "publicPayloadSourceLabel": "Fallback minimal admin",
        },
        "forecastDays": [],
        "districts": [],
    }


def _build_admin_snapshot_fallback_response(error: Exception) -> Dict[str, Any]:
    try:
        payload = get_public_prediction_payload()
    except Exception:
        payload = _build_minimal_admin_payload()

    payload.setdefault("meta", {})
    payload["meta"]["adminPreviewMode"] = "public_snapshot_fallback"
    payload["meta"]["adminPreviewError"] = str(error)
    payload["meta"]["publicPayloadSourceLabel"] = (
        payload["meta"].get("publicPayloadSourceLabel") or "Snapshot publik fallback admin"
    )

    try:
        history_entries = load_admin_history_state().get("entries", [])
    except Exception:
        history_entries = []

    try:
        publication = get_publication_summary(payload)
    except Exception:
        publication = {
            "hasPublishedSnapshot": False,
            "publishedAt": payload.get("meta", {}).get("publishedAt"),
            "payloadUpdatedAt": payload.get("meta", {}).get("updatedAt"),
            "publishedDistrictCount": len(payload.get("districts", [])),
            "sourceLabel": payload.get("meta", {}).get("publicPayloadSourceLabel") or "Fallback admin",
            "generatedFromLiveAt": payload.get("meta", {}).get("updatedAt"),
        }

    return {
        "status": "ok",
        "payload": payload,
        "overrides": _serialize_admin_overrides_for_client(),
        "publication": publication,
        "history": history_entries,
    }


@app.exception_handler(HTTPException)
async def http_exception_handler(_: Any, exc: HTTPException) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "status": "error",
            "message": exc.detail,
        },
        headers=exc.headers or None,
    )


@app.get("/api/health", response_model=HealthResponse)
def health() -> HealthResponse:
    return HealthResponse(**get_runtime_health_payload())


@app.get("/api/predictions")
def get_predictions() -> Dict[str, Any]:
    return get_public_prediction_payload()


@app.get("/api/predictions/live")
def get_live_predictions() -> Dict[str, Any]:
    return get_live_prediction_payload()


@app.get("/api/geojson")
def get_geojson(response: Response) -> Dict[str, Any]:
    response.headers["Cache-Control"] = "public, max-age=86400"
    return get_geojson_payload()


@app.get("/api/admin/publication", response_model=PublicationStateResponse, dependencies=[Depends(enforce_admin_api_access)])
def get_admin_publication_state() -> PublicationStateResponse:
    summary = get_publication_summary()
    return PublicationStateResponse(**summary)


@app.get("/api/admin/predictions/live", dependencies=[Depends(enforce_admin_api_access)])
def get_admin_live_predictions() -> Dict[str, Any]:
    try:
        return get_admin_live_preview_payload()
    except Exception as error:  # pragma: no cover - deploy/runtime defensive fallback
        try:
            return _build_admin_snapshot_fallback_response(error)
        except Exception as fallback_error:  # pragma: no cover - last defensive branch
            payload = _build_minimal_admin_payload()
            payload.setdefault("meta", {})
            payload["meta"]["adminPreviewMode"] = "minimal_fallback"
            payload["meta"]["adminPreviewError"] = str(error)
            payload["meta"]["adminPreviewFallbackError"] = str(fallback_error)
            return {
                "status": "ok",
                "payload": payload,
                "overrides": {},
                "publication": {
                    "hasPublishedSnapshot": False,
                    "publishedAt": payload.get("meta", {}).get("publishedAt"),
                    "payloadUpdatedAt": payload.get("meta", {}).get("updatedAt"),
                    "publishedDistrictCount": len(payload.get("districts", [])),
                    "sourceLabel": payload.get("meta", {}).get("publicPayloadSourceLabel") or "Fallback admin",
                    "generatedFromLiveAt": payload.get("meta", {}).get("updatedAt"),
                },
                "history": [],
            }


@app.get("/api/admin/prediction-runs", dependencies=[Depends(enforce_admin_api_access)])
def get_admin_prediction_runs(limit: int = 20) -> Dict[str, Any]:
    return get_prediction_run_history(limit=limit)


@app.get("/api/admin/prediction-runs/{run_id}", dependencies=[Depends(enforce_admin_api_access)])
def get_admin_prediction_run_detail(run_id: int) -> Dict[str, Any]:
    run_detail = get_prediction_run_by_id(run_id)
    if run_detail is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Run prediksi tidak ditemukan.",
        )
    return run_detail


@app.get("/api/predictions/history/{district_name}")
def get_public_prediction_history(district_name: str, limit: int = 3) -> Dict[str, Any]:
    return get_public_district_prediction_history(district_name=district_name, limit=limit)


@app.post(
    "/api/admin/overrides",
    response_model=AdminOverrideResponse,
    dependencies=[Depends(enforce_admin_api_access)],
)
def save_admin_override(payload: AdminOverrideRequest) -> AdminOverrideResponse:
    try:
        result = save_drainage_override(
            district_name=payload.districtName,
            drainage_condition=payload.drainageCondition,
        )
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(error)) from error
    except OSError as error:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Gagal menyimpan draft admin ke file override. {error}",
        ) from error

    return AdminOverrideResponse(**result)


@app.post(
    "/api/admin/refresh",
    response_model=GenericStatusResponse,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(enforce_admin_api_access)],
)
def refresh_admin_predictions(background_tasks: BackgroundTasks) -> GenericStatusResponse:
    result = queue_admin_refresh(trigger="admin_manual_refresh")
    if not result.get("alreadyRunning"):
        background_tasks.add_task(run_admin_refresh_job, "admin_manual_refresh")

    return GenericStatusResponse(
        status=result.get("status", "queued"),
        message=result.get("message", "Refresh backend masuk antrean."),
    )


@app.get(
    "/api/admin/refresh/status",
    response_model=GenericStatusResponse,
    dependencies=[Depends(enforce_admin_api_access)],
)
def get_admin_refresh_status() -> GenericStatusResponse:
    result = get_admin_refresh_status_payload()
    return GenericStatusResponse(**result)


@app.post(
    "/api/admin/publish",
    response_model=PublishResponse,
    dependencies=[Depends(enforce_admin_api_access)],
)
def publish_admin_predictions() -> PublishResponse:
    try:
        published_payload = publish_public_snapshot()
    except Exception as error:  # pragma: no cover - defensive response
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Snapshot publik gagal dipublish dari panel admin. {error}",
        ) from error

    return PublishResponse(
        status="ok",
        message=(
            "Snapshot publik berhasil dipublish dari panel admin. "
            f"{published_payload.get('meta', {}).get('adminOverrideCount', 0)} override drainase aktif ikut diterapkan."
        ),
        publishedAt=published_payload.get("meta", {}).get("publishedAt"),
    )


@app.get("/", include_in_schema=False, response_model=None)
def serve_root() -> FileResponse:
    return FileResponse(ROOT / "index.html", headers=get_static_cache_headers("index.html"))


@app.get("/admin.html", include_in_schema=False, response_model=None)
def serve_admin_page(authorization: Optional[str] = Header(default=None)) -> Union[FileResponse, PlainTextResponse]:
    return build_admin_html_response(authorization)


@app.get("/{asset_path:path}", include_in_schema=False, response_model=None)
def serve_static_asset(asset_path: str, authorization: Optional[str] = Header(default=None)) -> FileResponse:
    normalized_path = asset_path.strip().lstrip("/")
    candidate_path = (ROOT / normalized_path).resolve()

    try:
        candidate_path.relative_to(ROOT)
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File tidak ditemukan.") from error

    if normalized_path == "admin.html":
        response = build_admin_html_response(authorization)
        if isinstance(response, FileResponse):
            return response
        raise HTTPException(
            status_code=response.status_code,
            detail=response.body.decode("utf-8") if isinstance(response.body, bytes) else str(response.body),
            headers=dict(response.headers),
        )

    if not candidate_path.exists() or not candidate_path.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File tidak ditemukan.")

    return FileResponse(candidate_path, headers=get_static_cache_headers(normalized_path))
