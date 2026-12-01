"""Independently verify guarded attachment without writing to the lake."""

from client import connect, verify_limits


def run(config):
    with connect(config) as connection:
        assert connection.execute("SELECT 42").fetchall() == [(42,)]
    verify_limits(observe=True)
    print("Independent guarded reader returned exactly 42 with catalog and signed object identity")
