import os
import subprocess
import sys

SLOW = {"openpyxl", "textual", "statistics", "trendline.model"}


def test_a_simple_command_loads_nothing_slow(data_dir):
    """If this fails, an import of one of these needs to be `lazy`."""
    script = (
        "import sys\n"
        "from trendline.cli import app\n"
        "app(['breaks', 'list'], standalone_mode=False)\n"
        "print(*sys.modules)"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        env=os.environ | {"TRENDLINE_DATA_DIR": str(data_dir)},
        capture_output=True,
        text=True,
        check=True,
    )

    assert SLOW & set(result.stdout.split()) == set()
