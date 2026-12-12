"""authenticate jest atomowy: równoległe próby nie omijają blokady ani ochrony przed replayem."""

import threading

import pyotp
import pytest

import security
from security import AuthenticationError, authenticate, create_user, read_audit, verify_audit_chain
from security import users as users_mod

PW = "silne-haslo"
THREADS = 8


def run_parallel(fn, n=THREADS):
    barrier = threading.Barrier(n)
    results: list[object] = [None] * n

    def work(i):
        barrier.wait()
        try:
            results[i] = fn(i)
        except Exception as exc:  # noqa: BLE001
            results[i] = exc

    ts = [threading.Thread(target=work, args=(i,)) for i in range(n)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(timeout=120)
    return results


def test_parallel_same_totp_code_yields_exactly_one_session(clock):
    s = create_user("redaktor1", PW)
    code = pyotp.TOTP(s).at(clock["t"])
    res = run_parallel(lambda _i: authenticate("redaktor1", PW, code))
    ok = [r for r in res if isinstance(r, security.Session)]
    fail = [r for r in res if isinstance(r, AuthenticationError)]
    assert len(ok) == 1 and len(fail) == THREADS - 1, res


def test_parallel_wrong_attempts_cannot_exceed_lockout(clock):
    s = create_user("redaktor1", PW)
    res = run_parallel(lambda _i: authenticate("redaktor1", "zle-haslo-123", "000000"))
    assert all(isinstance(r, AuthenticationError) for r in res), res
    # po MAX_FAILED błędach konto jest zablokowane: poprawne dane też nie przechodzą
    with pytest.raises(AuthenticationError):
        authenticate("redaktor1", PW, pyotp.TOTP(s).at(clock["t"]))
    events = [e["event"] for e in read_audit()]
    assert events.count("login_failed") == users_mod.MAX_FAILED  # reszta to login_locked
    assert events.count("login_locked") == THREADS - users_mod.MAX_FAILED + 1
    assert verify_audit_chain()


def test_parallel_valid_logins_and_failures_keep_audit_consistent(clock):
    s = create_user("redaktor1", PW)
    code = pyotp.TOTP(s).at(clock["t"])

    def attempt(i):
        return authenticate("redaktor1", PW, code if i == 0 else "000000")

    res = run_parallel(attempt, 4)
    assert sum(isinstance(r, security.Session) for r in res) <= 1
    assert verify_audit_chain()
