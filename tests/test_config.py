import pytest
from pydantic import ValidationError

from trainlog.cli import main
from trainlog.config import DEV_JWT_SECRET, Settings


def test_defaults_work_for_development(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TRAINLOG_JWT_SECRET", raising=False)
    settings = Settings(_env_file=None)
    assert settings.environment == "dev"
    assert settings.jwt_secret.get_secret_value() == DEV_JWT_SECRET


def test_environment_variables_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRAINLOG_LOG_LEVEL", "DEBUG")
    monkeypatch.setenv("TRAINLOG_DATABASE_URL", "sqlite://")
    settings = Settings(_env_file=None)
    assert settings.log_level == "DEBUG"
    assert settings.database_url == "sqlite://"


def test_secret_is_hidden_in_repr() -> None:
    settings = Settings(_env_file=None, jwt_secret="x" * 40)
    assert "x" * 40 not in repr(settings)


@pytest.mark.parametrize("secret", [DEV_JWT_SECRET, "too-short"])
def test_prod_refuses_weak_secret(secret: str) -> None:
    with pytest.raises(ValidationError, match="JWT_SECRET"):
        Settings(_env_file=None, environment="prod", jwt_secret=secret)


def test_prod_accepts_strong_secret() -> None:
    settings = Settings(_env_file=None, environment="prod", jwt_secret="s" * 40)
    assert settings.environment == "prod"


def test_cli_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        main(["--version"])
    assert exit_info.value.code == 0
    assert "trainlog 0.1.0" in capsys.readouterr().out
