# ==========================================
# Stage 1: Node client builder
# ==========================================
FROM docker.io/node:24.15-bookworm-slim AS client-builder

ARG APP_HOME=/app
WORKDIR ${APP_HOME}

COPY ./package.json ${APP_HOME}
RUN npm install && npm cache clean --force
COPY . ${APP_HOME}
RUN npm run build

# ==========================================
# Stage 2: Python build stage
# ==========================================
FROM ghcr.io/astral-sh/uv:python3.14-bookworm-slim AS python-build-stage

ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=0
ARG APP_HOME=/app
WORKDIR ${APP_HOME}

# Install build-time GIS dependencies
RUN apt-get update && apt-get install --no-install-recommends -y \
  build-essential \
  libpq-dev \
  gdal-bin \
  libgdal-dev \
  libgeos-dev \
  libproj-dev \
  proj-bin \
  proj-data \
  && rm -rf /var/lib/apt/lists/*

# Install Python dependencies
RUN --mount=type=cache,target=/root/.cache/uv \
  --mount=type=bind,source=uv.lock,target=uv.lock \
  --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
  uv sync --locked --no-install-project --no-dev

COPY --from=client-builder ${APP_HOME} ${APP_HOME}

RUN --mount=type=cache,target=/root/.cache/uv \
  --mount=type=bind,source=uv.lock,target=uv.lock \
  --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
  uv sync --locked --no-dev

# 🔑 CRITICAL: Install GDAL Python bindings matching system libgdal
# Must run AFTER uv sync so it's added to the .venv
RUN GDAL_VERSION=$(gdal-config --version | cut -d. -f1-2) && \
  echo "📦 Installing gdal==${GDAL_VERSION}.*" && \
  uv pip install "gdal==${GDAL_VERSION}.*" --no-binary gdal

# ==========================================
# Stage 3: Python run stage
# ==========================================
FROM python:3.14-slim-bookworm AS python-run-stage

ARG APP_HOME=/app
WORKDIR ${APP_HOME}

RUN addgroup --system django \
  && adduser --system --ingroup django django

# Install runtime GIS libraries + CLI tools for subprocess calls
RUN apt-get update && apt-get install --no-install-recommends -y \
  libpq-dev \
  libgdal32 \
  libgeos-c1v5 \
  libproj25 \
  proj-data \
  gdal-bin \
  gettext \
  wait-for-it \
  && apt-get purge -y --auto-remove -o APT::AutoRemove::RecommendsImportant=false \
  && rm -rf /var/lib/apt/lists/*

COPY --chown=django:django ./compose/production/django/entrypoint /entrypoint
RUN sed -i 's/\r$//g' /entrypoint && chmod +x /entrypoint

COPY --chown=django:django ./compose/production/django/start /start
RUN sed -i 's/\r$//g' /start && chmod +x /start

# Copy app & .venv from build stage
COPY --from=python-build-stage --chown=django:django ${APP_HOME} ${APP_HOME}

RUN mkdir -p ${APP_HOME}/django_spmc/media \
  && chown -R django:django ${APP_HOME}

# Set environment variables
ENV PATH="/app/.venv/bin:$PATH" \
  GDAL_DATA=/usr/share/gdal \
  PROJ_LIB=/usr/share/proj \
  GDAL_CONFIG=/usr/bin/gdal-config \
  GEOS_CONFIG=/usr/bin/geos-config \
  DJANGO_SETTINGS_MODULE=config.settings.production

USER django

RUN DATABASE_URL="" \
  DJANGO_SETTINGS_MODULE="config.settings.test" \
  python manage.py compilemessages

ENTRYPOINT ["/entrypoint"]