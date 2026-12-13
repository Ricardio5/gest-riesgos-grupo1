import json
from pathlib import Path
import time
import pandas as pd
import requests

BASE_DIR = Path(__file__).resolve().parents[2]
LOAD_DIR = BASE_DIR / "etl" / "load"
FUENTES_DIR = BASE_DIR / "etl" / "fuentes"
GEO_DISTRITAL = BASE_DIR / "app" / "datos" / "peru_distrital_simple.geojson"
FUENTE_RESPALDO = FUENTES_DIR / "refugios_base.csv"
SALIDA_CSV = LOAD_DIR / "refugios.csv"

COLUMNAS_REFUGIOS = ["osm_id", "nombre", "tipo", "latitud", "longitud", "ubigeo"]

ENDPOINTS = [
    "https://overpass-api.de/api/interpreter",
    "https://lz4.overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
]

HEADERS = {
    "User-Agent": "gest-riesgos-grupo1-unalm/1.0 (proyecto-academico-el-nino)"
}

# Bounding box general del Perú (lat_sur, lon_oeste, lat_norte, lon_este)
PERU_BBOX = (-18.36, -81.35, -0.03, -68.65)


def generar_bloques_peru(
    bbox: tuple[float, float, float, float] = PERU_BBOX,
    filas_lat: int = 6,
    cols_lon: int = 4,
) -> list[tuple[float, float, float, float]]:
    lat_sur, lon_oeste, lat_norte, lon_este = bbox
    d_lat = (lat_norte - lat_sur) / filas_lat
    d_lon = (lon_este - lon_oeste) / cols_lon
    bloques = []
    for i in range(filas_lat):
        s = round(lat_sur + i * d_lat, 4)
        n = round(lat_sur + (i + 1) * d_lat, 4)
        for j in range(cols_lon):
            w = round(lon_oeste + j * d_lon, 4)
            e = round(lon_oeste + (j + 1) * d_lon, 4)
            bloques.append((s, w, n, e))
    return bloques


def consultar_overpass_bloque(bbox: tuple[float, float, float, float]) -> dict:
    sur, oeste, norte, este = bbox
    consulta = f"""
    [out:json][timeout:25];
    (
      node["leisure"~"^(park|recreation_ground|stadium)$"]({sur},{oeste},{norte},{este});
      way["leisure"~"^(park|recreation_ground|stadium)$"]({sur},{oeste},{norte},{este});
      node["amenity"~"^(school|hospital)$"]({sur},{oeste},{norte},{este});
      way["amenity"~"^(school|hospital)$"]({sur},{oeste},{norte},{este});
    );
    out center;
    """
    ultimo_error = None
    for url in ENDPOINTS:
        for _ in range(2):
            try:
                resp = requests.post(
                    url,
                    data={"data": consulta},
                    headers=HEADERS,
                    timeout=30,
                )
                resp.raise_for_status()
                if not resp.text.strip():
                    raise ValueError("Respuesta vacía de Overpass")
                return resp.json()
            except (requests.RequestException, ValueError) as exc:
                ultimo_error = exc
                time.sleep(2.0)
    raise RuntimeError(f"Bloque {bbox} sin respuesta: {ultimo_error}")


def consultar_overpass_peru() -> dict:
    bloques = generar_bloques_peru()
    elementos_por_id = {}
    bloques_ok = 0

    for idx, bloque in enumerate(bloques, start=1):
        try:
            data = consultar_overpass_bloque(bloque)
            bloques_ok += 1
            for el in data.get("elements", []):
                clave = f"{el.get('type', 'elem')}_{el.get('id')}"
                elementos_por_id[clave] = el
            print(f"[OVERPASS] Bloque {idx}/{len(bloques)} {bloque} -> acumulado: {len(elementos_por_id)}")
        except RuntimeError as exc:
            print(f"[AVISO] Bloque {idx}/{len(bloques)} {bloque} omitido: {exc}")
        time.sleep(2.0)

    if bloques_ok == 0:
        raise RuntimeError("Ningún bloque del Perú respondió en Overpass.")

    return {"elements": list(elementos_por_id.values())}


