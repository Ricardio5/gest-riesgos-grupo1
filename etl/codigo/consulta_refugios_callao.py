from pathlib import Path
import pandas as pd

BASE_DIR = Path(__file__).resolve().parents[2]
REFUGIOS_CSV = BASE_DIR / "etl" / "load" / "refugios_callao.csv"
COLUMNAS = ["osm_id", "nombre", "tipo", "latitud", "longitud", "ubigeo", "categoria"]


def cargar_refugios() -> pd.DataFrame:
    if not REFUGIOS_CSV.exists():
        return pd.DataFrame(columns=COLUMNAS)
    df = pd.read_csv(REFUGIOS_CSV, dtype={"ubigeo": str})
    if "ubigeo" in df.columns:
        df["ubigeo"] = df["ubigeo"].fillna("").astype(str).str.strip().str.zfill(6)
    return df


def obtener_refugios_por_ubigeo(ubigeo: str, limite: int = 10) -> pd.DataFrame:
    df = cargar_refugios()
    if df.empty or not ubigeo:
        return pd.DataFrame(columns=COLUMNAS)
    ubigeo_limpio = str(ubigeo).strip().zfill(6)
    filtrados = df[df["ubigeo"] == ubigeo_limpio]
    return filtrados.head(limite).reset_index(drop=True)
