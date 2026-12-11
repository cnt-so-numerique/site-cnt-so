# Leçons

## 2026-07-12 — Attribution de sortie dans les commandes enchaînées

**Erreur :** audit annonçant `db.sqlite3` versionné dans git (avec recommandation de purge d'historique) alors qu'il ne l'a jamais été. La commande `git ls-files | grep ... ; git check-ignore db.sqlite3` avait été lue comme si « db.sqlite3 » venait de `ls-files`, alors que c'était la sortie de `check-ignore` (qui affiche le chemin quand le fichier est ignoré).

**Règle :** avant d'annoncer un problème grave (fuite de données, faille), re-vérifier avec une commande *isolée et sans ambiguïté* (`git ls-files -s -- <path>`, `git ls-tree HEAD <path>`). Ne jamais enchaîner plusieurs commandes dont les sorties peuvent se confondre quand le résultat conditionne une action lourde (purge d'historique, réécriture de SHA).

## 2026-07-12 — Ne pas déployer cnt-adhesion depuis cette machine

**Erreur :** dans le cadre de la checklist preprod du site, commit + push de l'index `Adhesion.status` vers les remotes `github` et `prod` du clone local `~/PycharmProjects/cnt-adhesion`, puis tentative de migrate/restart sur le serveur. Or un dépôt autonome pour adhesion a été créé le matin même : le clone local et ses remotes n'étaient plus la bonne référence.

**Règle :** cnt-adhesion est un projet séparé avec son propre cycle de vie (dépôt autonome, checklist AVANT_PUBLICATION.md, app de paiement). Ne jamais y committer/pousser/déployer depuis une session consacrée au site cnt, même pour un « petit » changement listé dans preprod.md — signaler le besoin et laisser Arnaud le faire dans le bon contexte. Avant tout push vers un projet tiers, confirmer que le clone local est bien le dépôt de référence actuel.

## 2026-07-16 — Guide : réduire la consommation de tokens inutile

**Constat :** sur une session longue (refonte contact/adhésion, audit SEO, redesign), beaucoup de tokens perdus sur des choses évitables : sorties de commandes collées brutes dans le contexte (HTML complet, JSON, logs de tests), captures d'écran Puppeteer utilisées alors qu'une vérification textuelle suffisait, et surtout du churn de débogage (redémarrages répétés du serveur de dev, `pkill` mal compris) qui a fait perdre plusieurs allers-retours pour rien.

**Règle — à appliquer par défaut sur ce projet, sans qu'Arnaud ait à le redemander :**
1. **Rediriger, ne pas coller.** Toute sortie de commande volumineuse (page HTML, JSON, sortie de `manage.py test`) → rediriger vers un fichier (`> /tmp/...` ou le scratchpad) puis `grep`/`tail`/`head` uniquement ce qui est utile. Ne jamais laisser une commande déverser une réponse HTTP complète ou un log de 150 lignes dans le contexte si 3 lignes suffisent à répondre à la question.
2. **Captures d'écran seulement pour du visuel réel.** Puppeteer/screenshots réservés aux vérifications de mise en page, de design, de rendu — jamais pour confirmer un fait vérifiable en texte (statut HTTP, présence d'une classe CSS, contenu d'une balise meta). Dans ce cas, `curl` + `grep` suffit et coûte une fraction du prix.
3. **Diagnostiquer avant de réessayer.** Face à un comportement inattendu (serveur qui ne répond pas, commande qui échoue), chercher la cause once (`ps aux`, lire le log du process) plutôt que relancer plusieurs fois à l'aveugle — chaque essai raté coûte un aller-retour complet.
4. **Déléguer les explorations larges à un subagent** (Explore/general-purpose) : son transcript reste isolé, seul le résumé revient dans la conversation principale. À privilégier dès qu'une recherche dépasse 2-3 commandes.
5. **Sessions trop longues = mémoire, pas de scroll infini.** Le système de mémoire (`~/.claude/projects/.../memory/`) existe pour porter la continuité entre sessions — pas besoin de garder tout un historique de plusieurs jours dans un seul fil. Pour un nouveau chantier sans lien direct avec la conversation en cours, privilégier une nouvelle conversation (mémoire + `tasks/lessons.md` suffisent à reprendre le contexte).

