import asyncio
import logging
import sqlite3
import time
from collections import deque
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4, uuid5
from zipfile import BadZipFile

import psutil
from fastapi import FastAPI, Query, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse, JSONResponse
from pydantic import AwareDatetime, BaseModel, Field, ValidationError
from starlette.exceptions import HTTPException
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.staticfiles import StaticFiles

from sentinelfusion.browser_activity import BrowserActivity, SiteUpdate
from sentinelfusion.core.config import Settings, load_settings
from sentinelfusion.domain import (
    FlowObservation,
    InterfaceSample,
    Mode,
    PersonCount,
    SensorStatus,
    Snapshot,
)
from sentinelfusion.ml.quality import evaluation_counts
from sentinelfusion.ml.registry import MODEL_ID, list_models, load_model
from sentinelfusion.ml.replay import held_out_flows
from sentinelfusion.network.windows import adapter_info
from sentinelfusion.runtime import CameraLease, Runtime
from sentinelfusion.vision import MAX_FRAME_BYTES, load_rgb

logger = logging.getLogger(__name__)
SESSION_COOKIE = "sentinelfusion_session"
MAX_REPLAY = 64
EventKind = Literal[
    "interface_sample",
    "flow_observation",
    "intrusion_prediction",
    "person_count",
    "sensor_status",
    "service_observation",
    "watched_app",
    "alert",
]


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"


class ComponentStates(BaseModel):
    network_sensor: str
    vision: str
    remote_notifications: Literal["disabled", "enabled"] = "disabled"
    telemetry_export: Literal["disabled"] = "disabled"


class ReadinessResponse(BaseModel):
    status: Literal["ready", "not_ready"]
    profile: Literal["local", "container"]
    components: ComponentStates


class ErrorCode(StrEnum):
    NOT_FOUND = "not_found"
    METHOD_NOT_ALLOWED = "method_not_allowed"
    REQUEST_REJECTED = "request_rejected"
    INTERNAL_ERROR = "internal_error"


class ErrorBody(BaseModel):
    code: ErrorCode
    message: str


class PairRequest(BaseModel):
    code: Annotated[str, Field(min_length=20, max_length=96)]


class ModelRequest(BaseModel):
    model_id: Annotated[str, Field(min_length=1, max_length=48)]


class WindowsSample(BaseModel):
    event_id: UUID
    observed_at: AwareDatetime
    sample: InterfaceSample


class WindowsMonitorRequest(BaseModel):
    interface: Annotated[str, Field(min_length=1, max_length=128)]
    flows: bool = False


class WatchRequest(BaseModel):
    process: Annotated[str, Field(min_length=1, max_length=260)]
    watching: bool


class ReplayItem(BaseModel):
    at: AwareDatetime
    payload: Annotated[InterfaceSample | FlowObservation | PersonCount, Field(discriminator="kind")]


class ReplayRequest(BaseModel):
    run_id: UUID
    events: Annotated[list[ReplayItem], Field(min_length=1, max_length=MAX_REPLAY)]


async def bounded_body(request: Request, limit: int) -> bytes:
    size = 0
    chunks = bytearray()
    try:
        async with asyncio.timeout(3):
            async for chunk in request.stream():
                size += len(chunk)
                if size > limit:
                    raise HTTPException(413, "Request exceeds the accepted byte limit")
                chunks.extend(chunk)
    except TimeoutError:
        raise HTTPException(408, "Local request upload timed out") from None
    return bytes(chunks)


async def read_json[T: BaseModel](request: Request, schema: type[T], limit: int = 4096) -> T:
    try:
        return schema.model_validate_json(await bounded_body(request, limit))
    except ValidationError:
        raise HTTPException(422, "Invalid request payload") from None


def checks_origin(origin: str | None, host: str | None) -> bool:
    return host is not None and origin == f"http://{host}"


