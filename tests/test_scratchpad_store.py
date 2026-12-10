"""草稿存储：覆盖保存、恢复、清空与独立数据库路径。"""
from mathcoach.scratchpad import ScratchStore, scratch_db_path


def test_save_and_load_round_trip(tmp_path) -> None:
    """中文、公式与换行都能原样恢复。"""
    store = ScratchStore(tmp_path / "scratch.sqlite3")
    try:
        text = "先写 cos²x=1-sin²x\n标注：第一象限取正 √"
        store.save("ex-1", text)
        assert store.load("ex-1") == text
    finally:
        store.close()


def test_save_overwrites_existing_draft(tmp_path) -> None:
    """同一题目再次保存时覆盖旧内容。"""
    store = ScratchStore(tmp_path / "scratch.sqlite3")
    try:
        store.save("ex-1", "第一版")
        store.save("ex-1", "第二版")
        assert store.load("ex-1") == "第二版"
    finally:
        store.close()


def test_clear_removes_draft(tmp_path) -> None:
    """清空后重新读取为空串。"""
    store = ScratchStore(tmp_path / "scratch.sqlite3")
    try:
        store.save("ex-1", "草稿")
        store.clear("ex-1")
        assert store.load("ex-1") == ""
    finally:
        store.close()


def test_missing_exercise_returns_empty(tmp_path) -> None:
    """没有草稿的题目返回空串。"""
    store = ScratchStore(tmp_path / "scratch.sqlite3")
    try:
        assert store.load("missing") == ""
    finally:
        store.close()


def test_path_can_be_overridden(monkeypatch, tmp_path) -> None:
    """环境变量可覆盖草稿库路径。"""
    target = tmp_path / "custom" / "scratch.sqlite3"
    monkeypatch.setenv("MATHCOACH_SCRATCH_DB", str(target))

    assert scratch_db_path() == target
    store = ScratchStore()
    try:
        store.save("ex-1", "草稿")
    finally:
        store.close()
    assert target.is_file()
