"""Everything `ml/` imports must parse on Python 3.13, where training runs."""
# `ruff format` rewrites `except (A, B):` to a form that is a SyntaxError there; `# fmt:
# skip` prevents it. The parse check needs no 3.13, so it runs in CI; the subprocess
# check needs `.venv-ml`.

import ast
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
ML_PYTHON = REPO_ROOT / ".venv-ml" / "bin" / "python"
ML_VENV_VERSION = (3, 13)

# The torch-free entry points. Importing these pulls in the whole radarvan
# surface ml/ depends on (api_types, db, matches, repositories, ...).
ML_ENTRY_POINTS = ["ml.features", "ml.snapshot", "ml.split"]


def _radarvan_modules_reachable_from_ml() -> list[Path]:
    """Files of the radarvan modules ml imports, read from `sys.modules`."""
    for name in ML_ENTRY_POINTS:
        __import__(name)
    paths = {
        Path(mod.__file__)
        for name, mod in sys.modules.items()
        if name.split(".")[0] == "radarvan"
        and getattr(mod, "__file__", None)
        and str(mod.__file__).endswith(".py")
    }
    return sorted(paths)


def _ml_package_sources() -> list[Path]:
    """Every source file in the two ML packages themselves."""
    return sorted(
        path
        for pkg in ("ml", "ml_win_prediction_over_time")
        for path in (REPO_ROOT / pkg).rglob("*.py")
        if "__pycache__" not in path.parts
    )


REACHABLE = _radarvan_modules_reachable_from_ml() + _ml_package_sources()


def test_the_reachable_set_is_not_empty() -> None:
    """Guards the guard: an import change must not silently empty the list."""
    assert len(REACHABLE) > 10


@pytest.mark.parametrize("path", REACHABLE, ids=lambda p: p.name)
def test_module_parses_under_the_ml_venv_python(path: Path) -> None:
    major, minor = ML_VENV_VERSION
    try:
        ast.parse(path.read_text(), filename=str(path), feature_version=minor)
    except SyntaxError as e:  # pragma: no cover - only on a real regression
        pytest.fail(
            f"{path.relative_to(REPO_ROOT)} does not parse on Python "
            f"{major}.{minor}, which is what ml/ trains under: {e}\n"
            "If this is an `except A, B:` clause, parenthesize it and add "
            "`# fmt: skip` so ruff format does not undo it."
        )


@pytest.mark.slow
@pytest.mark.skipif(
    not ML_PYTHON.exists(), reason="ml training venv (.venv-ml) not built here"
)
@pytest.mark.parametrize(
    "module",
    [
        *ML_ENTRY_POINTS,
        # The other package trains under the same venv and has its own entry
        # points; importing them catches breakage a parse check cannot see.
        "ml_win_prediction_over_time.split",
        "ml_win_prediction_over_time.train",
        "ml_win_prediction_over_time.predict",
        "ml_win_prediction_over_time.export",
        "ml_win_prediction_over_time.rolling_eval",
        "ml_win_prediction_over_time.gbdt",
    ],
)
def test_module_imports_under_ml_venv(module: str) -> None:
    result = subprocess.run(  # noqa: S603
        [str(ML_PYTHON), "-c", f"import {module}"],
        cwd=REPO_ROOT,
        env={"PYTHONPATH": str(REPO_ROOT), "PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, (
        f"{module} does not import under {ML_PYTHON}:\n{result.stderr}"
    )
