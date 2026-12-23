"""Собирает статическую демо-версию в dist/ (для Netlify и любого статического хостинга).

В браузере код ядра (app/*.py, SQL, тестовые данные) выполняет Pyodide — Python,
скомпилированный в WebAssembly. Сервер не нужен; FastAPI-слой (app/main.py) не копируется.
"""
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
PYODIDE = "https://cdn.jsdelivr.net/pyodide/v0.27.2/full/pyodide.js"
SKIP = {"app/main.py", "app/mcp_server.py"}


def main():
    shutil.rmtree(DIST, ignore_errors=True)
    (DIST / "py").mkdir(parents=True)

    files = []
    for pattern in ("app/*.py", "app/schema.sql", "app/sql/*.sql", "mock_api/*.json", "mock_api/extended/*.json"):
        for src in sorted(ROOT.glob(pattern)):
            rel = src.relative_to(ROOT).as_posix()
            if rel in SKIP:
                continue
            dst = DIST / "py" / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            files.append(rel)
    (DIST / "py" / "manifest.json").write_text(json.dumps(files, indent=1), encoding="utf-8")

    html = (ROOT / "app/static/index.html").read_text(encoding="utf-8")
    marker = "<!--STATIC_MODE-->"
    assert marker in html, "в index.html нет маркера статического режима"
    html = html.replace(marker, '<script src="%s"></script>\n<script src="static-mode.js"></script>' % PYODIDE)
    (DIST / "index.html").write_text(html, encoding="utf-8")
    shutil.copy2(ROOT / "app/static/static-mode.js", DIST / "static-mode.js")
    print("dist/: %d файлов кода и данных" % len(files))


if __name__ == "__main__":
    main()
