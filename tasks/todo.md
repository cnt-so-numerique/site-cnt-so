# À faire — demandé le 15/11/2026 : carte interne des implantations

Carte dans /cms/, réservée à quelques personnes : les implantations de chaque
syndicat, un filtre par syndicat (tous ensemble ou au choix), et au clic les
coordonnées de contact + un texte libre. **Codé et vérifié en local le 15/11/2026, non commité, non déployé.**

Décisions d'Arnaud (15/11) : accès par une permission dédiée (pas « chefs ») ;
qui voit la carte peut aussi saisir/modifier toutes les implantations ; placement
par adresse (api-adresse.data.gouv.fr) puis ajustement à la souris.

## 1. Modèle (`cms/models.py` + migration)
- [x] `Implantation` : `syndicat` (FK SectionPage, PROTECT), `nom`, `adresse`,
      `latitude`/`longitude` (obligatoires), `contact_nom`, `telephone`, `email`,
      `texte_libre` (TextField), `modifie_le` (auto_now), `modifie_par` (FK user, null)
- [x] Permission propre dans `Meta.permissions` : `acceder_carte_implantations`
      (« Peut voir et modifier la carte des implantations ») ; les superutilisateurs l'ont d'office
- [x] Groupe « Carte des implantations » créé au `post_migrate` (comme les groupes
      éditoriaux) avec cette seule permission → on y ajoute les personnes depuis Utilisateurs

## 2. Écrans (`cms/implantations.py`, branchés dans `register_admin_urls`)
- [x] `/cms/implantations/` : carte Leaflet 1.9.4 (même fichier + empreinte que l'agenda),
      une couleur par syndicat, cases à cocher par syndicat + « Tous » / « Aucun »,
      recadrage sur les points visibles, liste textuelle sous la carte (accessibilité)
- [x] Bulle au clic : nom, syndicat, adresse, contact, téléphone (`tel:`), e-mail
      (`mailto:`), texte libre avec retours à la ligne, lien « Modifier »
- [x] Données passées par `json_script`, bulles construites en DOM (`textContent`),
      jamais par concaténation HTML
- [x] Ajouter / modifier / supprimer (confirmation) : formulaire Django dans le gabarit
      admin Wagtail, mini-carte avec bouton « Chercher l'adresse » puis point déplaçable
- [x] Entrée de menu « Implantations » visible seulement avec la permission ;
      toute vue sans la permission → 403 (même pour un rédacteur en chef)

## 3. Faille repérée au passage
- [x] `templates/content/site_agenda_events.html` : bulles construites avec `escapejs`
      → HTML d'un titre/lieu d'événement injecté dans la page publique. Passer aux
      mêmes bulles en `textContent` + test de non-régression

## 4. Vérification
- [x] Tests : accès refusé sans permission (rédacteur, chef), accordé via le groupe,
      menu masqué/affiché, création/modification/suppression, filtre présent par syndicat,
      contenu piégé `<img src=x onerror=…>` non interprété — tests validés par mutation
- [x] Vérification navigateur en local : filtre, bulles, géocodage, déplacement du point
- [x] Suite complète verte (1 773 tests)
- [x] Commit + déploiement (0455d9e, migration `cms.0052_implantation` appliquée le 19/11/2026)
- [ ] Ajouter les personnes au groupe « Carte des implantations » dans /cms/users/

## Points d'attention
- Données sensibles (lieux, noms, téléphones) : uniquement derrière /cms/ (connexion +
  double authentification des chefs), aucune URL publique, rien dans le sitemap
- L'adresse tapée part chez api-adresse.data.gouv.fr au moment de la recherche (choix
  validé) ; les tuiles viennent d'OpenStreetMap, qui voit la zone affichée, pas les données


Ajouts d'Arnaud (15/11) : une ville suffit si pas d'adresse précise ; type d'implantation ;
filtre par entreprise (« toutes les implantations Amazon »). Faits : type et entreprise
libres avec suggestions, regroupés sans casse ; liste triable (syndicat, entreprise, type, ville).

