"""اجرای برنامه با ``farshban`` یا ``python -m farshban``."""

from __future__ import annotations

import uvicorn

from farshban.config import get_settings


def main() -> None:
    settings = get_settings()
    uvicorn.run(
        "farshban.main:app",
        host=settings.host,
        port=settings.port,
        reload=False,
    )


if __name__ == "__main__":
    main()
