# Ante El Niño, El Perú Responde

Aplicación web para consultar el riesgo por inundaciones y movimientos en masa en el Perú, e identificar qué distritos requieren atención prioritaria.
  
## Integrantes (Grupo 1)

- Benavides Pezo, Jaime Emilio (jaimemiliobenav)
- Calderon Ortega, Julio Cesar (juliocesartlv753)
- Panduro Cruz, Ricardo Joaquin (Ricardio5)
- Soto Ortega, Fiorella Belen (belen482)
  
## Fuentes de datos

- **Nivel de riesgo:** SIGRID, escenario de verano 2027.
- **Pobreza monetaria:** INEI, 2018.
- **Población:** Censo 2025.

## Estructura del proyecto

```
gest-riesgos-grupo1/
├── app/
│   ├── index.html          # Aplicación web
│   └── datos/              # Límites geográficos (GeoJSON)
├── etl/
│   ├── codigo/             # Código del proceso ETL
│   ├── fuentes/            # Datos de origen
│   ├── load/               # CSV que consume la aplicación
│   └── resultados_censo/   # Resultados del censo y matriz de prioridad
├── requirements.txt        # Dependencias de Python
└── README.md
```

## Cómo ejecutar la aplicación

Se necesita Python 3 y conexión a internet (el mapa usa la librería Leaflet desde un CDN).

1. Desde la raíz del proyecto, inicia un servidor local:

   ```bash
   python3 -m http.server 8000
   ```

2. Abre <http://localhost:8000/app/> en el navegador.

No abras `index.html` con doble clic, porque los datos no se cargarán.

## Tecnologías

HTML, CSS, JavaScript, Leaflet y Python.