def require_origin(request: Request) -> None:
    if not checks_origin(request.headers.get("origin"), request.headers.get("host")):
        raise HTTPException(403, "Local browser origin required")


def cursor_number(value: str) -> int:
    if not value.isascii() or not value.isdecimal() or len(value) > 19:
        raise HTTPException(422, "Invalid event cursor")
    cursor = int(value)
    if cursor >= 2**63:
        raise HTTPException(422, "Invalid event cursor")
    return cursor


def create_app(settings: Settings | None = None) -> FastAPI:
    active_settings = settings if settings is not None else load_settings()
    runtime: Runtime | None = None
    pair_attempts: deque[float] = deque()
    ingest_attempts: deque[float] = deque()
    archive_attempts: deque[float] = deque()
    chrome_attempts: deque[float] = deque()
    adapter_attempts: deque[float] = deque()
    simulation_attempts: deque[float] = deque()
    browser_activity = BrowserActivity()

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        nonlocal runtime
        runtime = Runtime(active_settings)
        try:
            await runtime.start()
            logger.info("SentinelFusion local runtime ready")
            yield
        finally:
            browser_activity.clear()
            await runtime.close()
            runtime = None

    app = FastAPI(
        title="SentinelFusion",
        version="0.1.0",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.add_middleware(
        TrustedHostMiddleware,
        allowed_hosts=["localhost", "127.0.0.1"],
        www_redirect=False,
    )

    def service() -> Runtime:
        if runtime is None:
            raise HTTPException(503, "Runtime unavailable")
        return runtime

    async def operator(request: Request) -> tuple[Runtime, str]:
        rt = service()
        value = request.cookies.get(SESSION_COOKIE, "")
        if not await asyncio.to_thread(rt.store.allows, value, "operator"):
            raise HTTPException(401, "Pair this browser to view local events")
        return rt, value

    def rate_limit(attempts: deque[float], maximum: int, period: float) -> None:
        now = time.monotonic()
        while attempts and now - attempts[0] >= period:
            attempts.popleft()
        if len(attempts) >= maximum:
            raise HTTPException(429, "Local request limit reached")
        attempts.append(now)

    @app.middleware("http")
    async def security_headers(request: Request, call_next: Any) -> Response:
        result: Response = await call_next(request)
        result.headers["X-Content-Type-Options"] = "nosniff"
        result.headers["Referrer-Policy"] = "no-referrer"
        result.headers["X-Frame-Options"] = "DENY"
        result.headers["Permissions-Policy"] = "camera=(self), microphone=(), geolocation=()"
        result.headers["Content-Security-Policy"] = (
            "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' blob: data:; "
            "connect-src 'self' ws://127.0.0.1:* ws://localhost:*; media-src 'self' blob:; "
            "base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
        )
        if request.url.path.startswith("/api/"):
            result.headers["Cache-Control"] = "no-store"
        return result

    @app.exception_handler(HTTPException)
    async def api_error(_request: Request, error: HTTPException) -> JSONResponse:
        code, message = {
            404: (ErrorCode.NOT_FOUND, "Resource not found"),
            405: (ErrorCode.METHOD_NOT_ALLOWED, "Method not allowed"),
        }.get(error.status_code, (ErrorCode.REQUEST_REJECTED, str(error.detail)))
        return JSONResponse(
            ErrorBody(code=code, message=message).model_dump(mode="json"),
            status_code=error.status_code,
            headers=error.headers,
        )

    @app.exception_handler(Exception)
    async def unexpected_error(_request: Request, _error: Exception) -> JSONResponse:
        logger.error("Unexpected API error")
        return JSONResponse(
            ErrorBody(code=ErrorCode.INTERNAL_ERROR, message="Internal service error").model_dump(
                mode="json"
            ),
            status_code=500,
        )

    @app.get("/api/v1/health")
    async def health() -> HealthResponse:
        return HealthResponse()

    @app.get("/api/v1/readiness", responses={503: {"model": ReadinessResponse}})
    async def readiness(response: Response) -> ReadinessResponse:
        network = (
            runtime.component("network", active_settings.network_sensor_enabled)
            if runtime
            else "disabled"
        )
        vision = (
            ("ready" if runtime and runtime.detector else "unavailable")
            if active_settings.vision_enabled
            else "disabled"
        )
        ready = (
            runtime is not None
            and runtime.storage_ok
            and runtime.worker is not None
            and not runtime.worker.done()
            and network in ("ready", "disabled")
            and vision in ("ready", "disabled")
        )
        if runtime and runtime.windows_interface:
            ready = bool(ready and runtime and runtime.component("windows", True) == "ready")
        if active_settings.flow_capture_enabled or (runtime and runtime.windows_flows):
            ready = bool(ready and runtime and runtime.component("flows", True) == "ready")
        if active_settings.network_model_id and runtime and runtime.model is None:
            ready = False
        if not ready:
            response.status_code = 503
        return ReadinessResponse(
            status="ready" if ready else "not_ready",
            profile=active_settings.app_profile,
            components=ComponentStates(
                network_sensor=network,
                vision=vision,
                remote_notifications="enabled" if runtime and runtime.phone.enabled else "disabled",
            ),
        )

    @app.post("/api/v1/session")
    async def pair(request: Request, response: Response) -> dict[str, bool]:
        require_origin(request)
        rate_limit(pair_attempts, 12, 60)
        body = await read_json(request, PairRequest, 1024)
        token = await asyncio.to_thread(service().store.redeem, body.code)
        if token is None:
            raise HTTPException(401, "Pairing code is expired or invalid")
        response.set_cookie(SESSION_COOKIE, token, httponly=True, samesite="strict", max_age=28_800)
        return {"paired": True}

    @app.delete("/api/v1/session")
    async def logout(request: Request, response: Response) -> dict[str, bool]:
        require_origin(request)
        rt, token = await operator(request)
        await asyncio.to_thread(rt.store.revoke, token)
        if rt.camera and rt.camera.owner == token:
            rt.camera = None
        if browser_activity.owner == token:
            browser_activity.clear()
        async with rt.session_lock:
            if rt.windows_owner == token:
                await rt.set_windows_monitor("")
        response.delete_cookie(SESSION_COOKIE)
        return {"paired": False}

    @app.get("/api/v1/state")
    async def state(request: Request) -> dict[str, Any]:
        rt, token = await operator(request)
        memory = psutil.virtual_memory()
        detector = rt.detector
        gpu = None
        if detector and detector.device == "cuda":
            import torch

            gpu = {
                "allocated_bytes": torch.cuda.memory_allocated(),
                "reserved_bytes": torch.cuda.memory_reserved(),
            }
        return {
            "network": rt.component("network", active_settings.network_sensor_enabled),
            "flows": rt.component(
                "flows",
                active_settings.flow_capture_enabled or rt.windows_flows,
            ),
            "flow_reason": rt.health["flows"].reason if "flows" in rt.health else None,
            "windows": rt.component(
                "windows",
                active_settings.windows_ingest_enabled or bool(rt.windows_interface),
            ),
            "windows_interface": rt.windows_interface,
            "windows_controls": active_settings.app_profile == "local",
            "windows_flow_choice": not active_settings.flow_capture_enabled,
            "vision": ("ready" if detector else "unavailable")
            if active_settings.vision_enabled
            else "disabled",
            "vision_model": detector.model_id if detector else None,
            "vision_device": detector.device if detector else None,
            "camera_session_id": rt.current_camera_id()
            if rt.camera and rt.camera.owner == token
            else None,
            "network_model": rt.model.manifest.model_id if rt.model else None,
            "correlation": "ready"
            if rt.model
            and rt.current_camera_id()
            and rt.component(
                "flows",
                active_settings.flow_capture_enabled or rt.windows_flows,
            )
            == "ready"
            else "unavailable",
            "storage": "ready" if rt.storage_ok else "unavailable",
            "journal": rt.store.journal,
            "queue": {
                "pending": rt.queue.qsize(),
                "capacity": rt.queue.maxsize,
                "dropped": rt.dropped,
            },
            "cpu_percent": psutil.cpu_percent(),
            "memory": {"used_bytes": memory.total - memory.available, "total_bytes": memory.total},
            "gpu": gpu,
            "internet": "not_probed",
            "browser": browser_activity.snapshot(),
            "freshness_s": rt.policy.freshness_s,
        }

    async def adapter_names() -> list[str]:
        if active_settings.app_profile != "local":
            raise HTTPException(409, "Windows adapter controls require the local WSL runtime")
        rate_limit(adapter_attempts, 12, 30)
        try:
            return (await adapter_info("list")).splitlines()
        except OSError, TimeoutError, ValueError:
            raise HTTPException(503, "Windows adapters are unavailable through WSL") from None

    @app.get("/api/v1/windows/interfaces")
    async def list_windows_interfaces(request: Request) -> dict[str, list[str]]:
        await operator(request)
        return {"interfaces": await adapter_names()}

    @app.get("/api/v1/windows/traffic")
    async def windows_traffic(request: Request) -> dict[str, Any]:
        rt, _ = await operator(request)
        return {
            "interface": rt.windows_interface,
            "capture": rt.component("flows", rt.windows_flows),
            "reason": rt.health["flows"].reason
            if rt.windows_flows and "flows" in rt.health
            else None,
            **rt.traffic.snapshot(),
        }

    @app.post("/api/v1/alerts/simulate")
    async def simulate(request: Request) -> dict[str, Any]:
        require_origin(request)
        rt, _ = await operator(request)
        rate_limit(simulation_attempts, 6, 60)
        return (await rt.simulate_service_alert()).model_dump(mode="json")

    @app.put("/api/v1/windows/watch")
    async def watch_process(request: Request) -> dict[str, bool]:
        require_origin(request)
        rt, _ = await operator(request)
        body = await read_json(request, WatchRequest, 2048)
        try:
            rt.traffic.watch_app(body.process, body.watching)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from None
        return {"watching": body.watching}

    @app.get("/api/v1/phone")
    async def phone_status(request: Request) -> dict[str, Any]:
        rt, _ = await operator(request)
        return rt.phone.status()

    @app.post("/api/v1/phone/{action}")
    async def phone_action(
        action: Literal["prepare", "enable", "disable", "test"], request: Request
    ) -> dict[str, Any]:
        require_origin(request)
        rt, _ = await operator(request)
        if action == "test":
            if not rt.phone.dispatch(test=True):
                raise HTTPException(
                    409, "Enable phone alerts first and allow ten seconds between test messages"
                )
        else:
            try:
                rt.phone.configure(action)
            except ValueError:
                raise HTTPException(409, "Create a phone topic first") from None
        return rt.phone.status()

    @app.put("/api/v1/windows/monitor")
    async def start_windows_monitor(request: Request) -> dict[str, bool]:
        require_origin(request)
        rt, owner = await operator(request)
        body = await read_json(request, WindowsMonitorRequest, 1024)
        async with rt.session_lock:
            if rt.windows_interface:
                raise HTTPException(409, "Stop the current Windows monitor before starting another")
            if body.flows and active_settings.flow_capture_enabled:
                raise HTTPException(409, "WSL flow capture is already configured")
            if body.interface not in await adapter_names():
                raise HTTPException(422, "Select an available Windows adapter")
            if not await asyncio.to_thread(rt.store.allows, owner, "operator"):
                raise HTTPException(401, "Pair this browser again")
            await rt.set_windows_monitor(body.interface, body.flows, owner)
        return {"started": True}

    @app.delete("/api/v1/windows/monitor")
    async def stop_windows_monitor(request: Request) -> dict[str, bool]:
        require_origin(request)
        rt, _ = await operator(request)
        async with rt.session_lock:
            await rt.set_windows_monitor("")
        return {"stopped": True}

    @app.post("/api/v1/chrome/token")
    async def issue_chrome_token(request: Request) -> dict[str, str]:
        require_origin(request)
        _, owner = await operator(request)
        return {"token": browser_activity.pair(owner)}

    @app.delete("/api/v1/chrome/token")
    async def revoke_chrome(request: Request) -> dict[str, bool]:
        require_origin(request)
        await operator(request)
        browser_activity.clear()
        return {"stopped": True}

    @app.post("/api/v1/ingest/chrome")
    async def report_chrome(request: Request) -> dict[str, bool]:
        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not browser_activity.accepts(token):
            raise HTTPException(401, "Pair the browser extension again")
        rate_limit(chrome_attempts, 50, 10)
        data = await read_json(request, SiteUpdate, 512)
        if not browser_activity.accepts(token):
            raise HTTPException(401, "Browser sharing session has ended")
        browser_activity.update(data)
        return {"accepted": True}

    @app.get("/api/v1/events")
    async def events(
        request: Request,
        mode: Mode = "live",
        cursor: str | None = None,
        limit: Annotated[int, Query(ge=1, le=500)] = 100,
        kind: EventKind | None = None,
        since: AwareDatetime | None = None,
        until: AwareDatetime | None = None,
    ) -> Snapshot:
        rt, _ = await operator(request)
        if since and until and since > until:
            raise HTTPException(422, "Invalid observation time range")
        return await asyncio.to_thread(
            rt.store.page,
            mode,
            cursor_number(cursor) if cursor is not None else None,
            limit,
            kind,
            since,
            until,
        )

    @app.get("/api/v1/alerts")
    async def alerts(
        request: Request,
        mode: Mode = "live",
        cursor: str | None = None,
        limit: Annotated[int, Query(ge=1, le=500)] = 100,
    ) -> Snapshot:
        rt, _ = await operator(request)
        return await asyncio.to_thread(
            rt.store.page,
            mode,
            cursor_number(cursor) if cursor is not None else None,
            limit,
            "alert",
        )

    @app.get("/api/v1/models")
    async def models(request: Request) -> dict[str, Any]:
        rt, _ = await operator(request)
        available = await asyncio.to_thread(list_models, rt.models)
        return {
            "selected": rt.model.manifest.model_id if rt.model else None,
            "allow_experimental": active_settings.allow_experimental_network_model,
            "network": available,
            "archive_counts": await asyncio.to_thread(
                evaluation_counts, active_settings.state_dir, available
            ),
            "vision": rt.detector.model_id if rt.detector else None,
        }

    @app.put("/api/v1/models/network")
    async def select_network(request: Request) -> dict[str, str]:
        require_origin(request)
        rt, _ = await operator(request)
        body = await read_json(request, ModelRequest, 1024)
        if not MODEL_ID.fullmatch(body.model_id):
            raise HTTPException(422, "Invalid model ID")
        try:
            async with rt.session_lock:
                model = await rt.select_model(body.model_id)
        except OSError, ValueError, KeyError, RuntimeError, TypeError:
            raise HTTPException(409, "Model unavailable, experimental or incompatible") from None
        return {"selected": model.manifest.model_id}

    @app.post("/api/v1/ingest/windows", status_code=202)
    async def windows(request: Request) -> dict[str, bool]:
        rt = service()
        if not active_settings.windows_ingest_enabled:
            raise HTTPException(503, "Windows ingest is disabled")
        token = request.headers.get("authorization", "").removeprefix("Bearer ")
        if not await asyncio.to_thread(rt.store.allows, token, "sensor"):
            raise HTTPException(401, "Invalid sensor credential")
        rate_limit(ingest_attempts, 30, 10)
        body = await read_json(request, WindowsSample, 4096)
        if not -1 <= (datetime.now(UTC) - body.observed_at).total_seconds() <= 60:
            raise HTTPException(422, "Counter observation timestamp is outside the accepted window")
        if not rt.emit("windows-sensor", body.sample, body.observed_at, key=body.event_id):
            raise HTTPException(429, "Event queue full")
        if rt.component("windows", True) != "ready":
            rt.emit(
                "windows-sensor",
                SensorStatus(
                    component="windows",
                    state="ready",
                    reason="authenticated_counters",
                ),
                datetime.now(UTC),
            )
        return {"accepted": True}

    @app.post("/api/v1/replay", status_code=202)
    async def replay(request: Request) -> dict[str, int]:
        require_origin(request)
        rt, _ = await operator(request)
        batch = await read_json(request, ReplayRequest, 64 * 1024)
        if rt.queue.qsize() + len(batch.events) > rt.queue.maxsize:
            raise HTTPException(429, "Replay batch exceeds available queue capacity")
        for position, entry in enumerate(sorted(batch.events, key=lambda item: item.at)):
            rt.emit(
                "replay",
                entry.payload,
                entry.at,
                mode="replay",
                run=batch.run_id,
                key=uuid5(batch.run_id, f"{position}:{entry.model_dump_json()}"),
            )
        return {"queued": len(batch.events)}

    @app.post("/api/v1/replay/archived", status_code=202)
    async def replay_archived(request: Request) -> dict[str, UUID | str | int]:
        require_origin(request)
        rt, _ = await operator(request)
        rate_limit(archive_attempts, 4, 10)
        model = rt.model
        if model is None:
            try:
                model = await asyncio.to_thread(load_model, rt.models, "xgboost")
            except OSError, ValueError, KeyError, RuntimeError, TypeError:
                raise HTTPException(
                    409, "Install the trained XGBoost model or select a compatible network model"
                ) from None
        try:
            flows = await asyncio.to_thread(
                held_out_flows,
                active_settings.state_dir / "data/prepared.npz",
                model.manifest.dataset_sha256,
            )
        except OSError, ValueError, KeyError, BadZipFile:
            raise HTTPException(
                409, "The prepared local dataset for this model is missing or does not match"
            ) from None
        if rt.queue.qsize() + len(flows) > rt.queue.maxsize:
            raise HTTPException(429, "Replay batch exceeds available queue capacity")
        run = uuid4()
        replay_time = datetime.now(UTC)
        for features in flows:
            rt.emit(
                "archive-replay",
                FlowObservation(features=features),
                replay_time,
                mode="replay",
                run=run,
                model_override=model,
            )
        return {"run_id": run, "queued": len(flows), "model_id": model.manifest.model_id}

    @app.post("/api/v1/vision/session")
    async def open_camera(request: Request) -> dict[str, UUID]:
        require_origin(request)
        rt, token = await operator(request)
        if rt.detector is None:
            raise HTTPException(503, "Vision model unavailable")
        if rt.current_camera_id() and rt.camera and rt.camera.owner != token:
            raise HTTPException(409, "Another local camera session is active")
        lease = CameraLease(token)
        rt.camera = lease
        return {"session_id": lease.id}

    @app.delete("/api/v1/vision/session")
    async def stop_camera(request: Request) -> dict[str, bool]:
        require_origin(request)
        rt, token = await operator(request)
        lease = rt.camera
        if lease and lease.owner == token:
            rt.camera = None
            rt.emit(
                "browser-camera",
                SensorStatus(
                    component="vision",
                    state="disabled",
                    reason="operator_stopped",
                    camera_session_id=lease.id,
                ),
                datetime.now(UTC),
            )
        return {"stopped": True}

    @app.post("/api/v1/vision/frame", status_code=202)
    async def camera_frame(request: Request) -> dict[str, Any]:
        require_origin(request)
        rt, token = await operator(request)
        lease, detector = rt.camera, rt.detector
        if (
            detector is None
            or lease is None
            or lease.owner != token
            or rt.current_camera_id() != lease.id
            or str(lease.id) != request.headers.get("x-camera-session")
        ):
            raise HTTPException(409, "Start a fresh browser camera session")
        if request.headers.get("content-type") not in ("image/jpeg", "image/png"):
            raise HTTPException(415, "Expected a JPEG or PNG frame")
        if rt.vision_lock.locked():
            raise HTTPException(429, "Previous frame is still being processed")
        async with rt.vision_lock:
            data = await bounded_body(request, MAX_FRAME_BYTES)
            observed, started = datetime.now(UTC), time.perf_counter()
            try:
                image = await asyncio.to_thread(load_rgb, data)
                boxes = await asyncio.to_thread(detector.detect, image)
            except ValueError:
                raise HTTPException(422, "Image failed validation") from None
            except RuntimeError:
                rt.detector = None
                rt.camera = None
                raise HTTPException(503, "Vision inference unavailable") from None
            if rt.current_camera_id() != lease.id:
                raise HTTPException(409, "Camera session has ended")
            lease.touched = time.monotonic()
            count = PersonCount(
                camera_session_id=lease.id,
                count=len(boxes),
                model_id=detector.model_id,
                model_version=detector.version,
                inference_ms=(time.perf_counter() - started) * 1000,
            )
            if not rt.emit("browser-camera", count, observed):
                raise HTTPException(429, "Event queue full")
            return {"count": count.count, "inference_ms": count.inference_ms}

    @app.get("/api/v1/schema")
    async def schema(request: Request) -> dict[str, Any]:
        await operator(request)
        return app.openapi()

    @app.websocket("/api/v1/stream")
    async def stream(
        socket: WebSocket, mode: Mode = "live", cursor: str = "0", watch_site: bool = False
    ) -> None:
        rt = runtime
        token = socket.cookies.get(SESSION_COOKIE, "")
        if (
            rt is None
            or not checks_origin(socket.headers.get("origin"), socket.headers.get("host"))
            or not await asyncio.to_thread(rt.store.allows, token, "operator")
        ):
            await socket.close(code=1008)
            return
        try:
            after = cursor_number(cursor)
        except HTTPException:
            await socket.close(code=1008)
            return
        await socket.accept()
        last_site = None
        try:
            while await asyncio.to_thread(rt.store.allows, token, "operator"):
                if watch_site and mode == "live":
                    site = browser_activity.snapshot()
                    if site != last_site:
                        await asyncio.wait_for(
                            socket.send_json(
                                {"type": "browser", "browser": jsonable_encoder(site)}
                            ),
                            3.0,
                        )
                        last_site = site
                page = await asyncio.to_thread(rt.store.page, mode, after, 100)
                # SQLite may leave sequence gaps for duplicate inserts. Reset only at the retention boundary.
                if after and after + 1 < int(page.oldest_cursor):
                    await socket.send_json({"type": "reset"})
                    await socket.close(code=1000)
                    return
                if page.events:
                    await asyncio.wait_for(
                        socket.send_json({"type": "events", **page.model_dump(mode="json")}),
                        3.0,
                    )
                after = int(page.cursor)
                try:
                    message = await asyncio.wait_for(socket.receive(), 0.5)
                    if message["type"] == "websocket.disconnect":
                        return
                except TimeoutError:
                    pass
            await socket.close(code=1008)
        except WebSocketDisconnect, RuntimeError, TimeoutError, OSError, sqlite3.Error:
            return

    dist = active_settings.frontend_dir
    if (dist / "index.html").is_file():
        if (dist / "assets").is_dir():
            app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

        @app.get("/", include_in_schema=False)
        async def dashboard() -> FileResponse:
            return FileResponse(dist / "index.html")

    return app
