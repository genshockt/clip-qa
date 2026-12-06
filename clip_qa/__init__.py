"""clip-qa: one entry point that runs every pre-post check on a short video and returns PASS/FAIL per check."""
from .checks import run_checks, verdict, load_rules  # noqa: F401

__version__ = "0.1.0"
