"""مصفوفة العقود: كل مسار صوت معلن في المصفوفة، وكل مسار بيحمل البوابتين.

المراجعة سألت سؤال واحد: هل ممكن يتضاف مسار صوت جديد بلا بوابة؟ الرد لازم يكون "لأ" مضمون
باختبار، مش بالمراجعة بالعين. الاختبار بيقرا الـrouter الحقيقي ويقارنه بمصفوفة مكتوبة: مسار جديد
أو طريقة جديدة تفشّل الاختبار لحد ما تتكتب في المصفوفة ببوابتها، ومسار موجود بلا `CanUseAI` أو
بلا بوابة الصلاحية يفشّل كمان.

الفجوة الحقيقية اللي المصفوفة بتحرسها: `require_permission` بيرجّع closure بلا `code`، فحارس
بيعدّ الـcodes بس مش هيشوف البوابة دي أصلًا. عشان كده كل مسار لازم يعدّي الاختبارين مع بعض.
"""

from __future__ import annotations

import pytest

from app.modules.voice.routers import sessions as voice_sessions

#: المسار → الطرق المتوقعة. مسار جديد لازم يتكتب هنا الأول، وده المقصود: المصفوفة عقد.
MATRIX: dict[str, set[str]] = {
    "/voice/sessions": {"POST"},
    "/voice/sessions/{session_id}": {"GET"},
    "/voice/sessions/{session_id}/interrupt": {"POST"},
    "/voice/sessions/{session_id}/handoff": {"POST"},
    "/voice/sessions/{session_id}/close": {"POST"},
    "/voice/sessions/{session_id}/transport": {"POST"},
    "/voice/sessions/{session_id}/stream-ticket": {"POST"},
    # Voice picker (agent redesign): the catalog list and the per-voice preview.
    # Same VoiceCtx gate as every other voice route (CanUseAI + analytics:read).
    "/voice/voices": {"GET"},
    "/voice/voices/{voice_id}/preview": {"POST"},
    # Batch J: readiness checklist + per-turn metrics. Same VoiceCtx gate.
    "/voice/readiness": {"GET"},
    "/voice/metrics": {"GET"},
}

#: مسار السوكت مسوّى بتذكرة ستريم مش ببوابة الصلاحية، فبينفصل وبيتحرس بحاله.
STREAM_PATH = "/voice/sessions/{session_id}/stream"


def _http_routes():
    for route in voice_sessions.router.routes:
        path = getattr(route, "path", "")
        methods = getattr(route, "methods", None)
        if methods:
            yield path, set(methods), route


def _gate_names(route) -> list[str]:
    found: list[str] = []

    def walk(dependant) -> None:
        for dep in dependant.dependencies:
            found.append(getattr(dep.call, "code", None) or getattr(dep.call, "__name__", "?"))
            walk(dep)

    walk(route.dependant)
    return found


def test_every_http_route_is_in_the_matrix_and_nothing_extra() -> None:
    declared = {path: methods for path, methods, _ in _http_routes()}

    assert declared == MATRIX, (
        "a voice route changed without its contract: "
        f"added={set(declared) - set(MATRIX)} removed={set(MATRIX) - set(declared)}"
    )


def test_the_stream_is_a_websocket_not_an_http_route() -> None:
    """لو السوكت بقى HTTP route بلا تذكرة، المصفوفة هتكون غلط في أهم مسار."""
    http_paths = {path for path, _, _ in _http_routes()}

    assert STREAM_PATH not in http_paths
    websockets = [
        route for route in voice_sessions.router.routes if getattr(route, "path", "") == STREAM_PATH
    ]
    assert len(websockets) == 1, "the audio socket is missing or duplicated"


@pytest.mark.parametrize("path", sorted(MATRIX))
def test_every_http_route_asks_the_plan_and_the_permission(path: str) -> None:
    """البوابتان مع بعض: صلاحية المساعد + استحقاق الـAI. واحدة بس مش كفاية."""
    route = next(route for candidate, _, route in _http_routes() if candidate == path)
    gates = _gate_names(route)

    assert "CanUseAI" in gates, f"{path} can spend model budget without the AI plan: {gates}"
    # The permission gate must be NAMED. Counting dependencies passed while the gate was gone:
    # declared as two Depends on one Annotated alias, FastAPI kept only the entitlement.
    assert "analytics:read" in gates, f"{path} lost its permission gate: {gates}"


@pytest.mark.parametrize("path", sorted(MATRIX))
def test_no_http_route_accepts_unknown_body_fields(path: str) -> None:
    """`extra="forbid"` هو اللي بيخلي جسم غلط 422 بدل ما يتجاهل بصمت."""
    route = next(route for candidate, _, route in _http_routes() if candidate == path)
    body_param = None
    for param in route.dependant.body_params:
        body_param = param
    if body_param is None:
        return
    model = body_param.field_info.annotation
    config = getattr(model, "model_config", {})
    assert config.get("extra") == "forbid", f"{path} accepts unknown body fields silently"