ETIQUETAS_TIPO = {
    "park": "Parque",
    "school": "Colegio",
    "hospital": "Hospital",
    "recreation_ground": "Espacio recreativo",
    "stadium": "Estadio",
}


def limpiar_nombre(nombre_raw: str | None, tipo: str) -> str:
    base_tipo = ETIQUETAS_TIPO.get(tipo, tipo.replace("_", " ").title() or "Espacio abierto")
    if not nombre_raw:
        return base_tipo
    limpio = str(nombre_raw).strip()
    if not limpio or "sin nombre" in limpio.lower():
        return base_tipo
    return limpio


def normalizar_elementos(data: dict) -> pd.DataFrame:
    filas = []
    for el in data.get("elements", []):
        tags = el.get("tags", {})
        lat = el.get("lat")
        lon = el.get("lon")
        if lat is None or lon is None:
            centro = el.get("center", {})
            lat = centro.get("lat")
            lon = centro.get("lon")
        if lat is None or lon is None:
            continue

        tipo = tags.get("leisure") or tags.get("amenity") or "espacio_abierto"
        nombre = limpiar_nombre(tags.get("name") or tags.get("official_name"), tipo)

        filas.append(
            {
                "osm_id": f"{el.get('type', 'elem')}_{el.get('id')}",
                "nombre": nombre,
                "tipo": tipo,
                "latitud": round(float(lat), 6),
                "longitud": round(float(lon), 6),
                "ubigeo": pd.NA,
            }
        )

    df = pd.DataFrame(filas)
    if df.empty:
        return pd.DataFrame(columns=COLUMNAS_REFUGIOS)
    return df.drop_duplicates(subset=["osm_id"]).reset_index(drop=True)


def cargar_respaldo() -> pd.DataFrame:
    if FUENTE_RESPALDO.exists() and FUENTE_RESPALDO.stat().st_size > 0:
        df = pd.read_csv(FUENTE_RESPALDO, dtype={"ubigeo": str})
        if not df.empty and "nombre" in df.columns:
            tipos = (
                df["tipo"]
                if "tipo" in df.columns
                else pd.Series(["espacio_abierto"] * len(df), index=df.index)
            )
            df["nombre"] = [limpiar_nombre(nom, tip) for nom, tip in zip(df["nombre"], tipos)]
        print(f"[RESPALDO] Cargados {len(df)} registros desde {FUENTE_RESPALDO.name}.")
        return df
    print("[AVISO] refugios_base.csv está vacío o no existe.")
    return pd.DataFrame(columns=COLUMNAS_REFUGIOS)


def _punto_en_anillo(lon: float, lat: float, anillo: list[list[float]]) -> bool:
    dentro = False
    n = len(anillo)
    if n < 3:
        return False
    j = n - 1
    for i in range(n):
        xi, yi = anillo[i][0], anillo[i][1]
        xj, yj = anillo[j][0], anillo[j][1]
        cruza = ((yi > lat) != (yj > lat)) and (
            lon < (xj - xi) * (lat - yi) / ((yj - yi) if (yj - yi) != 0 else 1e-12) + xi
        )
        if cruza:
            dentro = not dentro
        j = i
    return dentro


def _punto_en_geometria(lon: float, lat: float, geom: dict) -> bool:
    gtype = geom.get("type")
    coords = geom.get("coordinates", [])
    if gtype == "Polygon":
        if not coords:
            return False
        if not _punto_en_anillo(lon, lat, coords[0]):
            return False
        for hueco in coords[1:]:
            if _punto_en_anillo(lon, lat, hueco):
                return False
        return True
    if gtype == "MultiPolygon":
        for poligono in coords:
            if not poligono:
                continue
            if _punto_en_anillo(lon, lat, poligono[0]):
                en_hueco = any(_punto_en_anillo(lon, lat, hueco) for hueco in poligono[1:])
                if not en_hueco:
                    return True
        return False
    return False


