import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import uvicorn

from backend.main import create_app


def main() -> None:
    with TemporaryDirectory(prefix="xhs-e2e-") as folder:
        uvicorn.run(
            create_app(Path(folder) / "app.db"), host="127.0.0.1", port=int(sys.argv[1]),
            timeout_graceful_shutdown=2,
        )


if __name__ == "__main__":
    main()
