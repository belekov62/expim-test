// Статическая демо-версия: поднимает Python (Pyodide) в браузере и загружает в него код ядра.
// Фронтенд вместо fetch('/api/...') вызывает app.browser.handle(...).
window.EXPIM_STATIC = true;
window.EXPIM_PY = (async () => {
  if (document.readyState === 'loading') await new Promise((r) => document.addEventListener('DOMContentLoaded', r));
  const overlay = document.createElement('div');
  overlay.id = 'pyLoading';
  overlay.innerHTML = '<div><b>Запускаем Python в браузере…</b><br><span>Pyodide + SQLite, первый раз 5–15 секунд</span></div>';
  document.body.appendChild(overlay);
  try {
    const py = await loadPyodide();
    await py.loadPackage('sqlite3');
    const files = await (await fetch('py/manifest.json')).json();
    await Promise.all(files.map(async (f) => {
      const text = await (await fetch('py/' + f)).text();
      const full = '/home/pyodide/' + f;
      py.FS.mkdirTree(full.slice(0, full.lastIndexOf('/')));
      py.FS.writeFile(full, text);
    }));
    py.runPython("import sys\nsys.path.insert(0, '/home/pyodide')\nfrom app.browser import handle");
    const handle = py.globals.get('handle');
    overlay.remove();
    return (method, path, params, body) => handle(method, path, params, body);
  } catch (e) {
    overlay.innerHTML = '<div><b>Не удалось запустить демо</b><br><span>' + String(e) + '</span></div>';
    throw e;
  }
})();
