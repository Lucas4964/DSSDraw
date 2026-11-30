from dssdraw.engine.textfile import engine_lines, join_lines, split_lines


def test_only_lf_ends_a_line_and_crlf_is_one_terminator():
    data = b"a\r\nb\nc\rd\r\n\r\ne"
    lines = split_lines(data)
    assert [l.content for l in lines] == [b"a", b"b", b"c\rd", b"", b"e"]   # lone CR stays in the line
    assert [l.eol for l in lines] == [b"\r\n", b"\n", b"\r\n", b"\r\n", b""]
    assert [l.number for l in lines] == [1, 2, 3, 4, 5]
    assert join_lines(lines) == data


def test_cr_cr_lf():
    lines = split_lines(b"x\r\r\ny")
    assert [l.content for l in lines] == [b"x\r", b"y"]
    assert join_lines(lines) == b"x\r\r\ny"


def test_trailing_terminator_has_no_phantom_line():
    lines = split_lines(b"x\r\n")
    assert len(lines) == 1 and lines[0].eol == b"\r\n"
    assert split_lines(b"") == []


def test_offsets():
    data = b"new a\r\nnew b"
    lines = split_lines(data)
    assert [data[l.start:l.start + len(l.content)] for l in lines] == [b"new a", b"new b"]


def test_ctrl_z_at_line_start_is_eof_but_not_mid_line():
    data = b"a kw=1\x1a\nb\n\x1a\nc\n"
    assert [l.content for l in engine_lines(data)] == [b"a kw=1\x1a", b"b"]
    assert len(split_lines(data)) == 4          # the document itself keeps every byte