**Compromis assumé :** filtrer/déléguer plus agressivement prive parfois de contexte utile en cas de bug inattendu (par exemple si l'info dont on a besoin n'était pas dans les 3 lignes qu'on a gardées). À doser selon la criticité — sur un correctif de prod ou un diagnostic de bug, mieux vaut garder plus de contexte que d'économiser des tokens.

## 2026-08-05 — Ne pas deviner ce que désigne un sigle

**Erreur :** ayant trouvé 7 catégories orphelines portant `section_slug='staa'`, j'ai
écrit dans le journal d'audit et dans un rapport à Arnaud qu'il s'agissait d'un
« syndicat agro-alimentaire absent de l'arborescence ». Pure invention à partir des
lettres. **STAA = Syndicat des Travailleur·euses Artistes-Auteurs**, syndicat bien
vivant de la CNT-SO qui a simplement son propre site (`staa-cnt-so.org`).

Le plus gênant : **l'information était dans le dépôt**, à deux endroits que je n'avais
pas interrogés — `content/context_processors.py:74` contient le libellé complet
« syndicat-des-travailleur-euse-s-artistes-auteurs-staa », et la base de dev a une
`SectionPage` `'STAA (Artistes-Auteurs)'` avec son `external_url`. J'avais requêté
`SectionPage` en prod (où la section n'existe pas) et conclu de cette seule absence.

**Règle :** un sigle inconnu se résout, il ne se devine pas. Avant d'écrire ce que
désigne un identifiant opaque trouvé en base — surtout dans un document qui fait
référence — chercher le libellé en clair : `grep -ri "<sigle>"` sur le dépôt entier
(gabarits, processeurs de contexte, fixtures, docs), et interroger la base de **dev**
autant que celle de prod, car dev garde des sections que la prod n'a pas. À défaut,
écrire « slug non identifié » et demander — jamais une étymologie plausible.

**Corollaire, plus large :** l'absence d'une ligne en production ne prouve pas
l'inexistence de la chose. Ici l'absence de la section STAA en prod était l'anomalie
à expliquer, pas la preuve que le syndicat avait disparu.

## 2026-08-05 — `git checkout --` n'est pas une restauration

**Erreur :** pour une contre-épreuve, j'ai retiré un `select_related` à la main
dans `cms/wagtail_hooks.py`, lancé le test (échec attendu, la preuve était
faite), puis « restauré » le fichier avec `git checkout -- cms/wagtail_hooks.py`.
Cette commande restaure depuis le **dernier commit**, pas depuis l'état de
travail : elle a emporté tout ce qui n'était pas commité dans ce fichier —
itérateur groupé, CSS, tri hiérarchique, méthode de bornage. Une heure de
travail effacée par une commande de « retour en arrière ».

**Règle :** pour une contre-épreuve, toujours `git stash push -- <fichier>` puis
`git stash pop`. `git checkout --` ne revient jamais à « avant ma
manipulation » — il revient au dernier commit, et détruit le reste sans
avertissement. Si le fichier n'est pas suivi par git (fichier neuf), le déplacer
(`mv`) et le remettre, jamais `checkout`.

**Ce qui a sauvé la mise :** les tests vivaient dans un AUTRE fichier, donc
intacts. Ils ont validé que la reconstruction était fidèle, au lieu de me faire
dépendre de ma mémoire. Corollaire : garder tests et code dans des fichiers
séparés a une valeur au-delà de l'organisation.

**Meilleur réflexe encore :** committer en local avant toute contre-épreuve
destructive. Un commit est réversible, un `checkout` non.

## 2026-08-15 — corriger l'utilisateur à partir d'une base périmée

**Erreur :** Arnaud demande d'ajouter des catégories « dans les secteurs ». Je
lui réponds qu'il n'existe pas de rubrique « Secteurs » et que ça s'appelle
« Syndicats ». C'était faux : en **production** la rubrique s'appelle bien
« Secteurs », c'est ma base de dev qui porte encore l'ancien nom. Le premier
`--dry-run` en prod n'a donc rien créé. J'ai corrigé l'utilisateur sur un point
où il connaissait l'état réel du site mieux que moi.

**Règle :** avant de reprendre l'utilisateur sur un nom d'objet visible dans
l'interface (rubrique, catégorie, libellé, syndicat), vérifier **en prod**, pas
en local. Quand son vocabulaire ne correspond pas au mien, l'hypothèse par
défaut est que ma source est périmée, pas qu'il se trompe. Il regarde le site,
moi une copie du 05/08.

**Corollaire déjà connu, encore vérifié :** la base de dev est désynchronisée de
la prod. C'est la 3e fois de la journée que la prod contredit mon local.

## 2026-08-15 — « 0 article » ne veut pas dire « doublon »

**Erreur :** j'ai qualifié « Syndicat national des transports et de
l'aménagement du territoire » (0 article) de doublon vide de
« Transport – Logistique », d'après la ressemblance des noms et le compteur à
zéro. Arnaud a confirmé sur cette base. En réalité, c'en est le **parent** :
0 article parce que c'est un nœud de hiérarchie, comme « Syndicalisme ». La
suppression aurait détaché la fille de la hiérarchie **sans rien lever**,
`CmsCategory.parent` étant en `SET_NULL`.

**Règle :** avant de proposer une suppression, regarder les relations
entrantes ET sortantes de l'objet, pas seulement son contenu. Un compteur à zéro
est autant le signe d'un conteneur que d'un rebut. Et quand un feu vert repose
sur mon diagnostic, c'est mon diagnostic qu'il faut vérifier avant d'agir, pas
le feu vert.

**Ce qui a sauvé la mise :** le contrôle d'inertie écrit dans la commande
(0 article ET 0 menu ET 0 sous-catégorie) a refusé sur les données réelles.
Écrire le garde-fou dans la commande plutôt que de vérifier à la main l'a rendu
opposable à ma propre erreur.

---

## 2026-08-16 — `{# #}` ne commente qu'une seule ligne

**Erreur :** j'ai écrit un commentaire d'explication sur cinq lignes dans
`templates/content/home.html` en `{# … #}`. Cette syntaxe Django est
**mono-ligne** : seule la première ligne a été mangée, les quatre suivantes se
sont affichées en clair sur la page d'accueil, en haut du carrousel. C'est la
capture d'écran qui l'a révélé, pas les tests — aucun test ne lit le texte
rendu de l'accueil.

**Règle :** un commentaire de template sur plusieurs lignes s'écrit
`{% comment %} … {% endcomment %}`. `{# #}` est réservé aux notes tenant sur
une ligne.

**Plus général :** une modification de template n'est pas vérifiée par la suite
de tests seule. Regarder la page rendue — ici, un `curl | grep` sur une phrase
du commentaire aurait suffi à le prouver en une seconde.

**Récidive (18/08/2026), troisième fois.** Encore dans un template, encore un
commentaire d'explication de deux lignes. `CommentaireDeGabaritTest` l'a
attrapé — la garde tient, mais je continue de la déclencher. La règle à
appliquer sans réfléchir : **dans un template, ne jamais écrire `{# #}`**.
Toujours `{% comment %}`, même pour une ligne. Le choix entre les deux syntaxes
n'apporte rien et coûte un aller-retour à chaque fois.

---

## 2026-08-16 — À spécificité égale, c'est l'ordre qui tranche

**Erreur :** pour rendre leurs proportions aux affiches en colonne unique,
j'ai écrit `height: auto` dans un `@media (max-width: 480px)` placé **avant**
la règle `.hp-manchette .hp-mcard:nth-child(-n+2) img { height: 280px }`.
Même spécificité, donc c'est la dernière écrite qui gagne : mon override a été
battu en silence. La capture d'écran était inchangée et j'ai failli conclure
que la règle ne s'appliquait pas du tout.

**Règle :** dans une feuille de style longue, un `@media` n'ajoute aucune
spécificité. Un override doit être écrit **après** la règle qu'il corrige, ou
porter un sélecteur plus spécifique.

**Ce qui a tranché :** lire `getComputedStyle().height` (280px) plutôt que de
raisonner sur la capture. Une propriété du même bloc (`max-height`) avait bien
pris — preuve que le sélecteur matchait et que le problème était la cascade,
pas le média.

---

## Ne pas parser du HTML à l'expression régulière (17/08/2026)

**Le piège :** pour convertir les cartes HTML de `/syndicats/` en fiches, j'ai
écrit une regex exigeant `<a href> … <img src> … titre … description`. Deux
cartes n'ont pas d'image mais un aplat de couleur : elles ont été **sautées en
silence**. Pire, le `.*?` peut franchir la frontière d'une carte et apparier le
titre de l'une avec la description de la suivante — l'import aurait été faux
sans rien signaler. J'ai cru la page à 13 cartes ; elle en comptait 19.

**Règle :** dès qu'il s'agit de lire du HTML existant, utiliser BeautifulSoup
(déjà dans `requirements.txt`). Une regex ne dit pas ce qu'elle n'a pas vu.

**Corollaire :** toute conversion de contenu doit s'annoncer avant d'écrire —
un `--dry-run` listant ce qui a été reconnu. C'est lui qui a révélé les six
cartes manquantes, sur la base de production et non en dev.

---

## Une lecture immédiate ne dit rien d'un système asynchrone (17/08/2026)

**Le piège :** après avoir ajouté une adresse à une liste OVH, le retrait a
échoué avec « does not exist ». J'ai annoncé à Arnaud une découverte « grave » —
un bug d'encodage d'URL dans `remove_subscriber` qui aurait empêché tout
désabonnement. C'était faux : les opérations OVH sont **asynchrones**, l'ajout
n'était pas encore appliqué. Même cause pour le compteur `nbSubscribers`
périmé, et pour l'adresse de test qui n'apparaissait pas dans `news3` avant
une minute.

**Règle :** face à une API distante, ne jamais diagnostiquer sur une lecture
qui suit immédiatement une écriture. Refaire la mesure après un délai avant
d'accuser le code.

**Corollaire :** je l'avais annoncé comme « grave » avant de vérifier. Une
hypothèse alarmante se qualifie d'abord, se communique ensuite — sinon on fait
courir l'utilisateur après un bug qui n'existe pas.

## Un test qui cherche une chaîne dans le gabarit ne teste rien (26/08/2026)

`assertIn('PAGES_VISEES = [1, 2]', html)` a été écrit pour couvrir l'exigence
« le tract fait 1 ou 2 pages, jamais entre les deux ». Il ne la couvre pas : il
vérifie qu'un littéral figure dans le fichier. Il reste vert si la pagination
sort trois pages, et devient rouge si quelqu'un ajoute une espace. Même chose
pour `assertIn('.zone { flex: 1 1 auto; overflow: hidden; }', html)`, qui
épingle un espacement de CSS.

**Règle** : quand l'exigence porte sur un résultat observable, le test doit
observer le résultat. Pour du JavaScript, cela veut dire un vrai navigateur
(`_pages_du_tract` dans `content/tests.py` : Chrome sans interface, `--dump-dom`,
lecture de `data-pages`), sauté proprement là où il n'y en a pas. Un test sauté
et annoncé vaut mieux qu'un test vert qui ne mesure rien.

**Et toujours vérifier par mutation** : casser volontairement le code et
regarder le test rougir. Les trois correctifs de cet audit ont été validés
ainsi ; sans ça je n'aurais pas su lesquels de mes tests étaient tautologiques.

## Vérifier qu'une fonction s'exécute avant de croire ce qu'elle dit (26/08/2026)

`aerer()` répartissait le blanc restant en bas de chaque page du tract. Elle le
mesurait par `zone.clientHeight - zone.scrollHeight`. Sur un conteneur qui ne
déborde pas, ces deux valeurs sont égales **par définition** : le « restant »
valait toujours 0 et la fonction sortait à la première ligne. Vingt lignes de
code, un commentaire explicatif, zéro effet — et personne ne l'a vu parce que
le résultat sans aération est simplement… du texte en haut de page.

**Règle** : une fonction dont l'effet est invisible à l'œil doit être vérifiée
par la mesure, pas par la relecture. Ici : compter les marges réellement posées
dans le DOM (`grep -c 'style="margin-bottom'`).

## `pkill -f` / `pgrep -f` se retournent contre mon propre shell (31/08/2026)

Trois fois dans la même session, `pkill -f "runserver 8978"` a tué la commande
en cours au lieu du serveur : la ligne de commande de mon propre shell contient
le motif recherché, puisque c'est moi qui viens de l'écrire. Résultat, la suite
de tests lancée juste après mourait avec un code 144 avant d'avoir rien produit,
et j'ai perdu trois passages à chercher pourquoi.

**Règle :** ne jamais chercher un processus par un motif que ma propre commande
contient. Soit lancer le serveur en notant son PID, soit filtrer explicitement :

```bash
PID=$(pgrep -f "manage\.py runserver 8978" | grep -v "^$$\$" | head -1)
```

Le plus simple reste de ne pas mélanger : arrêter le serveur dans une commande,
lancer les tests dans une autre.

## `runserver --noreload` garde les gabarits en mémoire (31/08/2026)

En vérifiant l'unification des étiquettes de catégorie, trois mesures
successives ont montré des valeurs inchangées alors que le fichier était
correct. Le serveur de développement avait été lancé AVANT l'édition, avec
`--noreload` : il servait la version compilée en mémoire. `curl | grep` a
tranché — 1 occurrence dans le fichier, 0 dans la page servie.

**Règle :** après avoir modifié un gabarit, redémarrer le serveur de
développement, ou ne pas utiliser `--noreload`. Et quand une mesure contredit
le fichier, comparer d'abord **ce que le serveur sert** à **ce que le fichier
contient**, avant de soupçonner le CSS ou la spécificité.

## Un StreamField ne se poste pas en JSON (31/08/2026)

Trois essais perdus à écrire un test qui soumet un corps d'article. Deux pièges
enchaînés, l'un cachant l'autre :

1. `StreamBlock.value_from_datadict` lit le **format préfixé**, pas un blob
   JSON : `body-count`, puis `body-<i>-type`, `-id`, `-order`, `-deleted`,
   `-value`. Un `data={'body': '[...]'}` lève `KeyError: 'body-count'`.
2. Le champ de texte riche est servi par **Draftail**, qui envoie du
   *contentstate* JSON — `{"blocks": [{"text": "…"}], "entityMap": {}}` — et
   **non du HTML**. Un `body-0-value='<p>x</p>'` lève un `JSONDecodeError`.

**Règle :** pour tester un corps d'article, construire le dictionnaire préfixé
et encoder la valeur riche en contentstate (helpers `_poste` et `_saisie_riche`
dans `cms.tests.EcranDeRedactionTest`). Et ce qui relève du HTML stocké — un
`<p><br/></p>` hérité de WordPress — se teste sur le crible lui-même, pas à
travers le formulaire : Draftail ne l'enverra jamais.

## Un code de statut ne distingue pas deux refus (31/08/2026)

Test écrit pour prouver qu'un chef placé sur la conf n'ouvre pas la newsletter
d'un autre syndicat : `assertEqual(r.status_code, 302)`. Il passait — et il
passait **aussi** en remettant le défaut d'avant, parce que l'autre garde-fou
répond 302 lui aussi. Deux refus différents, même code.

**Règle :** quand deux chemins mènent au même statut, l'assertion doit porter
sur ce qui les sépare — ici la destination (`/cms/` contre la liste des
newsletters) et l'absence du message de l'autre garde-fou. Corollaire de la
validation par mutation : un test qui passe avec ET sans le correctif ne teste
rien, même quand il échoue pour de bonnes raisons ailleurs.

## Un tuyau avale le code de retour (02/09/2026)

`git pull --ff-only | tail -3` : le code de retour d'un pipeline est celui de
sa **dernière** commande — `tail`, qui réussit toujours. `set -e` ne voyait donc
pas l'échec du pull. Le déploiement a continué : sauvegarde faite, service
redémarré, correctif jamais parti, et le tout s'annonçant réussi.

Même famille que la sauvegarde de 20 octets d'août : **une commande qui échoue
derrière un tuyau ne dit rien.**

**Règle :** `set -euo pipefail` dans tout script de déploiement, et aucun tuyau
sur ce qui compte. Pour lire le code de sortie d'une commande distante,
`ssh … > fichier 2>&1; echo $?` — pas `ssh … | tail`.

Ironie utile : en vérifiant que le garde-fou refusait bien, j'ai écrit
`ssh … | tail -8` puis lu `$?`, qui m'a répondu 0 alors que le script avait
échoué. Le piège se commet une ligne après l'avoir documenté.

## Mesurer en production, jamais en dev (02–03/09/2026)

Quatre conclusions fausses en deux jours, toutes tirées de la base de
développement :

- « la faute *Popuplaire* est en production » → non, seulement en dev (mais
  elle était bien dans le **slug** en prod : j'avais cherché dans les noms) ;
- « 247 catégories, 64 recopies » → 218 en prod, et les « recopies » étaient
  la taxonomie légitime du 13 ;
- « 0 article porte `is_featured` » → 1 en production, et la migration
  l'aurait effacé sans le garde-fou ;
- « les sites Debug/test sont dans le sélecteur » → seulement en dev.

**Règle :** toute affirmation chiffrée sur le contenu se vérifie **sur le
serveur**. La base de dev diverge, c'est noté depuis août.

## Pour une question de navigation, lire le HTML servi (02/09/2026)

Deux conclusions fausses d'affilée en interrogeant la base au lieu de la page :

- « Éducation & Recherche n'est dans aucun menu » → elle y était, reliée par
  **URL** et non par clé étrangère ;
- « Revendications est un lien mort » → c'était un parent de 8 enfants ; mon
  relevé ne descendait qu'à deux niveaux.

**Règle :** une question sur ce que voit un visiteur se tranche sur le HTML
rendu (`curl`), pas sur les relations en base. Et un arbre se lit
**récursivement**, sinon on prend les branches pour des feuilles.

## Un chiffre de dev répété comme un fait (11/09/2026)

J'ai annoncé trois fois « 1 061 articles et 48 pages sont encore en HTML
brut », jusque dans deux messages de commit, et proposé à Arnaud de « décider
du fonds » là-dessus. Le chiffre venait de la **base de développement**,
mesuré la veille pour dimensionner le travail. Arnaud : « tu es sûr ? on est
censé l'avoir déjà fait ». En production : 758 articles entièrement
modifiables, 960 dont le texte l'est déjà (il ne leur reste qu'un bloc image
hors médiathèque), 114 seulement entièrement en HTML brut — et 137 pages
convertibles en l'état, pas 1 100.

C'est la règle juste au-dessus, enfreinte une semaine après l'avoir écrite.
Ce qui l'a laissée passer : le chiffre est né comme un ordre de grandeur de
travail, légitime en dev, puis il a **changé de statut sans être remesuré** —
d'estimation à « reste à décider ».

Même séance, même famille : « ~32 articles absents du nouveau site », mesuré
par un détour (sitemap, puis recherche par titre). Il y en avait **deux**. Seule
la logique de l'import elle-même (`slugify(unquote(slug))` interrogé sur la
base de production) donnait le vrai chiffre.

**Règles :**
- un chiffre mesuré en dev porte son étiquette (« en dev ») chaque fois qu'il
  est répété — ou il n'est pas répété ;
- avant qu'un chiffre serve à proposer une décision, il se remesure **sur le
  serveur**, le jour même ;
- on mesure avec l'outil qui agira, pas avec un indicateur voisin.

## « L'éditeur répond 200 » — mais pas celui des rédacteurs (11/09/2026)

J'ai vérifié l'édition des articles convertis et déplacés sur
`/cms/pages/<id>/edit/`, et annoncé « éditeur 200 » pour chacun. Or dans ce
projet, les articles s'éditent par l'écran snippet
`/cms/snippets/cms/articlepage/edit/<id>/` — c'est là que mène tout lien
« Modifier » (`ArticlePage` y renvoie lui-même). Arnaud y a pris une 404 sur
l'article réimporté : son site courant était resté sur le STUCS, et l'écran
snippet est cloisonné par site courant, même pour un superutilisateur. Ma
vérification ne pouvait pas le voir.

**Règles :**
- vérifier l'écran que l'utilisateur ouvre réellement — celui vers lequel
  pointent les liens de l'interface —, pas un écran voisin qui affiche le même
  objet ;
- le vérifier dans ses conditions à lui : ici, le site courant de sa session.

## Une réparation vérifiée sur la présence des mots, pas sur le texte (11/09/2026)

Arnaud : « je vois des > partout ». La réparation du 15/08
(`repare_richtext_illisible`) remplaçait `<br` par `<br/>` et laissait le `>`
d'origine : **1 487 « > » visibles dans 262 articles**, pendant près d'un mois.
Son test vérifiait que « Avant » et « Après » étaient encore là —
`Avant<br/>>Après` les contient tous les deux.

J'avais recopié la même expression dans le convertisseur le 10/09. Elle n'y
nuisait pas, bs4 refermant les balises avant elle ; la mutation l'a montrée
morte, et je l'ai retirée **sans me demander si elle était juste**. Elle vivait
pourtant ailleurs, et abîmait déjà le site.

**Règles :**
- un test de transformation de texte compare la sortie **exacte**
  (`assertEqual`), jamais la seule présence de fragments ;
- une expression qui remplace une balise se teste sur la balise entière :
  `<br>` doit donner `<br/>`, pas « contenir `<br/>` » ;
- quand une mutation montre qu'un code est mort, se demander aussi s'il est
  juste : il est peut-être vivant ailleurs, sous le même nom.

## Une espace invisible désactivait un garde-fou (12/09/2026)

`range_categories_education` range 23 articles désignés par `(pk, fragment de
titre)`. Le fragment est le garde-fou : il refuse d'écrire si le `pk` a été
réattribué à un autre article. Or WordPress écrit la typographie française avec
des **espaces insécables** (U+00A0) devant « : » et « ! » — **12 des 23 titres
visés** en portent une. Mon fragment `AESH : face au mépris`, tapé avec une
espace ordinaire, ne correspondait donc à rien.

Deux choses l'ont attrapé avant toute écriture :

- **la projection sur un export réel de la prod**, jouée avant de déployer quoi
  que ce soit : « 22/23 rangés, 1 refusé ». Le garde-fou qui se déclenche est le
  rapport de bug le moins cher qui soit ;
- **`cat -A`**, ensuite, pour trancher. J'ai failli « corriger » un test qui
  était déjà juste, parce que l'insécable qu'il contenait est invisible à la
  lecture — et mon édition échouait sans que j'en comprenne la raison.

**Règles :**
- toute comparaison avec du texte hérité de WordPress porte sur **les mots**,
  pas sur la typographie : `' '.join(texte.split())` des deux côtés. Ça
  n'affaiblit pas le contrôle — il est là pour repérer un autre article, pas
  pour arbitrer une espace ;
- une commande pilotée par une table de données se **projette sur un export de
  production** avant d'être déployée, jamais seulement sur des tests ;
- quand un `Edit` échoue sur une chaîne qu'on croit exacte, lire les octets
  (`cat -A`) avant de récrire à l'aveugle. Le fichier avait raison.

Autre piège rencontré le même jour, celui-là dans le test : `page.latest_revision`
rend l'objet **mis en cache** au moment de l'assignation. Un test qui écrit une
révision, lance la commande, puis relit `page.latest_revision.content` relit son
propre souvenir, pas la base — il échouait alors que le code était juste. Relire
avec `revision.refresh_from_db()` (ou `ArticlePage.objects.get(pk=…)`, ce que
fait le test jumeau de `rend_au_syndicat`).

## Un constat qui n'écrit pas ne constate rien (12/09/2026)

Même commande, lancée en constat sur la production : « **0 entrée repointée** »,
et « rubrique trop maigre » pour les dix entrées de menu. La projection, elle,
en annonçait cinq. L'un des deux mentait.

C'était le constat. `ParentalManyToManyField.add()` ne travaille qu'en mémoire
jusqu'au `save()` ; je ne persistais que `if self.appliquer`. L'étape 3 comptait
donc les articles dans une base où l'étape 2 n'avait rien rangé — et annonçait
l'inverse exact de ce que `--appliquer` allait faire. Un constat qui ne montre
pas ce que l'écriture fera est pire qu'inutile : il autorise à tort, ou il
dissuade à tort.

**Règles :**
- une commande à `--dry-run` fait le travail **pour de vrai** dans la
  transaction, et c'est le `rollback` qui la rend blanche — jamais des `if`
  semés dans les étapes. C'est ce que fait déjà `range_categories_conf` ;
- dès qu'une étape lit ce qu'une étape précédente a écrit, sauter l'écriture
  casse la simulation en silence. Le test qui l'attrape n'assure pas « rien
  n'est écrit » mais « **la sortie annonce ce que l'écriture fera**, et la base
  n'a pas bougé » ;
- avant une écriture en production, poser une **barrière** : n'écrire que si le
  constat annonce les chiffres attendus. Ici elle a servi de second filet après
  que le constat a été corrigé.

## Retirer une permission d'une liste ne la retire à personne (12/09/2026)

« La newsletter c'est pour les super rédac ». Le réflexe était d'ôter les quatre
permissions de `_REDACTEUR_CONTENT` dans `content/apps.py` et d'en rester là.
Ça n'aurait rien fermé : la synchronisation fait `permissions.add(...)`, qui
**n'enlève jamais rien**. Tous les groupes `redacteur_<slug>` de production
avaient déjà reçu le droit ; ils l'auraient gardé indéfiniment, et le test
aurait pourtant été vert, puisqu'en base de test les groupes sont créés à neuf.

**Règles :**
- une permission se reprend **explicitement** (`permissions.remove`), dans une
  liste dédiée, rejouée à chaque migration — sinon un groupe recréé à la main
  rouvre la porte en silence ;
- le test qui le prouve doit **reposer le droit** avant de lancer la
  synchronisation. Un test qui part d'une base neuve ne distingue pas « retiré »
  de « jamais donné » ;
- fermer une porte se fait en trois endroits, pas un : la **vue** (qui refuse),
  le **bouton** (qui ne doit pas montrer une porte que la vue refermera), et la
  **permission** (qui décide de l'écran entier). N'en faire qu'un laisse un
  chemin ouvert ou une impasse déroutante.

**Et quand une règle change, on inverse les tests, on ne les efface pas.** Trois
tests garantissaient l'ancienne règle. Les supprimer aurait effacé la trace ;
inversés et commentés, ils disent ce qui était vrai, depuis quand ça ne l'est
plus, et pourquoi. Même chose pour la documentation : les fiches pratiques
annonçaient une rubrique « Première page » supprimée le matin même — **un
changement de données périme aussi les documents**, il faut les relire dans la
foulée.


## Masquer après coup ne masque pas (12/09/2026)

Pour lire la configuration de supervisor, j'ai affiché la ligne `environment=`
entière en lui appliquant un `sed` de caviardage. L'expression a raté une
variante, et **`ADHESION_WEBHOOK_SECRET` est apparu en clair** dans la
conversation. Le caviardage a posteriori suppose qu'on a prévu toutes les
formes du texte ; il suffit d'en oublier une.

**Règles :**
- ne jamais afficher un fichier de configuration en entier pour y chercher un
  réglage. Extraire **par construction** : `grep -o` sur le NOM de la variable,
  ou un test booléen (« renseigné / vide ») quand seule la présence importe ;
- quand la valeur elle-même doit être manipulée, la faire circuler **sur le
  serveur uniquement** — générer, écrire et vérifier dans un même script, sans
  qu'elle traverse jamais l'affichage ;
- un secret qui a fuité se **change**, il ne s'oublie pas. La rotation a pris
  cinq minutes ; l'exposition, elle, aurait duré indéfiniment.

Et un piège de rotation, propre à ce dépôt : `local_settings.py` étant importé
après `settings.py`, il écrase l'environnement. Changer la variable dans
supervisor seul n'aurait rien changé, et la vérification aurait « marché » —
avec l'ancienne clé. Procédure complète dans `!DEPLOIEMENT.md`.


## Chercher dans la page ce que la page contient (12/09/2026)

Trois fausses alertes dans la même journée, toutes de la même famille : j'ai
cherché dans du HTML rendu une chaîne prise ailleurs, et conclu à un défaut du
site alors que seule ma sonde était fautive.

- **l'espace insécable** : `AESH : face au mépris` tapé avec une espace
  ordinaire ne correspondait pas au titre, qui porte U+00A0 devant les
  deux-points (typographie française héritée de WordPress) ;
- **le `<title>`** : un `grep -c "<loc>"` a rendu `1` sur un sitemap de 733
  entrées, parce que le XML tient sur quelques lignes très longues — `grep -c`
  compte des LIGNES ;
- **l'apostrophe échappée** : `grep -F "c'est toujours non"` sur un titre venu
  de la base ne trouve rien dans la page, qui rend `c&#x27;est`. J'ai annoncé
  « article ABSENT » pour un article affiché trois fois.

**Règles :**
- pour vérifier qu'un contenu est affiché, chercher un fragment **sans
  ponctuation ni typographie** (`Rouill`, `LRA`) — les entités HTML, les
  insécables et les guillemets courbes font mentir toute recherche littérale ;
- `grep -c` compte des lignes, `grep -o | wc -l` compte des occurrences. Sur du
  XML ou du HTML minifié, seul le second dit la vérité ;
- et devant un résultat qui contredit un correctif qu'on vient de valider par
  les tests, **suspecter la sonde avant le code**. Les trois fois, le site avait
  raison.

## 17/09/2026 — Un script en gabarit : les tests Django n'en voient pas la syntaxe

**Ce qui s'est passé.** En mettant en commun la minuterie des deux carrousels,
ma découpe du script a laissé la moitié de l'ancien code derrière elle. Le
JavaScript rendu ne compilait plus : plus rien ne bougeait sur l'accueil, ni
défilement ni flèches. **Les 1 428 tests passaient** — ils cherchent du
balisage et des chaînes, jamais un programme valide. C'est le pilotage du
navigateur qui l'a montré, puis `node --check` qui a donné la ligne exacte.

**Règles :**
- après toute modification d'un `<script>` inclus dans un gabarit, extraire le
  script **rendu** (pas le gabarit) et le passer à `node --check` : trente
  secondes, et l'erreur est localisée ;
- ne jamais découper du code par index de chaîne sans relire la zone ensuite ;
- un test qui cherche `id="hp-pause"` prouve que le bouton est écrit, **pas**
  qu'il fonctionne : pour un comportement, piloter le navigateur ;
- le serveur local met les gabarits en cache quand `DEBUG` est faux : après
  modification d'un gabarit, **redémarrer** avant de conclure — j'ai cru un
  instant que ma correction n'avait rien changé.

## 18/09/2026 — Un test qui interroge une page d'erreur ne teste rien

En couvrant le correctif des métadonnées de partage, j'ai écrit trois tests qui
passaient au vert **sans rien vérifier** : ils cherchaient l'absence d'un
`og:image` sur une adresse qui répondait 404. Sur une page d'erreur, tout
`assertNotIn` est trivialement vrai. Un seul des quatre tests a échoué — celui
qui cherchait une présence — et c'est lui qui a révélé les trois autres.

C'est la même famille que « chercher dans la page ce que la page contient »
(12/09) et que le test du tract (18/08), mais par l'autre bout : là, la sonde
mentait ; ici, la page n'existait pas.

**Règles :**
- tout test qui lit du HTML **affirme d'abord le statut** (`assertEqual(r.status_code, 200)`),
  et dans le helper commun plutôt que dans chaque test ;
- un test bâti sur des `assertNotIn` seuls doit être accompagné d'un **contrôle
  positif** : sans lui, « ne rien annoncer » est vrai même quand le gabarit ne
  rend plus rien du tout ;
- en test, `page.url` de Wagtail vaut `None` (pas d'enregistrement `Site` sur
  l'arbre d'essai) — passer `None` au client donne une 404 silencieuse. Viser la
  route explicite (`/article/<slug>/`) ou rendre le gabarit directement.

Et, deuxième fois en deux jours : **`{# … #}` ne couvre pas plusieurs lignes.**
Le commentaire que j'écrivais pour expliquer le correctif contenait un
`{% if %}` d'illustration ; le gabarit est tombé en `TemplateSyntaxError`.
Pour tout commentaire de plus d'une ligne, ou qui cite une balise : `{% comment %}`.

## 21/09/2026 — Se connecter à un vrai compte en prod tue ses liens de réinitialisation

**Ce qui s'est passé.** Le 17/09, les comptes rédacteurs ont reçu leur lien
d'invitation (« Mot de passe oublié ? » est le SEUL moyen d'y entrer : leur mot
de passe est aléatoire et connu de personne). Dans la même séance, une
vérification côté serveur s'est **connectée à ces comptes** par script
(`Client().force_login()` ou équivalent) pour contrôler leurs droits. Trois
passages, reconnaissables à leurs paires de connexions à une seconde d'écart :
`auvergne`/`felix86` (14:12:20-21), `cntso`/`contact34` (14:20:38-40),
`media`/`nicolas13` (19:12:19-28). Aucune ne figure dans nginx : zéro
`POST /cms/login/` ce soir-là.

Or le jeton de réinitialisation de Django est signé avec `last_login` : toute
connexion l'annule. Le lien de `media`, envoyé à 18:56, est mort à 19:12. Le
21/09, son destinataire a vu « lien expiré ». Au décompte, **cinq comptes sur
neuf n'avaient jamais pu entrer**.

Le diagnostic est venu de la partie datée du jeton (avant le tiret, non
secrète) : `lien fabriqué 17/09 20:56`, comparée à `last_login` et aux clics
dans nginx. Un clic valide donne un **302** vers `set-password` ; un **200 seul**
est la page « lien invalide ».

**Règles :**
- **ne jamais se connecter à un compte réel en production** pour vérifier ses
  droits — pas de `force_login` sur la base de prod. Vérifier par
  `user.has_perm()`, par le queryset cloisonné, ou avec un compte jetable créé
  puis supprimé pour l'occasion ;
- une vérification qui écrit en base n'est pas une lecture : `force_login`
  déclenche `user_logged_in`, donc `update_last_login` ;
- avec des comptes **partagés**, la même chose arrive sans script : si un
  co-titulaire se connecte entre la demande et le clic, le lien meurt. Consigne
  aux syndicats : demander le lien et l'utiliser tout de suite.

---

## 24/09/2026 — Auditer le dépôt n'est pas auditer le service

En passant la liste des 20 points de mise en production, j'ai écrit « rien côté
nginx » pour la limite de requêtes par visiteur. C'est faux : nginx pose
`limit_req` **5/min par IP** sur `^/(cms|admin)/login/`, en `429`, sur
`$binary_remote_addr`. C'est la **deuxième fois** que je rate ce même garde-fou
— déjà le 18/09, où la mémoire du projet notait déjà « je l'avais ratée en
n'auditant que le dépôt ».

Le défaut de méthode est structurel, pas accidentel : `grep` ne voit que le
code versionné, alors qu'une part des protections d'un service vit ailleurs —
limites de débit et plafonds de taille dans **nginx**, planification et alertes
dans **systemd**, surveillance de disponibilité chez un **tiers** qui ne laisse
aucune trace locale. Conclure « absent » depuis le dépôt, c'est conclure depuis
un endroit d'où la chose est invisible par construction.

Même piège, même passe, sur le délai d'attente du client OVH : j'ai annoncé
« aucun timeout » parce que `cms/ovh_client.py` n'en passe pas. La bibliothèque
python-ovh en applique un de 180 s par défaut. Ne pas voir un réglage dans
*notre* code ne veut pas dire qu'il n'existe pas : les bibliothèques ont des
valeurs par défaut, il faut aller les lire.

**Règles :**
- avant d'écrire qu'un garde-fou **manque**, vérifier les trois étages :
  le dépôt, puis `nginx -T`, puis `systemctl list-timers` ;
- ce qui n'a pas été vérifié en prod se marque **« à confirmer en prod »**,
  jamais « absent » ;
- pour un réglage de bibliothèque (délai, nombre d'essais, taille), lire la
  valeur par défaut dans le paquet du `venv` avant de conclure à son absence.

---

## 24/09/2026 — Plusieurs sessions sur le même dépôt : jamais `git add` d'un fichier entier

Trois sessions Claude travaillaient en même temps dans `site cnt`. J'ai committé
ma purge RGPD par `git add content/tests.py` : le fichier contenait aussi un test
qu'une autre session avait écrit, **sans sa correction** (restée dans
`content/urls.py`, non commitée). Résultat : `main` a porté un test sans son code
pendant trois commits, dont un déployé. Puis, en rattrapant le coup, j'ai attribué
la correction à la mauvaise session, sur la foi d'une supposition (« c'est
forcément celle qui a touché `base.html` »), sans lancer `git log -S`.