## Revue
- Accès : permission `cms.acceder_carte_implantations` via le groupe « Carte des implantations »
  (créé au post_migrate), proposé aux SEULS superusers dans le formulaire utilisateur (un chef
  qui édite un membre ne lui retire pas l'accès) ; double authentification obligatoire pour ce groupe
- Géocodage : data.geopf.fr (successeur d'api-adresse.data.gouv.fr, même format), au clic seulement
- Trouvé en route : l'empreinte `integrity` de leaflet.js était TRONQUÉE depuis 60d0da2 → la carte
  de l'agenda public ne s'est jamais affichée. Corrigée ; nouveau test sur la longueur des empreintes
- Faille agenda (escapejs + HTML) corrigée, test validé par mutation (ancien gabarit → échec)
- Piège : Wagtail met `extra_js` AVANT le contenu → scripts sous DOMContentLoaded
- Vérifié au navigateur (puppeteer, session de test) : carte, filtre Amazon, bulle, texte piégé
  affiché en clair, recherche « Montreuil » (6 choix), enregistrement ; données d'essai supprimées

---

# À faire — demandé le 01/11/2026 : retours du STUCS sur son site

Source : pad https://annuel.framapad.org/p/site-internet-stucs-retours-combines-aoac
Plan à valider par Arnaud avant de coder. Mesuré en prod le 01/11 : 36 articles,
0 en Communiqués, 5 sans catégorie, diaporama vide, téléphone/ville/secteur actifs
au contact.

Décisions d'Arnaud (01/11) : téléphone et titres pour TOUS les syndicats ; le STUCS
trie lui-même ses articles ; pas d'adresse e-mail visible (formulaire allégé).

## 0. Avant de coder
- [x] Lire le brouillon non publié du STUCS (01/11 : aucun écart de contenu repéré,
      seul `rejoindre_text` signalé, sans doute par le format de comparaison)
- [x] Mesurer l'état actuel à 390 px en local (01/11, base de dev, images cassées,
      hauteurs approximatives) : marges 12 px ; logo 44 px de haut ; « Menu » à gauche
      à 162 px du haut, panneau ouvert depuis la droite ; 1er lien « Adhérer » vers
      4 380 px sur 6 192 ; étiquette rouge = nom long de la catégorie confédérale.
      Aucun débordement horizontal

## 1. Code, STUCS seul (case par syndicat, décochée par défaut) — CODÉ en local, non commité
- [x] Case « Accueil avec présentation » sur `SectionPage` (migration) : affiche
      `intro_text`, le bouton ADHÉRER et les réseaux sociaux en tête d'accueil, masque
      la manchette. Les autres syndicats, dont l'Éducation, ne changent pas
- [x] Moyen de masquer « Notre banque d'images » (décocher renvoie à celle de la conf)
- [x] Caisse d'actions : champs lien et texte par syndicat (migration), bloc en barre
      latérale à la place de « Soutenir la CNT-SO » s'ils sont remplis

## 2. Code, tous les syndicats — CODÉ en local, non commité
- [x] Listes : titre au premier plan, catégorie discrète ; ne plus afficher une
      catégorie de la confédération sur un syndicat
- [x] Page d'adhésion : « Pourquoi adhérer » au-dessus du bandeau « Adhérer »
- [x] Téléphone : marges des cartes, logo et nom en grand, bouton CNT dessous,
      menu cohérent et accessible au pouce

## 3. Réglages du STUCS en prod (séquence annoncée, à faire à la réouverture ou avant
selon le brouillon)
- [x] Menu (refait le 13/11) : Accueil / Actualités / Ressources (Vidéos, Droit du travail,
      Visuels à télécharger, Revue de presse) / Agenda / Adhésion / Contact ; Communiqués,
      Grève, Antifascisme et Fanzine désactivés (pas supprimés)
- [x] Catégorie Actualités (id 347) : les 35 articles y sont (13/11) ; Grève et Antifascisme
      devenus des tags, filtrés par pastilles (`?tag=`, ac67238) ; Communiqués retiré des
      articles ; tag « manchette » hérité de WordPress retiré ; sauvegarde
      /home/debian/sauvegarde-rangement-stucs-20261113-230637.json
