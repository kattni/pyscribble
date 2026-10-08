from pyscribble import constants


def test_constants_match_the_spec_table():
    assert constants.READ_CHUNK_SIZE == 490
    assert constants.PACKET_TIMEOUT == 10
    assert constants.PAIRING_TIMEOUT == 60
    assert constants.CONNECT_TIMEOUT == 15
    assert constants.RECONNECT_TIMEOUT == 10
    assert constants.SCAN_HINT_SECONDS == 10
    assert constants.IDLE_AUTOSAVE_SECONDS == 60
    assert constants.WINDOW_SIZE == (400, 760)


def test_a_read_chunk_and_its_header_fit_the_boards_packet_buffer():
    # The board's transfer characteristic is a packet buffer with a 512-byte maximum
    # packet; a reply larger than that loses its tail (measured on CircuitPython 10.3.1).
    from pyscribble.protocol.filetransfer import ReadResponse

    assert constants.READ_CHUNK_SIZE + ReadResponse.HEADER.size <= 512