Et je l'ai refait aussitôt : en écrivant cette leçon, j'ai « corrigé » en
nommant une troisième session, de nouveau sans preuve. Elle n'avait touché aucun
fichier de code. L'auteur réel est inconnu : une session fermée depuis, dont
l'historique ne garde pas le nom. Quand on ne sait pas, on écrit « inconnu ».

J'avais pourtant vérifié `git diff --stat` avant certains commits, mais pas
celui-là. La vérification n'était pas systématique.

**Règles :**
- quand une autre session est active, relire `git diff <fichier>` **hunk par hunk**
  avant chaque `git add`, et n'indexer que ses propres hunks (`git add -p`, ou
  une copie du fichier réduite à ses changements) ;
- avant d'attribuer un changement à quelqu'un, `git log -S "<ligne>"` ; ne jamais
  déduire l'auteur de qui « a l'air » de travailler sur ce fichier ;
- `ListAgents` au début d'un commit : savoir combien de sessions écrivent dans
  le dépôt.

---

## 25/09/2026 — Un test navigateur qui n'a jamais échoué ne prouve rien

J'ai déclaré le troisième niveau du menu « déjà fonctionnel sur mobile » après
un test à 390 px, et retiré la correction mobile. Arnaud a renvoyé une capture :
le sous-menu sortait de l'écran. Mon test avait deux défauts : il ne vérifiait
que le DÉBUT du lien, et `scrollIntoView` sur le lien caché faisait défiler le
panneau horizontalement — le navigateur allait chercher ce qu'un visiteur ne
voit jamais.

