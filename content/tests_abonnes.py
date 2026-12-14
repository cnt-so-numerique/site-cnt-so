"""Une personne, une lettre, plusieurs lignes : le consentement (14/12/2026).

OVH est simulé par un dictionnaire { liste → adresses } : ce qu'on vérifie,
c'est qui recevrait la prochaine lettre, pas quelles fonctions sont appelées.
"""
import hashlib
import hmac
import json
from unittest.mock import patch

from django.core import signing
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from cms.tests import _client_with_site, _ensure_section_page, _make_chef
from content.abonnes import nombre_d_abonnes
from content.models import Subscriber
from content.tests import make_redacteur

ADRESSE = 'camarade@example.org'
SECRET = 'secret-de-test'


class FauxOvh(dict):
    def ajouter(self, liste, email):
        self.setdefault(liste, set()).add(email.lower())

    def retirer(self, liste, email):
        from ovh.exceptions import ResourceNotFoundError
        if self.panne:
            raise RuntimeError('OVH en panne')
        if email.lower() not in self.get(liste, set()):
            raise ResourceNotFoundError('absente')
        self[liste].discard(email.lower())

    def porte(self, email):
        return sorted(nom for nom, adresses in self.items() if email.lower() in adresses)

    panne = False


@override_settings(ADHESION_WEBHOOK_SECRET=SECRET)
class BaseAbonnes(TestCase):
    def setUp(self):
        self.ovh = FauxOvh()
        for nom, faux in (('add_subscriber', self.ovh.ajouter),
                          ('remove_subscriber', self.ovh.retirer),
                          ('get_subscribers', lambda n: sorted(self.ovh.get(n, [])))):
            p = patch(f'cms.ovh_client.{nom}', side_effect=faux)
            p.start()
            self.addCleanup(p.stop)
        self.conf = _ensure_section_page(slug='principal', name='CNT-SO', site_type='main')
        self._listes(self.conf, 'news,news2')
        self.marseille = _ensure_section_page(slug='13', name='CNT-SO 13', site_type='regional')

    def _listes(self, site, listes, arrivee=''):
        site.ovh_mailing_list, site.ovh_liste_inscription = listes, arrivee
        type(site).objects.filter(pk=site.pk).update(
            ovh_mailing_list=listes, ovh_liste_inscription=arrivee)

    def _abonner(self, site, email=ADRESSE, **champs):
        return Subscriber.objects.create(site=site, email=email, is_active=True, **champs)

    def _actives(self, email=ADRESSE):
        return Subscriber.objects.filter(email__iexact=email, is_active=True).count()

    def _webhook(self, **corps):
        brut = json.dumps({'email': ADRESSE, **corps}).encode()
        signature = hmac.new(SECRET.encode(), brut, hashlib.sha256).hexdigest()
        return self.client.post('/api/newsletter/sync/', brut, content_type='application/json',
                                headers={'X-Webhook-Secret': signature})


class SortirDeLaLettreTest(BaseAbonnes):
    """Par quelque porte qu'on sorte, on sort de partout — et on y reste."""

    def _sorti(self):
        self.assertEqual(self.ovh.porte(ADRESSE), [])
        self.assertEqual(self._actives(), 0)
        # Le défaut d'origine : réenregistrer une ligne oubliée réinscrivait.
        for abonne in Subscriber.objects.all():
            abonne.save()
        call_command('verifie_abonnes_ovh', '--reparer', stdout=open('/dev/null', 'w'))
        self.assertEqual(self.ovh.porte(ADRESSE), [])

    def _partout(self):
        self._abonner(None)
        self._abonner(self.marseille)
        return self._abonner(self.conf)

    def test_par_l_adhesion(self):
        self._partout()
        r = self._webhook(newsletter_conf=False)
        self.assertEqual(r.json()['result']['conf'], 'unsubscribed')
        self._sorti()

    def test_par_le_lien_a_jeton_de_chaque_ligne(self):
        for site in (self.conf, None, self.marseille):
            with self.subTest(site=site):
                Subscriber.objects.all().delete()
                self._partout()
                jeton = Subscriber.objects.get(site=site).token
                self.client.post(reverse('content:newsletter_unsubscribe', args=[jeton]))
                self._sorti()

    def test_par_le_lien_signe(self):
        from content.views import SEL_DESABONNEMENT
        self._partout()
        jeton = signing.dumps({'e': ADRESSE, 's': 'principal'}, salt=SEL_DESABONNEMENT)
        self.client.post(reverse('content:newsletter_desabonnement_confirmer', args=[jeton]))
        self._sorti()

    def test_depuis_l_administration(self):
        ligne = self._partout()
        ligne.is_active = False
        ligne.save()
        self._sorti()

    def test_un_syndicat_qui_a_sa_liste_garde_sa_lettre(self):
        self._listes(self.marseille, 'lettre13')
        self._partout()
        self._webhook(newsletter_conf=False)
        self.assertEqual(self.ovh.porte(ADRESSE), ['lettre13'])
        self.assertEqual(self._actives(), 1)

    def test_quitter_un_syndicat_sans_liste_ne_sort_pas_de_la_conf(self):
        self._abonner(self.marseille)
        self._abonner(None)
        self._webhook(syndicat_slug='13', newsletter_synd=False)
        self.assertEqual(self.ovh.porte(ADRESSE), ['news'])
        self._webhook(newsletter_conf=False)
        self.assertEqual(self.ovh.porte(ADRESSE), [])

    def test_fin_d_adhesion_sans_ligne_d_adhesion_ne_change_rien(self):
        self._abonner(self.conf)
        r = self._webhook(newsletter_conf=False)
        self.assertEqual(r.json()['result']['conf'], 'noop')
        self.assertEqual(self.ovh.porte(ADRESSE), ['news'])

    def test_corriger_une_ligne_deja_inactive_ne_desabonne_personne(self):
        self._abonner(None)
        ancienne = Subscriber.objects.create(site=self.marseille, email=ADRESSE)
        ancienne.name = 'Corrigé'
        ancienne.save()
        self.assertEqual(self.ovh.porte(ADRESSE), ['news'])
        self.assertEqual(self._actives(), 1)

    def test_on_peut_revenir(self):
        self._partout()
        self._webhook(newsletter_conf=False)
        self._webhook(newsletter_conf=True)
        self.assertEqual(self.ovh.porte(ADRESSE), ['news'])


