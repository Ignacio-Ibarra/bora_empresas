# bora_empresas

La **empresa** como entidad central sobre los avisos del BORA: orquesta el parseo (`bora_pipeline`), consolida
(`bora_consolidacion`) y guarda en PostgreSQL. El diseño completo está en [`docs/empresas.md`](docs/empresas.md) (y el modelo de datos como diagrama: [`docs/modelo_de_datos.html`](docs/modelo_de_datos.html))
(secciones 3 y 4); las pantallas, en `bora_explorer/mockups/bora_empresas.html`.

**Estado:** esqueleto. Hoy tiene la configuración, Alembic y las tablas `empresa`, `empresa_aviso` y `pedido`. Todavía no hay
app web, ni eventos, ni consolidación, ni usuarios y permisos.

## Entorno

```bash
uv sync                          # crea el entorno (.venv) e instala las dependencias, incluido el grupo dev
cp .env.example .env             # y completar la conexión
```

## Base de pruebas (PostgreSQL en el server)

Una instancia de Postgres **solo para pruebas** en el server Linux, en su propia carpeta y su propio proyecto compose (no va en
el compose de `bora-dashboard` ni del explorer; no usar `--remove-orphans`). Los comandos de 1 a 3 se corren **en el server**.

### 1. Chequeos previos

```bash
docker --version && docker compose version
docker ps --format 'table {{.Names}}\t{{.Ports}}'      # puertos ya usados
ss -ltn | grep ':5433' || echo "5433 libre"
df -h ~                                                # alcanza con unos GB
docker pull postgres:16                                # si falla (registro o proxy del banco), avisar
```

### 2. Crear la instancia

```bash
mkdir -p ~/work/bora-pg-test && cd ~/work/bora-pg-test
umask 077
echo "BORA_PG_TEST_PASSWORD=$(openssl rand -hex 16)" > .env      # solo 0-9a-f: no hace falta URL-encode
```

Crear `docker-compose.yml` en esa carpeta con este contenido:

```yaml
services:
  bora-pg-test:
    image: postgres:16
    container_name: bora-pg-test
    environment:
      POSTGRES_DB: bora_test
      POSTGRES_USER: bora_test
      POSTGRES_PASSWORD: ${BORA_PG_TEST_PASSWORD}
    ports:
      - "5433:5432"
    volumes:
      - bora_pg_test_data:/var/lib/postgresql/data
    restart: unless-stopped
volumes:
  bora_pg_test_data:
```

Y levantarla:

```bash
docker compose up -d
docker compose logs --tail 20          # buscar: "database system is ready to accept connections"
```

La imagen crea solo `bora_test`. Crear también la base de desarrollo, que va a tener las copias de los datos reales:

```bash
docker exec bora-pg-test psql -U bora_test -d bora_test -c "create database bora_dev;"
```

Son **dos bases en la misma instancia** y con el mismo usuario: `bora_test` solo para los tests (schemas descartables) y
`bora_dev` para el desarrollo (schemas definitivos con datos reales). Los tests solo corren contra bases que terminan en `_test`,
así que nunca tocan `bora_dev`.

### 3. Verificar adentro del server

```bash
docker exec bora-pg-test pg_isready -U bora_test -d bora_test
docker exec bora-pg-test psql -U bora_test -d bora_test -c "select version();"
docker exec bora-pg-test psql -U bora_test -d bora_test -c "\l"      # tienen que figurar bora_test y bora_dev
```

### 4. Verificar la red desde tu notebook

En Git Bash (no hace falta PowerShell):

```bash
uv run python -c "import socket; socket.create_connection(('smoa7001lx', 5433), timeout=5); print('puerto abierto')"
```

Si da error de conexión o de tiempo: el firewall del server (`sudo firewall-cmd --list-all` o `sudo ufw status`, en el server) o la
red del banco bloquean el puerto. Pedir que lo abran **solo desde tu IP**: la imagen acepta conexiones con clave desde cualquier
dirección, así que el firewall es lo que limita quién entra.

### 5. Configurar este repo

Copiar `.env.example` a `.env` y completar los dos DSN, con la misma clave y distinta base:
`BORA_EMPRESAS_DSN` apunta a `.../bora_dev` y `BORA_EMPRESAS_TEST_DSN` a `.../bora_test`
(`postgresql+psycopg://bora_test:CLAVE@smoa7001lx:5433/bora_dev`). La clave se lee en el server
(`cat ~/work/bora-pg-test/.env`) y se pega a mano en el `.env`; no va a chats ni a git.

### 6. Comprobar

```bash
uv run python -m bora_empresas check-db     # sobre BORA_EMPRESAS_DSN (bora_dev): conecta, muestra versión y prueba crear/borrar un schema
uv run pytest -q                            # sin BORA_EMPRESAS_TEST_DSN se saltean los tests de Postgres
uv run python -m bora_empresas migrar       # aplica las migraciones al schema configurado
```

**Apagar o borrar (en el server):** `docker compose down` conserva los datos; `docker compose down -v` borra el volumen.

**Salvaguarda:** los tests crean un schema propio por corrida (`test_<hex>`) y lo borran al terminar, y se niegan a correr si
el nombre de la base no termina en `_test`.

