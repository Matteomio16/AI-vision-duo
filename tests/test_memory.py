import pytest

from core.memory import SessionStore


@pytest.fixture
def store(tmp_path):
    return SessionStore(tmp_path / "test.db")


def _talk(store, session_id):
    store.log_event(session_id, "transcript", "assistant", "Hi there.")
    store.log_event(session_id, "transcript", "user", "What am I holding?")
    store.log_event(session_id, "transcript", "assistant", "A blue mug.")


def test_summary_is_scoped(store):
    a = store.start_session("default")
    _talk(store, a)
    store.end_session(a)

    b = store.start_session("tutor-de")
    store.log_event(b, "transcript", "user", "Wie heisst das?")
    store.end_session(b)

    assert "blue mug" in store.get_last_summary("default")
    assert "Wie heisst das" in store.get_last_summary("tutor-de")
    assert "blue mug" not in store.get_last_summary("tutor-de")


def test_unknown_scope_has_no_memory(store):
    session_id = store.start_session("default")
    _talk(store, session_id)
    store.end_session(session_id)

    assert store.get_last_summary("kitchen") is None


def test_greeting_only_session_is_not_summarized(store):
    # The assistant greeted, the user never spoke. Summarizing this invents
    # detail that the next session would then load as remembered fact.
    session_id = store.start_session()
    store.log_event(session_id, "transcript", "assistant", "Hey! What are we looking at today?")
    store.end_session(session_id)

    assert store.get_last_summary() is None


def test_empty_session_is_not_summarized(store):
    session_id = store.start_session()
    store.end_session(session_id)

    assert store.get_last_summary() is None


def test_greeting_only_session_does_not_erase_older_memory(store):
    first = store.start_session()
    _talk(store, first)
    store.end_session(first)

    second = store.start_session()
    store.log_event(second, "transcript", "assistant", "Hello again!")
    store.end_session(second)

    assert "blue mug" in store.get_last_summary()


def test_camera_events_are_not_transcript(store):
    session_id = store.start_session()
    store.log_event(session_id, "camera", "system", "off")
    store.end_session(session_id)

    assert store.get_transcript(session_id) == []
    assert store.get_last_summary() is None


def test_usage_is_summed_per_session(store):
    session_id = store.start_session()
    store.log_usage(session_id, 100, 20)
    store.log_usage(session_id, 250, 30)

    assert store.get_session_stats(session_id) == {
        "prompt_tokens": 350,
        "completion_tokens": 50,
        "turns": 2,
    }


def test_usage_does_not_leak_between_sessions(store):
    a = store.start_session()
    b = store.start_session()
    store.log_usage(a, 100, 20)

    assert store.get_session_stats(b)["prompt_tokens"] == 0


def test_last_summary_is_the_most_recent(store):
    for text in ["a bookcase", "a hard drive"]:
        session_id = store.start_session()
        store.log_event(session_id, "transcript", "user", f"I am holding {text}")
        store.end_session(session_id)

    assert "hard drive" in store.get_last_summary()


def test_store_survives_reopening(tmp_path):
    path = tmp_path / "persist.db"
    first = SessionStore(path)
    session_id = first.start_session()
    _talk(first, session_id)
    first.end_session(session_id)

    reopened = SessionStore(path)
    assert "blue mug" in reopened.get_last_summary()