**Règles :**
- un test navigateur se valide comme un test unitaire : le faire échouer
  d'abord sur la version cassée (en ligne), sinon il ne mesure rien ;
- mesurer la boîte ENTIÈRE (gauche et droite) et cliquer aux deux bouts ;
- ne jamais `scrollIntoView` l'élément qu'on teste : faire défiler jusqu'à ce
  que le visiteur voit (l'entrée parente), puis remettre `scrollLeft` à 0.

## Test par mutation : restaurer par git, jamais par une copie dans /tmp (30/09/2026)
Une copie de sauvegarde `/tmp/.../sc.bak` d'une séance précédente a servi à
« restaurer » un fichier après mutation : elle datait d'avant la modification,
qui a disparu sans bruit. La suite complète a alors tourné sur l'ancien code.
Règle : muter un fichier propre avec `git stash` / `git diff > patch` ou une
copie au nom unique dans le scratchpad, et vérifier `git diff --stat` après
restauration.

## 05/10/2026 — Wagtail : la « dernière révision » n'est pas toujours ce que charge l'éditeur

`get_latest_revision_as_object()` renvoie la page publiée elle-même tant qu'il
n'y a pas de brouillon en attente (`has_unpublished_changes` faux). Écrire un
champ sans révision sur une page sans brouillon ne se fait donc PAS effacer au
premier « Publier ». J'avais affirmé le contraire (migration 0043, commande
`remplit_qui_sommes_nous`) ; la mutation l'a démenti. Règle : un risque se
prouve par une mutation qui échoue, pas par un commentaire.

