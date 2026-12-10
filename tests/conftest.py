import pytest

from reqguard import auth


@pytest.fixture(autouse=True)
def fast_password_hashing(monkeypatch):
    """scrypt at production cost takes ~100 ms per hash; the tests only need it to be correct."""
    monkeypatch.setattr(auth, "SCRYPT_N", 2 ** 10)
