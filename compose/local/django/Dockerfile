# define an alias for the specific python version used in this file.
FROM ghcr.io/astral-sh/uv:python3.14-bookworm-slim AS python

# Python build stage
FROM python AS python-build-stage

ARG APP_HOME=/app

WORKDIR ${APP_HOME}

# we need to move the virtualenv outside of the $APP_HOME directory because it will be overriden by the docker compose mount
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=0

# Install apt packages including GIS dependencies for GeoDjango
RUN apt-get update && apt-get install --no-install-recommends -y \
  build-essential \
  libpq-dev \
  gdal-bin \
  libgdal-dev \
  libgeos-dev \
  libproj-dev \
  proj-bin \
  proj-data \
  gettext \
  wait-for-it \
  && rm -rf /var/lib/apt/lists/*

# Requirements are installed here to ensure they will be cached.
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    --mount=type=bind,source=uv.lock,target=uv.lock:rw \
    uv sync --no-install-project

COPY . ${APP_HOME}

RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    --mount=type=bind,source=uv.lock,target=uv.lock:rw \
    uv sync

# Install GDAL Python bindings matching system libgdal version
RUN GDAL_VERSION=$(gdal-config --version | cut -d. -f1-2) && \
    echo "Installing gdal==${GDAL_VERSION}.*" && \
    uv pip install "gdal==${GDAL_VERSION}.*" --no-binary gdal

# Optional: Install other geospatial Python packages if needed
RUN uv pip install pyproj shapely

# devcontainer dependencies and utils
RUN apt-get update && apt-get install --no-install-recommends -y \
  sudo git bash-completion nano ssh \
  && rm -rf /var/lib/apt/lists/*

# Create devcontainer user and add it to sudoers
RUN groupadd --gid 1000 dev-user \
  && useradd --uid 1000 --gid dev-user --shell /bin/bash --create-home dev-user \
  && echo dev-user ALL=\(root\) NOPASSWD:ALL > /etc/sudoers.d/dev-user \
  && chmod 0440 /etc/sudoers.d/dev-user

# Set environment variables
ENV PATH="/${APP_HOME}/.venv/bin:$PATH" \
    PYTHONPATH="${APP_HOME}/.venv/lib/python3.14/site-packages:$PYTHONPATH" \
    # GIS environment variables for GeoDjango
    GDAL_CONFIG=/usr/bin/gdal-config \
    GEOS_CONFIG=/usr/bin/geos-config \
    PROJ_LIB=/usr/share/proj \
    GDAL_DATA=/usr/share/gdal \
    # Django settings
    DJANGO_SETTINGS_MODULE=config.settings.local

COPY ./compose/production/django/entrypoint /entrypoint
RUN sed -i 's/\r$//g' /entrypoint
RUN chmod +x /entrypoint

COPY ./compose/local/django/start /start
RUN sed -i 's/\r$//g' /start
RUN chmod +x /start

ENTRYPOINT ["/entrypoint"]