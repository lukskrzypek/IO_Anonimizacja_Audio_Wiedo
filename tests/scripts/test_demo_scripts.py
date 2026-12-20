"""Skrypty demo: nagrania, wznowienie, zegar, poświadczenia (bez pełnego pipeline)."""

from __future__ import annotations

import secrets
from pathlib import Path
from typing import Any

import demo_check
import demo_common as dc
import precompute_demo
import prepare_demo
import pyotp
import pytest


def test_find_recording_picks_mp4(tmp_path: Path) -> None:
    (tmp_path / "video1.mp4").write_bytes(b"x")
    (tmp_path / "video1.txt").write_text("no", encoding="utf-8")
    found = dc.find_recording("video1", tmp_path)
    assert found is not None
    assert found.name == "video1.mp4"
    assert dc.find_recording("video2", tmp_path) is None


def test_resume_action_covers_states() -> None:
    assert dc.resume_action(None) == "upload"
    assert dc.resume_action("review") == "skip"
    assert dc.resume_action("queued") == "wait"
    assert dc.resume_action("running") == "wait"
    assert dc.resume_action("error") == "retry"
    assert dc.resume_action("published") == "skip"


def test_clock_skew_thresholds() -> None:
    assert dc.classify_clock_skew(0.4)[0] == "OK"
    assert dc.classify_clock_skew(8.0)[0] == "UWAGA"
    assert dc.classify_clock_skew(-25.0)[0] == "BRAK"
    assert dc.classify_clock_skew(None)[0] == "UWAGA"


def test_credentials_roundtrip(tmp_path: Path) -> None:
    path = tmp_path / "demo_credentials.json"
    data = {
        "master_passphrase": "x" * 20,
        "users": {
            "editor": {"role": "editor", "password": "a" * 16, "totp_secret": "SECRET"},
            "authorized": {"role": "authorized", "password": "b" * 16, "totp_secret": "SECRET2"},
        },
    }
    dc.save_credentials(data, path)
    loaded = dc.load_credentials(path)
    assert loaded is not None
    assert loaded["users"]["editor"]["password"] == "a" * 16
    assert dc.load_credentials(tmp_path / "missing.json") is None


def test_otpauth_uri_contains_issuer_and_secret() -> None:
    uri = dc.otpauth_uri("editor", "MFRGGZDFMZTWQ2LK")
    assert uri.startswith("otpauth://totp/")
    assert "secret=MFRGGZDFMZTWQ2LK" in uri
    assert "issuer=ReportersWatch" in uri


def test_list_disk_jobs_reads_state(tmp_path: Path) -> None:
    job = tmp_path / "jobs" / "job_abc123def456"
    job.mkdir(parents=True)
    (job / "state.json").write_text(
        '{"status": "review", "progress": 100, "warnings": []}', encoding="utf-8"
    )
    (job / "job.json").write_text('{"display_name": "video1.mp4"}', encoding="utf-8")
    items = dc.list_disk_jobs(tmp_path)
    assert items == [
        {
            "job_id": "job_abc123def456",
            "status": "review",
            "progress": 100,
            "display_name": "video1.mp4",
        }
    ]


def test_jobs_index_roundtrip(tmp_path: Path) -> None:
    path = tmp_path / "demo_jobs.json"
    dc.save_jobs_index({"jobs": {"video1": {"job_id": "job_abc123def456"}}}, path)
    loaded = dc.load_jobs_index(path)
    assert loaded["jobs"]["video1"]["job_id"] == "job_abc123def456"


