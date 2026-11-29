"""Réglages gunicorn propres au conteneur (Dockerfile : --config python:cntso.gunicorn_conf).

Droits du socket. gunicorn crée le socket puis le donne à SON groupe (`cntso`) :
le groupe `caddy` hérité du dossier saute et Caddy ne peut plus s'y connecter
(constaté sur l'adhésion le 29/11/2026). Dans le conteneur, le groupe `caddy`
n'existe pas : impossible de le remettre. La garde est donc faite par le
DOSSIER /run/cntso (2750 cntso:caddy) ; le socket est ouvert à ceux qui
l'atteignent, c'est-à-dire `cntso` et Caddy.
"""
import os

SOCKET = '/run/cntso/gunicorn.sock'


def when_ready(server):
    if os.path.exists(SOCKET):
        os.chmod(SOCKET, 0o666)
