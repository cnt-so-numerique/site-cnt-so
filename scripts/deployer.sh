#!/usr/bin/env bash
# Déploie le site en production, depuis le poste, et s'arrête à la première
# étape qui rate.
#
# Le site tourne dans un conteneur Podman sous l'utilisateur `cntso`. Ce script
# ne touche au serveur que par UNE commande : la clé de déploiement ouvre le
# compte `cntso` (par Tailscale seulement) et n'y peut lancer que le script de
# déploiement du serveur, qui enchaîne : sauvegarde chiffrée de la base →
# image → migrations → contrôles → mise en service → retour automatique à la
# version d'avant si le site ne répond pas.
#
#   1. l'arbre est propre, on est sur main
#   2. les tests passent (sauf --sans-tests)
#   3. les DEUX dépôts GitHub reçoivent le même commit (organisation et
#      personnel : « censés » être identiques ne suffit pas, 14/11/2026)
#   4. livraison au serveur
#   5. les pages répondent
#
#   scripts/deployer.sh                 déploie
#   scripts/deployer.sh --verifier      dit ce qui serait fait, ne fait rien
#   scripts/deployer.sh --sans-tests    saute l'étape 2
#
# Revenir à une version précédente :
#   ssh cntso@100.123.242.42 images
#   ssh cntso@100.123.242.42 retour <révision>
set -euo pipefail
cd "$(dirname "$0")/.."

SERVEUR=cntso@100.123.242.42
CONTROLE_SSH=$(mktemp -d)
SSH_OPTS=(-o BatchMode=yes -o ControlMaster=auto
          -o "ControlPath=$CONTROLE_SSH/%r@%h:%p" -o ControlPersist=300)
fermer_ssh() { ssh "${SSH_OPTS[@]}" -O exit "$SERVEUR" 2>/dev/null || true; rm -rf "$CONTROLE_SSH"; }
trap fermer_ssh EXIT
serveur() { ssh "${SSH_OPTS[@]}" "$SERVEUR" "$@"; }

PY=venv/bin/python
[ -x "$PY" ] || PY=venv-31410/bin/python

TESTS=1
VERIF=0
for a in "$@"; do
  case "$a" in
    --verifier)   VERIF=1 ;;
    --sans-tests) TESTS=0 ;;
    *) echo "Option inconnue : $a" >&2; exit 1 ;;
  esac
done

vert()  { printf '\033[32m%s\033[0m\n' "$*"; }
etape() { printf '\n\033[1m%s\033[0m\n' "$*"; }
echoue() { printf '\n\033[31mÉCHEC : %s\033[0m\n' "$*"; exit 1; }

etape "1. État du dépôt"
[ -z "$(git status --porcelain)" ] || { git status --short; echoue "des modifications ne sont pas commitées."; }
[ "$(git rev-parse --abbrev-ref HEAD)" = main ] || echoue "on ne déploie que la branche main."
LOCAL=$(git rev-parse --short=12 HEAD)
AVANT=$(serveur version)
echo "  local      : $LOCAL"
echo "  production : $AVANT"
[ "$LOCAL" != "$AVANT" ] || { vert "  La production est déjà à jour."; exit 0; }
if git cat-file -e "$AVANT^{commit}" 2>/dev/null; then
  git log --oneline "$AVANT..$LOCAL" | sed 's/^/    /'
fi
[ "$VERIF" = 0 ] || { vert "Vérification seule : rien n'a été touché."; exit 0; }

if [ "$TESTS" = 1 ]; then
  etape "2. Suite de tests (PostgreSQL, comme en production)"
  docker compose up -d --wait db-test >/dev/null 2>&1 || echoue "la base de tests ne démarre pas (docker compose up db-test)."
  $PY manage.py test --parallel 2>&1 | tail -3 || echoue "la suite ne passe pas."
fi

etape "3. Poussée vers les deux dépôts GitHub"
git push cnt main 2>&1 | tail -1 || echoue "poussée vers le dépôt de l'organisation impossible."
git push origin main 2>&1 | tail -1 || echoue "poussée vers le dépôt personnel impossible."
[ "$(git ls-remote cnt main | cut -f1)" = "$(git ls-remote origin main | cut -f1)" ] \
  || echoue "les deux dépôts divergent."

etape "4. Livraison au serveur"
git bundle create - main 2>/dev/null | serveur deployer "$LOCAL" \
  || {
    # Dire l'état réel, pas le supposer : le 01/12/2026, ce message annonçait
    # « l'ancienne version sert toujours » sur un site arrêté.
    EN_SERVICE=$(serveur version 2>/dev/null || echo inconnue)
    ACCUEIL=$(curl -s -o /dev/null -w '%{http_code}' --max-time 15 "https://cnt-so.org/" || true)
    echoue "le déploiement s'est arrêté sur le serveur (voir ci-dessus). En service : $EN_SERVICE ; accueil : HTTP $ACCUEIL."
  }

etape "5. Vérification en ligne"
ECHECS=0
for attendu in "https://cnt-so.org/ 200" "https://cnt-so.org/contact/ 200" \
               "https://cnt-so.org/sitemap.xml 200" "https://cnt-so.org/cms/ 302" \
               "https://13.cnt-so.org/ 200" "https://educ.cnt-so.org/ 200"; do
  set -- $attendu
  code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 15 "$1" || true)
  if [ "$code" = "$2" ]; then printf '  %-36s %s\n' "$1" "$code"
  else printf '  %-36s %s (attendu %s)\n' "$1" "$code" "$2"; ECHECS=$((ECHECS + 1)); fi
done
APRES=$(serveur version)
echo "  production : $AVANT → $APRES"
[ "$ECHECS" = 0 ] || echoue "$ECHECS page(s) ne répondent pas comme attendu. Retour : ssh $SERVEUR retour $AVANT"
vert "Déployé : $APRES."