def test_demo_check_missing_recording_is_brak(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(
        demo_check, "find_demo_recordings", lambda: {"video1": None, "video2": None}
    )
    monkeypatch.setattr(demo_check, "live_clip_path", lambda: tmp_path / "brak.mp4")
    checks = demo_check.check_recordings()
    statuses = {c.name: c.status for c in checks}
    assert statuses["nagranie video1"] == "BRAK"
    assert statuses["nagranie video2"] == "BRAK"
    assert any(c.fix for c in checks if c.status == "BRAK")


def test_password_and_passphrase_lengths() -> None:
    assert len(dc.random_secret(dc.PASSWORD_LEN)) >= 10
    assert len(dc.random_secret(dc.PASSPHRASE_LEN)) >= 10


def test_powershell_env_lines_have_no_passphrase() -> None:
    lines = dc.powershell_env_lines()
    joined = "\n".join(lines)
    assert "ANON_MASTER_PASSPHRASE" not in joined
    assert "ANON_DATA_DIR" in joined


def test_layout_isolates_custom_data_dir(tmp_path: Path) -> None:
    layout = dc.layout_from_data_dir(tmp_path / "demo-test")
    root = (tmp_path / "demo-test").resolve()
    assert layout.isolated is True
    assert layout.root == root
    assert layout.data_dir == root / "jobs"
    assert layout.security_dir == root / "security"
    assert layout.creds_file == root / "security" / "demo_credentials.json"
    assert layout.live_dir == root / "live"
    assert layout.precompute_log == root / "logs" / "precompute.log"
    default = dc.layout_from_data_dir("data/demo-runtime")
    assert default.isolated is False
    assert default.root == dc.DEMO_ROOT.resolve()
    assert default.creds_file == dc.DEMO_ROOT.resolve() / "security" / "demo_credentials.json"


def test_set_env_points_to_sibling_dirs(tmp_path: Path) -> None:
    previous = dc.activate_layout(dc.layout_from_data_dir(tmp_path / "root"))
    try:
        env = dc.demo_env()
    finally:
        dc.activate_layout(previous)
    root = (tmp_path / "root").resolve()
    assert env["ANON_DATA_DIR"] == str(root / "jobs")
    assert env["ANON_SECURITY_DIR"] == str(root / "security")


def test_layout_root_passes_doctor_without_brak(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import doctor

    data_root = dc.ROOT / "data"
    before = sorted(p.name for p in data_root.iterdir())
    root = tmp_path / "demo-test"
    previous = dc.activate_layout(dc.layout_from_data_dir(root))
    try:
        prepare_demo._ensure_dirs()
        layout = dc.current_layout()
        for key, value in dc.demo_env().items():
            monkeypatch.setenv(key, value)
        checks = doctor.check_data_dirs("dev")
    finally:
        dc.activate_layout(previous)
    assert [c for c in checks if c.status == "BRAK"] == []
    assert any("rozdzielone" in c.name for c in checks)
    assert sorted(p.name for p in root.iterdir()) == ["jobs", "live", "logs", "security"]
    assert layout.security_dir.parent == layout.data_dir.parent == root.resolve()
    assert sorted(p.name for p in data_root.iterdir()) == before


def test_utf8_subprocess_polish_chars_read_correctly() -> None:
    import subprocess
    import sys

    code = "import sys; sys.stdout.buffer.write('Zażółć gęślą jaźń\\n'.encode('utf-8'))"
    result = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert result.stdout.strip() == "Zażółć gęślą jaźń"


def test_failed_server_start_gives_readable_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import subprocess
    import sys

    code = (
        "import sys; sys.stderr.buffer.write(('Błąd: ' + 'x' * 1000 + ' zażółć gęślą jaźń')"
        ".encode('utf-8')); sys.exit(3)"
    )
    real_popen = subprocess.Popen

    def fake_popen(cmd: Any, **kwargs: Any) -> Any:
        return real_popen([sys.executable, "-c", code], **kwargs)

    monkeypatch.setattr(precompute_demo.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(precompute_demo, "_server_up", lambda: False)
    monkeypatch.setattr(precompute_demo, "port_is_free", lambda *a, **k: True)
    monkeypatch.setattr(precompute_demo, "SERVER_READY_S", 5.0)
    monkeypatch.setattr(precompute_demo, "_log", lambda _m: None)
    monkeypatch.setattr(precompute_demo, "apply_demo_env", lambda _c: None)
    creds = {"master_passphrase": "x" * 20}
    with pytest.raises(RuntimeError) as info:
        precompute_demo._start_server(creds)
    message = str(info.value)
    assert message.startswith("Serwer demo nie wstał.")
    assert "zażółć gęślą jaźń" in message
    assert len(message) < 500


class _FakeResponse:
    def __init__(self, status_code: int, payload: dict[str, Any]) -> None:
        self.status_code = status_code
        self._payload = payload

    def json(self) -> dict[str, Any]:
        return self._payload


class AtrapaDemoClient:
    """ATRAPA klienta HTTP: login i upload bez serwera."""

    def __init__(self) -> None:
        self.uploaded: list[str] = []
        self._jobs: dict[str, dict[str, Any]] = {}
        self._n = 0

    def __enter__(self) -> AtrapaDemoClient:
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def post(self, url: str, **kwargs: Any) -> _FakeResponse:
        if url == "/auth/login":
            return _FakeResponse(200, {"token": "tok-test"})
        if url == "/jobs":
            files = kwargs.get("files") or {}
            name = str(files["file"][0])
            self._n += 1
            job_id = f"job_{self._n:012d}"
            self.uploaded.append(name)
            self._jobs[job_id] = {"status": "review", "progress": 100}
            return _FakeResponse(200, {"job_id": job_id})
        return _FakeResponse(404, {})

    def get(self, url: str, **kwargs: Any) -> _FakeResponse:
        if url.startswith("/jobs/"):
            job_id = url.rsplit("/", 1)[-1]
            data = self._jobs.get(job_id)
            if data is None:
                return _FakeResponse(404, {})
            return _FakeResponse(200, data)
        return _FakeResponse(404, {})


def _write_creds(path: Path, *, passphrase: str, editor_password: str, totp_secret: str) -> None:
    dc.save_credentials(
        {
            "master_passphrase": passphrase,
            "users": {
                "editor": {
                    "role": "editor",
                    "password": editor_password,
                    "totp_secret": totp_secret,
                },
                "authorized": {
                    "role": "authorized",
                    "password": editor_password + "x",
                    "totp_secret": totp_secret,
                },
            },
        },
        path,
    )


def test_precompute_input_and_data_dir_with_atrapa(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data_dir = tmp_path / "demo-test"
    clip_a = tmp_path / "proba_a.mp4"
    clip_b = tmp_path / "proba_b.mp4"
    clip_a.write_bytes(b"fake-a")
    clip_b.write_bytes(b"fake-b")
    layout = dc.layout_from_data_dir(data_dir)
    passphrase = secrets.token_hex(12)
    totp_secret = pyotp.random_base32()
    _write_creds(
        layout.creds_file,
        passphrase=passphrase,
        editor_password="editor-pass-16ch",
        totp_secret=totp_secret,
    )
    client = AtrapaDemoClient()
    monkeypatch.setattr(precompute_demo, "POLL_SECONDS", 0.0)

    code = precompute_demo.main(
        [
            "--input",
            str(clip_a),
            "--input",
            str(clip_b),
            "--data-dir",
            str(data_dir),
        ],
        client_factory=lambda: client,
        start_server_fn=lambda _creds: None,
    )
    assert code == 0
    assert client.uploaded == ["proba_a.mp4", "proba_b.mp4"]
    index = dc.load_jobs_index(layout.jobs_index)
    assert set(index["jobs"]) == {"proba_a", "proba_b"}
    log_text = layout.precompute_log.read_text(encoding="utf-8")
    assert passphrase not in log_text
    assert totp_secret not in log_text
    assert "editor-pass-16ch" not in log_text


def test_precompute_dry_run_hides_secrets(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    data_dir = tmp_path / "demo-test"
    clip = tmp_path / "krotki.mp4"
    clip.write_bytes(b"fake")
    layout = dc.layout_from_data_dir(data_dir)
    passphrase = secrets.token_hex(12)
    totp_secret = pyotp.random_base32()
    _write_creds(
        layout.creds_file,
        passphrase=passphrase,
        editor_password="editor-pass-16ch",
        totp_secret=totp_secret,
    )
    code = precompute_demo.main(["--input", str(clip), "--data-dir", str(data_dir), "--dry-run"])
    captured = capsys.readouterr()
    out = captured.out + captured.err
    assert code == 0
    assert "krotki.mp4" in out
    assert str(layout.precompute_log) in out
    assert str(layout.creds_file) in out
    assert "git check-ignore" in out
    assert passphrase not in out
    assert totp_secret not in out
    assert not layout.precompute_log.exists()


def test_prepare_demo_output_hides_secrets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    data_dir = tmp_path / "demo-test"
    passphrase = secrets.token_hex(12)
    editor_totp = pyotp.random_base32()
    authorized_totp = pyotp.random_base32()
    editor_password = secrets.token_hex(8)
    authorized_password = secrets.token_hex(8)
    secrets_out = {
        "editor": editor_totp,
        "authorized": authorized_totp,
    }

    monkeypatch.setattr(prepare_demo, "_check_recordings", lambda: 0)
    monkeypatch.setattr(prepare_demo, "_make_live_clip", lambda *_a, **_k: None)
    monkeypatch.setattr(prepare_demo, "_run_doctor", lambda: 0)
    monkeypatch.setattr(
        prepare_demo,
        "_new_credentials",
        lambda: {
            "master_passphrase": passphrase,
            "users": {
                "editor": {
                    "role": "editor",
                    "password": editor_password,
                    "totp_secret": "",
                },
                "authorized": {
                    "role": "authorized",
                    "password": authorized_password,
                    "totp_secret": "",
                },
            },
        },
    )

    sys_path_inserted = str(dc.ROOT / "src")
    monkeypatch.syspath_prepend(sys_path_inserted)
    import security

    monkeypatch.setattr(security, "configure", lambda *a, **k: None)
    monkeypatch.setattr(security, "reset", lambda: None)
    monkeypatch.setattr(
        security,
        "create_user",
        lambda login, password, role="editor": secrets_out[login],
    )
    monkeypatch.setattr(prepare_demo, "user_exists", lambda *_a, **_k: False)

    code = prepare_demo.main(["--data-dir", str(data_dir)])
    captured = capsys.readouterr()
    out = captured.out + captured.err
    assert code == 0
    layout = dc.layout_from_data_dir(data_dir)
    stored = dc.load_credentials(layout.creds_file)
    assert stored is not None
    assert stored["master_passphrase"] == passphrase
    env_text = layout.set_env_ps1.read_text(encoding="utf-8")
    assert passphrase in env_text
    for secret in (
        passphrase,
        editor_totp,
        authorized_totp,
        editor_password,
        authorized_password,
    ):
        assert secret not in out
    assert "otpauth://" not in out
    log_path = layout.precompute_log
    if log_path.exists():
        log_text = log_path.read_text(encoding="utf-8")
        for secret in (passphrase, editor_totp, authorized_totp):
            assert secret not in log_text
