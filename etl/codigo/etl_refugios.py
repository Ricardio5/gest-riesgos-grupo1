import json
from pathlib import Path
import time
import pandas as pd
import requests

BASE_DIR = Path(__file__).resolve().parents[2]
LOAD_DIR = BASE_DIR / "etl" / "load"
FUENTES_DIR = BASE_DIR / "etl" / "fuentes"
GEO_DISTRITAL = BASE_DIR / "app" / "datos" / "peru_distrital_simple.geojson"
DIM_UBIGEO = LOAD_DIR / "dim_ubigeo.csv"
FUENTE_RESPALDO = FUENTES_DIR / "refugios_base.csv"
SALIDA_CSV = LOAD_DIR / "refugios.csv"

COLUMNAS_REFUGIOS = ["osm_id", "nombre", "tipo", "latitud", "longitud", "ubigeo"]
UMBRAL_MIN_DEP = 20  # Departamentos con menos de este número de puntos se consultan de nuevo

ENDPOINTS = [
    "https://overpass-api.de/api/interpreter",
    "https://lz4.overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
]

HEADERS = {
    "User-Agent": "gest-riesgos-grupo1-unalm/1.0 (proyecto-academico-el-nino)"
}

PERU_BBOX = (-18.36, -81.35, -0.03, -68.65)

ETIQUETAS_TIPO = {
    "park": "Parque",
    "school": "Colegio",
    "hospital": "Hospital",
    "recreation_ground": "Espacio recreativo",
    "stadium": "Estadio",
    "sports_centre": "Centro deportivo",
    "community_centre": "Local comunal",
    "social_facility": "Centro de apoyo social",
    "townhall": "Municipalidad",
    "assembly_point": "Punto de reunión",
}


def generar_subbloques_bbox(
    bbox: tuple[float, float, float, float],
    filas_lat: int = 2,
    cols_lon: int = 2,
) -> list[tuple[float, float, float, float]]:
    lat_sur, lon_oeste, lat_norte, lon_este = bbox
    if lat_norte <= lat_sur or lon_este <= lon_oeste:
        return [(lat_sur - 0.05, lon_oeste - 0.05, lat_norte + 0.05, lon_este + 0.05)]
    d_lat = (lat_norte - lat_sur) / filas_lat
    d_lon = (lon_este - lon_oeste) / cols_lon
    bloques = []
    for i in range(filas_lat):
        s = round(lat_sur + i * d_lat - 0.01, 4)
        n = round(lat_sur + (i + 1) * d_lat + 0.01, 4)
        for j in range(cols_lon):
            w = round(lon_oeste + j * d_lon - 0.01, 4)
            e = round(lon_oeste + (j + 1) * d_lon + 0.01, 4)
            bloques.append((s, w, n, e))
    return bloques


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