## 27/10/2026 — Mutation restaurée, mais Python exécute encore la mutation

Mutation `OTP_TOTP_THROTTLE_FACTOR = 0` → `1` dans settings.py, puis
restauration par `shutil.move` de la copie. Même taille, même seconde de
modification : le `.pyc` de la mutation est resté valide aux yeux de Python, et
TOUTES les mutations suivantes, puis la suite complète, ont tourné avec le
facteur à 1. Symptôme : un test vert seul juste avant, rouge en continu après.
Règle : lancer les mutations avec `PYTHONDONTWRITEBYTECODE=1` et purger les
`__pycache__` avant ET après ; un test qui change d'avis sans changement de
code → soupçonner un cache avant le code.

## 28/10/2026 — Un réglage « refusé hors DEBUG » a cassé la CI

J'ai posé `DOUBLE_AUTH_OBLIGATOIRE = 'personne'` en mode test ET un garde-fou
qui le refuse quand DEBUG est faux. En local DEBUG est vrai (local_settings) :
tout était vert. La CI tourne exprès avec DEBUG faux, comme la prod → rouge
avant même le premier test. Règle : tout changement de `settings.py` se
vérifie aussi en régime CI — sans local_settings, DJANGO_DEBUG=False, les
variables de `.github/workflows/tests.yml` — en chargeant les réglages ET en
lançant la suite (module de réglages qui injecte un `cntso.local_settings`
vide dans `sys.modules`, puis `from cntso.settings import *`).

