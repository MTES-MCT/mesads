#
# Javascript builder for static files
#
FROM node:22 AS node-builder

WORKDIR /app
COPY package.json package-lock.json /app/

RUN npm ci

#
# Python builder
#
FROM python:3.13 AS python-builder

RUN python -m pip install \
  "pip @ https://files.pythonhosted.org/packages/3f/06/3e4420302363fbb71be3c7f35ce042f54bfca330e3e66b3a2e3c4cca579f/pip-26.2.2-py3-none-any.whl#sha256=fd7f4dfa8190e014013b9f08f3e973f4e4c26ffd179a204895533a7254813a70"

RUN pip install \
  poetry

RUN poetry config virtualenvs.path /venv

# Improve docker cache and install dependencies before copying code.
WORKDIR /app
COPY pyproject.toml poetry.lock /app/
RUN poetry install --no-root

#
# Local development
#
FROM python-builder AS local

# nodejs is required by mjml
RUN apt-get update && apt-get install -y \
  nodejs

RUN pip install \
  uwsgi

COPY --from=node-builder /app/node_modules /app/

ENTRYPOINT ["poetry", "run"]
CMD ["python", "manage.py", "runserver", "0.0.0.0:8000"]

#
# Production runner
#
FROM python:3.13

# nodejs is required by mjml
RUN apt-get update && apt-get install -y \
  nodejs \
  npm \
  ca-certificates

RUN python -m pip install \
  "pip @ https://files.pythonhosted.org/packages/3f/06/3e4420302363fbb71be3c7f35ce042f54bfca330e3e66b3a2e3c4cca579f/pip-26.2.2-py3-none-any.whl#sha256=fd7f4dfa8190e014013b9f08f3e973f4e4c26ffd179a204895533a7254813a70"

RUN pip install \
  poetry \
  uwsgi

WORKDIR /app

RUN poetry config virtualenvs.path /venv

COPY . /app/
COPY --from=node-builder /app/node_modules /app/node_modules
COPY --from=python-builder /venv /venv

RUN npm run build
RUN SECRET_KEY=temporary-build-key BREVO_API_KEY=temporary-build-key \
  DB_NAME=build DB_HOST=build DB_PORT=5432 DB_USER=build DB_PASSWORD=build \
  poetry run python manage.py collectstatic

EXPOSE 8000

ENTRYPOINT ["poetry", "run"]

# We can't use the syntax CMD [...] because we need subshells to provide variables.
# --enable-threads: required for sentry
# -M: start worker process
# -p: number of workers
# -R: restart worker after N requests
# --limit-post: allow to upload files up to 10MB
# --http-manage-expect: to upload large files, cURL first sends a 100-continue request which is not handled by default by uWSGI, see https://github.com/unbit/uwsgi/issues/2129
# --ignore-sigpipe, --ignore-write-errors, --disable-write-exceptions: don't report WriteError to sentry when client disconnects before the response is sent
# --cron: every hour, call python manage.py runcrons
CMD python manage.py makemigrations && python manage.py migrate && \
  uwsgi --enable-threads -H \$\(VIRTUAL_ENV\) \
  --http :8000 \
  --module mesads.wsgi \
  -M -p $(nproc) \
  -R 100 \
  -b 32768 \
  --static-map /static=/app/static \
  --limit-post=24000000 \
  --http-manage-expect \
  --ignore-sigpipe --ignore-write-errors --disable-write-exception \
  --cron='0 -1 -1 -1 -1 poetry run python /app/manage.py runcrons'
