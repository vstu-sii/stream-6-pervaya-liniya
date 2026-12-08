"""Load versioned instructions for the application and the Lab 4 experiments."""

from pathlib import Path


PROMPT_DIR = Path(__file__).resolve().parent
SYSTEM_PROMPT_FILES = {
    "A": PROMPT_DIR / "system-a-v1.txt",
    "B": PROMPT_DIR / "system-b-v1.txt",
    "B-compact": PROMPT_DIR / "system-b-compact-v1.txt",
}
SML_DRAFT_FILE = PROMPT_DIR / "sml-v1.txt"
REQUIRED_DETAILS_FILE = PROMPT_DIR / "required-details-v1.txt"


def _read_prompt(path):
    return path.read_text(encoding="utf-8").removesuffix("\n")


VARIANTS = {variant: _read_prompt(SYSTEM_PROMPT_FILES[variant]) for variant in ("A", "B")}
SYSTEM_PROMPT = VARIANTS["A"]
SML_DRAFT_PROMPT = _read_prompt(SML_DRAFT_FILE)
REQUIRED_DETAILS_PROMPT = _read_prompt(REQUIRED_DETAILS_FILE)

# Candidate for the paired cost experiment. Staging continues to select B.
COMPACT_SYSTEM_PROMPT = _read_prompt(SYSTEM_PROMPT_FILES["B-compact"])
