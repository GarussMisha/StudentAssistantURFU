"""Сценарий scripts/deploy.sh на подставных git/docker/curl/sleep."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BASH = shutil.which("bash")


def _fake_command(path: Path, body: str) -> None:
    path.write_text("#!/usr/bin/env bash\n" + body, encoding="utf-8", newline="\n")
    path.chmod(0o755)


@pytest.fixture
def harness(tmp_path):
    if BASH is None:
        pytest.skip("bash недоступен для проверки стадий deploy.sh")
    repo = tmp_path / "repo"
    scripts = repo / "scripts"
    scripts.mkdir(parents=True)
    shutil.copy(ROOT / "scripts" / "deploy.sh", scripts / "deploy.sh")

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "calls.log"

    _fake_command(
        bin_dir / "git",
        'printf "git %s\\n" "$*" >> "$FAKE_LOG"\n'
        'if [ "${FAKE_GIT_PULL_EXIT:-0}" != "0" ] && [ "$1" = "pull" ]; then exit 1; fi\n'
        'case "$1" in\n'
        "  symbolic-ref) exit 0;;\n"
        "  rev-parse) echo abc1234;;\n"
        "  *) exit 0;;\n"
        "esac\n",
    )
    _fake_command(
        bin_dir / "docker",
        'printf "docker %s (APP_VERSION=%s)\\n" "$*" "$APP_VERSION" >> "$FAKE_LOG"\n'
        'if [ "${FAKE_DOCKER_PULL_EXIT:-0}" != "0" ]; then\n'
        '  case " $* " in *" pull "*) exit 1;; esac\n'
        'fi\n',
    )
    _fake_command(
        bin_dir / "curl",
        'printf "curl %s\\n" "$*" >> "$FAKE_LOG"\n'
        "exit \"${FAKE_CURL_EXIT:-0}\"\n",
    )
    _fake_command(
        bin_dir / "sleep",
        'printf "sleep %s\\n" "$*" >> "$FAKE_LOG"\n'
        "exit 0\n",
    )

    env = os.environ.copy()
    env["PATH"] = str(bin_dir) + os.pathsep + env.get("PATH", "")
    env["FAKE_LOG"] = str(log)
    return repo, env, log


def _run_deploy(repo, env):
    return subprocess.run(
        [BASH, "scripts/deploy.sh"],
        cwd=repo,
        env=env,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def test_deploy_order_flags_and_healthcheck(harness):
    repo, env, log = harness

    result = _run_deploy(repo, env)

    assert result.returncode == 0, result.stderr
    lines = log.read_text(encoding="utf-8").splitlines()
    assert "git pull --ff-only" in lines
    assert lines.index("git symbolic-ref -q HEAD") < lines.index("git pull --ff-only")
    pull = next(line for line in lines if "docker compose" in line and " pull " in line)
    build = next(line for line in lines if "docker compose" in line and " build " in line)
    rev_parse = lines.index("git rev-parse --short HEAD")
    assert lines.index("git pull --ff-only") < rev_parse < lines.index(build)
    migrate = next(line for line in lines if "docker compose run --rm migrate" in line)
    up = next(line for line in lines if "docker compose up -d" in line)
    assert "postgres qdrant caddy" in pull
    assert "--profile prod" in pull
    assert "--no-cache" in build
    assert "APP_VERSION=abc1234" in build
    assert " compose build " in build
    assert lines.index(pull) < lines.index(build) < lines.index(migrate) < lines.index(up)
    assert any(line.startswith("curl -fsS ") for line in lines)


def test_deploy_git_pull_failure_stops_before_build(harness):
    repo, env, log = harness
    env["FAKE_GIT_PULL_EXIT"] = "1"

    result = _run_deploy(repo, env)

    assert result.returncode != 0
    lines = log.read_text(encoding="utf-8").splitlines()
    assert "git pull --ff-only" in lines
    assert not any("rev-parse" in line for line in lines)
    assert not any(line.startswith("docker ") for line in lines)


def test_deploy_pull_failure_stops_before_build(harness):
    repo, env, log = harness
    env["FAKE_DOCKER_PULL_EXIT"] = "1"

    result = _run_deploy(repo, env)

    assert result.returncode != 0
    assert "не удалось скачать закреплённые образы" in result.stderr
    lines = log.read_text(encoding="utf-8").splitlines()
    assert not any(" build " in line for line in lines)
    assert not any("run --rm migrate" in line for line in lines)
    assert not any(" up -d" in line for line in lines)


def test_deploy_healthcheck_timeout_returns_one(harness):
    repo, env, log = harness
    env["FAKE_CURL_EXIT"] = "1"

    result = _run_deploy(repo, env)

    assert result.returncode == 1
    assert "healthcheck failed" in result.stderr
    lines = log.read_text(encoding="utf-8").splitlines()
    assert sum(1 for line in lines if line.startswith("curl ")) == 30
    assert sum(1 for line in lines if line == "sleep 2") == 30
