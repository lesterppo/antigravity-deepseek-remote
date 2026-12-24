"""wrap_command must produce a single terminal-safe line that runs
multiline scripts and preserves exit status (regression: multiline
--bash scripts hung the dispatch, 2026-12-24)."""
import os
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from ds_daemon import wrap_command


def run_wrapped(cmd):
    wrapped = wrap_command(cmd, "testtok123")
    assert "\n" not in wrapped
    r = subprocess.run(["bash", "-c", wrapped], capture_output=True,
                       text=True)
    return r.stdout


def test_multiline_script():
    out = run_wrapped("echo one\necho two\nx=3; echo $((x+4))")
    assert "DSSTART_testtok123" in out
    assert "one" in out and "two" in out and "7" in out
    assert "DSEND_testtok123:0" in out


def test_exit_status_preserved():
    out = run_wrapped("echo before\nexit 7")
    assert "before" in out
    assert "DSEND_testtok123:7" in out


def test_quotes_and_dollar():
    out = run_wrapped("echo 'a b' \"c $HOME\"; echo 'semi;colon'")
    assert "a b" in out and "semi;colon" in out
    assert "DSEND_testtok123:0" in out


if __name__ == "__main__":
    test_multiline_script()
    test_exit_status_preserved()
    test_quotes_and_dollar()
    print("3/3 wrap tests pass")
