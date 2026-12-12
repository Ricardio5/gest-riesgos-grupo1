"""Automatiza una múltiple descarga del Censo 2025 (INEI)

Todos los archivos se almacenan en elt/fuentes/inei_censo2025. Se ejecuta una sola vez.
"""
# Importación de librerias
from pathlib import Path
import time
import urllib.request
import urllib.error

# Link a extraer
BASE = ("https://proyectos.inei.gob.pe/dir-segmentacion-ci/postcensal/prod/adjuntos/"
        "censos-2025/descarga_datos/tabulados/{codigo}/poblacion/{archivo}")

# Secciones del censo de ínteres
ARCHIVOS = ["Indicadores_demograficos.xlsx", "Discapacidad.xlsx"]

# Departamentos de Interes, Lima = 15, Lima Centro: 26, Lima Metropolitana: 27
CODIGOS = [f"{i:02d}" for i in range(1, 26) if i != 15] + ["26", "27"]

# Destino donde van los archivos descargados
DESTINO = Path(__file__).resolve().parents[1] / "fuentes" / "inei_censo2025"

# Descarga únicamente si el archivo no existe o esta vacio
def descargar(url: str, ruta: Path) -> str:
    if ruta.exists() and ruta.stat().st_size > 0:
        return "ya existe"
    req = urllib.request.Request(url, headers={"User-Agent": "gest-riesgos-grupo1 (proyecto academico)"})
    try:
        # Empieza la descarga
        with urllib.request.urlopen(req, timeout=60) as r:
            ruta.write_bytes(r.read())
        return f"ok ({ruta.stat().st_size / 1e6:.1f} MB)"
    except urllib.error.HTTPError as e: # Respuesta = Error
        return f"ERROR HTTP {e.code}"
    except urllib.error.URLError as e: # No conexión
        return f"ERROR {e.reason}"


def main() -> None:
    # Crea la carpeta si no existe
    DESTINO.mkdir(parents=True, exist_ok=True)
    errores = 0
    # Descarga los 52 csv.
    for codigo in CODIGOS:
        for archivo in ARCHIVOS:
            # Nombre de archivo
            ruta = DESTINO / f"{codigo}_{archivo}"
            # Rellena BASE y descarga
            estado = descargar(BASE.format(codigo=codigo, archivo=archivo), ruta)
            errores += estado.startswith("ERROR")
            print(f"{codigo} {archivo:32s} {estado}")
            time.sleep(0.5)  # no saturar el servidor del INEI
    print(f"\nListo. Archivos en {DESTINO} | errores: {errores}")

# Solo corre cuando se ejecuta manualmente
if __name__ == "__main__":
    main()
