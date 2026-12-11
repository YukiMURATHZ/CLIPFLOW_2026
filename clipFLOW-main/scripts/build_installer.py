#!/usr/bin/env python
"""Build Windows installer with Inno Setup."""
import subprocess
import sys
from pathlib import Path

BASE = Path(__file__).parent
ISS = BASE / "installer.iss"
ISCC_PATHS = [
    r"C:\Program Files\Inno Setup 7\ISCC.exe",
    r"C:\Program Files (x86)\Inno Setup 7\ISCC.exe",
    r"C:\Program Files\Inno Setup 6\ISCC.exe",
    r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
    r"C:\Program Files (x86)\Inno Setup 5\ISCC.exe",
]

def find_iscc() -> Path | None:
    for p in ISCC_PATHS:
        if Path(p).exists():
            return Path(p)
    return None

def main():
    iscc = find_iscc()
    if not iscc:
        print("[ERROR] Inno Setup Compiler (ISCC.exe) no encontrado.")
        print("   Descarga e instala Inno Setup 6 desde: https://jrsoftware.org/isdl.php")
        print(f"   Rutas buscadas: {ISCC_PATHS}")
        return 1

    print(f"[OK] ISCC encontrado: {iscc}")
    print("[BUILD] Compilando instalador...")

    result = subprocess.run([str(iscc), str(ISS)], cwd=BASE)
    if result.returncode == 0:
        output_dir = BASE / "installer_output"
        exes = list(output_dir.glob("*.exe"))
        if exes:
            print(f"[SUCCESS] Instalador creado: {exes[0]}")
            print(f"   Tamano: {exes[0].stat().st_size / 1024 / 1024:.1f} MB")
        else:
            print("[SUCCESS] Compilacion exitosa (ver installer_output/)")
        return 0
    else:
        print(f"[ERROR] Error compilando (codigo {result.returncode})")
        return result.returncode

if __name__ == "__main__":
    sys.exit(main())