import pytest

from lattice.store import Store


@pytest.fixture
def store():
    return Store(":memory:")