def obtener_bloques_departamentos_faltantes(df_existente: pd.DataFrame) -> list[tuple[str, tuple[float, float, float, float]]]:
    if not DIM_UBIGEO.exists() or not GEO_DISTRITAL.exists():
        return [("PERU", b) for b in generar_subbloques_bbox(PERU_BBOX, filas_lat=6, cols_lon=4)]

    dim = pd.read_csv(DIM_UBIGEO, dtype={"ubigeo": str})
    dim["ubigeo"] = dim["ubigeo"].str.strip().str.zfill(6)

    conteos = {}
    if not df_existente.empty and "ubigeo" in df_existente.columns:
        ub_series = df_existente["ubigeo"].dropna().astype(str).str.strip().str.zfill(6)
        mapa_ub_dep = dict(zip(dim["ubigeo"], dim["departamento"]))
        for ub in ub_series:
            dep = mapa_ub_dep.get(ub)
            if dep:
                conteos[dep] = conteos.get(dep, 0) + 1

    deps_objetivo = [
        dep for dep in sorted(dim["departamento"].dropna().unique())
        if conteos.get(dep, 0) < UMBRAL_MIN_DEP
    ]
    if not deps_objetivo:
        print("[INFO] Todos los departamentos ya superan el umbral mínimo.")
        return []

    ub_a_dep = dict(zip(dim["ubigeo"], dim["departamento"]))
    bbox_por_dep: dict[str, list[float]] = {}

    with GEO_DISTRITAL.open("r", encoding="utf-8") as f:
        geo = json.load(f)

    for feat in geo.get("features", []):
        props = feat.get("properties") or {}
        ub = str(props.get("IDDIST") or "").strip().zfill(6)
        dep = ub_a_dep.get(ub)
        if dep not in deps_objetivo or not feat.get("geometry"):
            continue
        s, w, n, e = _bbox_geometria(feat["geometry"])
        if dep not in bbox_por_dep:
            bbox_por_dep[dep] = [s, w, n, e]
        else:
            b = bbox_por_dep[dep]
            b[0] = min(b[0], s)
            b[1] = min(b[1], w)
            b[2] = max(b[2], n)
            b[3] = max(b[3], e)

    print(f"[OBJETIVO] Departamentos a completar (<{UMBRAL_MIN_DEP} puntos): {', '.join(deps_objetivo)}")
    tareas = []
    for dep in deps_objetivo:
        if dep in bbox_por_dep:
            s, w, n, e = bbox_por_dep[dep]
            # Departamentos extensos se dividen en 2x2 para evitar timeouts de Overpass
            area_span = (n - s) * (e - w)
            filas, cols = (2, 2) if area_span > 4.0 else (1, 1)
            for sub in generar_subbloques_bbox((s, w, n, e), filas_lat=filas, cols_lon=cols):
                tareas.append((dep, sub))
    return tareas