class ToutesLesListesTest(BaseAbonnes):
    def test_la_liste_d_arrivee_est_balayee_meme_non_cochee(self):
        self._listes(self.conf, 'news', 'news9')
        abonne = self._abonner(self.conf)
        self.assertEqual(self.ovh.porte(ADRESSE), ['news9'])
        self.client.post(reverse('content:newsletter_unsubscribe', args=[abonne.token]))
        self.assertEqual(self.ovh.porte(ADRESSE), [])

    def test_ovh_en_panne_le_consentement_est_coupe_et_la_trace_reste(self):
        self._abonner(None)
        self._abonner(self.conf)
        self.ovh.panne = True
        self._webhook(newsletter_conf=False)
        self.assertEqual(self._actives(), 0)
        self.assertEqual(Subscriber.objects.exclude(ovh_list='').count(), 2)

    def test_la_purge_ne_retire_pas_qui_est_revenu(self):
        """Une ligne en attente de retrait, et la personne revenue par l'autre."""
        from datetime import timedelta
        from django.utils import timezone
        ancienne = self._abonner(self.conf)
        Subscriber.objects.filter(pk=ancienne.pk).update(
            is_active=False, subscribed_at=timezone.now() - timedelta(days=4000))
        self._abonner(None)
        call_command('purge_donnees_personnelles', stdout=open('/dev/null', 'w'))
        self.assertEqual(self.ovh.porte(ADRESSE), ['news'])
        self.assertFalse(Subscriber.objects.filter(pk=ancienne.pk).exists())


class VoirLesAbonnesTest(BaseAbonnes):
    """Les adhésions (`site=None`) n'apparaissaient nulle part dans /cms/."""

    def setUp(self):
        super().setUp()
        self.adhesion = self._abonner(None, 'adhesion@example.org')
        self._abonner(self.conf, 'site@example.org')
        self._abonner(None, 'DOUBLE@example.org')
        self._abonner(self.conf, 'double@example.org', name='Nom du formulaire')
        self._abonner(self.marseille, 'voisine@example.org')
        self.chef = _client_with_site(_make_chef('chef-abonnes'), self.conf)

    def test_l_export_contient_tout_le_monde_une_seule_fois(self):
        lignes = self.chef.get('/cms/abonnes/export/').content.decode('utf-8-sig').splitlines()
        self.assertEqual([li.split(',')[0].lower() for li in lignes[1:]],
                         ['adhesion@example.org', 'double@example.org', 'site@example.org'])
        self.assertIn('Nom du formulaire', lignes[2])

    def test_les_compteurs_disent_comme_l_export(self):
        self.assertEqual(nombre_d_abonnes(self.conf), 3)
        self.assertEqual(nombre_d_abonnes(self.marseille), 1)

    def test_la_liste_montre_les_adhesions(self):
        html = self.chef.get('/cms/snippets/content/subscriber/').content.decode()
        self.assertIn('adhesion@example.org', html)
        self.assertNotIn('voisine@example.org', html)

    def test_un_autre_syndicat_ne_les_voit_pas(self):
        voisin = _client_with_site(make_redacteur('redac-13', site=self.marseille), self.marseille)
        r = voisin.get('/cms/snippets/content/subscriber/')
        self.assertNotIn('adhesion@example.org', r.content.decode())
        r = voisin.get(f'/cms/snippets/content/subscriber/edit/{self.adhesion.pk}/')
        self.assertIn(r.status_code, (302, 403, 404))

    def test_modifier_une_adhesion_la_laisse_une_adhesion(self):
        """Même quand la même adresse existe déjà côté formulaire."""
        from django.contrib.auth.models import Permission
        from cms.cloisonnement import ViewSetCloisonne
        redac = make_redacteur('redac-conf', site=self.conf)
        redac.user_permissions.add(*Permission.objects.filter(
            codename__in=['change_subscriber', 'view_subscriber', 'access_admin']))
        double = Subscriber.objects.get(site=None, email='DOUBLE@example.org')
        Subscriber.objects.filter(pk=double.pk).update(email='double@example.org')
        client = _client_with_site(redac, self.conf)
        with patch.object(ViewSetCloisonne, '_syndicat_a_imposer', return_value=self.conf):
            r = client.post(f'/cms/snippets/content/subscriber/edit/{double.pk}/', {
                'site': '', 'email': 'double@example.org', 'name': 'Corrigé', 'is_active': 'on'})
        self.assertEqual(r.status_code, 302)
        double.refresh_from_db()
        self.assertEqual((double.site, double.name), (None, 'Corrigé'))
