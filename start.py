import argparse
import os
import shutil
import subprocess
import sys
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def run(command: list[str], cwd: Path = ROOT) -> None:
    subprocess.run(command, cwd=cwd, check=True)


def install_if_changed(marker: Path, manifest: Path, command: list[str], cwd: Path) -> None:
    digest = sha256(manifest.read_bytes()).hexdigest()
    if marker.is_file() and marker.read_text() == digest:
        return
    run(command, cwd)
    marker.write_text(digest)


def main() -> None:
    parser = argparse.ArgumentParser(description="启动本机笔记采集工具")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()

    if sys.version_info < (3, 11):
        parser.exit(1, "需要 Python 3.11 或更高版本。\n")
    npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
    if npm is None:
        parser.exit(1, "需要已安装的 Node.js 和 npm。\n")

    venv = ROOT / ".venv"
    python = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not python.exists():
        run([sys.executable, "-m", "venv", str(venv)])
    install_if_changed(
        venv / ".xhs-requirements", ROOT / "backend/requirements.txt",
        [str(python), "-m", "pip", "install", "--disable-pip-version-check", "-r", "backend/requirements.txt"], ROOT,
    )

    frontend = ROOT / "frontend"
    install_if_changed(frontend / "node_modules/.xhs-lock", frontend / "package-lock.json", [npm, "ci"], frontend)
    run([npm, "run", "build"], frontend)
    run([
        str(python), "-m", "uvicorn", "backend.main:app", "--host", "127.0.0.1",
        "--port", str(args.port), "--workers", "1", "--timeout-graceful-shutdown", "2",
    ])


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except subprocess.CalledProcessError as error:
        raise SystemExit(error.returncode) from None
