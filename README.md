# RadarOfertas ML

Aplicación de escritorio en Python para monitorear ofertas, clasificar descuentos por tramos, calcular equivalencias en dólares en tiempo real y seguir precios históricos en Mercado Libre.

## Características principales

- **Explorador y Clasificador de Ofertas:** búsqueda multi-término (separados por coma), filtros rápidos (solo con descuento, envío gratis, reputación `5_green`, nuevos, rango de precio) y clasificación automática en 4 tramos de descuento.
- **Conversión automática a USD (Burbuja Verde):** actualización automática cada 20 minutos en segundo plano y caché local en `config.json`.
  - **Argentina (`MLA`):** USDT / Binance P2P (con fallback automático a DolarApi Cripto) o Dólar Blue.
  - **Latinoamérica (`MLM`, `MLC`, `MCO`, `MLB`):** tasa oficial vía `open.er-api.com`.
- **Radar de Seguimiento Histórico:** base SQLite local (`radar_data.db`) con precio inicial, actual, mínimo/máximo histórico, variación porcentual real, historial completo, monitoreo automático configurable (15, 30 o 60 min) y alertas opcionales por Telegram.
- **Exportación profesional:** genera archivos `.xlsx` (con enlaces clicables y formato numérico) y `.csv` incluyendo la columna en `US$`.

## Instalación para desarrollo

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python main.py
```

## Compilar en un único ejecutable (.exe) para Windows

Instala PyInstaller en tu entorno:

```bash
pip install pyinstaller
```

Ejecuta el siguiente comando desde la carpeta del proyecto para generar un único archivo `.exe` sin consola (`dist\RadarOfertasML.exe`):

```bash
pyinstaller --noconfirm --onefile --noconsole --collect-all customtkinter --name "RadarOfertasML" main.py
```

> **Nota:** `config.json` y `radar_data.db` se crean automáticamente en la misma carpeta donde se ubique `RadarOfertasML.exe`.
