# Janus — Arquitectura de Producción
# Objetivo: 50k usuarios, sin deuda técnica de escala
# Fecha: 2026-06-27

---

## Stack completo

| Componente        | Tecnología                          | Por qué                                                              |
|-------------------|-------------------------------------|----------------------------------------------------------------------|
| Backend           | Cloud Run (FastAPI)                 | Escala a 0, escala a N, pago por request, sin gestión de VMs         |
| Base de datos     | Cloud SQL PostgreSQL 16 (HA)        | Managed, backups automáticos, resize sin downtime                    |
| Pool de conexiones| Cloud SQL + asyncpg pool nativo     | FastAPI async + asyncpg maneja bien sin PgBouncer externo            |
| LLM narración     | Gemini 1.5 Flash (Vertex AI)        | Mismo modelo pero con cuotas enterprise y billing centralizado       |
| Frontend          | Firebase Hosting                    | CDN global, deploy con un comando, free tier generoso                |
| CI/CD             | Cloud Build                         | Buildea la imagen Docker en cloud, sin Docker local                  |
| Secrets           | Secret Manager                      | API keys, DB password, admin key                                     |
| Logs / trazas     | Cloud Logging + Cloud Monitoring    | Necesario para la delivery de la project-sprint ("agent execution logs")|
| Imágenes          | Artifact Registry                   | Reemplaza gcr.io, más moderno                                        |

---

## Cloud Run — configuración para 50k usuarios

```bash
gcloud run deploy janus-backend \
  --image REGION-docker.pkg.dev/PROJECT/janus/backend:latest \
  --region southamerica-east1 \
  --min-instances 2 \          # evita cold start en horas de uso
  --max-instances 50 \         # 50k usuarios no son 50k concurrentes
  --concurrency 80 \           # FastAPI async aguanta bien esto
  --cpu 2 \
  --memory 1Gi \
  --timeout 300 \              # Gemini puede tardar; no cortar la request
  --allow-unauthenticated
```

`min-instances 2`: los primeros dos usuarios del día no esperan cold start (3-5 segundos).
`concurrency 80`: cada instancia de Cloud Run maneja 80 requests simultáneas. Con async FastAPI + asyncpg esto es cómodo.
`timeout 300`: el reporte genera 5 llamadas a Gemini en secuencia. Con Flash son ~2-4s cada una → 10-20s total. 300s es margen amplio.

---

## Cloud SQL — tamaño correcto

```bash
gcloud sql instances create janus-db \
  --database-version=POSTGRES_16 \
  --tier=db-n1-standard-2 \    # 2 vCPU, 7.5 GB RAM
  --region=southamerica-east1 \
  --availability-type=REGIONAL \ # Alta disponibilidad — failover automático
  --storage-size=50GB \
  --storage-auto-increase \
  --backup-start-time=03:00
```

`db-n1-standard-2` para 50k usuarios es correcto. La carga real es:
- DAU ≈ 1-5% de usuarios totales = 500-2500 activos por día
- Pico realista: 50-200 sesiones concurrentes
- asyncpg + pool de 20-50 conexiones es suficiente

`db-f1-micro` (el que propuse antes) es demasiado pequeño para prod real. No lo uses.

---

## Gemini — el cuello de botella real

El problema: `generate_narrative()` hace 5 llamadas síncronas en secuencia.
Con 50k usuarios esto no falla, pero cada reporte tarda 10-25 segundos bloqueando.

**Solución para la project-sprint (ahora):** nada. Es aceptable para MVP.
La primera GET /sessions/{id}/report llama a Gemini y cachea. Requests subsiguientes son instantáneas.

**Solución correcta post-project-sprint:** hacer las 5 llamadas en paralelo con asyncio.

```python
# app/core/dispatcher.py — versión async futura (no tocar ahora)
import asyncio
import google.generativeai as genai

async def generate_all_sections_parallel(sections: list[SectionInput]) -> list[tuple[str, str]]:
    tasks = [generate_narrative_async(s) for s in sections]
    return await asyncio.gather(*tasks)
```

Esto reduciría el tiempo de reporte de 20s → 4-5s (tiempo de la sección más lenta).
Dejarlo para después del deploy inicial.

---

## Gemini — cuotas

Con `gemini-1.5-flash` en Google AI Studio (free tier):
- 1500 RPM (requests por minuto)
- 50k usuarios × 5 secciones = 250k llamadas totales (no por minuto)

Para 50k usuarios distribuidos en el tiempo: sin problema con el free tier.
Si hay picos masivos: migrar a Vertex AI (billing, sin rate limits estrictos).

