"""Wrong settings stop the start, and the reason has no key in it."""

import pytest
from pydantic import ValidationError

from gateway.config import Settings

REAL = {"cloud_mode": "real", "cloud_model": "m", "cloud_api_key": "not-a-real-key"}


@pytest.mark.parametrize(
    "wrong",
    [
        {"cloud_api_base": ""},
        {"cloud_api_base": "http://api.example.com/v1"},  # the key would go over an open line
        {"cloud_api_base": "https://api.example.com/v1", "cloud_model": ""},
        {"cloud_api_base": "https://api.example.com/v1", "cloud_timeout_s": "x"},
    ],
)
def test_a_real_cloud_needs_all_its_settings(wrong):
    with pytest.raises(ValidationError) as e:
        Settings(_env_file=None, **(REAL | wrong))
    assert "not-a-real-key" not in str(e.value)


@pytest.mark.parametrize("base", ["https://api.example.com/v1", "http://localhost:11434/v1"])
def test_a_real_cloud_starts_with_https_or_on_this_computer(base):
    assert Settings(_env_file=None, **REAL, cloud_api_base=base).cloud_api_base == base
