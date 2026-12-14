"""Endpoint API du webhook cnt-adhesion (synchronisation newsletter).

Les endpoints d'upload d'Editor.js ont été retirés le 01/08/2026 : l'éditeur a
disparu avec l'app `redaction/`, plus aucun client ne les appelait, et ils
acceptaient un téléversement de tout compte connecté sans contrôle de rôle ni
rattachement à un syndicat.
"""
import hashlib
import hmac
import json
import logging
import re

from django.conf import settings
from django.http import JsonResponse
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.csrf import csrf_exempt

from content.abonnes import desabonner, lettre_de, lignes_de_la_lettre
from content.models import Subscriber
from content.ovh_sync import toutes_les_listes

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Intégration cnt-adhesion : sync newsletter
# ---------------------------------------------------------------------------

def _verify_adhesion_signature(request) -> bool:
    secret = getattr(settings, 'ADHESION_WEBHOOK_SECRET', '')
    if not secret:
        logger.warning("ADHESION_WEBHOOK_SECRET non configuré — webhook refusé.")
        return False
    sig = request.headers.get('X-Webhook-Secret', '')
    expected = hmac.new(secret.encode(), request.body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, sig)


#: Fenêtre d'acceptation d'une requête horodatée, en secondes.
WEBHOOK_FENETRE = 300


def _rejouee(request, data) -> str:
    """Le motif de refus d'une requête rejouée, ou '' si elle est neuve.

    La signature couvre le corps et rien d'autre : une requête captée restait
    valable indéfiniment — réinscrire, des mois plus tard, quelqu'un qui
    s'était désabonné (audit du 28/10/2026). D'où `horodatage` (secondes
    Unix) dans le corps signé, et le refus d'un doublon dans la fenêtre.

    Tant que cnt-adhesion ne l'envoie pas, l'horodatage reste facultatif :
    `ADHESION_WEBHOOK_HORODATAGE_OBLIGATOIRE` le rend obligatoire.
    """
    from django.core.cache import caches
    horodatage = data.get('horodatage')
    if horodatage is None:
        if getattr(settings, 'ADHESION_WEBHOOK_HORODATAGE_OBLIGATOIRE', False):
            return 'horodatage manquant'
        return ''
    try:
        ecart = abs(timezone.now().timestamp() - float(horodatage))
    except (TypeError, ValueError):
        return 'horodatage invalide'
    if ecart > WEBHOOK_FENETRE:
        return 'requête périmée'
    signature = request.headers.get('X-Webhook-Secret', '')
    if not caches['limites'].add(f'webhook-adhesion:{signature}', 1, 2 * WEBHOOK_FENETRE):
        return 'requête déjà reçue'
    return ''


def _get_section_page(slug: str):
    try:
        from cms.models import SectionPage
        from django.db.models import Q
        return SectionPage.objects.filter(Q(slug=slug) | Q(legacy_site_slug=slug)).first()
    except Exception:
        return None


def _sync_sub(email: str, site, actif: bool) -> str:
    if actif:
        # La répercussion vers les listes OVH passe par le signal post_save
        # de cms/apps.py — d'où le save() plutôt qu'un .update().
        sub, created = Subscriber.objects.get_or_create(
            site=site, email=email,
            defaults={'is_active': True, 'confirmed_at': timezone.now()},
        )
        if not created and not sub.is_active:
            sub.is_active = True
            sub.confirmed_at = timezone.now()
            sub.save(update_fields=['is_active', 'confirmed_at'])
        return 'subscribed' if created else 'updated'
    lignes = Subscriber.objects.filter(site=site, email=email)
    if not lignes.exists():
        return 'noop'
    lettre = lettre_de(site)
    if site is not None and lettre != site and any(
            a.is_active and a.site_id != site.pk for a in lignes_de_la_lettre(lettre, email)):
        # Un syndicat sans liste n'a pas de lettre à lui : le quitter ne doit
        # pas sortir de celle de la confédération qui s'y est abonné aussi.
        lignes.update(is_active=False)
    else:
        desabonner(site, email)
    return 'unsubscribed'


NOM_LISTE_OVH = re.compile(r'^[a-z0-9][a-z0-9._-]{0,99}$')