**Recomendación:** empezar con Google AI Studio (gratis), migrar a Vertex AI cuando tengas revenue que lo justifique.

```python
# Para Vertex AI en el futuro — cambio mínimo en backends.py:
import vertexai
from vertexai.generative_models import GenerativeModel

vertexai.init(project=PROJECT_ID, location=REGION)
model = GenerativeModel("gemini-1.5-flash")
response = model.generate_content(prompt)
```

---

## Firebase Hosting — configuración

```bash
# Una sola vez:
firebase init hosting

# Cada deploy:
npm run build            # en frontend/
firebase deploy --only hosting
```

`firebase.json` ya está configurado (archivo generado anteriormente).
El frontend hace requests a Cloud Run. La URL de Cloud Run va en `VITE_API_BASE_URL` al buildear.

```bash
VITE_API_BASE_URL=https://janus-backend-xxxx-uc.a.run.app npm run build
```

---

## Docker — workflow real en Linux

Vos no corrés Docker. Cloud Build lo hace.

```bash
# En lugar de Dockerfile local, Cloud Build buildea en la nube:
gcloud builds submit --tag REGION-docker.pkg.dev/PROJECT/janus/backend:latest ./backend

# Cloud Build:
# 1. Sube el source a GCS
# 2. Buildea la imagen en un worker de Google
# 3. Pushea a Artifact Registry
# 4. Cloud Run la despliega
```

Costo de Cloud Build: 120 minutos gratis/mes. Un build de Janus tarda ~3-5 minutos.

---

## Variables de entorno en producción

Todas van en Secret Manager. Cloud Run las inyecta como env vars al arrancar.

```bash
# Crear secrets:
echo -n "TU_GEMINI_KEY"   | gcloud secrets create janus-gemini-key --data-file=-
echo -n "TU_ADMIN_KEY"    | gcloud secrets create janus-admin-key  --data-file=-
echo -n "TU_DB_PASSWORD"  | gcloud secrets create janus-db-pass    --data-file=-

# Referenciar en Cloud Run:
--update-secrets JANUS_GEMINI_API_KEY=janus-gemini-key:latest
--update-secrets JANUS_ADMIN_API_KEY=janus-admin-key:latest
```

---

## CORS en producción

En `app/main.py`, cambiar:

```python
# ANTES:
allow_origins=["http://localhost:5173"] if settings.env == "development" else [],

# DESPUÉS:
ALLOWED_ORIGINS = [
    "http://localhost:5173",                          # dev
    "https://tu-proyecto.web.app",                   # Firebase Hosting
    "https://tu-proyecto.firebaseapp.com",           # Firebase Hosting (alternativo)
]
allow_origins=ALLOWED_ORIGINS if settings.env != "development" else ["http://localhost:5173"],
```

O mejor: leer el origin desde env var:
```python
# config.py
allowed_origins: list[str] = ["http://localhost:5173"]

# main.py
allow_origins=settings.allowed_origins
```

---

## Checklist de deploy inicial

```
[ ] Crear proyecto en Google Cloud
[ ] Habilitar APIs: Cloud Run, Cloud SQL, Secret Manager, Artifact Registry, Cloud Build, Firebase
[ ] Crear instancia Cloud SQL (db-n1-standard-2, HA, region southamerica-east1)
[ ] Crear secrets en Secret Manager (Gemini key, admin key, DB password)
[ ] Aplicar migraciones Alembic (via cloud-sql-proxy en local o Cloud Shell)
[ ] Buildear imagen: gcloud builds submit
[ ] Deploy Cloud Run con variables y Cloud SQL conectado
[ ] Buildear frontend con VITE_API_BASE_URL de Cloud Run
[ ] Deploy Firebase Hosting
[ ] Verificar /health y /api/v1/status
[ ] Configurar alertas en Cloud Monitoring (CPU > 80%, error rate > 1%)
```

---

## Costo estimado mensual (50k usuarios, uso real)

| Servicio          | Estimado/mes   |
|-------------------|----------------|
| Cloud Run         | ~$5-20         | (pago por request, min 2 instancias idle)
| Cloud SQL (n1-s2) | ~$60-80        | (HA + storage)
| Gemini API        | ~$0            | (free tier cubre 250k calls/mes en Flash)
| Firebase Hosting  | ~$0            | (free tier: 10GB transfer)
| Secret Manager    | ~$0            | (<$1)
| Cloud Build       | ~$0            | (120 min gratis/mes)
| **Total**         | **~$65-100/mes** |

Una empresa que paga por Janus cubre esto con amplio margen.
