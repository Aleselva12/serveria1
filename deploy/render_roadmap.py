"""Copy the current Home project status where the frontend build can read it."""
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]


if __name__=='__main__':
    # Frontend Docker/check builds receive only frontend/, never the sibling docs/.
    (ROOT/'frontend/src/project-status.generated.json').write_text(
        (ROOT/'docs/project-status.json').read_text(encoding='utf-8'),encoding='utf-8')
