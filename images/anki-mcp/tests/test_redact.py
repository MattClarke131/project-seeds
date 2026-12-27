import hashlib
import logging

from anki_mcp.redact import MASK, RedactingFormatter, redact

# Computed, so no key-shaped literal sits in the file.
SECRET = hashlib.sha1(b"redact-test").hexdigest()


def test_redact_masks_every_occurrence():
    assert redact(f"a {SECRET} b {SECRET}", SECRET) == f"a {MASK} b {MASK}"


def test_redact_leaves_text_alone_without_a_secret():
    assert redact("plain", "") == "plain"


def make_logger(stream):
    handler = logging.StreamHandler(stream)
    handler.setFormatter(RedactingFormatter(SECRET))
    logger = logging.getLogger("test-redact")
    logger.handlers[:] = [handler]
    logger.propagate = False
    logger.setLevel(logging.INFO)
    return logger


def test_formatter_masks_messages_and_tracebacks(tmp_path):
    with (tmp_path / "log.txt").open("w+") as stream:
        logger = make_logger(stream)
        logger.info("sending %s", SECRET)
        try:
            raise RuntimeError(f"failed with {SECRET}")
        except RuntimeError:
            logger.exception("boom")
        stream.seek(0)
        text = stream.read()
    assert SECRET not in text
    assert MASK in text


def test_formatter_masks_every_secret():
    record = logging.LogRecord("test", logging.INFO, __file__, 1, f"{SECRET} other-secret", None, None)
    assert RedactingFormatter(SECRET, "other-secret").format(record) == f"INFO:test:{MASK} {MASK}"
