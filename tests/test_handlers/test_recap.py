from recap_bot.handlers.recap import _split_message
from recap_bot.prompts import STYLES


def test_split_message_short():
    text = "Short message"
    chunks = _split_message(text)
    assert chunks == [text]


def test_split_message_long():
    text = "a" * 10000
    chunks = _split_message(text)
    assert len(chunks) > 1
    assert all(len(c) <= 4096 for c in chunks)


def test_split_message_exact_limit():
    text = "x" * 4096
    chunks = _split_message(text)
    assert chunks == [text]


def test_split_preserves_content():
    lines = [f"Line {i}\n" for i in range(200)]
    text = "".join(lines)
    chunks = _split_message(text)
    reassembled = "\n".join(chunks)
    # The split strips trailing newlines between chunks, so check all content present
    assert all(line.strip() in reassembled for line in lines)


def test_styles_dict_has_required_keys():
    assert "default" in STYLES