def _listes_confederales() -> set:
    from cms.models import SectionPage
    principal = SectionPage.objects.filter(slug='principal').first()
    return set(toutes_les_listes(principal))


def _sync_listes_internes(email: str, demande: dict) -> dict:
    """Inscrit à — ou retire de — les listes de travail internes d'un syndicat.

    Ce ne sont pas des newsletters : aucune ligne `Subscriber`, qui les ferait
    passer pour un consentement à une lettre. cnt-adhesion nomme les listes ;
    on n'accepte qu'un nom de liste OVH, et jamais une liste de la
    confédération — une erreur de réglage ne doit pas pouvoir y toucher par
    ce chemin. Une panne OVH est rapportée, pas levée : elle ne doit pas faire
    échouer la synchronisation de la lettre confédérale.
    """
    from cms import ovh_client

    inscrire = bool(demande.get('inscrire'))
    confederales = _listes_confederales()
    resultat = {'faites': [], 'refusees': [], 'erreurs': {}}
    for nom in demande.get('listes') or []:
        nom = str(nom).strip().lower()
        if not NOM_LISTE_OVH.match(nom) or nom in confederales:
            resultat['refusees'].append(nom)
            continue
        try:
            if inscrire:
                ovh_client.add_subscriber(nom, email)
            else:
                ovh_client.remove_subscriber(nom, email)
            resultat['faites'].append(nom)
        except Exception as e:
            logger.warning("Liste interne %s (%s) pour %s : %s",
                           nom, 'inscription' if inscrire else 'retrait', email, e)
            resultat['erreurs'][nom] = str(e)[:200]
    return resultat


@method_decorator(csrf_exempt, name='dispatch')
class NewsletterSyncView(View):
    """
    Reçoit les préférences newsletter depuis cnt-adhesion.

    POST /api/newsletter/sync/
    Header: X-Webhook-Secret: <hmac-sha256 du body>
    Body JSON: {
        "email": "...",
        "newsletter_conf": true,      // facultatif
        "newsletter_synd": false,     // facultatif
        "syndicat_slug": "paris",
        "listes_internes": {          // facultatif
            "inscrire": true, "listes": ["numerique"]
        }
    }

    L'adhésion vaut consentement — pas de double opt-in pour ces abonnés.

    **Une clé absente laisse la liste correspondante inchangée.** Elle valait
    auparavant « désabonne » : cnt-adhesion, qui pousse ses préférences à
    chaque encaissement, réinscrivait donc à la lettre confédérale ceux qui
    s'en étaient retirés par le lien de désinscription — leur sortie tenait
    jusqu'au prélèvement suivant.
    """

    def post(self, request):
        if not _verify_adhesion_signature(request):
            return JsonResponse({'error': 'signature invalide'}, status=403)

        try:
            data = json.loads(request.body)
        except json.JSONDecodeError:
            return JsonResponse({'error': 'JSON invalide'}, status=400)

        motif = _rejouee(request, data)
        if motif:
            logger.warning("Webhook adhésion refusé : %s.", motif)
            return JsonResponse({'error': motif}, status=403)

        email = data.get('email', '').strip().lower()
        if not email:
            return JsonResponse({'error': 'email manquant'}, status=400)

        newsletter_conf = data.get('newsletter_conf')
        newsletter_synd = data.get('newsletter_synd')
        syndicat_slug = data.get('syndicat_slug', '')

        result = {}
        if newsletter_conf is None:
            result['conf'] = 'inchangé'
        else:
            result['conf'] = _sync_sub(email, site=None, actif=bool(newsletter_conf))

        if syndicat_slug:
            section = _get_section_page(syndicat_slug)
            if section is None:
                result['synd'] = f'section introuvable: {syndicat_slug}'
                logger.warning("SectionPage introuvable pour slug '%s'", syndicat_slug)
            elif newsletter_synd is None:
                result['synd'] = 'inchangé'
            else:
                result['synd'] = _sync_sub(email, site=section,
                                           actif=bool(newsletter_synd))

        listes_internes = data.get('listes_internes')
        if isinstance(listes_internes, dict):
            result['listes_internes'] = _sync_listes_internes(email, listes_internes)

        logger.info("Sync newsletter adhesion %s : %s", email, result)
        return JsonResponse({'ok': True, 'result': result})
