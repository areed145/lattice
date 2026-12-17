"""The startup banner: renders in the logo's ramp, and stays quiet off a terminal."""
import io

from rich.console import Console

from lattice import console


def _render() -> str:
    buf = io.StringIO()
    console.print_banner(Console(file=buf, width=100, force_terminal=True, color_system="truecolor"))
    return buf.getvalue()


def test_banner_has_the_lettering_truss_and_version():
    from lattice import __version__

    out = _render()
    assert "██" in out and "◉" in out and f"v{__version__}" in out


def test_banner_uses_the_ramp_and_violet_hub():
    out = _render()
    r, g, b = (int(console.RAMP[-1][i:i + 2], 16) for i in (1, 3, 5))
    assert f"38;2;{r};{g};{b}" in out


def test_banner_is_silent_off_a_terminal(capsys):
    console.print_banner()
    assert capsys.readouterr().out == ""
