"""Make sure the Python packages a script needs are importable.

If they are missing, create (once) a private venv, pip install them there, and re-run the current
script with that venv's Python. Default venv: ~/.cache/raster-to-svg/venv (override with
RASTER_TO_SVG_VENV). Nothing is installed into the system Python.
"""
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

# import name -> pip name
PACKAGES = {"PIL": "pillow", "numpy": "numpy", "cairosvg": "cairosvg", "vtracer": "vtracer"}


def venv_dir():
    return Path(os.environ.get("RASTER_TO_SVG_VENV", Path.home() / ".cache" / "raster-to-svg" / "venv"))


def ensure(*modules):
    missing = [m for m in modules if importlib.util.find_spec(m) is None]
    if not missing:
        return
    venv = venv_dir()
    py = venv / "bin" / "python"
    if os.environ.get("_R2S_REEXEC") == "2":
        sys.exit(f"Could not import {missing} even after installing them into {venv}.")
    if not py.exists():
        print(f"[setup] creating venv {venv}", file=sys.stderr)
        subprocess.run([sys.executable, "-m", "venv", str(venv)], check=True)
    check = f"import importlib.util as u, sys; sys.exit(any(u.find_spec(m) is None for m in {list(modules)!r}))"
    probe = subprocess.run([str(py), "-c", check], capture_output=True)
    if probe.returncode != 0:
        # install the whole set once, so later scripts do not pay for pip again
        pkgs = sorted(set(PACKAGES.values()) | {PACKAGES.get(m, m) for m in modules})
        print(f"[setup] pip install {' '.join(pkgs)} into {venv} (first run only)", file=sys.stderr)
        subprocess.run([str(py), "-m", "pip", "install", "-q", "--disable-pip-version-check", *pkgs], check=True)
    env = dict(os.environ, _R2S_REEXEC=str(int(os.environ.get("_R2S_REEXEC", "0")) + 1))
    os.execve(str(py), [str(py), *sys.argv], env)


def has(module):
    if importlib.util.find_spec(module) is None:
        return False
    try:
        importlib.import_module(module)
        return True
    except Exception:  # cairosvg raises OSError when the cairo C library is missing
        return False
