"""Add a small, repeatable local showcase dataset without deleting shop data.

Run from the repository root:
    .venv\\Scripts\\python.exe scripts\\seed_showcase.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlmodel import Session  # noqa: E402

from app.config import settings  # noqa: E402
from app.db import engine, init_db  # noqa: E402
from app.seed import seed_showcase  # noqa: E402


def main() -> None:
    if not settings.DATABASE_URL.startswith("sqlite"):
        raise RuntimeError("The showcase seeder only supports a local SQLite database.")
    init_db()
    with Session(engine) as session:
        seed_showcase(session)
    print("Showcase data is ready. Existing shop and customer records were preserved.")
    print("No WhatsApp message was sent; reminders use the app's configured delivery mode.")


if __name__ == "__main__":
    main()
