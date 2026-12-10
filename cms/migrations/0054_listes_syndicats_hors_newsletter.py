"""Seule la confédération a une newsletter (décision d'Arnaud, 10/12/2026).

Pour chaque syndicat autre que `principal` :

- ses listes « newsletter » (`ovh_mailing_list`, et la liste d'arrivée
  `ovh_liste_inscription`) passent dans « listes gérées hors newsletter » —
  le syndicat garde la main dessus depuis « Listes mails » ;
- `newsletter_active` est décoché ;
- la dernière révision de la fiche reçoit le même changement : l'écran
  « Mon syndicat » s'ouvre sur elle, et l'enregistrer remettait sinon les
  anciennes valeurs.

Les abonné·es que le site avait posé·es sur l'une de ces listes sont
désactivé·es localement, et leur `ovh_list` vidé, SANS rien retirer chez OVH :
l'adresse reste sur la liste, devenue liste de travail gérée à la main. Les
laisser actifs les aurait fait router vers les listes de la confédération
(`listes_de_labonne` suit `site_de_diffusion`) : un ré-enregistrement, ou
`verifie_abonnes_ovh --reparer`, les aurait inscrits à la lettre confédérale
qu'ils n'ont jamais demandée. `.update()` : aucun signal, donc aucun appel OVH.

Non réversible au sens strict : le retour arrière ne sait pas quelles listes
étaient « newsletter » avant. Il ne fait rien.
"""
from django.db import migrations


def _noms(*champs):
    noms = []
    for champ in champs:
        noms += [n.strip() for n in (champ or '').split(',') if n.strip()]
    return list(dict.fromkeys(noms))


def basculer(apps, schema_editor):
    SectionPage = apps.get_model('cms', 'SectionPage')
    Revision = apps.get_model('wagtailcore', 'Revision')
    Subscriber = apps.get_model('content', 'Subscriber')

    for sp in SectionPage.objects.exclude(slug='principal'):
        deplacees = _noms(sp.ovh_mailing_list, sp.ovh_liste_inscription)
        if not deplacees and not sp.newsletter_active:
            continue
        gerees = ','.join(_noms(sp.ovh_listes_gerees, *deplacees))
        SectionPage.objects.filter(pk=sp.pk).update(
            ovh_mailing_list='', ovh_liste_inscription='',
            ovh_listes_gerees=gerees, newsletter_active=False)

        if sp.latest_revision_id:
            rev = Revision.objects.filter(pk=sp.latest_revision_id).first()
            if rev is not None and isinstance(rev.content, dict):
                c = rev.content
                c.update({
                    'ovh_mailing_list': '', 'ovh_liste_inscription': '',
                    'newsletter_active': False,
                    'ovh_listes_gerees': ','.join(_noms(c.get('ovh_listes_gerees'), *deplacees)),
                })
                Revision.objects.filter(pk=rev.pk).update(content=c)

        if deplacees:
            Subscriber.objects.filter(site_id=sp.pk, ovh_list__in=deplacees).update(
                is_active=False, ovh_list='')


class Migration(migrations.Migration):

    dependencies = [
        ('cms', '0053_aide_listes_ovh_cases'),
        ('content', '0039_menu_titre_et_ranger_sous'),
        ('wagtailcore', '0098_apitoken'),
    ]

    operations = [
        migrations.RunPython(basculer, migrations.RunPython.noop),
    ]
