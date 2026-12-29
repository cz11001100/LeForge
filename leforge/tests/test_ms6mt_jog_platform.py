from unittest.mock import patch

import pytest

from leforge import ms6mt_jog


@pytest.mark.parametrize("system,expected,module", [
    ("linux", "linux", "leforge.ms6mt_jog_linux"),
    ("win32", "windows", "leforge.ms6mt_jog_windows"),
])
def test_platform_selects_matching_backend(system, expected, module):
    with patch.object(ms6mt_jog.sys, "platform", system):
        assert ms6mt_jog.jog_platform() == {"platform": expected}
        implementation, commands = ms6mt_jog.jog_implementation()
        assert implementation.__module__ == module
        assert commands.__module__ == module


def test_unsupported_platform_is_rejected():
    with patch.object(ms6mt_jog.sys, "platform", "darwin"):
        assert ms6mt_jog.jog_platform() == {"platform": "unsupported"}
        with pytest.raises(ms6mt_jog.Refused):
            ms6mt_jog.jog_implementation()
