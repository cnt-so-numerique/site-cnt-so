# Sauvegarde externalisée sur le NAS Synology

*Révision 2026-11-28 — tout ce qui n'est pas public est chiffré à clé publique (voir Historique en bas).*

## Chiffrement : la clé « Sauvegardes CNT-SO »

Depuis le 28/11/2026, le serveur chiffre les dumps, les médias de l'adhésion, les
secrets et la config avec la **clé publique** GPG « Sauvegardes CNT-SO » :

- empreinte `64DC C49A DFE7 7987 5D08  6947 D528 D149 D8CB FA92`
  (sous-clé de chiffrement `…6F45 292C DC65 385F`) ;
- clé publique sur le serveur : `/etc/cnt-backup/sauvegardes-cnt-public.asc` ;
- **clé privée** et sa phrase : Bitwarden d'Arnaud (entrée « GPG — Sauvegardes
  CNT-SO »), **jamais sur le serveur ni sur le NAS**.

Un serveur piraté ne peut pas relire ses propres sauvegardes ; un NAS saisi (il se
déverrouille seul au démarrage : DSM ne permet pas d'éviter le coffre local) ne
livre que du chiffré. **Perdre la clé privée, c'est perdre tout l'historique.**

Seuls les médias du site (publics) et la copie système de `copie-systeme.sh`
(chiffrée, elle, par la phrase symétrique `/root/.backup_env_pass`) n'utilisent pas
cette clé.

## Architecture

Le **NAS tire** (pull) les sauvegardes depuis le serveur, jamais l'inverse :
- pas besoin d'exposer le NAS sur internet (connexion SSH sortante uniquement) ;
- un serveur compromis ne peut pas détruire l'historique de sauvegardes.

### Côté serveur — `/var/backups/cnt/` (staging)

Un timer systemd (`pg-backup.timer`, **3h30**) exécute `/usr/local/bin/pg_backup.sh` :

| Sous-dossier | Contenu | Méthode |
|---|---|---|
| `postgres/` | dumps quotidiens des 3 bases (cntso + adhesion + timetrack, cluster dédié :5433), `*.dump.gpg`, rétention 3 j sur le serveur | `pg_dump -Fc \| gpg -e` |
| `media-cntso/` | miroir des uploads du site (≈ 7,5 Go), **en clair : public** | liens durs (`rsync --link-dest`, coût disque ≈ 0) |
| `secrets/` | `media-cnt-adhesion.tar.gpg` (relevés fiscaux, logos…), `.env` adhésion, `local_settings.py` et `.env` du site, `timetrack.env`, `letsencrypt.tar.gz.gpg`, `config-serveur.tar.gz.gpg` (vhosts, supervisor, timers, ce script, quiz-syntec) | `gpg -e` (clé publique) |

Écriture dans `FICHIER.part` puis renommage : un dump raté ne laisse jamais un
fichier tronqué que le NAS prendrait pour une sauvegarde. Ancienne version du
script conservée en `/usr/local/bin/pg_backup.sh.avant-gpg`.

⚠️ Le serveur n'a **pas de service cron** : toute planification passe par systemd
(le cron du 12/07 n'a jamais tourné — découvert le 18/07).

### Côté NAS (« nononas », DS224+, `192.168.1.27`)

- **Une seule clé** : `/var/services/homes/nononas/.ssh/nas-cnt`, installée sur le
  serveur pour l'utilisateur `nasbackup` (mot de passe verrouillé) avec
  `restrict,command="/usr/bin/rrsync -ro /var/backups/cnt"` — lecture seule sur le
  staging uniquement, pas de shell, pas de forwarding.
- **Destination** : `/volume2/sauvegardes-cnt/` (volume2 **chiffré**) :
  - `postgres/` : accumulation des `*.dump.gpg`, purge à 60 j (le serveur ne garde
    que 3 j) ; `--exclude="*.dump"` : jamais de dump en clair ;
  - `media/` : miroir du media du site (`--exclude=matomo/tmp`) ;
  - `secrets/` : archives chiffrées (dont les médias de l'adhésion) ;
  - `jour-j-20261128/` : sauvegardes du chiffrement du disque, chiffrées ;
  - `backup.log` : journal de chaque passage.
- **Script** : `/volume2/sauvegardes-cnt/backup-cnt.sh`
- **Tâche planifiée DSM** : utilisateur `nononas`, tous les jours à **4h30**,
  script `sh "/volume2/sauvegardes-cnt/backup-cnt.sh"`.

### (Recommandé) Snapshots
Si le volume 2 est en **btrfs** : installer « Snapshot Replication » et planifier un
snapshot quotidien de « sauvegardes-cnt » (rétention ~4 semaines). Protège le miroir
media contre une suppression accidentelle côté serveur qui serait propagée par `--delete`.

## Restauration (résumé)

Tout se déchiffre **sur le poste qui détient la clé privée** (importée depuis
Bitwarden : `gpg --import`), jamais sur le serveur.

1. Code : cloner les dépôts GitHub (site + adhésion).
2. Base : sur le poste, `gpg -d cntso-AAAAMMJJ-HHMMSS.dump.gpg > cntso.dump`, copier
   `cntso.dump` sur le serveur puis
   `sudo -u postgres pg_restore -d cntso --clean --if-exists cntso.dump`
   (idem `adhesion`, `timetrack`) ; effacer le dump en clair ensuite.
3. Médias du site : rsync du NAS vers `/var/www/cntso/media/` (inverser le sens, clé admin).
   Médias de l'adhésion : `gpg -d media-cnt-adhesion.tar.gpg | tar xf - -C /var/www/cnt-adhesion`.
4. Secrets : `gpg -d cnt-adhesion.env.gpg > .env`, idem `local_settings.py`, etc.
   Seule la copie système (`systeme/…tar.zst.gpg`) se déchiffre avec la phrase
   symétrique (`/root/.backup_env_pass`, Bitwarden) au lieu de la clé privée.

Vérification faite le 28/11/2026 : dumps adhésion (31 tables), cntso (86),
timetrack (9) et l'archive des médias de l'adhésion se déchiffrent et se relisent ;
3 anciens dumps chiffrés après coup sur le NAS redonnent exactement l'original (sha256).

Tester la restauration une fois par an (ou après changement de config serveur) —
une sauvegarde jamais restaurée n'est pas une sauvegarde.

**Dernier test réussi : 2026-07-12** — dump récupéré depuis le NAS et restauré dans
un PostgreSQL 15 jetable (Docker local) : 83 tables, 1 800 articles, 1 878 pages
Wagtail, requêtes de cohérence OK.

## Surveillance

Le log est dans `/volume2/sauvegardes-cnt/backup.log`. Optionnel :
DSM → Planificateur de tâches → Paramètres → envoyer les résultats par e-mail en
cas d'échec.

## Historique

- **2026-07-12** : premier montage — deux clés (`id_dumps`, `id_media`), dumps via
  cron (qui ne tournait pas, faute de service cron), pulls séparés dumps + media.
- **2026-07-18** : refonte — timer systemd fonctionnel, staging unique
  `/var/backups/cnt` (bases + médias × 2 + secrets chiffrés), **clé unique `nas-cnt`**
  (les clés `id_dumps`/`id_media` sont révoquées côté serveur et peuvent être
  supprimées du NAS). Un doublon temporaire créé le même jour sur volume1
  (« sauvegarde base adhesion cnt-so » + tâche « Sauvegarde CNT ») est à retirer
  au profit du volume2 chiffré.
- **2026-11-28** : chiffrement à clé publique. Le NAS se déverrouille seul au
  démarrage (coffre de clés local imposé par DSM 7.4) et gardait 64 jours de
  dumps de l'adhésion **en clair**. Désormais le serveur chiffre tout ce qui
  n'est pas public pour la clé « Sauvegardes CNT-SO » ; les 192 anciens dumps et
  les sauvegardes du jour J ont été chiffrés sur place sur le NAS, puis les
  versions en clair supprimées (NAS, serveur, poste). Plus de miroir en clair
  des médias de l'adhésion (archive `secrets/media-cnt-adhesion.tar.gpg`).
  Ancien script NAS : `backup-cnt.sh.avant-gpg`.