## 28/10/2026 — « Fuite » annoncée sur un identifiant mal lu

J'ai signalé qu'un rédacteur voyait l'explorateur « sous le site confédéral »
parce que `/cms/pages/` le renvoyait vers `/cms/pages/4/`, que j'ai pris pour la
conf sans vérifier. C'était SON syndicat. Le constat a voyagé dans trois bilans
et le plan avant d'être démenti. Règle : un identifiant se résout (titre, type,
slug) avant d'écrire une conclusion dessus ; une fuite se prouve par un contenu
d'AUTRUI effectivement affiché, pas par un nombre de lignes.

## 28/10/2026 — « Il n'y a pas de petit défaut : une faille est une faille »

Mon bilan d'audit rangeait en « faible » des titres de brouillons d'un autre
syndicat lisibles par un rédacteur, un webhook rejouable, une injection de
formules dans l'export CSV, et laissait trois « doutes non prouvés » de
sécurité sans suite. Arnaud : pas de petite faille. Règle : un audit sépare
*failles* (accès, fuite, contournement, injection, rejeu — toutes à corriger)
et *défauts fonctionnels* ; un doute de sécurité se reproduit ou se réfute
AVANT de rendre le bilan, il n'est jamais une conclusion.

## 28/10/2026 — Deux détecteurs aveugles en une heure

