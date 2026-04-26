from state.conversation import (
    SqliteConversationStore,
    MemoryConversationStore,
    mark_field,
    get_current_field_key,
    FIELD_ORDER,
)


def _donor():
    return {"donor_code": "DNR-1", "name": "Budi"}


def test_memory_store_round_trip():
    s = MemoryConversationStore()
    state = s.create("62800", _donor(), row_no=1)
    state.history.append({"role": "user", "content": "hi"})
    s.update(state)
    got = s.get("62800")
    assert got.history == [{"role": "user", "content": "hi"}]


def test_sqlite_store_persists_across_instances(tmp_path):
    db = tmp_path / "convo.sqlite"
    s1 = SqliteConversationStore(db)
    state = s1.create("62800", _donor(), row_no=7)
    state.collected = {"order_code": "ORD-1"}
    state.history = [{"role": "assistant", "content": "hi"}]
    state.step = 1
    s1.update(state)

    # simulate a process restart
    s2 = SqliteConversationStore(db)
    got = s2.get("62800")
    assert got is not None
    assert got.row_no == 7
    assert got.collected == {"order_code": "ORD-1"}
    assert got.history == [{"role": "assistant", "content": "hi"}]
    assert got.step == 1


def test_sqlite_delete(tmp_path):
    s = SqliteConversationStore(tmp_path / "c.sqlite")
    s.create("62800", _donor(), 1)
    assert s.get("62800") is not None
    s.delete("62800")
    assert s.get("62800") is None


def test_sqlite_all_active_excludes_completed(tmp_path):
    s = SqliteConversationStore(tmp_path / "c.sqlite")
    a = s.create("62800", _donor(), 1)
    b = s.create("62900", _donor(), 2)
    b.completed = True
    s.update(b)
    active = s.all_active()
    phones = {row["phone"] for row in active}
    assert "62800" in phones
    assert "62900" not in phones


def test_mark_field_advances_step():
    s = MemoryConversationStore()
    state = s.create("62800", _donor(), 1)
    assert get_current_field_key(state) == FIELD_ORDER[0]
    done = mark_field(state, "ORD-1")
    assert state.collected[FIELD_ORDER[0]] == "ORD-1"
    assert state.step == 1
    assert done is False