- [x] Doublon 844/1960 (même article WP 3170) : 844 supprimé, son PDF reporté sur 1960,
      redirection 301 de son adresse
- [x] Droit du travail créée (id 348), VIDE : au STUCS d'y ranger
- [x] Accueil sans cadre gris ni barre rouge : chapô, bouton et réseaux sur une ligne (f378045)
- [x] Présentation dans `intro_text` + case « Accueil avec présentation » (prod, 11/11 ;
      fiche et révision 1610, site toujours en test). Caisse d'actions, banque d'images masquée, bouton « Adhérer au STUCS » : faits
- [x] Contact : ne garder que nom, e-mail et message (décocher téléphone, ville,
      secteur et objet ; décision d'Arnaud, 01/11)
- [x] Texte de présentation : retirer le `*`, « antisexiste » ; description du site
      en « Travailleur·euses » (validé par Arnaud, 01/11)

## 4. Vérification
- [x] Tests ajoutés et validés par mutation, suite complète (1 748), CI verte (14/11)
- [x] Contrôle à 390 px du STUCS (rendu prod, 13/11) ; déployé. Reste un coup d'œil sur un
      vrai téléphone
- [ ] Le STUCS relit sur le site en test avant réouverture

## 5. En attente du STUCS (Arnaud, 13/11 : « c'est eux qui vont trancher »)
- [ ] Bloc rouge « Nous rejoindre ? » de la colonne de droite : garder, retirer de
      l'accueil seulement, ou de tout le site — NE PAS y toucher avant leur réponse
- [ ] Ranger des articles dans « Droit du travail »

---

# À faire — demandé le 27/10/2026 : retirer wagtail-seo et wagtail-2fa

Constat : deux extensions à l'arrêt, qui bloquent seules Wagtail 8. Mesuré en
prod le 27/10 : 0 appareil TOTP confirmé, 0 page avec `canonical_url` ou
`og_image` (ArticlePage et SectionPage). Les gabarits n'utilisent aucune des deux :
les balises de partage sont écrites à la main (base.html, article_detail.html).
Aucune de nos migrations ne les importe.

## 1. wagtail-seo — FAIT et DÉPLOYÉ le 27/10 (c44b8c5)
- [x] `SeoMixin` retiré de `SectionPage` et `ArticlePage` ; `promote_panels`
      d'ArticlePage = `Page.promote_panels` + l'existant (les champs slug/seo_title/
      search_description y apparaissaient en double)
- [x] Migration `cms.0048_retrait_wagtailseo` (canonical_url, og_image)
- [x] Aperçus : 200 (article et site) ; 302 anciennes révisions contenant
      `og_image` se rechargent sans erreur
- [x] `migrate wagtailseo zero` en dev (table SeoSettings vide), app retirée,
      paquet désinstallé du venv, requirements.txt
- [x] `ArticlePageSeoTest` supprimé : il ne testait que la présence du paquet ;
      les balises réellement servies sont déjà couvertes (content/tests.py ~10353,
      cms/tests.py ~2079). Suite complète : 1 638 tests OK
- [x] Prod : SeoSettings = 1 ligne aux valeurs par défaut (rien de renseigné),
      `migrate wagtailseo zero` avec l'ancien code, déploiement (code 0),
      paquet désinstallé ; article et /cms/login/ en 200, og:image présent

Constat hors lot : `seo_title` et `search_description` ne sont lus par AUCUN
gabarit (le <title> et la meta description viennent du titre et de l'extrait),
et aucun écran d'édition ne les montre (0 page remplie). **Décision d'Arnaud,
28/10/2026 : ne rien faire** — le titre et l'extrait suffisent.

## 2. wagtail-2fa → double authentification maison sur django-otp
Décidé le 27/10 : **obligatoire pour les superutilisateurs, facultative pour
les rédacteurs** ; « obligatoire pour tous » = un réglage, plus tard.
Comptes partagés dans les syndicats : un appareil **par personne** sur le même
compte (nommé, révocable seul), pas un QR code commun.

Constats (27/10) : wagtail-2fa = ~600 lignes de tuyauterie sur django-otp
(maintenu, limite déjà les essais) ; 0 appareil en prod ; 4 superutilisateurs
et 15 comptes actifs en dev. Deux trous à ne pas reproduire :
- `/admin/` (admin Django) n'est pas couvert : un superutilisateur y entre au
  seul mot de passe ;
- une session « mot de passe OK, code pas encore donné » garde ses droits sur le
  site public (sites en test réservés aux rédacteurs, aperçus).

### Règle centrale (middleware `cms.double_auth.DoubleAuthMiddleware`)
Une session **doit être vérifiée** si le compte a au moins un appareil
confirmé, ou s'il est superutilisateur (réglage `DOUBLE_AUTH_OBLIGATOIRE`,
valeurs `'superutilisateurs'` | `'tous'`). Tant qu'elle ne l'est pas :
- sur `/cms/` et `/admin/` → redirection vers la page du code (ou vers
  l'enrôlement si le compte n'a pas encore d'appareil), en gardant `?next=` ;
- partout ailleurs → la requête est traitée comme **anonyme** ;
- toujours permis : page du code, enrôlement, déconnexion, fichiers de l'admin.
Les sessions déjà ouvertes au déploiement passent par la même règle : les
superutilisateurs seront invités à s'enrôler à leur prochain clic.

### Écrans — FAIT le 27/10 (cms/double_auth.py, templates/cms/double_auth/)
- [x] **Code** : `/cms/double-auth/code/` (TOTP ou code de secours) ; limitation
      PAR COMPTE (`EchecsDoubleAuth`, 1 s, 2 s, 4 s… plafond 15 min) ; celle de
      django-otp est coupée (`OTP_*_THROTTLE_FACTOR = 0`) : par appareil, elle
      bloquait les téléphones des comptes partagés (prouvé par mutation)
- [x] **Mes appareils** (menu du compte) : nom, ajout, dernière utilisation,
      retirer. Pas de « renommer » : on retire et on rajoute (YAGNI)
- [x] **Ajouter** : QR code SVG + clé en clair, nom, mot de passe, code ; la clé
      vit en session, rien en base avant le bon code (`verify_token` aurait
      enregistré un appareil confirmé sur un code faux)
- [x] **Codes de secours** : 10, remis d'office au premier téléphone, affichés
      une fois, régénérables ; effacés avec le dernier téléphone
- [x] **Superutilisateur → autre compte** : lien sur la fiche utilisateur
- [x] **Dernier recours** : `manage.py retire_double_auth <compte>`
- [x] Tests : `cms/tests_double_auth.py` (20) + site en test dans
      `SectionDomainMiddlewareTest` ; 14 mutations toutes tuées ; suite
      complète 1 660 OK. Pendant les tests `DOUBLE_AUTH_OBLIGATOIRE='personne'`
      (refusé hors DEBUG par settings.py)
- [x] Contrôle navigateur (bureau + mobile) : enrôlement forcé, codes de
      secours, page des appareils, code à la reconnexion, code de secours,
      lien sur la fiche. **A trouvé un bug que les tests rataient** : la requête
      de fond `current-site-fragment`, renvoyée vers l'enrôlement, tirait une
      nouvelle clé → enrôlement impossible. Corrigé + test.
- [x] 27/10 (soir) : obligatoire AUSSI pour les rédacteurs en chef (réglage
      renommé `'chefs'`, règle `is_chef`), à la demande d'Arnaud, pour le compte
      partagé `media`. Deuxième personne d'un compte partagé : entre par un code
      de secours puis ajoute son téléphone (consigne sur la page du code, testé)
- [x] Notice pour les rédacteurs : document « Double authentification — notice pour les rédacteurs » (Claude Docs, 27/10)

### Retrait de wagtail-2fa — DÉPLOYÉ le 27/10 (5de754a)
- [x] App, middleware, réglage, requirements.txt (+ `six`, qui ne servait qu'à
      lui) ; `migrate wagtail_2fa zero` en dev (permission `enable_2fa` : 0
      groupe, 0 compte)
- [x] Prod : seul superutilisateur `arnaud`, permission `enable_2fa` sur 0
      groupe/0 compte ; `migrate wagtail_2fa zero` avec l'ancien code,
      deploiement.sh (code 0, cms.0049 appliquée), paquets désinstallés ;
      /cms/login/, /admin/login/ et / en 200
- [ ] Arnaud enregistre son téléphone TOUT DE SUITE (premier passage dans /cms/)

## 3. Wagtail 8 — DÉPLOYÉ le 28/10/2026 (ff19711)
- [x] Dépendances : wagtail 8.0.1, draftjs_exporter 5.2 → 7.3.1, + django-ninja,
      pydantic (+ core, annotated-types, typing-inspection), swapper ;
      wagtailmedia 0.19.1 passe. Une seule migration : wagtailcore.0098_apitoken
- [x] **Régression trouvée et corrigée** : en Wagtail 8, la politique de
      permissions vient d'un registre global, et pour une PAGE c'est l'arbre des
      pages → les rédacteurs (permissions de modèle seulement) n'accédaient plus
      à leurs articles (13 tests rouges). Correctif dans `cms/cloisonnement.py` :
      `ModelPermissionPolicy` injectée dans NOS écrans seulement (via
      `construct_view`), PAS enregistrée globalement — sinon l'explorateur de
      pages, non cloisonné, en aurait hérité. Marche aussi en 7.4.
- [x] Suites : 1 662 OK en 8 ET en 7.4
- [x] Contrôle navigateur en rédacteur (copie de la base migrée en 8) : menu
      identique à la 7.4, liste et édition de ses articles, bouton Publier ;
      articles d'un autre syndicat en 404 ; explorateur de pages : tout refus
- [x] Déploiement 28/10 : sauvegarde ~/cntso-avant-wagtail8-20261028-0617.sql.gz
      (13 Mo, 88 tables), deploiement.sh code 0, wagtailcore.0098 appliquée,
      Wagtail 8.0.1 en prod ; accueil, article, recherche, /cms/login/,
      /admin/login/ en 200, aucune erreur au journal. Retour arrière si besoin :
      commit 8f24ea5, `pip install -r requirements.txt`, `migrate wagtailcore 0097`
- ~~Constat : un rédacteur verrait l'explorateur sous le site confédéral~~
  **FAUX, vérifié le 28/10** : la page 4 était SON syndicat (CNT-SO 13), pas la
  conf. Wagtail le confine à son sous-arbre (accueil, autres sites, articles des
  autres → renvoyé sur sa page) ; aucune page rangée sous le syndicat d'un autre
  (1 782 pages : 700 hors de tout syndicat, sous l'accueil, invisibles des
  rédacteurs). Rien à corriger.
- Plus tard (Wagtail 9) : tests qui importent `wagtail.images.permissions.
  permission_policy` / `wagtail.documents…` (avertissements RemovedInWagtail90)

## 3. Finir
- [ ] requirements.txt, suite complète, contrôle visuel de l'admin
- [ ] Déploiement : séquence annoncée (migrate zero AVANT le pull qui retire les apps)
- [ ] Ensuite seulement : montée Wagtail 8 (chantier séparé)

# À faire — demandé le 05/10/2026 : « Qui sommes-nous » modifiable

Constat : texte écrit en dur dans `qui_sommes_nous.html` ; la page Wagtail
`qui-sommes-nous` existe mais l'URL est prise par la vue ; les deux images de
la page sont en 404 en prod (anciennes adresses WordPress).

- [x] Bloc « Cartes » (pictogramme + titre + texte), dans tous les corps de page
- [x] La vue lit la page Wagtail : corps dans la colonne, extrait dans le bandeau
- [x] Commande `remplit_qui_sommes_nous` : recopie le texte actuel (révision
      publiée), crée la page si absente, refuse d'écraser un corps rempli
- [x] Tests + mutation ; suite complète ; contrôle visuel
- [ ] Déploiement : migrate + commande en prod

Aussi : le bloc « Citation » n'avait aucun style sur tout le site (corrigé dans base.html).

# À faire — demandé le 17/09/2026

## 1. Retirer la case « Fiche pratique — téléchargeable en tract »
- [x] Compter en prod les articles qui l'ont cochée (attendu : le forfait jours)
- [x] Retirer `FieldPanel('fiche_pratique')` de l'éditeur (cms/models.py)
- [x] Garder le champ, la route `/article/<slug>/tract/` et le gabarit : l'article
      du forfait jours garde son tract
- [x] Décocher les autres articles s'il y en a (à valider avec Arnaud)

## 2. Carrousel : remettre le défilement automatique
- [x] Minuterie (≈6 s), **avec bouton pause** — WCAG 2.2.2 l'exige au-delà de 5 s
- [x] Arrêt au survol et au focus clavier ; respect de `prefers-reduced-motion`
- [x] Le défilement reprend là où l'on est après un clic sur flèche/pastille

## 3. Écran des messages reçus (/cms/contact/)
- [x] Ligne entière cliquable (le lien « Lire » devient superflu)
- [x] Par ligne : marquer lu / non lu, supprimer (avec confirmation)
- [x] Sélection multiple + suppression de masse (avec confirmation et compte)
- [x] Cloisonnement : un rédacteur n'agit que sur les messages de son syndicat

## 4. « Répondre par mail »
- [x] Encoder correctement le `mailto:` (objet, accents, espaces)
- [x] Ajouter « copier l'adresse » : marche même sans logiciel de courrier associé

## Vérification
- [x] Tests + mutation pour chaque point ; suite complète
- [x] Contrôle dans un vrai navigateur pour le carrousel et l'écran des messages

## Fait le 17/09/2026 — en attente de déploiement

- **Case « Fiche pratique » retirée de l'éditeur.** Un seul article la portait en
  production (« Forfait jours », pk 1917) : il garde son tract, le champ et la
  route restent. 4 tests.
- **Carrousel : défilement automatique (6 s) avec bouton pause.** Suspendu au
  survol, au focus clavier et quand l'onglet passe en arrière-plan ; ne démarre
  pas si l'utilisateur a réduit les animations. Vérifié dans un vrai navigateur :
  défile, la pause tient, la reprise repart, le survol suspend.
  Le test qui interdisait `setInterval` est réécrit autour de l'exigence réelle
  (WCAG 2.2.2) : si ça défile, la pause doit exister. Validé par mutation.
- **Écran des messages** : ligne entière cliquable (lien étendu, utilisable au
  clavier), boutons « marquer lu/non lu » et « supprimer » par ligne, sélection
  multiple et suppression de masse avec confirmation chiffrée. Toute action
  repasse par le filtre de syndicat. 8 tests, 5 mutations détectées.
- **« Répondre par mail »** : objet encodé (`Re%3A%20…`), arobase laissée
  littérale, plus un bouton « copier l'adresse » qui marche sans logiciel de
  courrier.
- **Piège trouvé au passage** : `{# … #}` sur plusieurs lignes n'est PAS un
  commentaire Django — le texte s'affichait dans la page. Utiliser
  `{% comment %}`. C'est un test qui l'a attrapé.

# Vidéos Facebook dans le bloc « Vidéo / iFrame » — 19/11/2026

Un collègue n'arrivait pas à intégrer une vidéo Facebook : Wagtail ne connaît plus
Facebook (oEmbed sous clé Meta depuis 2020), le lien était refusé à l'enregistrement.

- [x] `cms/embeds.py` : finder maison → lecteur sans clé `facebook.com/plugins/video.php`
      (pas de script Facebook, CSP inchangée). Pages `/…/videos/…`, `watch?v=`, `video.php`,
      reels (format vertical) ; liens courts `fb.watch` / `share/v|r` dépliés à l'enregistrement
- [x] `WAGTAILEMBEDS_FINDERS` : Facebook puis oEmbed Wagtail
- [x] `cms/tests_embeds.py` (15 tests, sans réseau, validés par mutation) ; suite complète verte
- [x] Lecteur vérifié dans un navigateur (vidéo publique de la page Facebook officielle)
- [ ] Essayer le lien réel du collègue (liens courts non vérifiés contre le vrai Facebook)
- [x] Commit + déploiement (0661ea1, 19/11/2026) ; finder actif en prod, vérifié sur le serveur
- Limite : seules les vidéos publiques s'affichent ; le cadre dépose les cookies Facebook