def consultar_overpass_bloque(bbox: tuple[float, float, float, float]) -> dict:
    sur, oeste, norte, este = bbox
    consulta = f"""
    [out:json][timeout:35];
    (
      node["leisure"~"^(park|recreation_ground|stadium|sports_centre)$"]({sur},{oeste},{norte},{este});
      way["leisure"~"^(park|recreation_ground|stadium|sports_centre)$"]({sur},{oeste},{norte},{este});
      node["amenity"~"^(school|hospital|community_centre|social_facility|townhall)$"]({sur},{oeste},{norte},{este});
      way["amenity"~"^(school|hospital|community_centre|social_facility|townhall)$"]({sur},{oeste},{norte},{este});
      node["emergency"="assembly_point"]({sur},{oeste},{norte},{este});
      way["emergency"="assembly_point"]({sur},{oeste},{norte},{este});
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
                    timeout=40,
                )
                resp.raise_for_status()
                if not resp.text.strip():
                    raise ValueError("Respuesta vacía de Overpass")
                return resp.json()
            except (requests.RequestException, ValueError) as exc:
                ultimo_error = exc
                time.sleep(2.5)
    raise RuntimeError(f"Bloque {bbox} sin respuesta: {ultimo_error}")


def limpiar_nombre(nombre_raw: str | None, tipo: str) -> str:
    base_tipo = ETIQUETAS_TIPO.get(tipo, tipo.replace("_", " ").title() or "Espacio abierto")
    if not nombre_raw:
        return base_tipo
    limpio = str(nombre_raw).strip()
    if not limpio or limpio.lower() in ("nan", "none") or "sin nombre" in limpio.lower():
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

        tipo = tags.get("emergency") or tags.get("leisure") or tags.get("amenity") or "espacio_abierto"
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


def cargar_datos_actuales() -> pd.DataFrame:
    partes = []
    for ruta in (SALIDA_CSV, FUENTE_RESPALDO):
        if ruta.exists() and ruta.stat().st_size > 0:
            df = pd.read_csv(ruta, dtype={"ubigeo": str})
            if not df.empty:
                partes.append(df)
    if not partes:
        return pd.DataFrame(columns=COLUMNAS_REFUGIOS)
    base = pd.concat(partes, ignore_index=True)
    for col in COLUMNAS_REFUGIOS:
        if col not in base.columns:
            base[col] = pd.NA
    base = base[COLUMNAS_REFUGIOS].drop_duplicates(subset=["osm_id"]).reset_index(drop=True)
    print(f"[BASE] Registros previos conservados: {len(base)}")
    return base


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
        if not coords or not _punto_en_anillo(lon, lat, coords[0]):
            return False
        return not any(_punto_en_anillo(lon, lat, hueco) for hueco in coords[1:])
    if gtype == "MultiPolygon":
        for poligono in coords:
            if poligono and _punto_en_anillo(lon, lat, poligono[0]):
                if not any(_punto_en_anillo(lon, lat, hueco) for hueco in poligono[1:]):
                    return True
        return False
    return False


def cargar_poligonos_distritales() -> list[tuple[str, tuple[float, float, float, float], dict]]:
    if not GEO_DISTRITAL.exists():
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


def asignar_ubigeo(df: pd.DataFrame, poligonos: list) -> pd.DataFrame:
    if df.empty:
        return df
    df = df.dropna(subset=["latitud", "longitud"]).copy()
    ubigeos = []
    for _, fila in df.iterrows():
        lat = float(fila["latitud"])
        lon = float(fila["longitud"])
        asignado = None
        for ub, (s, w, n, e), geom in poligonos:
            if s <= lat <= n and w <= lon <= e and _punto_en_geometria(lon, lat, geom):
                asignado = ub
                break
        if not asignado and poligonos:
            mejor_ub = None
            mejor_dist2 = float("inf")
            for ub, (s, w, n, e), _ in poligonos:
                if (s - 0.05) <= lat <= (n + 0.05) and (w - 0.05) <= lon <= (e + 0.05):
                    d2 = (lat - (s + n) / 2) ** 2 + (lon - (w + e) / 2) ** 2
                    if d2 < mejor_dist2:
                        mejor_dist2 = d2
                        mejor_ub = ub
            asignado = mejor_ub
        if not asignado:
            ub_act = fila.get("ubigeo")
            asignado = str(ub_act).strip().zfill(6) if pd.notna(ub_act) and str(ub_act).strip() not in ("", "nan", "None") else "150101"
        ubigeos.append(asignado)
    df["ubigeo"] = ubigeos
    return df


def guardar_salida(df: pd.DataFrame) -> None:
    df = df[COLUMNAS_REFUGIOS].drop_duplicates(subset=["osm_id"]).reset_index(drop=True)
    df.to_csv(SALIDA_CSV, index=False, encoding="utf-8-sig")
    if not df.empty:
        df.to_csv(FUENTE_RESPALDO, index=False, encoding="utf-8-sig")


def main() -> None:
    LOAD_DIR.mkdir(parents=True, exist_ok=True)
    FUENTES_DIR.mkdir(parents=True, exist_ok=True)

    df_actual = cargar_datos_actuales()
    tareas = obtener_bloques_departamentos_faltantes(df_actual)
    poligonos = cargar_poligonos_distritales()

    if not df_actual.empty:
        df_actual = asignar_ubigeo(df_actual, poligonos)
        guardar_salida(df_actual)

    nuevos_dfs = [df_actual] if not df_actual.empty else []

    for idx, (dep, bloque) in enumerate(tareas, start=1):
        try:
            data = consultar_overpass_bloque(bloque)
            df_bloque = normalizar_elementos(data)
            if not df_bloque.empty:
                df_bloque = asignar_ubigeo(df_bloque, poligonos)
                nuevos_dfs.append(df_bloque)
                df_combinado = pd.concat(nuevos_dfs, ignore_index=True).drop_duplicates(subset=["osm_id"])
                nuevos_dfs = [df_combinado]
                guardar_salida(df_combinado)
                print(f"[OK] {idx}/{len(tareas)} ({dep}) {bloque} -> total acumulado: {len(df_combinado)}")
            else:
                print(f"[VACIO] {idx}/{len(tareas)} ({dep}) {bloque}")
        except RuntimeError as exc:
            print(f"[AVISO] {idx}/{len(tareas)} ({dep}) {bloque} omitido: {exc}")
        time.sleep(2.0)

    df_final = pd.concat(nuevos_dfs, ignore_index=True) if nuevos_dfs else pd.DataFrame(columns=COLUMNAS_REFUGIOS)
    df_final = asignar_ubigeo(df_final, poligonos)
    guardar_salida(df_final)
    print(f"Listo. Total final en {SALIDA_CSV}: {len(df_final)} registros.")


if __name__ == "__main__":
    main()