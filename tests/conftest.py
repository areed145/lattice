import pytest

from lattice import model, resolve


@pytest.fixture(autouse=True)
def two_sites(tmp_path):
    """the tests run with two sites: "home" (the default) and "cabin", and a fresh data dir"""
    resolve.configure("home", ["home", "cabin"])
    model.configure(str(tmp_path), ["home", "cabin"])
    yield