1. **`chrome --headless --enable-logging=stderr --dump-dom` n'écrit PAS les
   refus CSP** : 0 refus mesuré sur une page dont j'avais retiré le nonce.
   Seule la mutation l'a montré. Détecteur qui marche : puppeteer avec
   `evaluateOnNewDocument` + écouteur `securitypolicyviolation` posé AVANT le
   chargement (script dans le scratchpad, `executablePath` = Chrome 150 de
   `~/.cache/puppeteer`, le puppeteer de npx cherchant un Chrome 131 absent).
2. **`pkill -f "runserver 127.0.0.1:8765"` a tué ma propre commande**, qui
   contenait ce motif — en plein milieu d'une mutation : `base.html` est resté
   muté. Rattrapé parce que j'avais copié le fichier avant. Règle : un serveur
   lancé pour un essai s'arrête par son PID (`echo $! > fichier`), jamais par
   motif ; toute mutation se fait sur copie, restaurée dans un `finally`.

## 11/11/2026 — Écrire un champ en prod par `manage.py shell` : vérifier son TYPE, et la révision avant de valider
J'ai mis une chaîne HTML dans `SectionPage.intro_text`, qui est un StreamField (un
`intro_text` TextField existe plus haut dans models.py, sur un autre modèle). La révision
illisible a cassé TOUT le site pendant ~1 min 30 (500 sur chaque `/<segment>/`) : le
middleware de maintenance relit la dernière révision de chaque syndicat en test à chaque
requête.
- Avant d'écrire : `Model._meta.get_field(nom)` → type exact ; StreamField = `[('bloc', valeur)]`.
- Toute écriture de révision dans `transaction.atomic()`, suivie de
  `page.get_latest_revision_as_object()` DANS la transaction ; exception → rollback.