## Migraciones

Con Alembic, escritas a mano (sin autogenerate), en `src/bora_empresas/migrations/versions/`. Toman el schema de la
configuración, por eso los tests pueden migrar a uno distinto en cada corrida. Para ver el SQL sin conectarse:
`uv run alembic upgrade head --sql`.

## Web app (desarrollo)

FastAPI + Jinja + Tailwind/HTMX, el mismo stack que `bora_explorer`. Por ahora es de solo lectura y sin login (el login con
CAS y los permisos vienen después). Usa `BORA_EMPRESAS_DSN` (la base `bora_dev`):

```bash
uv run python -m bora_empresas migrar            # si todavía no aplicaste las migraciones
uv run python -m bora_empresas cargar-ejemplo    # empresa SINTÉTICA para tener algo que ver (--quitar la borra)
uv run python -m bora_empresas web               # http://127.0.0.1:8001
```

Pantallas: `/` (lista con búsqueda) y `/empresa/<id>` (ficha, personas, avisos y eventos).

### Traer una empresa desde el pipeline

`bora_empresas` pide al pipeline (`bora_pipeline`, API asíncrona `POST /api/empresa`) que procese una empresa y guarda el resultado:
la empresa, sus avisos (`empresa_aviso`), los eventos, las personas y la ficha. Hace falta el pipeline corriendo con `BORA_API_TOKEN`
y, acá, `BORA_EMPRESAS_PIPELINE_URL` y `BORA_EMPRESAS_PIPELINE_TOKEN` (ver `.env.example`):

```bash
uv run python -m bora_empresas migrar
uv run python -m bora_empresas traer-empresa 30-12345678-1                       # --force reparsea; --razon-social si el timeline no conoce el CUIT
```

Si algún aviso falló o quedó pendiente la empresa no es consolidable: se guarda el estado de cada aviso y no se toca la ficha. Si un
aviso ya pertenece a otra empresa, avisa «Requiere acción» y no escribe nada.

### Login y permisos

- **Login:** el mismo de `bora_explorer`: `AUTH_BACKEND=fake` en desarrollo (escribís el usuario que quieras) y `cas` contra el CAS
  del banco (`AUTH_CAS_SERVER_URL`, `AUTH_SERVICE_URL`, `AUTH_CAS_CA_BUNDLE`).
- **Permisos (RBAC):** el código pregunta por el permiso, nunca por el rol. Los usuarios, roles y permisos viven en su **propio schema**
  de Postgres (`auth` por defecto, `BORA_EMPRESAS_AUTH_SCHEMA_NAME`), aparte del de la aplicación. El catálogo de permisos sale de
  `permisos.py` y se sincroniza solo en `migrar` y al arrancar la web; hoy hay un solo rol, `owner`, con todos.
- **Un usuario nuevo entra sin permisos** (ve una página «Sin permiso»). Reciben `owner` los logins de `BORA_EMPRESAS_OWNERS` (separados
  por coma) al ingresar, o se asigna a mano:

```bash
uv run python -m bora_empresas usuarios                         # quién entró y con qué roles
uv run python -m bora_empresas asignar-rol ana.perez owner      # --quitar para sacarlo
```

- Sin el permiso `persona.ver_documento`, los DNI y CUIT salen enmascarados desde la consulta (no solo en el HTML). Las correcciones
  y restauraciones de eventos quedan en la tabla `auditoria` con el usuario.
- **Personas corregibles** (`/persona/<id>`, permisos `persona.corregir` y `persona.ver_documento`): se puede cargar a mano el DNI o el CUIT de un titular
  que el aviso no traía. Se valida el largo del DNI y el dígito verificador del CUIT, y el DNI de una persona física se deduce del CUIT. La persona guarda
  el original del parseo y se puede restaurar; la corrección sobrevive a regenerar la empresa. La razón social de la empresa sigue a la denominación vigente.
- **Alta por CUIT** (`/pedidos`, permiso `empresa.pedir_alta`; verla pide `empresa.ver`): un CUIT por línea (con o sin guiones, y opcionalmente la razón social si el timeline
  no lo conoce). La web solo encola en la tabla `pedido`; un hilo de fondo de la propia web toma los pedidos de a uno, se los pide al pipeline, guarda empresa, avisos,
  eventos y ficha, y cierra el pedido (`ok`, `failed`, `needs_action` por conflicto de empresa o avisos sin parsear, `unsupported`). Necesita `BORA_EMPRESAS_PIPELINE_URL` y
  `BORA_EMPRESAS_PIPELINE_TOKEN`; `BORA_EMPRESAS_PEDIDOS_WORKER=false` lo apaga. Un solo proceso web con worker: al arrancar, los pedidos que quedaron `processing` vuelven a la cola.

## Convención de herramientas

Instalar y manejar paquetes con `uv` (`uv sync`, `uv add <paquete>`, `uv add --dev <paquete>`) y ejecutar todo con `uv run`
(tests, comandos, scripts). No usar `pip` ni llamar al `python` del `.venv` a mano.

## Convenciones

- Datos sintéticos en los tests: nunca CUIT, nombres ni avisos reales.
- Las bases y los `.env` no se versionan.
