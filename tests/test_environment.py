import importlib
import os
import pkgutil
import subprocess
import sys

import pytest

import FRS
from FRS.__main__ import main

pytestmark = pytest.mark.windows


def test_all_modules_import_without_network():
    for module in pkgutil.walk_packages(FRS.__path__, prefix="FRS."):
        importlib.import_module(module.name)


def test_environment_command_is_safe(capsys):
    main(["--check-environment"])
    assert "수집·DB 접속·학습 미실행" in capsys.readouterr().out


def test_no_arguments_prints_help(capsys):
    main([])
    assert "--check-environment" in capsys.readouterr().out


def test_environment_command_prints_korean_on_a_non_korean_locale():
    result = subprocess.run(
        [sys.executable, "-m", "FRS", "--check-environment"],
        env={**os.environ, "PYTHONIOENCODING": "cp1252"},
        capture_output=True,
        check=True,
    )
    assert "수집·DB 접속·학습 미실행" in result.stdout.decode("utf-8")
