# Image de production du site cnt-so.org (phase 3 de docs/caddy-podman.md,
# dépôt cnt-adhesion). Même modèle que l'adhésion :
#   - Podman SANS root, `--userns=keep-id` : le processus a l'identité de
#     l'utilisateur `cntso` du serveur (uid/gid FIXES 1101), reconnu par
#     PostgreSQL par son socket (« peer »), sans mot de passe ;
#   - système de fichiers de l'image en lecture seule ; inscriptibles :
#     media/, logs/, /tmp, le dossier du socket ;
#   - secrets hors de l'image : cntso/local_settings.py et l'environnement sont
#     MONTÉS au lancement (deploy/podman/ du dépôt cnt-adhesion).
#
# Image de base épinglée par EMPREINTE (même que l'adhésion, 19/12/2026, 3.14.11). Pour
# la mettre à jour : `docker pull python:3.14-slim`, relever l'empreinte,
# la remplacer ici, faire passer la suite de tests.
FROM docker.io/library/python:3.14-slim@sha256:f184ac0582d6fbb935f7398493e0e2dc0a378afb0ee0ce9fe9cf42529e419f76

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    # Fichiers statiques à empreinte, compressés (cntso/settings.py).
    STATIQUES_MANIFESTE=1 \
    # Seuls dossiers inscriptibles à l'exécution : /tmp (tmpfs).
    HOME=/tmp \
    XDG_CACHE_HOME=/tmp/cache

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir --only-binary=:all: -r requirements.txt

# Ce qui entre ici est fixé par .dockerignore (liste blanche).
COPY . .

# chmod : le code doit être lisible par l'utilisateur qui fait tourner le site,
# quels que soient les droits du dossier de construction (extrait sous umask
# 077 sur le serveur). Lisible, jamais inscriptible.
# DJANGO_DEBUG=true le temps de collectstatic seulement : en production, le site
# exige SECRET_KEY, qui n'a rien à faire dans une image.
RUN DJANGO_DEBUG=true python manage.py collectstatic --noinput \
    && mkdir -p /app/media /app/logs /run/cntso \
    && chmod -R a+rX,go-w /app

USER 1101:1101

# Socket Unix, pas de port : seul Caddy peut parler au site (garde : le
# dossier /run/cntso, 2750 cntso:caddy ; voir cntso/gunicorn_conf.py).
# Fichiers créés en 0644 (umask par défaut) : les médias sont publics, servis
# par Caddy. `--worker-tmp-dir /dev/shm` : l'image est en lecture seule.
CMD ["gunicorn", "cntso.wsgi:application", \
     "--config", "python:cntso.gunicorn_conf", \
     "--bind", "unix:/run/cntso/gunicorn.sock", \
     "--workers", "6", \
     "--worker-tmp-dir", "/dev/shm", \
     "--error-logfile", "-"]
