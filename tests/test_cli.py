"""CLI tests — exercise argparse plumbing and command output paths."""

from __future__ import annotations

from reverse_quant.cli import build_parser, main


def test_parser_has_all_commands():
    parser = build_parser()
    sub_actions = [a for a in parser._actions if a.dest == "command"]
    assert sub_actions, "no subparsers configured"
    cmds = set(sub_actions[0].choices)
    assert cmds == {"list-cases", "show-case", "new-case", "doctor"}


def test_list_cases_smoke(capsys):
    rc = main(["list-cases"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "jane_street_sebi_2025" in out


def test_show_case_smoke(capsys):
    rc = main(["show-case", "jane_street_sebi_2025"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "Jane Street" in out
    assert "BANKNIFTY" in out


def test_show_case_missing_slug_returns_error(capsys):
    rc = main(["show-case", "definitely_not_a_real_slug"])
    assert rc == 1


def test_doctor_reports_missing_or_ok(capsys):
    rc = main(["doctor", "jane_street_sebi_2025"])
    # rc=0 if SEBI PDF is on disk; rc=1 if not. Both are valid outcomes.
    assert rc in (0, 1)
    out = capsys.readouterr().out
    assert "jane_street_sebi_2025" in out
