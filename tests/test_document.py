from pyscribble.document import Document


def test_name_is_the_last_path_component():
    assert Document("/code.py", "a", "a").name == "code.py"
    assert Document("/settings.toml", "", "").name == "settings.toml"


def test_dirty_is_a_comparison_not_a_flag():
    document = Document("/code.py", "print(1)\n", "print(1)\n")
    assert document.dirty is False
    document.text = "print(2)\n"
    assert document.dirty is True
    document.text = "print(1)\n"
    assert document.dirty is False


def test_recording_a_saved_snapshot_cleans_only_that_snapshot():
    document = Document("/code.py", "a", "b")
    document.board_text = "b"
    assert document.dirty is False
    document.text = "c"
    assert document.dirty is True
