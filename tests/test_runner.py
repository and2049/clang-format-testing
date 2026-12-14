import os
import stat

from cfcheck.model import RunStatus, Style
from cfcheck.runner import Formatter


def fake_binary(tmp_path, body):
    path = tmp_path / "fake-clang-format"
    path.write_text("#!/bin/sh\n" + body)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return str(path)


STYLE = Style.from_dict("style", {})


def test_crash_that_does_not_repeat_is_replaced_by_the_second_run(tmp_path, capsys):
    marker = tmp_path / "ran-once"
    binary = fake_binary(tmp_path, f'if [ ! -e "{marker}" ]; then touch "{marker}"; kill -ILL $$; fi\ncat\n')
    result = Formatter(binary, str(tmp_path / "cache")).format("int x;\n", STYLE, "x.cpp")
    assert result.status is RunStatus.OK
    assert result.output == "int x;\n"
    assert "signal 4 once" in capsys.readouterr().err


def test_crash_that_repeats_is_reported_and_cached(tmp_path, capsys):
    counter = tmp_path / "runs"
    binary = fake_binary(tmp_path, f'echo run >> "{counter}"\nkill -ABRT $$\n')
    formatter = Formatter(binary, str(tmp_path / "cache"))
    result = formatter.format("int x;\n", STYLE, "x.cpp")
    assert (result.status, result.returncode) == (RunStatus.CRASH, -6)
    assert capsys.readouterr().err == ""
    assert formatter.format("int x;\n", STYLE, "x.cpp") == result
    assert counter.read_text().count("run") == 2


def test_nonzero_exit_is_not_rerun(tmp_path):
    counter = tmp_path / "runs"
    binary = fake_binary(tmp_path, f'echo run >> "{counter}"\necho bad >&2\nexit 1\n')
    result = Formatter(binary, None).format("int x;\n", STYLE, "x.cpp")
    assert result.status is RunStatus.ERROR_EXIT
    assert counter.read_text().count("run") == 1


def test_assertion_signature_is_the_same_for_macos_and_glibc_messages():
    from cfcheck.model import RunResult
    from cfcheck.oracles.crash import failure_signature

    macos = "Assertion failed: (Line.Level <= IndentForLevel.size()), function nextLine, file UnwrappedLineFormatter.cpp, line 86.\n"
    glibc = (
        "clang-format: /home/runner/work/x/src/clang/lib/Format/UnwrappedLineFormatter.cpp:86: void clang::format::(anonymous namespace)"
        "::LevelIndentTracker::nextLine(const AnnotatedLine &): Assertion `Line.Level <= IndentForLevel.size()' failed.\n"
    )
    expected = "assert:UnwrappedLineFormatter.cpp:Line.Level <= IndentForLevel.size()"
    assert failure_signature(RunResult(RunStatus.CRASH, -6, "", macos)) == expected
    assert failure_signature(RunResult(RunStatus.CRASH, -6, "", glibc)) == expected
    assert failure_signature(RunResult(RunStatus.CRASH, -11, "", "")) == "signal:11"
