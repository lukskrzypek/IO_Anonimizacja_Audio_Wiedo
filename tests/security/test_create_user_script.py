"""scripts/create_user.py: konto powstaje, sekret idzie na stdout, hasło nigdzie."""

import getpass

import create_user as script  # scripts/ jest w pythonpath (pyproject)
import pytest

import security
from security import authenticate

PW = "silne-haslo-skryptu"


@pytest.fixture
def env(monkeypatch, sec):
    monkeypatch.setenv("ANON_SECURITY_DIR", str(sec))
    monkeypatch.setenv("ANON_MASTER_PASSPHRASE", "haslo-glowne-testowe")


def passwords(monkeypatch, *values):
    it = iter(values)
    monkeypatch.setattr(getpass, "getpass", lambda _prompt="": next(it))


def test_creates_account_and_prints_secret_once(env, monkeypatch, capsys, clock):
    import pyotp

    passwords(monkeypatch, PW, PW)
    assert script.main(["--login", "redaktor1", "--role", "authorized"]) == 0
    out = capsys.readouterr()
    assert PW not in out.out + out.err
    secret = next(line.split(": ")[1] for line in out.out.splitlines() if "Sekret TOTP" in line)
    security.configure(env_dir(monkeypatch), "haslo-glowne-testowe")
    s = authenticate("redaktor1", PW, pyotp.TOTP(secret).at(clock["t"]))
    assert s.role == "authorized"


def env_dir(monkeypatch):
    import os

    return os.environ["ANON_SECURITY_DIR"]


def test_default_role_is_editor(env, monkeypatch, capsys):
    passwords(monkeypatch, PW, PW)
    assert script.main(["--login", "redaktor1"]) == 0
    assert "(editor)" in capsys.readouterr().out


def test_invalid_role_is_argparse_error(env, monkeypatch):
    passwords(monkeypatch, PW, PW)
    with pytest.raises(SystemExit) as exc:
        script.main(["--login", "redaktor1", "--role", "admin"])
    assert exc.value.code == 2


def test_password_mismatch_creates_nothing(env, monkeypatch, capsys):
    passwords(monkeypatch, PW, PW + "x", PW, PW)
    assert script.main(["--login", "redaktor1"]) == 1
    assert "różnią" in capsys.readouterr().err
    assert script.main(["--login", "redaktor1"]) == 0  # login nadal wolny


@pytest.mark.parametrize("login,pw", [("zły login!", PW), ("redaktor1", "krotkie")])
def test_invalid_input_exit_1_polish_message_no_traceback(env, monkeypatch, capsys, login, pw):
    passwords(monkeypatch, pw, pw)
    assert script.main(["--login", login]) == 1
    err = capsys.readouterr().err
    assert "Niepoprawne dane" in err and "Traceback" not in err and pw not in err


def test_duplicate_login_exit_1(env, monkeypatch, capsys):
    passwords(monkeypatch, PW, PW, PW, PW)
    assert script.main(["--login", "redaktor1"]) == 0
    assert script.main(["--login", "redaktor1"]) == 1
    assert "już istnieje" in capsys.readouterr().err


def test_missing_config_exit_1(monkeypatch, capsys, sec):
    monkeypatch.delenv("ANON_SECURITY_DIR", raising=False)
    monkeypatch.delenv("ANON_MASTER_PASSPHRASE", raising=False)
    passwords(monkeypatch, PW, PW)
    assert script.main(["--login", "redaktor1"]) == 1
    assert "konfiguracji" in capsys.readouterr().err


def test_prompts_for_login_and_role_when_not_given(env, monkeypatch, capsys):
    answers = iter(["redaktor2", "authorized"])
    monkeypatch.setattr("builtins.input", lambda _prompt="": next(answers))
    passwords(monkeypatch, PW, PW)
    assert script.main([]) == 0
    out = capsys.readouterr().out
    assert "'redaktor2' (authorized)" in out and "otpauth://totp/" in out and PW not in out


def test_prompted_invalid_role_exit_2(env, monkeypatch, capsys):
    answers = iter(["redaktor3", "admin"])
    monkeypatch.setattr("builtins.input", lambda _prompt="": next(answers))
    assert script.main([]) == 2
    assert "Nieznana rola" in capsys.readouterr().err
