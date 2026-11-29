#!/bin/bash
# ANCIEN script de déploiement, lancé SUR le serveur (git pull, pip, supervisor).
# Il ne sert plus depuis le 29/11/2026 : le site tourne dans un conteneur
# Podman et se déploie DEPUIS LE POSTE, avec scripts/deployer.sh.
# Gardé pour l'historique (git log -p deploiement.sh), il refuse de tourner.
echo "Ce script ne sert plus : depuis le poste, lancer scripts/deployer.sh (voir !DEPLOIEMENT.md)." >&2
exit 1
