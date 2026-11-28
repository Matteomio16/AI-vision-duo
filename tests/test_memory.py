import pytest

from core.memory import SessionStore


@pytest.fixture
def store(tmp_path):
    return SessionStore(tmp_path / "test.db")


def _talk(store, session_id):
    store.log_event(session_id, "transcript", "assistant", "Hi there.")
    store.log_event(session_id, "transcript", "user", "Here is the meter cabinet.")
    store.log_event(session_id, "transcript", "assistant", "Looks like old screw fuses.")


def test_summary_is_scoped(store):
    a = store.start_session("reonic:house-a")
    _talk(store, a)
    store.end_session(a)

    b = store.start_session("reonic:house-b")
    store.log_event(b, "transcript", "user", "Showing the south roof.")
    store.end_session(b)

    assert "meter cabinet" in store.get_last_summary("reonic:house-a")
    assert "south roof" in store.get_last_summary("reonic:house-b")
    assert "meter cabinet" not in store.get_last_summary("reonic:house-b")


def test_greeting_only_session_does_not_poison_memory(store):
    first = store.start_session("reonic:house-a")
    _talk(store, first)
    store.end_session(first)

    second = store.start_session("reonic:house-a")
    store.log_event(second, "transcript", "assistant", "Ready when you are!")
    store.end_session(second)

    assert "meter cabinet" in store.get_last_summary("reonic:house-a")


def test_visit_bundle_combines_transcript_photos_observations_and_flags(store):
    sid = store.start_session("reonic:house-42")
    _talk(store, sid)
    store.log_artifact(
        sid,
        photo_id="p1",
        slot_id="photo_meter_cabinet_open",
        label="Open meter cabinet",
        filename="photo_meter_cabinet_open_p1.jpg",
        path="/tmp/photo_meter_cabinet_open_p1.jpg",
        sharpness=240.5,
        is_blurry=False,
        trigger="gemini_live_tool",
    )
    store.log_observation(
        sid,
        item_id="meter_cabinet_compliant",
        value="Outdated (Screw Fuses / Replacement Required)",
        evidence="Visible Diazed screw fuses",
        confidence="high",
    )
    store.log_flag(
        sid,
        kind="outdated_meter_cabinet",
        severity="high",
        title="Old screw-fuse cabinet",
        details="Likely needs replacement under VDE-AR-N 4100",
        photo_id="p1",
    )

    bundle = store.get_visit_bundle(sid)
    assert len(bundle["transcript"]) == 3
    assert len(bundle["photos"]) == 1
    assert len(bundle["observations"]) == 1
    assert len(bundle["flags"]) == 1
    assert bundle["flags"][0]["photo_id"] == "p1"
