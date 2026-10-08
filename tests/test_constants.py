from pyscribble import constants


def test_constants_match_the_spec_table():
    assert constants.READ_CHUNK_SIZE == 512
    assert constants.PACKET_TIMEOUT == 10
    assert constants.PAIRING_TIMEOUT == 60
    assert constants.CONNECT_TIMEOUT == 15
    assert constants.RECONNECT_TIMEOUT == 10
    assert constants.SCAN_HINT_SECONDS == 10
    assert constants.IDLE_AUTOSAVE_SECONDS == 60
    assert constants.WINDOW_SIZE == (400, 760)