def _bbox_geometria(geom: dict) -> tuple[float, float, float, float]:
    lons, lats = [], []

    def recorrer(obj):
        if isinstance(obj, (list, tuple)):
            if len(obj) >= 2 and isinstance(obj[0], (int, float)) and isinstance(obj[1], (int, float)):
                lons.append(float(obj[0]))
                lats.append(float(obj[1]))
            else:
                for item in obj:
                    recorrer(item)

    recorrer(geom.get("coordinates", []))
    if not lons or not lats:
        return (0.0, 0.0, 0.0, 0.0)
    return (min(lats), min(lons), max(lats), max(lons))


def cargar_poligonos_distritales() -> list[tuple[str, tuple[float, float, float, float], dict]]:
    if not GEO_DISTRITAL.exists():
        print(f"[AVISO] No se encontró {GEO_DISTRITAL}; se mantendrá ubigeo existente o 150101.")
        return []
    with GEO_DISTRITAL.open("r", encoding="utf-8") as f:
        data = json.load(f)
    poligonos = []
    for feat in data.get("features", []):
        props = feat.get("properties") or {}
        ub = str(props.get("IDDIST") or "").strip().zfill(6)
        geom = feat.get("geometry")
        if ub and geom:
            poligonos.append((ub, _bbox_geometria(geom), geom))
    return poligonos


def asignar_ubigeo(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df
    df = df.dropna(subset=["latitud", "longitud"]).copy()
    poligonos = cargar_poligonos_distritales()

    ubigeos = []
    for _, fila in df.iterrows():
        lat = float(fila["latitud"])
        lon = float(fila["longitud"])

        asignado = None
        for ub, (s, w, n, e), geom in poligonos:
            if s <= lat <= n and w <= lon <= e and _punto_en_geometria(lon, lat, geom):
                asignado = ub
                break

        # Respaldo por cercanía al centro del bbox si el punto cae justo en borde/costa
        if not asignado and poligonos:
            mejor_ub = None
            mejor_dist2 = float("inf")
            for ub, (s, w, n, e), _ in poligonos:
                if (s - 0.03) <= lat <= (n + 0.03) and (w - 0.03) <= lon <= (e + 0.03):
                    clat = (s + n) / 2
                    clon = (w + e) / 2
                    d2 = (lat - clat) ** 2 + (lon - clon) ** 2
                    if d2 < mejor_dist2:
                        mejor_dist2 = d2
                        mejor_ub = ub
            asignado = mejor_ub

        if not asignado:
            ubigeo_actual = fila.get("ubigeo")
            if pd.notna(ubigeo_actual) and str(ubigeo_actual).strip() not in ("", "nan", "None"):
                asignado = str(ubigeo_actual).strip().zfill(6)
            else:
                asignado = "150101"

        ubigeos.append(asignado)

    df["ubigeo"] = ubigeos
    return df


def main() -> None:
    LOAD_DIR.mkdir(parents=True, exist_ok=True)
    FUENTES_DIR.mkdir(parents=True, exist_ok=True)
    df_refugios = pd.DataFrame(columns=COLUMNAS_REFUGIOS)

    try:
        raw_json = consultar_overpass_peru()
        df_extraido = normalizar_elementos(raw_json)
        if not df_extraido.empty:
            df_refugios = df_extraido
            print(f"Obtenidos {len(df_refugios)} registros en Perú desde Overpass API.")
        else:
            print("[AVISO] Overpass devolvió 0 registros.")
    except RuntimeError as exc:
        print(f"[AVISO] Overpass no disponible: {exc}")

    if df_refugios.empty:
        df_refugios = cargar_respaldo()

    for col in COLUMNAS_REFUGIOS:
        if col not in df_refugios.columns:
            df_refugios[col] = pd.NA

    df_refugios = asignar_ubigeo(df_refugios)
    df_refugios = df_refugios[COLUMNAS_REFUGIOS]

    df_refugios.to_csv(SALIDA_CSV, index=False, encoding="utf-8-sig")
    print(f"Guardados {len(df_refugios)} registros limpios en {SALIDA_CSV}")

    if not df_refugios.empty:
        df_refugios.to_csv(FUENTE_RESPALDO, index=False, encoding="utf-8-sig")
        print(f"Respaldo sincronizado en {FUENTE_RESPALDO}")


if __name__ == "__main__":
    main()