"""Qui est abonné à quelle lettre : la seule définition.

Une même personne peut tenir sur PLUSIEURS lignes `Subscriber` pour une seule
lettre. Celle de la confédération en a trois sortes :

- `site=<principal>` : inscription par le formulaire du site ;
- `site=None`        : inscription par l'adhésion (webhook cnt-adhesion) ;
- `site=<syndicat sans liste OVH>` : ses inscrits vont sur les listes de la
  confédération (`site_de_diffusion`, règle du 17/08/2026).

Chaque écran devait s'en souvenir, et la moitié l'oubliait : un désabonnement
n'éteignait qu'une ligne, et le premier enregistrement de l'autre remettait la
personne sur la liste (audit du 14/12/2026). Passer par ici, toujours.
"""
from django.db.models import Count, Q
from django.db.models.functions import Lower

from content import ovh_sync
from content.models import Subscriber


def lettre_de(site):
    """Le syndicat dont les listes portent RÉELLEMENT les abonnés de `site`."""
    if site is None:
        from cms.models import SectionPage
        site = SectionPage.objects.filter(slug='principal').first()
    return ovh_sync.site_de_diffusion(site) if site else None


def abonnes_de(site):
    """Les abonnés à montrer pour ce syndicat ; adhésions comprises pour la
    confédération."""
    cible = Q(site=site)
    if site is not None and site.slug == 'principal':
        cible |= Q(site__isnull=True)
    return Subscriber.objects.filter(cible)


def adresses_actives(site):
    """Les abonnés actifs, une seule ligne par adresse : celle du formulaire
    d'abord, qui porte le nom."""
    vues, uniques = set(), []
    for abonne in abonnes_de(site).filter(is_active=True).order_by(
            Lower('email'), 'site_id'):
        cle = abonne.email.lower()
        if cle not in vues:
            vues.add(cle)
            uniques.append(abonne)
    return uniques


def nombre_d_abonnes(site):
    return abonnes_de(site).filter(is_active=True).aggregate(
        n=Count(Lower('email'), distinct=True))['n']


def lignes_de_la_lettre(lettre, email):
    """Toutes les lignes de cette personne pour cette lettre, quelle que soit
    la porte d'entrée et la casse de l'adresse."""
    return [a for a in Subscriber.objects.filter(email__iexact=email).select_related('site')
            if lettre_de(a.site) == lettre]


def desabonner(site, email):
    """Sort une personne de la lettre : toutes ses lignes, toutes les listes.

    Vrai si plus aucune liste OVH ne porte l'adresse. Sinon le consentement est
    quand même coupé en base, et `ovh_list` reste renseigné : c'est la trace
    qui permet de retenter le retrait (purge nocturne).
    """
    lettre = lettre_de(site)
    lignes = Subscriber.objects.filter(
        pk__in=[a.pk for a in lignes_de_la_lettre(lettre, email)])
    # `update` et non `save` : le signal de cms/apps.py rappellerait ici.
    lignes.update(is_active=False)
    if not ovh_sync.ovh_unsubscribe(lettre, email):
        return False
    lignes.update(ovh_list='')
    return True
