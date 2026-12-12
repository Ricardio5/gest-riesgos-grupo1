"""ETL de posibles refugios de emergencia en el Callao (fuente: OpenStreetMap / Overpass API).

A diferencia del script de Lima, busca locales techados y de apoyo (colegios, coliseos,
centros comunales, hospitales, bomberos) y obtiene el distrito desde los límites de OSM.
"""
from pathlib import Path
import time

import pandas as pd
import requests

BASE_DIR = Path(__file__).resolve().parents[2]
LOAD_DIR = BASE_DIR / "etl" / "load"
FUENTES_DIR = BASE_DIR / "etl" / "fuentes"
FUENTE_RESPALDO = FUENTES_DIR / "refugios_callao_base.csv"
SALIDA_CSV = LOAD_DIR / "refugios_callao.csv"

COLUMNAS_REFUGIOS = ["osm_id", "nombre", "tipo", "latitud", "longitud", "ubigeo", "categoria"]

ENDPOINTS = [
    "https://overpass-api.de/api/interpreter",
    "https://lz4.overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
]

HEADERS = {
    "User-Agent": "gest-riesgos-grupo1-unalm/1.0 (proyecto-academico-el-nino)"
}

# Recuadro del Callao (lat_sur, lon_oeste, lat_norte, lon_este)
BBOX = (-12.09, -77.20, -11.74, -77.05)

# ubigeo INEI -> expresión para el nombre del distrito en OSM
DISTRITOS = {
    "070101": "^Callao$",
    "070102": "^Bellavista$",
    "070103": "^Carmen de [Ll]a Legua",
    "070104": "^La Perla$",
    "070105": "^La Punta$",
    "070106": "^Ventanilla$",
    "070107": "^Mi Per[uú]$",
}

CATEGORIAS = {
    "school": "local_techado",
    "college": "local_techado",
    "university": "local_techado",
    "community_centre": "local_techado",
    "stadium": "recinto_deportivo",
    "sports_centre": "recinto_deportivo",
    "hospital": "apoyo_emergencia",
    "clinic": "apoyo_emergencia",
    "fire_station": "apoyo_emergencia",
}


def consultar_overpass(patron: str) -> dict:
    sur, oeste, norte, este = BBOX
    consulta = f"""
    [out:json][timeout:25];
    rel["boundary"="administrative"]["admin_level"="8"]["name"~"{patron}"]({sur},{oeste},{norte},{este});
    map_to_area->.distrito;
    (
      nwr["amenity"~"^(school|college|university|community_centre|hospital|clinic|fire_station)$"](area.distrito);
      nwr["leisure"~"^(stadium|sports_centre)$"](area.distrito);
    );
    out center;
    """
    ultimo_error = None
    for url in ENDPOINTS:
        try:
            resp = requests.post(url, data={"data": consulta}, headers=HEADERS, timeout=30)
            resp.raise_for_status()
            data = resp.json()
            # Overpass puede responder 200 con resultados incompletos y un "remark" de error
            if "error" in data.get("remark", ""):
                raise ValueError(data["remark"])
            return data
        except (requests.RequestException, ValueError) as exc:
            ultimo_error = exc
            print(f"[AVISO] Falló {url}: {exc}")
    raise RuntimeError(f"Ningún servidor de Overpass respondió. Último error: {ultimo_error}")


def normalizar_elementos(data: dict, ubigeo: str) -> list[dict]:
    filas = []
    for el in data.get("elements", []):
        tags = el.get("tags", {})
        centro = el.get("center", {})
        lat = el.get("lat", centro.get("lat"))
        lon = el.get("lon", centro.get("lon"))
        if lat is None or lon is None:
            continue

        tipo = tags.get("amenity") if tags.get("amenity") in CATEGORIAS else tags.get("leisure")
        nombre = (
            tags.get("name")
            or tags.get("official_name")
            or f"{tipo.replace('_', ' ').title()} sin nombre"
        )
        filas.append(
            {
                "osm_id": f"{el.get('type', 'elem')}_{el.get('id')}",
                "nombre": nombre.strip(),
                "tipo": tipo,
                "latitud": round(float(lat), 6),
                "longitud": round(float(lon), 6),
                "ubigeo": ubigeo,
                "categoria": CATEGORIAS[tipo],
            }
        )
    return filas


def extraer_callao() -> tuple[pd.DataFrame, list[str]]:
    filas, fallidos = [], []
    for ubigeo, patron in DISTRITOS.items():
        try:
            nuevas = normalizar_elementos(consultar_overpass(patron), ubigeo)
            print(f"Distrito {ubigeo}: {len(nuevas)} registros.")
            filas.extend(nuevas)
            if not nuevas:
                fallidos.append(ubigeo)
        except RuntimeError as exc:
            print(f"[AVISO] Distrito {ubigeo}: {exc}")
            fallidos.append(ubigeo)
        time.sleep(2)  # pausa para no saturar el servidor público
    df = pd.DataFrame(filas, columns=COLUMNAS_REFUGIOS)
    return df.drop_duplicates(subset=["osm_id"]).reset_index(drop=True), fallidos


def cargar_respaldo() -> pd.DataFrame:
    if FUENTE_RESPALDO.exists() and FUENTE_RESPALDO.stat().st_size > 0:
        df = pd.read_csv(FUENTE_RESPALDO, dtype={"ubigeo": str})
        print(f"[RESPALDO] Cargados {len(df)} registros desde {FUENTE_RESPALDO.name}.")
        return df
    print(f"[AVISO] {FUENTE_RESPALDO.name} está vacío o no existe.")
    return pd.DataFrame(columns=COLUMNAS_REFUGIOS)


def main() -> None:
    LOAD_DIR.mkdir(parents=True, exist_ok=True)
    FUENTES_DIR.mkdir(parents=True, exist_ok=True)

    df, fallidos = extraer_callao()
    completo = not fallidos

    if not completo:
        print(f"[AVISO] Distritos sin datos: {', '.join(fallidos)}")
        # Completa los distritos fallidos con el respaldo, si existe
        respaldo = cargar_respaldo()
        respaldo = respaldo[respaldo["ubigeo"].isin(fallidos)]
        df = pd.concat([df, respaldo], ignore_index=True)

    if df.empty:
        raise SystemExit("[ERROR] No se obtuvieron datos; no se generó el CSV.")

    df = df[COLUMNAS_REFUGIOS]
    df.to_csv(SALIDA_CSV, index=False, encoding="utf-8-sig")
    print(f"Guardados {len(df)} registros en {SALIDA_CSV}")

    # El respaldo solo se actualiza con una extracción completa
    if completo:
        df.to_csv(FUENTE_RESPALDO, index=False, encoding="utf-8-sig")
        print(f"Respaldo sincronizado en {FUENTE_RESPALDO}")


if __name__ == "__main__":
    main()
