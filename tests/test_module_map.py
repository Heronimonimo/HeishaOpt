"""The package layout (docs/modules.md): the module map is up to date, and models/ stays pure Python (no Home
Assistant import), so its modules run in the tests and the model build as they are."""
import ast, glob, os, subprocess, sys
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
r = subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'module_map.py'), '--check'], capture_output=True, text=True)
assert r.returncode == 0, r.stdout + r.stderr
for p in glob.glob(os.path.join(ROOT, 'custom_components', 'wp_optimizer', 'models', '*.py')):
    for n in ast.walk(ast.parse(open(p, encoding='utf-8').read())):
        mods = [a.name for a in n.names] if isinstance(n, ast.Import) else [n.module or ''] if isinstance(n, ast.ImportFrom) and not n.level else []
        assert not any(m.split('.')[0] in ('homeassistant', 'voluptuous', 'aiohttp') for m in mods), (p, mods)
print("module map up to date; models/ is pure Python")
