import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
D = ROOT / "data" / "sample_project"


@pytest.fixture(scope="session", autouse=True)
def sample_data():
    if not (D / "ground_truth.json").exists():
        subprocess.check_call([sys.executable, str(ROOT / "data" / "make_sample_project.py")])
    return D


@pytest.fixture
def truth():
    return json.loads((D / "ground_truth.json").read_text())


@pytest.fixture
def oracle():
    from amber_suite.testing import OracleLLM

    def make(mutate=None):
        return OracleLLM(D / "ground_truth.json", mutate)

    return make


@pytest.fixture
def pkg():
    from amber_suite.core.schemas import PackageContext

    return PackageContext(**json.loads((D / "package.json").read_text()))
