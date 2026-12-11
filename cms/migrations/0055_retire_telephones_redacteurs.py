"""Retire la double authentification des rédacteurs (décision d'Arnaud, 11/12/2026).

Depuis le 11/12/2026, DOUBLE_AUTH_OBLIGATOIRE vaut 'chefs'. Mais un compte qui
garde un téléphone reste contrôlé, et tous les rédacteurs en avaient enregistré
un pendant la période « tous » (29/11 – 11/12). On efface donc téléphones,
codes de secours et compteur d'échecs de tout compte qui n'est PAS soumis
à l'obligation en mode 'chefs' — même règle que `cms.double_auth.est_obligatoire` :

- superutilisateur,
- groupe `redacteur_en_chef`,
- permission `cms.acceder_carte_implantations`, directe ou par un groupe.

Ces comptes-là gardent leurs téléphones. Irréversible : un rédacteur qui veut
la protection réenregistre son téléphone dans /cms/double-auth/.
"""
from django.db import migrations
from django.db.models import Q


def retirer(apps, schema_editor):
    User = apps.get_model('auth', 'User')
    TOTPDevice = apps.get_model('otp_totp', 'TOTPDevice')
    StaticDevice = apps.get_model('otp_static', 'StaticDevice')
    EchecsDoubleAuth = apps.get_model('cms', 'EchecsDoubleAuth')

    carte = Q(user_permissions__codename='acceder_carte_implantations',
              user_permissions__content_type__app_label='cms') | Q(
        groups__permissions__codename='acceder_carte_implantations',
        groups__permissions__content_type__app_label='cms')
    chefs = User.objects.filter(
        Q(is_superuser=True) | Q(groups__name='redacteur_en_chef') | carte
    ).values_list('pk', flat=True)

    redacteurs = User.objects.exclude(pk__in=list(chefs))
    telephones = TOTPDevice.objects.filter(user__in=redacteurs)
    nb_tel = telephones.count()
    telephones.delete()
    StaticDevice.objects.filter(user__in=redacteurs).delete()
    EchecsDoubleAuth.objects.filter(user__in=redacteurs).delete()
    if nb_tel:
        print(f"\n  double auth : {nb_tel} téléphone(s) retiré(s) des comptes non-chefs")


class Migration(migrations.Migration):

    dependencies = [
        ('cms', '0054_listes_syndicats_hors_newsletter'),
        ('otp_totp', '0003_add_timestamps'),
        ('otp_static', '0003_add_timestamps'),
        ('auth', '0012_alter_user_first_name_max_length'),
    ]

    operations = [
        migrations.RunPython(retirer, migrations.RunPython.noop),
    ]
