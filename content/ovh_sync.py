"""
Miroir des consentements newsletter vers les listes OVH.

L'envoi des newsletters passe par les listes OVH du syndicat : chaque
inscription/désinscription confirmée côté site est donc répercutée sur
ces listes. Une liste OVH est plafonnée à 5000 abonnés : l'ajout vise la
PREMIÈRE liste NON PLEINE du champ ovh_mailing_list (ex. « news,news2 » :
on remplit news, puis news2 automatiquement — ajouter une liste news3
dans le champ suffit à étendre la capacité, sans changement de code).
Un abonné n'est inscrit qu'à une seule liste (pas de doublon d'envoi) ;
le retrait balaie toutes les listes. Les erreurs OVH sont loguées sans
bloquer le visiteur — la base interne Subscriber reste la trace du
consentement.
"""
import logging

from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger(__name__)

_COUNT_CACHE_TTL = 300  # 5 minutes


def lists_for_site(site):
    """Noms des listes OVH du syndicat (champ multi-valeurs, séparées par des virgules)."""
    raw = getattr(site, 'ovh_mailing_list', '') if site else ''
    return [n.strip() for n in (raw or '').split(',') if n.strip()]


def toutes_les_listes(site):
    """Toutes les listes où une adresse du syndicat peut se trouver.

    `lists_for_site` dit où PART la newsletter. Au retrait, il faut aussi la
    liste d'arrivée des inscrits : non cochée parmi les premières, le
    désabonnement l'oubliait et annonçait un succès (audit du 14/12/2026).
    """
    noms = lists_for_site(site)
    arrivee = (getattr(site, 'ovh_liste_inscription', '') or '').strip() if site else ''
    return noms + [arrivee] if arrivee and arrivee not in noms else noms


def list_count(name):
    """
    Nombre d'abonnés d'une liste OVH (compte réel côté OVH, mis en cache).
    Fail-open : en cas d'erreur API, retourne 0 — la liste est alors
    considérée non pleine et on retombe sur le comportement historique
    (première liste), plutôt que de perdre l'inscription.
    """
    if not getattr(settings, 'OVH_APPLICATION_KEY', ''):
        return 0  # pas d'identifiants OVH (dev/tests) : pas d'appel réseau
    key = f'ovh_count_{name}'
    cached = cache.get(key)
    if cached is not None:
        return cached
    try:
        # On ÉNUMÈRE les abonnés au lieu de croire le champ `nbSubscribers` :
        # OVH applique les changements de liste de façon asynchrone et ce
        # compteur reste périmé, parfois de beaucoup. Le 17/08/2026 il
        # annonçait 1 260 abonnés sur « news » qui en comptait 5 000 — soit le
        # plafond dur d'OVH. Résultat : le site croyait la liste disponible,
        # continuait d'y inscrire, et chaque ajout échouait en silence.
        from cms.ovh_client import get_subscribers
        count = len(get_subscribers(name))
    except Exception as e:
        logger.warning("Comptage liste OVH %s impossible : %s", name, e)
        return 0
    cache.set(key, count, _COUNT_CACHE_TTL)
    return count


def pick_list(site):
    """
    Choisit la liste où inscrire un nouvel abonné : la première dont le
    nombre d'abonnés est sous le plafond (settings.OVH_LIST_CAP, marge
    sous la limite dure OVH de 5000). Si toutes sont pleines, retourne la
    dernière en le signalant — il est temps de créer une liste de plus.
    """
    lists = lists_for_site(site)
    if not lists:
        return None
    cap = getattr(settings, 'OVH_LIST_CAP', 4900)

    # Une liste dédiée aux inscrits du site, s'il y en a une : elle les tient
    # à part des adresses héritées de l'ancien site, dont on ne connaît ni
    # l'origine ni le consentement.
    dediee = (getattr(site, 'ovh_liste_inscription', '') or '').strip()
    if dediee:
        if list_count(dediee) < cap:
            return dediee
        logger.critical(
            "La liste d'inscription %s de %s est pleine — en créer une autre.",
            dediee, site,
        )
    for name in lists:
        if list_count(name) < cap:
            return name
    logger.critical(
        "Toutes les listes OVH de %s sont pleines (%s) — créer une liste "
        "supplémentaire et l'ajouter au champ ovh_mailing_list.",
        site, ', '.join(lists),
    )
    return lists[-1]


def site_de_diffusion(site):
    """Le syndicat dont la liste recevra cette inscription.

    Seule la confédération diffuse une newsletter : les autres listes OVH sont
    des listes de travail internes, réservées aux adhérent·es et non
    destinées à la diffusion publique (arbitrage d'Arnaud, 17/08/2026).

    La règle suit les données plutôt qu'un nom écrit en dur : un syndicat qui
    a une liste garde ses inscrits, les autres envoient vers la conf. Rendre
    sa liste à un syndicat suffirait donc à lui rendre sa newsletter, sans
    toucher au code. Et surtout, personne n'atterrit plus dans une base que
    nul n'utilise.
    """
    if lists_for_site(site):
        return site
    from cms.models import SectionPage
    return SectionPage.objects.filter(slug='principal').first() or site


def ovh_subscribe(site, email):
    """Inscrit l'email sur la première liste non pleine. Retourne le nom de
    la liste utilisée, ou None en cas d'échec/absence de liste."""
    name = pick_list(site)
    if not name:
        return None
    try:
        from cms.ovh_client import add_subscriber
        add_subscriber(name, email)
        cache.delete(f'ovh_count_{name}')
        return name
    except Exception as e:
        logger.warning("Ajout à la liste OVH %s impossible pour %s : %s", name, email, e)
        return None


def ovh_unsubscribe(site, email):
    """Retire l'adresse de toutes les listes du site.

    Vrai seulement si AUCUNE liste ne la porte plus à l'issue : retirée, ou
    déjà absente (404). Un retrait réussi sur `news3` ne couvre pas un échec sur
    `news` — la personne continuerait de recevoir (audit du 28/10/2026).
    """
    from ovh.exceptions import ResourceNotFoundError
    from cms.ovh_client import remove_subscriber
    complet = True
    for name in toutes_les_listes(site):
        try:
            remove_subscriber(name, email)
        except ResourceNotFoundError:
            pass
        except Exception as e:
            complet = False
            logger.warning("Retrait de la liste OVH %s impossible pour %s : %s", name, email, e)
    return complet