- Juste après : curl sur `/`, `/<syndicat>/` et une page en `/<segment>/` (pas seulement le site visé).

## 13/11/2026 — Une autre session édite les mêmes fichiers : `git add -p`, jamais le fichier entier
Mon `git add content/tests.py` (ac67238) a embarqué un test en cours d'une autre session,
dont le gabarit n'est arrivé qu'au commit suivant : CI rouge sur ac67238. Avant chaque
commit : `git diff --stat` ; une ligne que je n'ai pas écrite → `git add -p` (ou demander).
Et avant `deploiement.sh` : `git log <prod>..origin/main` — l'autre session peut avoir poussé.

## 15/11/2026 — L'adresse publique d'un article n'est pas `get_url()`
Pour une redirection vers un article, `page.get_url()` rend le chemin de l'arbre Wagtail
(`https://rhone-alpes.cnt-so.org/rhone-alpes/<slug>/`), pas l'adresse publique
(`/article/<slug>/`) : la 301 du doublon Perrache a abouti, mais par deux sauts et sur une
adresse secondaire. Utiliser `get_absolute_url()` (ou écrire l'adresse publique en dur),
et SUIVRE la redirection avec `curl -sL` dans la simulation, avant d'écrire.

## Ne pas inventer de texte éditorial (23/11/2026)

Pour le bloc « Boutique du STUCS », j'avais ajouté une phrase d'accroche de mon cru :
Arnaud voulait seulement le titre demandé. Quand un bloc est demandé avec un intitulé,
mettre ce texte-là et rien d'autre ; proposer une accroche plutôt que l'écrire.

## Bug d'affichage : demander ce qui manque avant de corriger (01/12/2026)

« Bug d'affichage de l'encart Suivez-nous » : j'ai corrigé un espacement et un titre
visibles en local, alors que chez Arnaud les logos ne s'affichaient pas du tout
(bloqueur de pub : `##.social-icon-link` dans Fanboy Social/Annoyances). Quand le
rendu local paraît correct, demander navigateur + capture avant de toucher au code,
et soupçonner un bloqueur dès qu'un élément « social »/« share » disparaît seul.
Ne jamais nommer une classe `social-*`/`*-share` sans la vérifier contre ces listes.

## 11/12/2026 — commandes sudo sur le serveur
- Erreur répétée : proposer `! ssh -t cnt-so 'sudo …'`. Avec `!`, pas de TTY : sudo ne peut pas demander le mot de passe, la commande échoue à chaque fois.
- Règle : je fais moi-même tout ce qui ne demande pas sudo (scp vers `cnt-so:/tmp/`, diff, `caddy adapt`, journaux). La seule étape sudo est UNE ligne, déjà vérifiée, à coller dans le terminal de l'utilisateur.
