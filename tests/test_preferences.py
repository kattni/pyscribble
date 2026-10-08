import json

from pyscribble.preferences import RememberedBoard, load, save


def test_load_returns_none_when_nothing_is_stored(tmp_path):
    assert load(tmp_path / "last_board.json") is None


def test_save_then_load_round_trips(tmp_path):
    path = tmp_path / "config" / "last_board.json"
    save(path, RememberedBoard(id="ABC-123", name="CIRCUITPY"))
    assert load(path) == RememberedBoard(id="ABC-123", name="CIRCUITPY")
    assert json.loads(path.read_text()) == {"id": "ABC-123", "name": "CIRCUITPY"}


def test_save_overwrites_the_previous_board(tmp_path):
    path = tmp_path / "last_board.json"
    save(path, RememberedBoard(id="one", name="A"))
    save(path, RememberedBoard(id="two", name=None))
    assert load(path) == RememberedBoard(id="two", name=None)


def test_corrupt_or_wrong_shaped_files_are_ignored(tmp_path):
    path = tmp_path / "last_board.json"
    path.write_text("{not json")
    assert load(path) is None
    path.write_text(json.dumps({"name": "no id here"}))
    assert load(path) is None
    path.write_text(json.dumps({"id": 42, "name": "x"}))
    assert load(path) is None
