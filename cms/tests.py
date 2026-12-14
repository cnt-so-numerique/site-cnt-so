"""
Tests pour les fonctionnalités récentes :
- Sous-site STUCS (vues, menu, catégories)
- Modèle Event (agenda)
- Champs SectionPage (linkstack, framaform, intro_text, rejoindre_text, agenda_text)
- Recherche Wagtail FTS
- Interface listes mails OVH + sync abonnés
"""
from datetime import date, timedelta
from unittest.mock import patch, MagicMock

from django.test import TestCase, Client, override_settings
from django.urls import reverse
from django.utils import timezone

from wagtail.rich_text import RichText

from cms.models import (
    ArticlePage, CarouselArticle, CmsCategory, ContentPage, Event, HomePage, SectionPage,
)
from content.models import ContactMessage
from content.tests import (
    make_article_page, make_cms_category, make_content_page, make_superuser,
    _ensure_section_page,
)


# ── Helpers ───────────────────────────────────────────────────────────────────

def make_stucs_section():
    sp = _ensure_section_page(
        slug='stucs', name='STUCS', site_type='sectoral', live=True,
    )
    # Mettre à jour les champs STUCS si pas encore définis
    if not sp.linkstack_url:
        sp.linkstack_url = 'https://linkstack.fr/@stucs_cntso'
        sp.framaform_url = 'https://framaforms.org/adherer-au-stucs-1733747573'
        sp.save(update_fields=['linkstack_url', 'framaform_url'])
    return sp


def make_event(section, title='Événement test', days_from_now=7, **kwargs):
    return Event.objects.create(
        section=section,
        title=title,
        date=date.today() + timedelta(days=days_from_now),
        **kwargs
    )


# ── SectionPage — nouveaux champs ─────────────────────────────────────────────

class SectionPageNewFieldsTest(TestCase):

    def test_linkstack_url_saved(self):
        sp = make_stucs_section()
        sp.linkstack_url = 'https://linkstack.fr/@stucs_cntso'
        sp.save()
        sp.refresh_from_db()
        self.assertEqual(sp.linkstack_url, 'https://linkstack.fr/@stucs_cntso')

    def test_framaform_url_saved(self):
        sp = make_stucs_section()
        sp.framaform_url = 'https://framaforms.org/test'
        sp.save()
        sp.refresh_from_db()
        self.assertEqual(sp.framaform_url, 'https://framaforms.org/test')

    def test_agenda_text_blank_by_default(self):
        sp = make_stucs_section()
        self.assertEqual(list(sp.agenda_text), [])

    def test_rejoindre_text_blank_by_default(self):
        sp = make_stucs_section()
        self.assertEqual(list(sp.rejoindre_text), [])

    def test_intro_text_blank_by_default(self):
        sp = make_stucs_section()
        self.assertEqual(list(sp.intro_text), [])


# ── Modèle Event ──────────────────────────────────────────────────────────────

class EventModelTest(TestCase):

    def setUp(self):
        self.stucs = make_stucs_section()

    def test_create_event(self):
        ev = make_event(self.stucs, 'Réunion', days_from_now=3)
        self.assertEqual(ev.title, 'Réunion')
        self.assertEqual(ev.section, self.stucs)
        self.assertFalse(ev.is_past)

    def test_past_event(self):
        # timezone.now().date() et non date.today() : autour de minuit, la date
        # locale et la date du fuseau Django divergent et is_past compare à
        # now().date() — test flaky sinon.
        from django.utils import timezone
        ev = Event.objects.create(
            section=self.stucs, title='Passé',
            date=timezone.now().date() - timedelta(days=1),
        )
        self.assertTrue(ev.is_past)

    def test_str(self):
        ev = make_event(self.stucs, 'Concert', days_from_now=5)
        self.assertIn('Concert', str(ev))
        self.assertIn('/', str(ev))

    def test_ordering_by_date(self):
        make_event(self.stucs, 'B', days_from_now=10)
        make_event(self.stucs, 'A', days_from_now=2)
        events = list(Event.objects.filter(section=self.stucs))
        self.assertEqual(events[0].title, 'A')
        self.assertEqual(events[1].title, 'B')

    def test_optional_fields_blank(self):
        ev = Event.objects.create(section=self.stucs, title='Minimal', date=date.today())
        self.assertEqual(ev.location, '')
        self.assertIsNone(ev.time)
        self.assertIsNone(ev.end_date)
        self.assertEqual(ev.url, '')

    def test_event_with_all_fields(self):
        import datetime
        ev = Event.objects.create(
            section=self.stucs,
            title='Complet',
            date=date.today() + timedelta(days=3),
            end_date=date.today() + timedelta(days=4),
            time=datetime.time(19, 30),
            location='Paris',
            description='Description test',
            url='https://example.org',
        )
        self.assertEqual(ev.location, 'Paris')
        self.assertEqual(ev.url, 'https://example.org')


# ── Vues STUCS ────────────────────────────────────────────────────────────────

class StucsHomeViewTest(TestCase):

    def setUp(self):
        self.client = Client()
        self.stucs = make_stucs_section()

    def test_home_returns_200(self):
        r = self.client.get('/stucs/')
        self.assertEqual(r.status_code, 200)

    def test_home_uses_stucs_template(self):
        r = self.client.get('/stucs/')
        self.assertTemplateUsed(r, 'content/sectoral_site_home.html')

    def test_home_shows_articles(self):
        make_article_page(section_slug='stucs', title='Article STUCS test')
        r = self.client.get('/stucs/')
        self.assertContains(r, 'Article STUCS test')

    def test_home_contains_site_title(self):
        r = self.client.get('/stucs/')
        self.assertContains(r, 'STUCS')

    def test_home_shows_rejoindre_block(self):
        # Le bloc sidebar "Nous rejoindre" pointe vers la page unifiée de la section
        r = self.client.get('/stucs/')
        self.assertContains(r, 'Nous rejoindre')
        self.assertContains(r, '/stucs/rejoindre/')


class StucsRejoindreViewTest(TestCase):

    def setUp(self):
        self.client = Client()
        self.stucs = make_stucs_section()

    def test_get_returns_200(self):
        r = self.client.get('/stucs/rejoindre/')
        self.assertEqual(r.status_code, 200)

    def test_uses_rejoindre_template(self):
        r = self.client.get('/stucs/rejoindre/')
        self.assertTemplateUsed(r, 'content/site_rejoindre.html')

    def test_shows_adherer_button(self):
        r = self.client.get('/stucs/rejoindre/')
        self.assertContains(r, '/adherer/stucs/')

    def test_renvoie_vers_le_formulaire_de_contact(self):
        # Le formulaire vivait en double sur cette page ; il n'en reste qu'un
        # lien vers /<slug>/contact/, seul endroit où le formulaire est servi.
        r = self.client.get('/stucs/rejoindre/')
        self.assertContains(r, '/stucs/contact/')

    def test_plus_de_formulaire_dans_la_page(self):
        r = self.client.get('/stucs/rejoindre/')
        self.assertNotContains(r, 'csrfmiddlewaretoken')

    def test_la_page_ne_recoit_plus_de_post(self):
        # Le doublon était aussi un doublon de traitement : la page acceptait
        # des messages. Un POST ne doit plus rien créer.
        avant = ContactMessage.objects.count()
        r = self.client.post('/stucs/rejoindre/', {
            'name': 'Test User',
            'email': 'test@example.org',
            'message': 'Je voudrais adhérer',
        })
        self.assertEqual(r.status_code, 405)
        self.assertEqual(ContactMessage.objects.count(), avant)

    def test_banniere_reprend_les_champs_du_cms(self):
        self.stucs.rejoindre_accroche = "On adhère en cinq minutes."
        self.stucs.rejoindre_atouts = "Premier atout\nDeuxième atout"
        self.stucs.rejoindre_bouton = "Je rejoins le syndicat"
        self.stucs.save()
        r = self.client.get('/stucs/rejoindre/')
        self.assertContains(r, "On adhère en cinq minutes.")
        self.assertContains(r, "Premier atout")
        self.assertContains(r, "Deuxième atout")
        self.assertContains(r, "Je rejoins le syndicat")

    def test_bouton_vide_retombe_sur_le_libelle_par_defaut(self):
        # Le bouton est le seul chemin vers l'adhésion : vidé, il doit tenir.
        self.stucs.rejoindre_bouton = ''
        self.stucs.save()
        r = self.client.get('/stucs/rejoindre/')
        self.assertContains(r, 'Adhérer maintenant')
        self.assertContains(r, '/adherer/stucs/')

    def test_le_corps_vient_du_cms(self):
        # Le texte des encadrés n'est plus écrit dans le gabarit : ce qu'un
        # syndicat écrit dans /cms/ est ce qui s'affiche, et rien d'autre.
        self.stucs.rejoindre_text = [
            ('contenu', RichText('<h3>Notre section</h3><p>Un texte à nous.</p>')),
        ]
        self.stucs.save()
        r = self.client.get('/stucs/rejoindre/')
        self.assertContains(r, 'Un texte à nous.')
        self.assertContains(r, 'class="rj-texte"')

    # ── Mise en page du 13/11/2026 : bannière, texte, deux cadres ───────────

    def test_banniere_affichee_entiere_avec_sa_description(self):
        from wagtail.images import get_image_model
        from wagtail.images.tests.utils import get_test_image_file
        image = get_image_model().objects.create(
            title='banniere-stucs.png', file=get_test_image_file(),
            description='Soutiens tes camarades de luth, soutiens le STUCS CNT-SO')
        self.stucs.rejoindre_banniere = image
        self.stucs.save()
        html = self.client.get('/stucs/rejoindre/').content.decode()
        self.assertIn('class="rj-banniere"', html)
        self.assertIn('alt="Soutiens tes camarades de luth, soutiens le STUCS CNT-SO"', html)
        # Une affiche ne se recadre pas : jamais de rendu « fill ».
        self.assertNotIn('.fill-', html[html.index('rj-banniere"'):])
        # La bannière vient avant le titre de la page.
        self.assertLess(html.index('class="rj-banniere"'), html.index('Nous rejoindre</h1>'))

    def test_sans_banniere_pas_de_cadre_vide(self):
        r = self.client.get('/stucs/rejoindre/')
        self.assertNotContains(r, 'class="rj-banniere"')

    def test_texte_puis_les_deux_cadres_cote_a_cote(self):
        self.stucs.rejoindre_text = [('contenu', RichText('<p>Pourquoi nous ?</p>'))]
        self.stucs.save()
        html = self.client.get('/stucs/rejoindre/').content.decode()
        texte = html.index('Pourquoi nous ?')
        cadres = html.index('class="rj-cadres"')
        adherer = html.index('/adherer/stucs/', cadres)
        contact = html.index('/stucs/contact/', cadres)
        self.assertLess(texte, cadres)
        self.assertLess(adherer, contact)

    def test_les_titres_et_textes_des_cadres_viennent_du_cms(self):
        self.stucs.rejoindre_adherer_titre = 'Comment ça marche ?'
        self.stucs.rejoindre_accroche = 'Premier paragraphe.\nLa cotisation est à partir de 4 €.'
        self.stucs.rejoindre_atouts = ''
        self.stucs.rejoindre_question_titre = 'Une question ?'
        self.stucs.rejoindre_question_texte = 'Des militant·es du STUCS te répondent.'
        self.stucs.save()
        html = self.client.get('/stucs/rejoindre/').content.decode()
        self.assertIn('<h2>Comment ça marche ?</h2>', html)
        # Un retour à la ligne passe à la ligne, sans casser le paragraphe.
        self.assertIn('<p>Premier paragraphe.<br>La cotisation est à partir de 4 €.</p>', html)
        self.assertNotIn('class="rj-atouts"', html)
        self.assertIn('<h2>Une question ?</h2>', html)
        self.assertIn('Des militant·es du STUCS te répondent.', html)

    def test_titres_vides_retombent_sur_les_libelles_par_defaut(self):
        self.stucs.rejoindre_adherer_titre = ''
        self.stucs.rejoindre_question_titre = '  '
        self.stucs.save()
        html = self.client.get('/stucs/rejoindre/').content.decode()
        self.assertIn(f'<h2>Adhérer à {self.stucs.name}</h2>', html)
        self.assertIn("<h2>Une question avant d&#x27;adhérer ?</h2>", html)

    def test_corps_vide_laisse_la_page_debout(self):
        # Le corps est facultatif : le bandeau d'adhésion et le lien de contact
        # doivent tenir sans lui.
        self.stucs.rejoindre_text = []
        self.stucs.save()
        r = self.client.get('/stucs/rejoindre/')
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, '/adherer/stucs/')
        self.assertContains(r, '/stucs/contact/')


class StucsRessourcesViewTest(TestCase):

    def setUp(self):
        self.client = Client()
        self.stucs = make_stucs_section()

    def test_get_returns_200(self):
        r = self.client.get('/stucs/ressources/')
        self.assertEqual(r.status_code, 200)

    def test_uses_ressources_template(self):
        r = self.client.get('/stucs/ressources/')
        self.assertTemplateUsed(r, 'content/site_ressources.html')

    def test_filter_by_category(self):
        cat = make_cms_category(name='Communiques', slug='communiques', section_slug='stucs')
        art = make_article_page(section_slug='stucs', title='Tract STUCS test',
                                slug='tract-stucs-test', categories=[cat])
        r = self.client.get('/stucs/ressources/?cat=communiques')
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Tract STUCS test')

    def test_unknown_category_returns_empty(self):
        # Catégorie inexistante → active_cat=None → vue "Tout" avec empty state
        r = self.client.get('/stucs/ressources/?cat=inexistant')
        self.assertEqual(r.status_code, 200)
        # Pas de catégorie inexistante → retombe sur "Tout" qui peut être vide
        self.assertContains(r, 'Ressources')

    def test_shows_categories_pills(self):
        # Seules les catégories avec au moins un article publié sont affichées
        cat = make_cms_category(name='Grève', slug='greve', section_slug='stucs')
        make_article_page(section_slug='stucs', title='Art Grève', slug='art-greve',
                          categories=[cat])
        r = self.client.get('/stucs/ressources/')
        self.assertContains(r, 'Grève')

    def test_empty_category_hidden_from_pills(self):
        make_cms_category(name='Catégorie Vide', slug='cat-vide', section_slug='stucs')
        r = self.client.get('/stucs/ressources/')
        self.assertNotContains(r, 'Catégorie Vide')


class StucsAgendaViewTest(TestCase):

    def setUp(self):
        self.client = Client()
        self.stucs = make_stucs_section()

    def test_get_returns_200(self):
        r = self.client.get('/stucs/agenda/')
        self.assertEqual(r.status_code, 200)

    def test_uses_agenda_template(self):
        r = self.client.get('/stucs/agenda/')
        self.assertTemplateUsed(r, 'content/site_agenda_events.html')

    def test_shows_upcoming_events(self):
        make_event(self.stucs, 'Grand concert', days_from_now=5)
        r = self.client.get('/stucs/agenda/')
        self.assertContains(r, 'Grand concert')

    def test_past_events_shown_in_past_section(self):
        make_event(self.stucs, 'Vieux concert', days_from_now=-10)
        r = self.client.get('/stucs/agenda/')
        # L'événement passé apparaît dans la section "passés"
        self.assertContains(r, 'Vieux concert')
        self.assertContains(r, 'passés')

    def test_empty_state_shown(self):
        r = self.client.get('/stucs/agenda/')
        self.assertContains(r, 'Aucun événement')

    def test_shows_event_location(self):
        make_event(self.stucs, 'Concert', days_from_now=3, location='Salle Pleyel')
        r = self.client.get('/stucs/agenda/')
        self.assertContains(r, 'Salle Pleyel')


# ── Recherche Wagtail ─────────────────────────────────────────────────────────

class WagtailSearchTest(TestCase):

    def setUp(self):
        self.client = Client()

    def test_search_returns_200(self):
        r = self.client.get('/recherche/?q=test')
        self.assertEqual(r.status_code, 200)

    def test_empty_query_returns_no_results(self):
        r = self.client.get('/recherche/?q=')
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, 'résultat')

    def test_search_finds_article_by_title(self):
        make_article_page(title='Greve generale unique', slug='greve-generale-unique')
        r = self.client.get('/recherche/?q=greve')
        self.assertEqual(r.status_code, 200)

    def test_search_view_uses_correct_template(self):
        r = self.client.get('/recherche/?q=test')
        self.assertTemplateUsed(r, 'content/search.html')


# ── Intégration menu STUCS ────────────────────────────────────────────────────

class StucsMenuIntegrationTest(TestCase):

    def setUp(self):
        self.stucs = make_stucs_section()

    def test_nav_renders_without_menu_items(self):
        """Le fallback 'Aucun menu configuré' s'affiche si aucun MenuItem."""
        from content.models import MenuItem
        MenuItem.objects.filter(site=self.stucs).delete()
        r = Client().get('/stucs/')
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Aucun menu')

    def test_nav_uses_menu_items_when_present(self):
        from content.models import MenuItem
        MenuItem.objects.create(
            site=self.stucs, menu='main', title='Test Nav',
            url='/stucs/', link_type='url', order=1, is_active=True,
        )
        r = Client().get('/stucs/')
        self.assertContains(r, 'Test Nav')


# ── Carousel ──────────────────────────────────────────────────────────────────

class CarouselModelTest(TestCase):

    def setUp(self):
        self.stucs = make_stucs_section()

    def test_create_carousel_article(self):
        art = make_article_page(section_slug='stucs', title='Une à la une')
        ci = CarouselArticle.objects.create(page=self.stucs, article=art, sort_order=0)
        self.assertEqual(ci.article, art)
        self.assertEqual(ci.page, self.stucs)

    def test_carousel_items_count(self):
        for i in range(3):
            art = make_article_page(section_slug='stucs', title=f'Actu {i}', slug=f'actu-{i}')
            CarouselArticle.objects.create(page=self.stucs, article=art, sort_order=i)
        self.assertEqual(self.stucs.carousel_items.count(), 3)

    def test_carousel_ordering(self):
        a = make_article_page(section_slug='stucs', title='Second', slug='second')
        b = make_article_page(section_slug='stucs', title='Premier', slug='premier')
        CarouselArticle.objects.create(page=self.stucs, article=a, sort_order=1)
        CarouselArticle.objects.create(page=self.stucs, article=b, sort_order=0)
        items = list(self.stucs.carousel_items.select_related('article').all())
        self.assertEqual(items[0].article.title, 'Premier')
        self.assertEqual(items[1].article.title, 'Second')


class CarouselHomeViewTest(TestCase):

    def setUp(self):
        self.client = Client()
        self.stucs = make_stucs_section()

    def test_carousel_hidden_when_no_items(self):
        r = self.client.get('/stucs/')
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, 'sc-hero-wrap')

    def test_carousel_visible_with_items(self):
        art = make_article_page(section_slug='stucs', title='À la une test', slug='a-la-une-test')
        CarouselArticle.objects.create(page=self.stucs, article=art, sort_order=0)
        r = self.client.get('/stucs/')
        self.assertContains(r, 'sc-hero-wrap')
        self.assertContains(r, 'À la une test')

    def test_carousel_shows_multiple_slides(self):
        for i in range(3):
            art = make_article_page(section_slug='stucs', title=f'Slide titre {i}', slug=f'slide-{i}')
            CarouselArticle.objects.create(page=self.stucs, article=art, sort_order=i)
        r = self.client.get('/stucs/')
        # Chaque slide doit afficher son titre
        for i in range(3):
            self.assertContains(r, f'Slide titre {i}')

    def test_carousel_in_context(self):
        art = make_article_page(section_slug='stucs', title='Contexte carousel', slug='contexte-carousel')
        CarouselArticle.objects.create(page=self.stucs, article=art, sort_order=0)
        r = self.client.get('/stucs/')
        self.assertIn('carousel_articles', r.context)
        self.assertEqual(len(r.context['carousel_articles']), 1)

    def test_carousel_in_context_for_main_site(self):
        r = self.client.get('/')
        # Depuis la refonte "une de journal", la home principale a aussi son carrousel
        self.assertIn('carousel_articles', r.context)

    def test_carousel_image_url_in_html(self):
        from wagtail.images.models import Image as WagtailImage
        import io
        from PIL import Image as PilImage
        buf = io.BytesIO()
        PilImage.new('RGB', (100, 100), color='red').save(buf, format='JPEG')
        buf.seek(0)
        from django.core.files.uploadedfile import InMemoryUploadedFile
        f = InMemoryUploadedFile(buf, 'file', 'test_carousel.jpg', 'image/jpeg', buf.getbuffer().nbytes, None)
        img = WagtailImage(title='Test image carousel')
        img.file.save('test_carousel.jpg', f, save=True)
        art = make_article_page(
            section_slug='stucs', title='Article avec image', slug='article-avec-image',
            featured_image=img,
        )
        CarouselArticle.objects.create(page=self.stucs, article=art, sort_order=0)
        r = self.client.get('/stucs/')
        self.assertContains(r, img.file.name.split('/')[-1].split('.')[0])


# ── any_image_url ─────────────────────────────────────────────────────────────

class AnyImageUrlTest(TestCase):

    def test_returns_none_when_no_image(self):
        art = make_article_page(title='Sans image', slug='sans-image')
        self.assertIsNone(art.any_image_url)

    def test_returns_wagtail_image_url(self):
        from wagtail.images.models import Image as WagtailImage
        import io
        from PIL import Image as PilImage
        buf = io.BytesIO()
        PilImage.new('RGB', (100, 100), color='blue').save(buf, format='JPEG')
        buf.seek(0)
        from django.core.files.uploadedfile import InMemoryUploadedFile
        f = InMemoryUploadedFile(buf, 'file', 'test_any.jpg', 'image/jpeg', buf.getbuffer().nbytes, None)
        img = WagtailImage(title='Test img')
        img.file.save('test_any.jpg', f, save=True)
        art = make_article_page(title='Avec image', slug='avec-image', featured_image=img)
        url = art.any_image_url
        self.assertIsNotNone(url)
        self.assertIn('test_any', url)

    def test_un_numero_d_image_repris_ne_sert_pas_l_ancienne_rendition(self):
        # Entre deux tests, la base est remise à zéro mais pas le cache : sous
        # SQLite, l'image suivante reprend le même numéro, et le cache des
        # renditions (clé : numéro + empreinte, vide dans les tests) servait
        # l'URL de l'image du test précédent. Échecs aléatoires d'AnyImageUrlTest
        # et de CarouselHomeViewTest en parallèle (13/11/2026).
        from wagtail.images import get_image_model
        from wagtail.images.tests.utils import get_test_image_file
        Image = get_image_model()
        ancienne = Image.objects.create(title='a', file=get_test_image_file('ancienne.png'))
        numero = ancienne.pk
        art = make_article_page(title='Avant', slug='avant', featured_image=ancienne)
        self.assertIn('ancienne', art.any_image_url)
        art.delete()
        ancienne.delete()  # comme le retour arrière de la base en fin de test
        nouvelle = Image.objects.create(pk=numero, title='n',
                                        file=get_test_image_file('nouvelle.png'))
        art = make_article_page(title='Après', slug='apres', featured_image=nouvelle)
        self.assertIn('nouvelle', art.any_image_url)


# ── section_slug preservation ─────────────────────────────────────────────────

class ArticlePageSectionSlugTest(TestCase):

    def test_section_slug_not_overwritten_on_save(self):
        """save() ne doit pas écraser un section_slug déjà renseigné."""
        art = make_article_page(section_slug='stucs', title='Preservation test', slug='preservation-test')
        self.assertEqual(art.section_slug, 'stucs')
        art.title = 'Preservation test modifié'
        art.save()
        art.refresh_from_db()
        self.assertEqual(art.section_slug, 'stucs')

    def test_section_slug_auto_filled_when_empty(self):
        """save() remplit section_slug quand il est vide sur un article existant."""
        art = make_article_page(section_slug='stucs', title='Auto slug test', slug='auto-slug-test')
        # Vider section_slug directement en DB sans passer par save()
        ArticlePage.objects.filter(pk=art.pk).update(section_slug='')
        art.refresh_from_db()
        self.assertEqual(art.section_slug, '')
        # Appeler save() → doit re-remplir depuis le parent
        art.save()
        art.refresh_from_db()
        self.assertNotEqual(art.section_slug, '')


# ── Réseaux sociaux ───────────────────────────────────────────────────────────

class SocialFieldsTest(TestCase):

    def setUp(self):
        self.stucs = make_stucs_section()

    def test_social_fields_blank_by_default(self):
        sp = _ensure_section_page(slug='test-social', name='Test Social', site_type='sectoral')
        for field in ('social_mastodon', 'social_bluesky', 'social_twitter',
                      'social_facebook', 'social_instagram', 'social_youtube',
                      'social_telegram', 'social_discord'):
            self.assertEqual(getattr(sp, field), '', f'{field} should be blank')

    def test_social_fields_saved(self):
        self.stucs.social_mastodon = 'https://mastodon.social/@stucs'
        self.stucs.social_bluesky = 'https://bsky.app/profile/stucs.bsky.social'
        self.stucs.save(update_fields=['social_mastodon', 'social_bluesky'])
        self.stucs.refresh_from_db()
        self.assertEqual(self.stucs.social_mastodon, 'https://mastodon.social/@stucs')
        self.assertEqual(self.stucs.social_bluesky, 'https://bsky.app/profile/stucs.bsky.social')

    def test_social_icons_shown_in_sidebar(self):
        self.stucs.social_mastodon = 'https://mastodon.social/@stucs'
        self.stucs.save(update_fields=['social_mastodon'])
        r = Client().get('/stucs/')
        self.assertContains(r, 'mastodon.social/@stucs')
        self.assertContains(r, 'si-mastodon')

    def test_social_icons_not_shown_when_empty(self):
        social_fields = ['social_mastodon', 'social_bluesky', 'social_twitter',
                         'social_facebook', 'social_instagram', 'social_youtube',
                         'social_telegram', 'social_discord']
        SectionPage.objects.filter(pk=self.stucs.pk).update(
            **{f: '' for f in social_fields}
        )
        r = Client().get('/stucs/')
        # Quand tous les champs sont vides, le div social n'est pas rendu (CSS seul ne compte pas)
        self.assertNotContains(r, '<div class="social-icons-row">')

    def test_social_icons_class_not_blocked_by_adblockers(self):
        # Fanboy Social / Annoyances (uBlock, AdBlock…) masquent
        # `.social-icon-link` : l'encart n'affichait plus que son titre.
        self.stucs.social_mastodon = 'https://mastodon.social/@stucs'
        self.stucs.save(update_fields=['social_mastodon'])
        r = Client().get('/stucs/')
        self.assertContains(r, 'class="rs-lien si-mastodon"')
        self.assertNotContains(r, 'social-icon-link')


# ── rejoindre_url : toujours la page interne unifiée ──────────────────────────

class RejoindreUrlTest(TestCase):

    def setUp(self):
        self.stucs = make_stucs_section()

    def test_rejoindre_url_is_internal_page(self):
        # rejoindre_url pointe toujours vers la page /rejoindre/ de la section,
        # quel que soit framaform_url ou les MenuItem existants.
        r = Client().get('/stucs/')
        self.assertContains(r, '<a href="/stucs/rejoindre/"')

    def test_rejoindre_url_ignores_menu_item(self):
        from content.models import MenuItem
        MenuItem.objects.create(
            site=self.stucs, menu='main', title='Nous rejoindre',
            url='https://mon-formulaire.org/rejoindre',
            link_type='url', order=1, is_active=True,
        )
        r = Client().get('/stucs/')
        self.assertContains(r, '<a href="/stucs/rejoindre/"')

    def test_la_page_article_porte_le_bouton_nous_rejoindre(self):
        art = make_article_page(section_slug='stucs', title='Article STUCS ctx', slug='article-stucs-ctx')
        url = reverse('content:site_article_detail', args=['stucs', art.slug])
        r = Client().get(url)
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, '<a href="/stucs/rejoindre/"')


# ── Sidebar sectorial sur article ─────────────────────────────────────────────

class SectoralArticleSidebarTest(TestCase):

    def setUp(self):
        self.stucs = make_stucs_section()

    def test_sectoral_article_uses_sectoral_sidebar(self):
        art = make_article_page(section_slug='stucs', title='Article sidebar', slug='article-sidebar')
        url = reverse('content:site_article_detail', args=['stucs', art.slug])
        r = Client().get(url)
        self.assertEqual(r.status_code, 200)
        self.assertTemplateUsed(r, 'content/_sectoral_sidebar.html')

    def test_main_article_uses_main_sidebar(self):
        art = make_article_page(section_slug='principal', title='Article principal', slug='article-principal')
        url = reverse('content:article_detail', args=[art.slug])
        r = Client().get(url)
        self.assertEqual(r.status_code, 200)
        self.assertTemplateNotUsed(r, 'content/_sectoral_sidebar.html')


# ── OVH client ────────────────────────────────────────────────────────────────

class OvhClientTest(TestCase):
    """Tests unitaires du module ovh_client — OVH API mocké."""

    def _make_client(self):
        mock_client = MagicMock()
        mock_client.get.side_effect = lambda path: {
            '/email/domain/cnt-so.info/mailingList': ['actu-stucs-cntso', 'info-cntso'],
            '/email/domain/cnt-so.info/mailingList/actu-stucs-cntso/subscriber': [
                'alice@example.com', 'bob@example.com',
            ],
        }.get(path, [])
        mock_client.post.return_value = {}
        mock_client.delete.return_value = {}
        return mock_client

    @patch('cms.ovh_client.get_client')
    def test_list_mailing_lists(self, mock_get_client):
        mock_get_client.return_value = self._make_client()
        from cms.ovh_client import list_mailing_lists
        result = list_mailing_lists()
        self.assertIn('actu-stucs-cntso', result)
        self.assertIn('info-cntso', result)
        self.assertEqual(sorted(result), result)  # trié

    @patch('cms.ovh_client.get_client')
    def test_get_subscribers_returns_sorted_list(self, mock_get_client):
        mock_get_client.return_value = self._make_client()
        from cms.ovh_client import get_subscribers
        result = get_subscribers('actu-stucs-cntso')
        self.assertIn('alice@example.com', result)
        self.assertIn('bob@example.com', result)
        self.assertEqual(sorted(result), result)

    @patch('cms.ovh_client.get_client')
    def test_add_subscriber_posts_to_api(self, mock_get_client):
        mock_client = self._make_client()
        mock_get_client.return_value = mock_client
        from cms.ovh_client import add_subscriber
        result = add_subscriber('actu-stucs-cntso', 'new@example.com')
        self.assertTrue(result)
        mock_client.post.assert_called_once_with(
            '/email/domain/cnt-so.info/mailingList/actu-stucs-cntso/subscriber',
            email='new@example.com',
        )

    @patch('cms.ovh_client.get_client')
    def test_add_subscriber_duplicate_returns_false(self, mock_get_client):
        import ovh.exceptions
        mock_client = self._make_client()
        mock_client.post.side_effect = ovh.exceptions.APIError('already exist')
        mock_get_client.return_value = mock_client
        from cms.ovh_client import add_subscriber
        result = add_subscriber('actu-stucs-cntso', 'alice@example.com')
        self.assertFalse(result)

    @patch('cms.ovh_client.get_client')
    def test_remove_subscriber_calls_delete(self, mock_get_client):
        mock_client = self._make_client()
        mock_get_client.return_value = mock_client
        from cms.ovh_client import remove_subscriber
        remove_subscriber('actu-stucs-cntso', 'alice@example.com')
        mock_client.delete.assert_called_once_with(
            '/email/domain/cnt-so.info/mailingList/actu-stucs-cntso/subscriber/alice@example.com'
        )

    @patch('cms.ovh_client.get_client')
    def test_remove_subscriber_encode_l_adresse(self, mock_get_client):
        """Django accepte `#` dans une adresse : non encodé, il coupait le
        chemin et le retrait visait une autre adresse (audit du 28/10/2026)."""
        mock_client = self._make_client()
        mock_get_client.return_value = mock_client
        from cms.ovh_client import remove_subscriber
        remove_subscriber('news', 'victime%40gmail.com#@evil.fr')
        mock_client.delete.assert_called_once_with(
            '/email/domain/cnt-so.info/mailingList/news/subscriber/'
            'victime%2540gmail.com%23@evil.fr'
        )


# ── Vues CMS listes mails ─────────────────────────────────────────────────────

class MailingListIndexViewTest(TestCase):

    def setUp(self):
        self.user = make_superuser()
        self.client = Client()
        self.client.force_login(self.user)

    @patch('cms.ovh_client.list_mailing_lists', return_value=['actu-stucs-cntso', 'info-cntso'])
    @patch('cms.ovh_client.get_subscribers', return_value=['a@b.com'])
    def test_index_lists_all_lists(self, mock_subs, mock_lists):
        r = self.client.get('/cms/mailing-lists/')
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'actu-stucs-cntso')
        self.assertContains(r, 'info-cntso')

    @patch('cms.ovh_client.list_mailing_lists', return_value=['actu-stucs-cntso'])
    @patch('cms.ovh_client.get_subscribers', return_value=['x@y.com', 'a@b.com'])
    def test_index_shows_subscriber_count(self, mock_subs, mock_lists):
        r = self.client.get('/cms/mailing-lists/')
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, '2 abonné')

    @patch('cms.ovh_client.list_mailing_lists', side_effect=Exception('OVH indisponible'))
    def test_index_shows_error_when_api_fails(self, mock_lists):
        r = self.client.get('/cms/mailing-lists/')
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'OVH indisponible')

    def test_index_redirects_anonymous(self):
        r = Client().get('/cms/mailing-lists/')
        self.assertIn(r.status_code, [302, 403])


class OVHMailingListWidgetTest(TestCase):
    """Les deux champs de listes de la fiche syndicat se règlent par cases à
    cocher (10/12/2026) : « Listes gérées » était une zone de texte à remplir
    de noms séparés par des virgules, sans savoir lesquels existaient."""

    LISTES = ['autre-liste', 'educ_recherche', 'educ_recherche13']

    def _rendu(self, valeur, listes=LISTES):
        from cms.widgets import OVHMailingListWidget
        with patch('cms.ovh_client.list_mailing_lists', return_value=listes):
            return OVHMailingListWidget().render('ovh_listes_gerees', valeur)

    def test_fiche_syndicat_propose_des_cases_pour_les_listes_gerees(self):
        section = make_stucs_section()
        section.ovh_listes_gerees = 'educ_recherche13'
        section.save(update_fields=['ovh_listes_gerees'])
        c = Client()
        c.force_login(make_superuser())
        with patch('cms.ovh_client.list_mailing_lists', return_value=self.LISTES):
            r = c.get(f'/cms/snippets/cms/sectionpage/edit/{section.pk}/')
        self.assertEqual(r.status_code, 200)
        html = r.content.decode()
        self.assertIn('type="checkbox" name="ovh_listes_gerees" value="educ_recherche13" checked', html)
        self.assertIn('type="checkbox" name="ovh_listes_gerees" value="autre-liste" ', html)
        self.assertNotIn('<textarea name="ovh_listes_gerees"', html)

    def test_aller_retour_des_cases_vers_le_champ(self):
        from django.http import QueryDict
        from cms.widgets import OVHMailingListWidget
        data = QueryDict(mutable=True)
        data.setlist('ovh_listes_gerees', ['educ_recherche', 'educ_recherche13'])
        self.assertEqual(
            OVHMailingListWidget().value_from_datadict(data, {}, 'ovh_listes_gerees'),
            'educ_recherche,educ_recherche13')

    def test_une_liste_absente_chez_ovh_reste_cochee(self):
        """Sans case, enregistrer la fiche effaçait la liste sans le dire."""
        html = self._rendu('educ_recherche, liste-disparue')
        self.assertIn('value="liste-disparue" checked', html)
        self.assertIn('introuvable chez OVH', html)

    def test_recapitulatif_des_listes_cochees(self):
        html = self._rendu('educ_recherche13')
        self.assertIn('Cochées', html)
        self.assertIn('Aucune liste cochée', self._rendu(''))

    def test_couleurs_du_theme_et_pas_de_fond_blanc_fixe(self):
        """Fond blanc fixe + texte clair du thème sombre = noms illisibles."""
        html = self._rendu('educ_recherche')
        self.assertIn('var(--w-color-surface-field)', html)
        self.assertIn('var(--w-color-text-context)', html)
        self.assertNotIn('#f9fafb', html)
        self.assertNotIn('#fde8ea', html)

    def test_panne_ovh_conserve_le_reglage(self):
        from cms.widgets import OVHMailingListWidget
        with patch('cms.ovh_client.list_mailing_lists', side_effect=Exception('panne')):
            html = OVHMailingListWidget().render('ovh_listes_gerees', 'educ_recherche13')
        self.assertIn('type="hidden" name="ovh_listes_gerees" value="educ_recherche13"', html)


class MigrationListesSyndicatsHorsNewsletterTest(TestCase):
    """0054 : seule la confédération garde des listes « newsletter »."""

    def _basculer(self):
        import importlib
        from django.apps import apps
        m = importlib.import_module('cms.migrations.0054_listes_syndicats_hors_newsletter')
        m.basculer(apps, None)

    def setUp(self):
        from content.models import Subscriber
        self.conf = _ensure_section_page(slug='principal', name='Confédération',
                                         site_type='main')
        self.conf.ovh_mailing_list = 'news,news2'
        self.conf.ovh_liste_inscription = 'news3'
        self.conf.newsletter_active = True
        self.conf.save()
        self.educ = make_stucs_section()
        self.educ.ovh_mailing_list = 'educ_recherche'
        self.educ.ovh_liste_inscription = 'educ_inscrits'
        self.educ.ovh_listes_gerees = 'educ_recherche13'
        self.educ.newsletter_active = True
        self.educ.save()
        self.educ.save_revision()
        # Créés inactifs puis `.update()` : pas de signal, donc pas d'appel OVH.
        self.sur_liste_syndicat = Subscriber.objects.create(site=self.educ, email='a@ex.org')
        self.sur_liste_conf = Subscriber.objects.create(site=self.educ, email='b@ex.org')
        Subscriber.objects.filter(pk=self.sur_liste_syndicat.pk).update(
            is_active=True, ovh_list='educ_recherche')
        Subscriber.objects.filter(pk=self.sur_liste_conf.pk).update(
            is_active=True, ovh_list='news3')

    def test_les_listes_du_syndicat_passent_hors_newsletter(self):
        with patch('cms.ovh_client.get_client') as ovh:
            self._basculer()
        ovh.assert_not_called()
        self.educ.refresh_from_db()
        self.assertEqual(self.educ.ovh_mailing_list, '')
        self.assertEqual(self.educ.ovh_liste_inscription, '')
        self.assertFalse(self.educ.newsletter_active)
        self.assertEqual(self.educ.ovh_listes_gerees,
                         'educ_recherche13,educ_recherche,educ_inscrits')

    def test_la_confederation_garde_sa_newsletter(self):
        self._basculer()
        self.conf.refresh_from_db()
        self.assertEqual(self.conf.ovh_mailing_list, 'news,news2')
        self.assertEqual(self.conf.ovh_liste_inscription, 'news3')
        self.assertTrue(self.conf.newsletter_active)

    def test_la_derniere_revision_suit(self):
        """Sinon « Mon syndicat » s'ouvre sur l'ancienne valeur et la remet."""
        self._basculer()
        self.educ.refresh_from_db()
        rev = self.educ.latest_revision.as_object()
        self.assertEqual(rev.ovh_mailing_list, '')
        self.assertFalse(rev.newsletter_active)
        self.assertIn('educ_recherche', rev.ovh_listes_gerees.split(','))

    def test_abonnes_poses_sur_la_liste_du_syndicat_desactives_sans_appel_ovh(self):
        with patch('cms.ovh_client.get_client') as ovh:
            self._basculer()
        ovh.assert_not_called()
        self.sur_liste_syndicat.refresh_from_db()
        self.assertFalse(self.sur_liste_syndicat.is_active)
        self.assertEqual(self.sur_liste_syndicat.ovh_list, '')
        self.sur_liste_conf.refresh_from_db()
        self.assertTrue(self.sur_liste_conf.is_active,
                        "un abonné déjà routé vers la conf n'a pas à bouger")
        self.assertEqual(self.sur_liste_conf.ovh_list, 'news3')


class MailingListDetailViewTest(TestCase):

    def setUp(self):
        self.user = make_superuser()
        self.client = Client()
        self.client.force_login(self.user)

    @patch('cms.ovh_client.get_subscribers', return_value=['alice@example.com', 'bob@example.com'])
    def test_detail_shows_subscribers(self, mock_subs):
        r = self.client.get('/cms/mailing-lists/actu-stucs-cntso/')
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'alice@example.com')
        self.assertContains(r, 'bob@example.com')

    @patch('cms.ovh_client.get_subscribers', return_value=['alice@example.com'])
    def test_detail_shows_list_name(self, mock_subs):
        r = self.client.get('/cms/mailing-lists/actu-stucs-cntso/')
        self.assertContains(r, 'actu-stucs-cntso')

    @patch('cms.ovh_client.add_subscriber', return_value=True)
    @patch('cms.ovh_client.get_subscribers', return_value=['alice@example.com', 'new@example.com'])
    def test_post_add_subscriber(self, mock_subs, mock_add):
        r = self.client.post('/cms/mailing-lists/actu-stucs-cntso/', {
            'action': 'add', 'email': 'new@example.com',
        })
        self.assertEqual(r.status_code, 200)
        mock_add.assert_called_once_with('actu-stucs-cntso', 'new@example.com')
        self.assertContains(r, 'ajouté')

    @patch('cms.ovh_client.add_subscriber', return_value=False)
    @patch('cms.ovh_client.get_subscribers', return_value=['alice@example.com'])
    def test_post_add_duplicate_shows_already_subscribed(self, mock_subs, mock_add):
        r = self.client.post('/cms/mailing-lists/actu-stucs-cntso/', {
            'action': 'add', 'email': 'alice@example.com',
        })
        self.assertContains(r, 'déjà abonné')

    @patch('cms.ovh_client.remove_subscriber')
    @patch('cms.ovh_client.get_subscribers', return_value=[])
    def test_post_remove_subscriber(self, mock_subs, mock_remove):
        r = self.client.post('/cms/mailing-lists/actu-stucs-cntso/', {
            'action': 'remove', 'email': 'alice@example.com',
        })
        self.assertEqual(r.status_code, 200)
        mock_remove.assert_called_once_with('actu-stucs-cntso', 'alice@example.com')
        self.assertContains(r, 'retiré')

    @patch('cms.ovh_client.get_subscribers', return_value=[])
    def test_post_missing_email_shows_error(self, mock_subs):
        r = self.client.post('/cms/mailing-lists/actu-stucs-cntso/', {'action': 'add', 'email': ''})
        self.assertContains(r, 'manquante')

    @patch('cms.ovh_client.add_subscriber', side_effect=Exception('Erreur réseau OVH'))
    @patch('cms.ovh_client.get_subscribers', return_value=[])
    def test_post_api_error_shows_message(self, mock_subs, mock_add):
        r = self.client.post('/cms/mailing-lists/actu-stucs-cntso/', {
            'action': 'add', 'email': 'x@y.com',
        })
        self.assertContains(r, 'Erreur réseau OVH')


# ── Sync abonnés → OVH ────────────────────────────────────────────────────────

class OvhUnsubscribeTest(TestCase):
    """Le retrait n'est réussi que si AUCUNE liste ne porte plus l'adresse
    (audit du 28/10/2026)."""

    def _retirer(self, effets):
        """`effets` : liste → exception levée par OVH, ou None (retirée)."""
        from content.ovh_sync import ovh_unsubscribe

        def retrait(liste, email):
            if effets[liste]:
                raise effets[liste]

        with patch('content.ovh_sync.lists_for_site', return_value=list(effets)), \
                patch('cms.ovh_client.remove_subscriber', side_effect=retrait):
            return ovh_unsubscribe(object(), 'a@example.org')

    def test_absente_d_une_liste_compte_comme_retiree(self):
        import ovh.exceptions
        absente = ovh.exceptions.ResourceNotFoundError('404')
        self.assertTrue(self._retirer({'news': absente, 'news3': None}))

    def test_un_echec_sur_une_liste_n_est_pas_couvert_par_les_autres(self):
        import ovh.exceptions
        self.assertFalse(self._retirer(
            {'news': ovh.exceptions.APIError('500'), 'news3': None}))

    def test_le_signal_garde_la_trace_si_le_retrait_echoue(self):
        from content.models import Subscriber
        from content.tests import make_site
        site = make_site()
        with patch('content.ovh_sync.ovh_subscribe', return_value='news3'):
            abo = Subscriber.objects.create(site=site, email='a@example.org',
                                            is_active=True)
        abo.refresh_from_db()
        self.assertEqual(abo.ovh_list, 'news3')
        with patch('content.ovh_sync.ovh_unsubscribe', return_value=False):
            abo.is_active = False
            abo.save()
        abo.refresh_from_db()
        self.assertEqual(abo.ovh_list, 'news3')
        with patch('content.ovh_sync.ovh_unsubscribe', return_value=True):
            abo.save()
        abo.refresh_from_db()
        self.assertEqual(abo.ovh_list, '')


class SubscriberOvhSyncTest(TestCase):
    """Signal post_save Subscriber → add_subscriber OVH."""

    def setUp(self):
        self.stucs = make_stucs_section()
        self.stucs.ovh_mailing_list = 'actu-stucs-cntso'
        self.stucs.save(update_fields=['ovh_mailing_list'])

    def _make_subscriber(self, email='test@example.com', is_active=False):
        from content.models import Subscriber
        return Subscriber.objects.create(
            site=self.stucs,
            email=email,
            is_active=is_active,
        )

    @patch('cms.ovh_client.add_subscriber')
    def test_confirmed_subscriber_synced_to_ovh(self, mock_add):
        sub = self._make_subscriber(is_active=False)
        sub.is_active = True
        sub.save()
        mock_add.assert_called_once_with('actu-stucs-cntso', 'test@example.com')

    @patch('cms.ovh_client.add_subscriber')
    def test_inactive_subscriber_not_synced(self, mock_add):
        self._make_subscriber(is_active=False)
        mock_add.assert_not_called()

    @patch('cms.ovh_client.add_subscriber')
    def test_no_sync_when_site_has_no_ovh_list(self, mock_add):
        self.stucs.ovh_mailing_list = ''
        self.stucs.save(update_fields=['ovh_mailing_list'])
        sub = self._make_subscriber(email='other@example.com', is_active=False)
        sub.is_active = True
        sub.save()
        mock_add.assert_not_called()

    @patch('cms.ovh_client.add_subscriber')
    def test_no_sync_when_subscriber_has_no_site(self, mock_add):
        from content.models import Subscriber
        sub = Subscriber.objects.create(email='nosyte@example.com', site=None, is_active=False)
        sub.is_active = True
        sub.save()
        mock_add.assert_not_called()

    @patch('cms.ovh_client.add_subscriber', side_effect=Exception('OVH down'))
    def test_ovh_failure_does_not_block_subscriber_save(self, mock_add):
        sub = self._make_subscriber(is_active=False)
        sub.is_active = True
        sub.save()  # ne doit pas lever d'exception
        from content.models import Subscriber
        self.assertTrue(Subscriber.objects.get(pk=sub.pk).is_active)

    @patch('cms.ovh_client.add_subscriber')
    def test_sync_only_on_confirmation_not_on_every_save(self, mock_add):
        sub = self._make_subscriber(is_active=True)
        mock_add.reset_mock()
        # Resave sans changer is_active — le signal se déclenche mais is_active=True toujours
        sub.name = 'Changed'
        sub.save()
        # add_subscriber appelé à chaque save avec is_active=True, c'est le comportement attendu
        # (OVH ignore les doublons côté API)
        mock_add.assert_called_with('actu-stucs-cntso', 'test@example.com')


class OvhListRoutingTest(TestCase):
    """Répartition sur plusieurs listes OVH plafonnées (news, news2, …)."""

    def setUp(self):
        self.stucs = make_stucs_section()
        self.stucs.ovh_mailing_list = 'news,news2'
        self.stucs.save(update_fields=['ovh_mailing_list'])

    def _make_active_subscriber(self, email='routing@example.com'):
        from content.models import Subscriber
        return Subscriber.objects.create(site=self.stucs, email=email, is_active=True)

    @patch('cms.ovh_client.add_subscriber')
    @patch('content.ovh_sync.list_count', return_value=0)
    def test_liste_non_pleine_prend_la_premiere(self, mock_count, mock_add):
        sub = self._make_active_subscriber()
        mock_add.assert_called_once_with('news', 'routing@example.com')
        from content.models import Subscriber
        self.assertEqual(Subscriber.objects.get(pk=sub.pk).ovh_list, 'news')

    @patch('cms.ovh_client.add_subscriber')
    def test_premiere_pleine_bascule_sur_la_deuxieme(self, mock_add):
        with patch('content.ovh_sync.list_count',
                   side_effect=lambda name: 5000 if name == 'news' else 12):
            sub = self._make_active_subscriber(email='overflow@example.com')
        mock_add.assert_called_once_with('news2', 'overflow@example.com')
        from content.models import Subscriber
        self.assertEqual(Subscriber.objects.get(pk=sub.pk).ovh_list, 'news2')

    @patch('cms.ovh_client.add_subscriber')
    @patch('content.ovh_sync.list_count', return_value=5000)
    def test_toutes_pleines_utilise_la_derniere_et_alerte(self, mock_count, mock_add):
        with self.assertLogs('content.ovh_sync', level='CRITICAL'):
            self._make_active_subscriber(email='full@example.com')
        mock_add.assert_called_once_with('news2', 'full@example.com')

    @patch('cms.ovh_client.remove_subscriber')
    @patch('cms.ovh_client.add_subscriber')
    @patch('content.ovh_sync.list_count', return_value=0)
    def test_desinscription_efface_ovh_list(self, mock_count, mock_add, mock_remove):
        sub = self._make_active_subscriber(email='bye@example.com')
        sub.refresh_from_db()
        self.assertEqual(sub.ovh_list, 'news')
        sub.is_active = False
        sub.save()
        sub.refresh_from_db()
        self.assertEqual(sub.ovh_list, '')
        # le retrait balaie toutes les listes
        mock_remove.assert_any_call('news', 'bye@example.com')
        mock_remove.assert_any_call('news2', 'bye@example.com')


# ── champ ovh_mailing_list sur SectionPage ────────────────────────────────────

class SectionPageOvhMailingListFieldTest(TestCase):

    def test_field_defaults_to_blank(self):
        sp = _ensure_section_page(slug='test-ovh-field', name='Test OVH', site_type='sectoral')
        self.assertEqual(sp.ovh_mailing_list, '')

    def test_field_can_be_set_and_saved(self):
        sp = _ensure_section_page(slug='test-ovh-save', name='Test OVH Save', site_type='sectoral')
        sp.ovh_mailing_list = 'ma-liste-test'
        sp.save(update_fields=['ovh_mailing_list'])
        sp.refresh_from_db()
        self.assertEqual(sp.ovh_mailing_list, 'ma-liste-test')


# ── Contrôle d'accès aux listes mails ────────────────────────────────────────

def _make_chef(username='chef', password='pass'):
    """Crée un utilisateur rédacteur-en-chef avec les permissions Wagtail admin."""
    from content.tests import _setup_editorial_groups
    from django.contrib.auth.models import User, Group, Permission
    _setup_editorial_groups()
    user = User.objects.create_user(username=username, password=password)
    group = Group.objects.get(name='redacteur_en_chef')
    user.groups.add(group)
    # Permission d'accès à l'admin Wagtail
    try:
        user.user_permissions.add(Permission.objects.get(codename='access_admin'))
    except Permission.DoesNotExist:
        pass
    return user


def _client_with_site(user, site):
    """Retourne un Client authentifié avec le syndicat courant en session."""
    from cms.site_context import SESSION_KEY
    c = Client()
    c.force_login(user)
    session = c.session
    session[SESSION_KEY] = site.pk
    session.save()
    return c


class MailingListAccessControlTest(TestCase):
    """Contrôle d'accès : superadmin voit tout, chef voit sa liste, autres bloqués."""

    def setUp(self):
        self.stucs = make_stucs_section()
        self.stucs.ovh_mailing_list = 'actu-stucs-cntso'
        self.stucs.save(update_fields=['ovh_mailing_list'])

    # ── Index ──────────────────────────────────────────────────────────────────

    @patch('cms.ovh_client.list_mailing_lists', return_value=['actu-stucs-cntso', 'info-cntso'])
    @patch('cms.ovh_client.get_subscribers', return_value=[])
    def test_superadmin_sees_all_lists(self, mock_subs, mock_lists):
        c = Client()
        c.force_login(make_superuser(username='su-access'))
        r = c.get('/cms/mailing-lists/')
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'actu-stucs-cntso')
        self.assertContains(r, 'info-cntso')

    @patch('cms.ovh_client.list_mailing_lists', return_value=['actu-stucs-cntso', 'info-cntso'])
    @patch('cms.ovh_client.get_subscribers', return_value=[])
    def test_chef_sees_only_their_list(self, mock_subs, mock_lists):
        chef = _make_chef(username='chef-access')
        c = _client_with_site(chef, self.stucs)
        r = c.get('/cms/mailing-lists/')
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'actu-stucs-cntso')
        self.assertNotContains(r, 'info-cntso')

    def test_chef_without_ovh_list_gets_forbidden(self):
        self.stucs.ovh_mailing_list = ''
        self.stucs.save(update_fields=['ovh_mailing_list'])
        chef = _make_chef(username='chef-nolist')
        c = _client_with_site(chef, self.stucs)
        r = c.get('/cms/mailing-lists/')
        self.assertEqual(r.status_code, 403)

    def test_redacteur_gets_forbidden_on_index(self):
        from content.tests import _setup_editorial_groups
        from django.contrib.auth.models import User, Group
        _setup_editorial_groups()
        user = User.objects.create_user(username='redac-access', password='pass')
        user.groups.add(Group.objects.get(name='redacteur'))
        c = Client()
        c.force_login(user)
        r = c.get('/cms/mailing-lists/')
        self.assertEqual(r.status_code, 403)

    # ── Détail ─────────────────────────────────────────────────────────────────

    @patch('cms.ovh_client.get_subscribers', return_value=['alice@example.com'])
    def test_chef_can_access_their_list_detail(self, mock_subs):
        chef = _make_chef(username='chef-detail')
        c = _client_with_site(chef, self.stucs)
        r = c.get('/cms/mailing-lists/actu-stucs-cntso/')
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'alice@example.com')

    def test_chef_cannot_access_other_list_detail(self):
        chef = _make_chef(username='chef-noaccess')
        c = _client_with_site(chef, self.stucs)
        r = c.get('/cms/mailing-lists/info-cntso/')  # liste d'un autre syndicat
        self.assertEqual(r.status_code, 403)

    def test_chef_cannot_post_to_other_list(self):
        chef = _make_chef(username='chef-nopost')
        c = _client_with_site(chef, self.stucs)
        r = c.post('/cms/mailing-lists/info-cntso/', {'action': 'add', 'email': 'x@y.com'})
        self.assertEqual(r.status_code, 403)

    @patch('cms.ovh_client.get_subscribers', return_value=[])
    def test_superadmin_can_access_any_list_detail(self, mock_subs):
        c = Client()
        c.force_login(make_superuser(username='su-detail'))
        r = c.get('/cms/mailing-lists/info-cntso/')
        self.assertEqual(r.status_code, 200)


# ── Simplification de l'admin pour les rédacteurs débutants ───────────────────

def _make_redacteur(site, username='redacteur-simpl', password='pass'):
    """Crée un utilisateur du groupe redacteur rattaché à un syndicat."""
    from content.tests import _setup_editorial_groups
    from django.contrib.auth.models import User, Group
    from content.models import Author
    _setup_editorial_groups()
    user = User.objects.create_user(username=username, password=password)
    user.groups.add(Group.objects.get(name='redacteur'))
    Author.objects.create(user=user, site=site, username=username, display_name=username)
    return user


class AdminChefOnlyViewsTest(TestCase):
    """Les vues de gestion (syndicats, menus) sont réservées aux chefs."""

    def setUp(self):
        self.site = _ensure_section_page(slug='simpl-admin', name='Simpl Admin', site_type='sectoral')
        self.redacteur = _make_redacteur(self.site)
        self.redac_client = Client()
        self.redac_client.force_login(self.redacteur)

    def _chef_client(self, username):
        chef = _make_chef(username=username)
        return _client_with_site(chef, self.site)

    def test_syndicats_redirige_redacteur(self):
        r = self.redac_client.get('/cms/syndicats/')
        self.assertEqual(r.status_code, 302)
        self.assertEqual(r['Location'], '/cms/')

    def test_syndicats_ok_chef(self):
        r = self._chef_client('chef-synd').get('/cms/syndicats/')
        self.assertEqual(r.status_code, 200)

    def test_menus_ok_redacteur_avec_syndicat(self):
        """Lot 6 : les menus du syndicat sont un outil de ses rédacteurs
        (vues Move/Reorder sécurisées par scoping site)."""
        r = self.redac_client.get('/cms/menus/')
        self.assertEqual(r.status_code, 200)

    def test_menus_redirige_sans_syndicat(self):
        from django.contrib.auth.models import User, Permission
        sans = User.objects.create_user(username='menus-sans-synd', password='pass')
        sans.user_permissions.add(Permission.objects.get(codename='access_admin'))
        sans = User.objects.get(pk=sans.pk)
        c = Client()
        c.force_login(sans)
        r = c.get('/cms/menus/')
        self.assertEqual(r.status_code, 302)
        self.assertEqual(r['Location'], '/cms/')

    def test_menus_ok_chef(self):
        r = self._chef_client('chef-menus').get('/cms/menus/')
        self.assertEqual(r.status_code, 200)

    def test_une_entree_qui_ne_mene_nulle_part_est_signalee(self):
        """« Revendications » d'Éducation (24/09/2026) : type URL, adresse
        « # », aucune sous-entrée. Le site la masque, l'arbre ne disait rien."""
        from content.models import MenuItem
        MenuItem.objects.create(site=self.site, menu='main', title='Revendications',
                                link_type='url', url='#', is_active=True)
        titre = MenuItem.objects.create(site=self.site, menu='main', title='Nous connaître',
                                        link_type='url', url='#', is_active=True)
        MenuItem.objects.create(site=self.site, menu='main', title='Contact', parent=titre,
                                link_type='contact', is_active=True)
        html = self._chef_client('chef-impasse').get('/cms/menus/').content.decode()
        # Un seul badge : le titre de sous-menu à « # » n'est pas une impasse.
        self.assertEqual(html.count('class="menu-impasse"'), 1)
        badge = html.index('class="menu-impasse"')
        self.assertLess(html.rindex('Revendications', 0, badge), badge)
        self.assertGreater(html.rindex('Revendications', 0, badge),
                           html.rfind('Nous connaître', 0, badge))

    def test_menu_move_get_refuse_pour_tous(self):
        # Un GET mutateur contournerait la protection CSRF : POST uniquement
        r = self.redac_client.get('/cms/menus/move/', {'item': 1, 'action': 'up'})
        self.assertEqual(r.status_code, 405)
        r = self._chef_client('chef-move-get').get('/cms/menus/move/', {'item': 1, 'action': 'up'})
        self.assertEqual(r.status_code, 405)

    def test_menu_reorder_403_sans_syndicat(self):
        # Vue JSON : 403 explicite, pas de redirection qu'un fetch suivrait
        from django.contrib.auth.models import User, Permission
        sans = User.objects.create_user(username='reorder-sans-synd', password='pass')
        sans.user_permissions.add(Permission.objects.get(codename='access_admin'))
        sans = User.objects.get(pk=sans.pk)
        c = Client()
        c.force_login(sans)
        r = c.post(
            '/cms/menus/reorder/', '{"items": []}', content_type='application/json'
        )
        self.assertEqual(r.status_code, 403)

    def test_menu_reorder_ok_chef(self):
        r = self._chef_client('chef-reorder').post(
            '/cms/menus/reorder/', '{"items": []}', content_type='application/json'
        )
        self.assertEqual(r.status_code, 200)


class AdminMenuVisibilityTest(TestCase):
    """Les entrées de menu chef-only sont masquées pour les rédacteurs."""

    def setUp(self):
        self.site = _ensure_section_page(slug='simpl-menu', name='Simpl Menu', site_type='sectoral')
        self.redacteur = _make_redacteur(self.site, username='redacteur-menu')

    def _request_for(self, user):
        from django.test import RequestFactory
        request = RequestFactory().get('/cms/')
        request.user = user
        request.session = {}
        return request

    def test_syndicats_cache_pour_redacteur(self):
        from cms.wagtail_hooks import add_syndicats_menu_item
        item = add_syndicats_menu_item()
        self.assertFalse(item.is_shown(self._request_for(self.redacteur)))
        self.assertTrue(item.is_shown(self._request_for(make_superuser(username='su-menu-synd'))))

    def test_listes_mails_visible_pour_redacteur_avec_syndicat(self):
        """Autonomie 2026-07-16 : la liste OVH du syndicat est gérée par ses
        rédacteurs — l'entrée apparaît dès qu'un syndicat est résolu, et
        reste cachée pour un compte sans syndicat."""
        from cms.wagtail_hooks import add_mailing_lists_menu_item
        item = add_mailing_lists_menu_item()
        self.assertTrue(item.is_shown(self._request_for(self.redacteur)))
        self.assertTrue(item.is_shown(self._request_for(make_superuser(username='su-menu-ml'))))
        from django.contrib.auth.models import User
        sans_syndicat = User.objects.create_user(username='sans-synd-menu', password='pass')
        self.assertFalse(item.is_shown(self._request_for(sans_syndicat)))

    def test_menus_images_documents_retablis(self):
        """Lot 9 : depuis les médias cloisonnés (lot 7), Images et Documents
        ne sont plus masqués — Wagtail les montre aux utilisateurs ayant des
        permissions de collection. 'explorer' reste caché (snippets)."""
        from content.wagtail_hooks import hide_unused_wagtail_menus

        class _Item:
            def __init__(self, name):
                self.name = name

        items = [_Item(n) for n in
                 ('explorer', 'images', 'documents', 'reports')]
        hide_unused_wagtail_menus(self._request_for(self.redacteur), items)
        names = {i.name for i in items}
        self.assertEqual(names, {'images', 'documents'})
        items = [_Item(n) for n in
                 ('explorer', 'images', 'documents', 'reports')]
        hide_unused_wagtail_menus(
            self._request_for(make_superuser(username='su-menu-img')), items)
        self.assertEqual({i.name for i in items},
                         {'images', 'documents', 'reports'})


class DashboardPanelRoleTest(TestCase):
    """Le panneau dashboard n'affiche que les outils accessibles au rôle."""

    def setUp(self):
        self.site = _ensure_section_page(slug='simpl-dash', name='Simpl Dash', site_type='sectoral')

    def test_redacteur_voit_tous_les_outils_de_son_syndicat(self):
        """Autonomie 2026-07-16 : contact, newsletter, listes OVH et menus
        (sécurisés au lot 6) sont des outils du syndicat, visibles par ses
        rédacteurs."""
        redacteur = _make_redacteur(self.site, username='redacteur-dash')
        c = Client()
        c.force_login(redacteur)
        r = c.get('/cms/')
        self.assertEqual(r.status_code, 200)
        content = r.content.decode()
        self.assertIn('Nouvel article', content)
        self.assertIn('Comment publier', content)
        self.assertIn('Listes mails OVH', content)
        self.assertIn('Config formulaire', content)
        self.assertIn('Menus du site', content)

    def test_chef_voit_tous_les_outils(self):
        chef = _make_chef(username='chef-dash')
        c = _client_with_site(chef, self.site)
        r = c.get('/cms/')
        self.assertEqual(r.status_code, 200)
        content = r.content.decode()
        self.assertIn('Nouvel article', content)
        self.assertIn('Listes mails OVH', content)
        self.assertIn('Menus du site', content)
        self.assertNotIn('Comment publier', content)


class UserSyndicatFormTest(TestCase):
    """Le formulaire Utilisateurs (/cms/users/) porte un champ Syndicat
    qui synchronise la fiche Author (cloisonnement par site)."""

    def setUp(self):
        self.site = _ensure_section_page(slug='fusion-synd', name='Fusion Synd', site_type='sectoral')
        self.admin = make_superuser(username='su-fusion')
        self.client = Client()
        self.client.force_login(self.admin)

    def _user_data(self, **extra):
        data = {
            'username': 'fusion-user', 'email': 'fusion@example.org',
            'first_name': 'Fu', 'last_name': 'Sion',
            'password1': 'mdp-Tres-solide-42', 'password2': 'mdp-Tres-solide-42',
            # Aucun groupe coché : c'est le champ « Syndicat » qui rattache.
            'groups': [],
        }
        data.update(extra)
        return data

    def test_champ_syndicat_affiche_dans_les_formulaires(self):
        r = self.client.get(reverse('wagtailusers_users:add'))
        self.assertContains(r, 'name="syndicats"')

    def test_le_gabarit_redacteur_n_est_pas_proposable(self):
        """« redacteur » sans suffixe est le gabarit dont chaque syndicat copie
        ses permissions, pas un rôle : il n'a aucun droit d'arbre. Un compte
        n'ayant que lui semblerait configuré sans rien pouvoir publier."""
        from django.contrib.auth.models import Group
        Group.objects.get_or_create(name='redacteur')
        r = self.client.get(reverse('wagtailusers_users:add'))
        proposes = {g.name for g in r.context['form'].fields['groups'].queryset}
        self.assertNotIn('redacteur', proposes)

    def test_creation_utilisateur_cree_la_fiche_auteur(self):
        from content.models import Author
        self.client.post(reverse('wagtailusers_users:add'),
                         self._user_data(syndicats=[self.site.pk]))
        from django.contrib.auth.models import User
        user = User.objects.get(username='fusion-user')
        author = Author.objects.get(user=user)
        self.assertEqual(author.site, self.site)

    def test_edition_change_le_syndicat(self):
        from content.models import Author
        from django.contrib.auth.models import User
        self.client.post(reverse('wagtailusers_users:add'),
                         self._user_data(syndicats=[self.site.pk]))
        user = User.objects.get(username='fusion-user')
        autre = _ensure_section_page(slug='fusion-autre', name='Fusion Autre', site_type='sectoral')
        self.client.post(reverse('wagtailusers_users:edit', args=[user.pk]),
                         self._user_data(is_active='on', syndicats=[autre.pk]))
        self.assertEqual(Author.objects.get(user=user).site, autre)

    def test_creation_sans_syndicat_ne_cree_pas_de_fiche(self):
        from content.models import Author
        from django.contrib.auth.models import User
        self.client.post(reverse('wagtailusers_users:add'), self._user_data())
        user = User.objects.get(username='fusion-user')
        self.assertFalse(Author.objects.filter(user=user).exists())

    def test_reutilise_une_fiche_wordpress_orpheline(self):
        """Une fiche Author legacy (même username, sans user) est reliée au compte."""
        from content.models import Author
        from django.contrib.auth.models import User
        legacy = Author.objects.create(username='fusion-user', display_name='Legacy WP')
        self.client.post(reverse('wagtailusers_users:add'),
                         self._user_data(syndicats=[self.site.pk]))
        user = User.objects.get(username='fusion-user')
        legacy.refresh_from_db()
        self.assertEqual(legacy.user, user)
        self.assertEqual(legacy.site, self.site)
        self.assertEqual(Author.objects.filter(username='fusion-user').count(), 1)


class UserAccountManagementTest(TestCase):
    """Lot 8 du chantier autonomie : l'équipe confédérale (redacteur_en_chef,
    non-superuser) crée et gère les comptes rédacteurs dans /cms/users/, sans
    pouvoir toucher aux superusers ni s'octroyer le statut administrateur.
    Le champ Syndicat synchronise aussi le groupe redacteur_<slug>."""

    def setUp(self):
        from django.contrib.auth.models import Group
        from content.tests import _setup_editorial_groups
        _setup_editorial_groups()
        self.site_a = _ensure_section_page(slug='synd-a', name='Synd A', site_type='sectoral')
        self.site_b = _ensure_section_page(slug='synd-b', name='Synd B', site_type='sectoral')
        # get_or_create : le signal de provisionnement (cms/apps.py) crée
        # déjà ces groupes à la création des SectionPage ci-dessus
        self.group_a, _ = Group.objects.get_or_create(name='redacteur_synd-a')
        self.group_b, _ = Group.objects.get_or_create(name='redacteur_synd-b')
        self.chef = self._make_chef('chef-comptes')
        self.superuser = make_superuser(username='su-comptes')
        self.client = Client()
        self.client.force_login(self.chef)

    def _make_chef(self, username):
        from django.contrib.auth.models import Group, User
        chef = User.objects.create_user(username, password='pass')
        chef.groups.add(Group.objects.get(name='redacteur_en_chef'))
        return User.objects.get(pk=chef.pk)

    def _user_data(self, **extra):
        data = {
            'username': 'nouveau-redac', 'email': 'r@example.org',
            'first_name': 'Re', 'last_name': 'Dac',
            'password1': 'mdp-Tres-solide-42', 'password2': 'mdp-Tres-solide-42',
        }
        data.update(extra)
        return data

    def test_chef_group_has_user_management_perms(self):
        self.assertTrue(self.chef.has_perm('auth.add_user'))
        self.assertTrue(self.chef.has_perm('auth.change_user'))
        self.assertFalse(self.chef.has_perm('auth.delete_user'))

    def test_chef_accesses_user_index_and_add_form(self):
        self.assertEqual(
            self.client.get(reverse('wagtailusers_users:index')).status_code, 200)
        r = self.client.get(reverse('wagtailusers_users:add'))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'name="syndicats"')

    def test_admin_checkbox_hidden_from_non_superuser(self):
        r = self.client.get(reverse('wagtailusers_users:add'))
        self.assertNotContains(r, 'name="is_superuser"')

    def test_admin_checkbox_visible_for_superuser(self):
        self.client.force_login(self.superuser)
        r = self.client.get(reverse('wagtailusers_users:add'))
        self.assertContains(r, 'name="is_superuser"')

    def test_chef_cannot_grant_superuser(self):
        from django.contrib.auth.models import User
        self.client.post(reverse('wagtailusers_users:add'),
                         self._user_data(is_superuser='on'))
        user = User.objects.get(username='nouveau-redac')
        self.assertFalse(user.is_superuser)

    def test_creation_with_syndicat_joins_section_group(self):
        from django.contrib.auth.models import User
        from content.models import Author
        self.client.post(reverse('wagtailusers_users:add'),
                         self._user_data(syndicats=[self.site_a.pk]))
        user = User.objects.get(username='nouveau-redac')
        self.assertIn(self.group_a, user.groups.all())
        self.assertEqual(Author.objects.get(user=user).site, self.site_a)

    def test_syndicat_change_moves_section_group(self):
        from django.contrib.auth.models import User
        self.client.post(reverse('wagtailusers_users:add'),
                         self._user_data(syndicats=[self.site_a.pk]))
        user = User.objects.get(username='nouveau-redac')
        self.client.post(reverse('wagtailusers_users:edit', args=[user.pk]),
                         self._user_data(is_active='on', syndicats=[self.site_b.pk]))
        groups = set(user.groups.values_list('name', flat=True))
        self.assertIn('redacteur_synd-b', groups)
        self.assertNotIn('redacteur_synd-a', groups)

    def test_syndicat_initial_reflects_group_membership(self):
        """Un compte rattaché par groupe seul (sans fiche Author) garde son
        syndicat pré-sélectionné à l'édition — sinon un simple save le
        décrocherait de son groupe."""
        from django.contrib.auth.models import User
        from content.admin_forms import SyndicatUserEditForm
        u = User.objects.create_user('groupe-seul', password='pass')
        u.groups.add(self.group_a)
        form = SyndicatUserEditForm(instance=User.objects.get(pk=u.pk),
                                    request_user=self.superuser)
        self.assertEqual(form.fields['syndicats'].initial, [self.site_a.pk])

    def test_chef_cannot_edit_superuser(self):
        r = self.client.get(
            reverse('wagtailusers_users:edit', args=[self.superuser.pk]))
        self.assertNotEqual(r.status_code, 200)
        r = self.client.post(
            reverse('wagtailusers_users:edit', args=[self.superuser.pk]),
            self._user_data(username='su-comptes', is_active='on',
                            password1='Pirate-42x!', password2='Pirate-42x!'))
        self.assertNotEqual(r.status_code, 200)
        self.superuser.refresh_from_db()
        self.assertFalse(self.superuser.check_password('Pirate-42x!'))

    def test_superuser_can_still_edit_superuser(self):
        self.client.force_login(self.superuser)
        r = self.client.get(
            reverse('wagtailusers_users:edit', args=[self.superuser.pk]))
        self.assertEqual(r.status_code, 200)


class RedacteurPlusieursSyndicatsTest(TestCase):
    """Un rédacteur peut être rattaché à plusieurs syndicats. Roberto, ajouté
    à l'educ en plus du sien, ne la voyait pas : la résolution s'arrêtait au
    premier groupe et le formulaire retirait les autres (Arnaud, 30/09/2026)."""

    def setUp(self):
        from django.contrib.auth.models import Group, User
        from content.tests import _setup_editorial_groups
        _setup_editorial_groups()
        self.site_a = _ensure_section_page(slug='multi-a', name='Multi A', site_type='sectoral')
        self.site_b = _ensure_section_page(slug='multi-b', name='Multi B', site_type='sectoral')
        self.voisin = _ensure_section_page(slug='multi-c', name='Multi C', site_type='sectoral')
        self.group_a, _ = Group.objects.get_or_create(name='redacteur_multi-a')
        self.group_b, _ = Group.objects.get_or_create(name='redacteur_multi-b')
        Group.objects.get_or_create(name='redacteur_multi-c')
        self.redac = User.objects.create_user('multi-redac', password='pass')
        self.redac.groups.add(self.group_a, self.group_b)
        self.client = Client()
        self.client.force_login(self.redac)

    def _request(self, site_id=None):
        from django.test import RequestFactory
        request = RequestFactory().get('/')
        request.user = self.redac
        request.session = {'cms_current_site_id': site_id} if site_id else {}
        return request

    def test_les_deux_syndicats_sont_disponibles(self):
        from cms.site_context import get_available_sites
        self.assertEqual(set(get_available_sites(self._request())),
                         {self.site_a, self.site_b})

    def test_la_session_choisit_parmi_ses_syndicats(self):
        from cms.site_context import get_current_site
        self.assertEqual(get_current_site(self._request(self.site_b.pk)), self.site_b)

    def test_la_session_n_ouvre_pas_un_site_voisin(self):
        from cms.site_context import get_current_site
        self.assertIn(get_current_site(self._request(self.voisin.pk)),
                      {self.site_a, self.site_b})

    def test_bascule_vers_son_second_syndicat(self):
        self.client.get(f'/cms/select-site/?site_id={self.site_b.pk}')
        self.assertEqual(self.client.session.get('cms_current_site_id'), self.site_b.pk)

    def test_bascule_refusee_vers_un_voisin(self):
        self.client.get(f'/cms/select-site/?site_id={self.voisin.pk}')
        self.assertNotEqual(self.client.session.get('cms_current_site_id'), self.voisin.pk)

    def test_le_selecteur_est_affiche(self):
        r = self.client.get('/cms/current-site-fragment/')
        self.assertContains(r, 'id="cnt-site-select"')
        self.assertContains(r, 'Multi B')
        self.assertNotContains(r, 'Multi C')

    def test_un_seul_syndicat_pas_de_selecteur(self):
        self.redac.groups.remove(self.group_b)
        r = self.client.get('/cms/current-site-fragment/')
        self.assertNotContains(r, 'id="cnt-site-select"')
        self.assertContains(r, 'Multi A')

    def test_le_formulaire_rattache_a_deux_syndicats(self):
        from django.contrib.auth.models import User
        from content.models import Author
        self.client.force_login(make_superuser(username='su-multi'))
        self.client.post(reverse('wagtailusers_users:add'), {
            'username': 'deux-synd', 'email': 'd@example.org',
            'first_name': 'De', 'last_name': 'Ux',
            'password1': 'mdp-Tres-solide-42', 'password2': 'mdp-Tres-solide-42',
            'syndicats': [self.site_a.pk, self.site_b.pk],
        })
        user = User.objects.get(username='deux-synd')
        groups = set(user.groups.values_list('name', flat=True))
        self.assertTrue({'redacteur_multi-a', 'redacteur_multi-b'} <= groups)
        self.assertIn(Author.objects.get(user=user).site, {self.site_a, self.site_b})

    def test_l_edition_conserve_les_deux_syndicats(self):
        """Pré-cochés à l'édition : un simple enregistrement ne décroche pas
        le second syndicat, comme il le faisait avant."""
        from django.contrib.auth.models import User
        from content.admin_forms import SyndicatUserEditForm
        form = SyndicatUserEditForm(instance=User.objects.get(pk=self.redac.pk),
                                    request_user=make_superuser(username='su-multi2'))
        self.assertEqual(set(form.fields['syndicats'].initial),
                         {self.site_a.pk, self.site_b.pk})


class SyndicatSansBrouillonTest(TestCase):
    """« Mon syndicat » : le bouton principal publie directement, pas de brouillon
    qui dort en attente de « Publier » (piège pour les rédacteurs)."""

    def setUp(self):
        self.site = _ensure_section_page(slug='synd-direct', name='Synd Direct', site_type='sectoral')
        self.client = Client()
        self.client.force_login(make_superuser(username='su-synd-direct'))

    def test_publier_est_le_bouton_principal(self):
        r = self.client.get(f'/cms/snippets/cms/sectionpage/edit/{self.site.pk}/')
        self.assertEqual(r.status_code, 200)
        content = r.content.decode()
        self.assertIn('name="action-publish"', content)
        self.assertNotIn('Enregistrer le brouillon', content)
        self.assertNotIn('Rouvrir le site au public', content)
        # Le gabarit de Wagtail écrivait « Publier » en dur : ce libellé-ci ne
        # s'était jamais affiché.
        self.assertIn('>Enregistrer</em>', content)

    def test_le_libelle_dun_site_ferme_ne_deborde_pas_sur_le_suivant(self):
        """Les boutons de Wagtail sont des instances partagées entre requêtes."""
        ferme = _ensure_section_page(slug='synd-ferme', name='Synd Fermé',
                                     site_type='sectoral')
        ferme.unpublish()
        self.client.get(f'/cms/snippets/cms/sectionpage/edit/{ferme.pk}/')
        r = self.client.get(f'/cms/snippets/cms/sectionpage/edit/{self.site.pk}/')
        self.assertNotContains(r, 'Rouvrir le site au public')
        self.assertNotContains(r, 'le site reste fermé')

    def test_un_chef_ouvre_la_fiche_dun_syndicat_ferme(self):
        """Avec la conf en base (comme en prod), le CMS d'un chef est sur
        `principal` et doit basculer vers le syndicat de la fiche. La bascule
        n'acceptait que les sites du sélecteur — publiés ou en test : un
        syndicat fermé sans page de maintenance répondait 404, et ne pouvait
        donc plus être rouvert depuis l'admin (03/10/2026)."""
        _ensure_section_page(slug='principal', name='CNT-SO', site_type='main')
        ferme = _ensure_section_page(slug='synd-ferme', name='Synd Fermé',
                                     site_type='sectoral')
        ferme.unpublish()
        r = self.client.get(f'/cms/snippets/cms/sectionpage/edit/{ferme.pk}/')
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Rouvrir le site au public')

    def test_un_redacteur_reste_cloisonne_hors_de_ses_syndicats_fermes(self):
        """L'ouverture ne vaut que pour les chefs confédéraux."""
        from content.tests import make_redacteur, _setup_editorial_groups
        _setup_editorial_groups()
        _ensure_section_page(slug='principal', name='CNT-SO', site_type='main')
        ferme = _ensure_section_page(slug='synd-ferme', name='Synd Fermé',
                                     site_type='sectoral')
        ferme.unpublish()
        c = Client()
        c.force_login(make_redacteur(username='redac-voisin', site=self.site))
        r = c.get(f'/cms/snippets/cms/sectionpage/edit/{ferme.pk}/')
        self.assertEqual(r.status_code, 404)

    def test_un_syndicat_ferme_ne_se_rouvre_pas_en_enregistrant(self):
        """Sur un syndicat dépublié, publier c'est le rouvrir : le gros bouton
        « Enregistrer » le rendait public à la moindre correction de sa fiche
        (03/10/2026). Il enregistre désormais en brouillon, et la réouverture
        passe par la flèche, sous son vrai nom."""
        self.site.unpublish()
        r = self.client.get(f'/cms/snippets/cms/sectionpage/edit/{self.site.pk}/')
        self.assertEqual(r.status_code, 200)
        content = r.content.decode()
        enregistrer = content.find('Enregistrer (le site reste fermé)')
        rouvrir = content.find('Rouvrir le site au public')
        self.assertNotEqual(enregistrer, -1)
        self.assertNotEqual(rouvrir, -1)
        self.assertLess(enregistrer, rouvrir, "la réouverture est le bouton principal")

    def test_les_articles_gardent_leur_brouillon(self):
        """Le hook ne touche que SectionPage : les articles gardent le circuit brouillon."""
        art = make_article_page(title='Article brouillon test', section_slug='synd-direct')
        r = self.client.get(f'/cms/snippets/cms/articlepage/edit/{art.pk}/')
        self.assertEqual(r.status_code, 200)
        self.assertIn('brouillon', r.content.decode().lower())


class CustomDomainFieldTest(TestCase):
    """Phase 1 domaines fédérations : champ custom_domain sur SectionPage."""

    def setUp(self):
        self.site = _ensure_section_page(slug='dom-test', name='Dom Test', site_type='sectoral')

    def test_vide_par_defaut_et_base_url_relative(self):
        self.assertEqual(self.site.custom_domain, '')
        self.assertEqual(self.site.base_url, '')

    def test_base_url_avec_domaine(self):
        self.site.custom_domain = 'stucs.cnt-so.org'
        self.assertEqual(self.site.base_url, 'https://stucs.cnt-so.org')

    def test_clean_rejette_schema_et_slash(self):
        from django.core.exceptions import ValidationError
        for bad in ['https://stucs.cnt-so.org', 'stucs.cnt-so.org/', 'stucs cnt', 'a@b.org']:
            self.site.custom_domain = bad
            with self.assertRaises(ValidationError, msg=bad):
                self.site.clean()

    def test_clean_normalise_en_minuscules(self):
        self.site.custom_domain = ' STUCS.CNT-SO.ORG '
        self.site.clean()
        self.assertEqual(self.site.custom_domain, 'stucs.cnt-so.org')

    def test_clean_refuse_les_doublons(self):
        from django.core.exceptions import ValidationError
        autre = _ensure_section_page(slug='dom-autre', name='Dom Autre', site_type='sectoral')
        autre.custom_domain = 'stucs.cnt-so.org'
        autre.save(update_fields=['custom_domain'])
        self.site.custom_domain = 'stucs.cnt-so.org'
        with self.assertRaises(ValidationError):
            self.site.clean()

    def test_domaines_vides_multiples_autorises(self):
        # Deux sections sans domaine ne doivent pas se bloquer mutuellement
        _ensure_section_page(slug='dom-vide2', name='Dom Vide2', site_type='sectoral')
        self.site.clean()  # ne lève pas


from django.test import override_settings


@override_settings(ALLOWED_HOSTS=['testserver', 'stucs.cnt-so.org'],
                   MAIN_SITE_BASE_URL='https://cnt-so.org')
class SectionDomainMiddlewareTest(TestCase):
    """Phase 2 domaines fédérations : résolution par hôte."""

    HOST = 'stucs.cnt-so.org'

    def setUp(self):
        from django.core.cache import cache
        cache.clear()  # le lookup hôte→section est mis en cache 60 s
        self.stucs = make_stucs_section()
        self.stucs.custom_domain = self.HOST
        self.stucs.save(update_fields=['custom_domain'])
        self.autre = _ensure_section_page(slug='mw-autre', name='MW Autre', site_type='sectoral')
        self.article = make_article_page(title='Article middleware', section_slug='stucs')

    def test_hote_principal_redirige_vers_le_domaine(self):
        # Phase 4 : le chemin d'une section à domaine 301 vers ce domaine
        r = self.client.get('/stucs/')
        self.assertEqual(r.status_code, 301)
        self.assertEqual(r['Location'], f'https://{self.HOST}/')

    def test_hote_principal_redirige_article_vers_le_domaine(self):
        r = self.client.get('/stucs/article/article-middleware/?p=2')
        self.assertEqual(r.status_code, 301)
        self.assertEqual(r['Location'],
                         f'https://{self.HOST}/article/article-middleware/?p=2')

    def test_section_sans_domaine_reste_en_chemin(self):
        r = self.client.get('/mw-autre/')
        self.assertEqual(r.status_code, 200)

    def test_racine_du_domaine_sert_la_home_du_sous_site(self):
        r = self.client.get('/', HTTP_HOST=self.HOST)
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'STUCS')

    def test_article_sans_prefixe(self):
        r = self.client.get('/article/article-middleware/', HTTP_HOST=self.HOST)
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Article middleware')

    def test_contact_sans_prefixe(self):
        r = self.client.get('/contact/', HTTP_HOST=self.HOST)
        self.assertEqual(r.status_code, 200)

    def test_propre_prefixe_redirige_en_301_sans_prefixe(self):
        r = self.client.get('/stucs/article/article-middleware/?x=1', HTTP_HOST=self.HOST)
        self.assertEqual(r.status_code, 301)
        self.assertEqual(r['Location'], '/article/article-middleware/?x=1')

    def test_post_sur_prefixe_non_redirige(self):
        r = self.client.post('/stucs/newsletter/inscription/', {'email': 'x@y.fr'},
                             HTTP_HOST=self.HOST)
        self.assertNotEqual(r.status_code, 301)

    def test_cms_redirige_vers_admin_central(self):
        r = self.client.get('/cms/dashboard/', HTTP_HOST=self.HOST)
        self.assertEqual(r.status_code, 301)
        self.assertEqual(r['Location'], 'https://cnt-so.org/cms/dashboard/')

    def test_contenu_autre_section_renvoye_au_site_principal(self):
        r = self.client.get('/mw-autre/', HTTP_HOST=self.HOST)
        self.assertEqual(r.status_code, 301)
        self.assertEqual(r['Location'], 'https://cnt-so.org/mw-autre/')

    def test_page_globale_renvoyee_au_site_principal(self):
        r = self.client.get('/qui-sommes-nous/', HTTP_HOST=self.HOST)
        self.assertEqual(r.status_code, 301)
        self.assertEqual(r['Location'], 'https://cnt-so.org/qui-sommes-nous/')

    def test_feed_de_la_section(self):
        r = self.client.get('/feed/', HTTP_HOST=self.HOST)
        self.assertEqual(r.status_code, 200)
        self.assertIn('xml', r['Content-Type'])

    def test_domaine_vide_aucun_effet(self):
        self.stucs.custom_domain = ''
        self.stucs.save(update_fields=['custom_domain'])
        from django.core.cache import cache
        cache.clear()
        r = self.client.get('/', HTTP_HOST=self.HOST)
        # plus de section pour cet hôte → home confédérale servie normalement
        self.assertEqual(r.status_code, 200)
        self.assertTemplateUsed(r, 'content/home.html')

    def _depublier(self):
        from django.core.cache import cache
        self.stucs.refresh_from_db()
        self.stucs.unpublish()
        cache.clear()

    def test_domaine_depublie_ne_sert_plus_la_conf(self):
        # Dépublier le STUCS faisait retomber son domaine sur « hôte
        # principal » : l'accueil et le contact de la conf y étaient servis en
        # 200 (mesuré le 28/09/2026).
        self._depublier()
        for chemin in ('/', '/contact/', '/article/article-middleware/'):
            r = self.client.get(chemin, HTTP_HOST=self.HOST)
            self.assertEqual(r.status_code, 302, chemin)
            self.assertEqual(r['Location'], 'https://cnt-so.org/', chemin)

    def test_domaine_depublie_refuse_les_formulaires(self):
        self._depublier()
        r = self.client.post('/contact/', {'email': 'x@y.fr'}, HTTP_HOST=self.HOST)
        self.assertEqual(r.status_code, 404)

    def _cocher_maintenance_en_brouillon(self):
        # Comme dans /cms/ : sur une page dépubliée, « Enregistrer le
        # brouillon » n'écrit que la révision, pas la ligne en base.
        from django.core.cache import cache
        self.stucs.refresh_from_db()
        brouillon = self.stucs.get_latest_revision_as_object()
        brouillon.page_maintenance = True
        brouillon.save_revision()
        cache.clear()

    def test_maintenance_sur_le_domaine(self):
        self._depublier()
        self._cocher_maintenance_en_brouillon()
        self.stucs.refresh_from_db()
        self.assertFalse(self.stucs.page_maintenance)  # seul le brouillon la porte
        for chemin in ('/', '/contact/', '/article/article-middleware/'):
            r = self.client.get(chemin, HTTP_HOST=self.HOST)
            self.assertEqual(r.status_code, 503, chemin)
            self.assertContains(r, 'Site en maintenance', status_code=503)
            self.assertContains(r, 'https://cnt-so.org/', status_code=503)
        r = self.client.post('/contact/', {'email': 'x@y.fr'}, HTTP_HOST=self.HOST)
        self.assertEqual(r.status_code, 503)

    def test_maintenance_ne_declenche_aucune_alerte(self):
        # Le 503 de maintenance est voulu. Journalisé en ERROR par Django, il
        # partait en alerte, une par adresse visitée : 1 788 courriels entre
        # le 28 et le 30/09/2026, les robots parcourant le site fermé.
        self._depublier()
        self._cocher_maintenance_en_brouillon()
        with self.assertNoLogs('django.request', level='ERROR'):
            for chemin in ('/', '/contact/', '/article/article-middleware/'):
                r = self.client.get(chemin, HTTP_HOST=self.HOST)
                self.assertEqual(r.status_code, 503, chemin)

    def test_maintenance_sur_le_chemin_du_site_principal(self):
        self.stucs.custom_domain = ''
        self.stucs.save(update_fields=['custom_domain'])
        self._depublier()
        self._cocher_maintenance_en_brouillon()
        for chemin in ('/stucs/', '/stucs/article/article-middleware/'):
            r = self.client.get(chemin)
            self.assertEqual(r.status_code, 503, chemin)
            self.assertContains(r, 'STUCS', status_code=503)
        # Le reste du site confédéral n'est pas touché
        self.assertEqual(self.client.get('/mw-autre/').status_code, 200)

    def test_sans_la_case_un_site_depublie_reste_en_404(self):
        self.stucs.custom_domain = ''
        self.stucs.save(update_fields=['custom_domain'])
        self._depublier()
        self.assertEqual(self.client.get('/stucs/').status_code, 404)

    def test_case_sans_effet_sur_un_site_publie(self):
        self.stucs.page_maintenance = True
        self.stucs.save_revision().publish()
        from django.core.cache import cache
        cache.clear()
        self.assertEqual(self.client.get('/', HTTP_HOST=self.HOST).status_code, 200)

    def test_domaine_republie_se_rouvre(self):
        self._depublier()
        self.stucs.refresh_from_db()
        self.stucs.save_revision().publish()
        from django.core.cache import cache
        cache.clear()
        r = self.client.get('/', HTTP_HOST=self.HOST)
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'STUCS')

    # ── Site en test : le STUCS reprend son site avant de le rouvrir ──────

    def _compte(self, groupe):
        from django.contrib.auth.models import Group, User
        u = User.objects.create_user(f'u-{groupe}', password='x')
        u.groups.add(Group.objects.get_or_create(name=groupe)[0])
        return u

    def _en_test(self):
        self._depublier()
        self._cocher_maintenance_en_brouillon()

    def test_site_en_test_ouvert_a_ses_redacteurs(self):
        # Comme le compte `spectacle` en prod (groupe redacteur_stucs)
        self._en_test()
        self.client.force_login(self._compte('redacteur_stucs'))
        for chemin in ('/stucs/', '/stucs/article/article-middleware/',
                       '/stucs/contact/'):
            r = self.client.get(chemin)
            self.assertEqual(r.status_code, 200, chemin)
            self.assertContains(r, 'Site en test')
            self.assertEqual(r['X-Robots-Tag'], 'noindex, nofollow')
            self.assertIn('no-store', r['Cache-Control'])
        self.assertContains(self.client.get('/stucs/'), 'Article middleware')

    def test_site_en_test_ne_renvoie_pas_vers_son_domaine(self):
        # Le domaine affiche la maintenance : un lien vers lui ramènerait le
        # rédacteur sur la maintenance à chaque clic.
        self._en_test()
        self.client.force_login(self._compte('redacteur_stucs'))
        r = self.client.get('/stucs/')
        self.assertNotContains(r, self.HOST, status_code=200)
        self.assertContains(r, '/stucs/article/article-middleware/')

    def test_site_en_test_ferme_aux_autres(self):
        self._en_test()
        for compte in (None, self._compte('redacteur_mw-autre')):
            self.client.logout()
            if compte:
                self.client.force_login(compte)
            for chemin in ('/stucs/', '/stucs/article/article-middleware/'):
                r = self.client.get(chemin)
                self.assertEqual(r.status_code, 503, (compte, chemin))
                self.assertNotContains(r, 'Article middleware', status_code=503)

    def test_revision_illisible_ne_fait_pas_tomber_le_site(self):
        # Incident du 11/11/2026 : une chaîne brute écrite dans le StreamField
        # `intro_text` de la dernière révision du STUCS, en test. `en_test()`
        # reconstruisait la page entière pour lire une case : TypeError, et 500
        # sur toutes les adresses en /<segment>/ pendant 1 min 30.
        from django.core.cache import cache
        self._en_test()
        self.stucs.refresh_from_db()
        brouillon = self.stucs.get_latest_revision_as_object()
        brouillon.intro_text = '<p>Texte brut</p>'  # le geste exact du 11/11
        brouillon.save_revision()
        self.stucs.refresh_from_db()
        cache.clear()
        with self.assertRaises(TypeError):  # la révision est bien illisible
            self.stucs.get_latest_revision_as_object()
        self.assertEqual(self.client.get('/mw-autre/').status_code, 200)
        self.assertEqual(self.client.get('/stucs/').status_code, 503)
        self.client.force_login(self._compte('redacteur_stucs'))
        self.assertContains(self.client.get('/stucs/'), 'Site en test')

    def test_site_en_test_ferme_a_une_session_sans_son_code(self):
        # Mot de passe donné, code de double authentification pas encore :
        # la session est anonyme hors de /cms/ (cms/double_auth.py).
        from django.test import override_settings
        from django_otp.plugins.otp_totp.models import TOTPDevice
        self._en_test()
        compte = self._compte('redacteur_stucs')
        TOTPDevice.objects.create(user=compte, name='tél', confirmed=True)
        self.client.force_login(compte)
        with override_settings(DOUBLE_AUTH_OBLIGATOIRE='chefs'):
            r = self.client.get('/stucs/')
        self.assertEqual(r.status_code, 503)
        self.assertNotContains(r, 'Article middleware', status_code=503)

    def test_site_en_test_refuse_les_formulaires_aux_autres(self):
        # La vue ne s'exécute pas : `process_view` tranche avant elle, et
        # `get_section_or_404` refuserait de toute façon le syndicat dépublié
        # (double verrou, vérifié par mutation le 01/10/2026).
        self._en_test()
        from content.views import SiteContactView
        with patch.object(SiteContactView, 'post') as vue:
            r = self.client.post('/stucs/contact/', {'email': 'x@y.fr'})
        self.assertEqual(r.status_code, 503)
        vue.assert_not_called()

    def test_maintenance_propose_l_acces_membres(self):
        self._en_test()
        lien = 'https://cnt-so.org/cms/login/?next=/stucs/'
        self.assertContains(self.client.get('/stucs/'), lien, status_code=503)
        self.assertContains(self.client.get('/', HTTP_HOST=self.HOST), lien,
                            status_code=503)

    def test_le_public_ne_voit_jamais_le_bandeau(self):
        # Site publié, rédacteur connecté : pas de « site en test »
        self.client.force_login(self._compte('redacteur_stucs'))
        r = self.client.get('/', HTTP_HOST=self.HOST)
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, 'Site en test')


@override_settings(ALLOWED_HOSTS=['testserver', 'stucs.cnt-so.org'],
                   MAIN_SITE_BASE_URL='https://cnt-so.org')
class SectionDomainWagtailPageTest(TestCase):
    """Pages Wagtail d'une section (ContentPage) servies sur son domaine
    autonome — cas découvert avec la page « Qui sommes-nous ? » de Numérique."""

    HOST = 'stucs.cnt-so.org'

    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        self.stucs = make_stucs_section()
        self.stucs.custom_domain = self.HOST
        self.stucs.save(update_fields=['custom_domain'])
        self.page = self.stucs.add_child(instance=ContentPage(
            title='Qui sommes-nous ?', slug='qui-sommes-nous',
            section_slug='stucs', live=True,
        ))
        # Le Site Wagtail doit pointer sur la HomePage de test pour que le
        # catch-all Wagtail serve les pages (page.url sinon None)
        from wagtail.models import Site
        from content.tests import _get_article_parent
        site = Site.objects.get(is_default_site=True)
        site.root_page = _get_article_parent()
        site.save()

    def test_page_wagtail_de_la_section_servie_sur_le_domaine(self):
        r = self.client.get('/qui-sommes-nous/', HTTP_HOST=self.HOST)
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Qui sommes-nous')

    def test_get_absolute_url_sans_prefixe_sur_le_domaine(self):
        self.assertEqual(self.page.get_absolute_url(),
                         f'https://{self.HOST}/qui-sommes-nous/')

    def test_ancienne_url_page_redirige_sans_boucle(self):
        r = self.client.get('/page/qui-sommes-nous/', HTTP_HOST=self.HOST)
        self.assertEqual(r.status_code, 301)
        self.assertEqual(r['Location'], f'https://{self.HOST}/qui-sommes-nous/')

    def test_prefixe_de_section_redirige_vers_url_nue(self):
        r = self.client.get('/stucs/qui-sommes-nous/', HTTP_HOST=self.HOST)
        self.assertEqual(r.status_code, 301)
        self.assertEqual(r['Location'], '/qui-sommes-nous/')

    def test_page_inconnue_toujours_renvoyee_au_principal(self):
        r = self.client.get('/page-inexistante/', HTTP_HOST=self.HOST)
        self.assertEqual(r.status_code, 301)
        self.assertEqual(r['Location'], 'https://cnt-so.org/page-inexistante/')

    def test_page_depubliee_renvoyee_au_principal(self):
        self.page.live = False
        self.page.save(update_fields=['live'])
        r = self.client.get('/qui-sommes-nous/', HTTP_HOST=self.HOST)
        self.assertEqual(r.status_code, 301)
        self.assertEqual(r['Location'], 'https://cnt-so.org/qui-sommes-nous/')

    def test_sans_domaine_url_relative_wagtail(self):
        self.stucs.custom_domain = ''
        self.stucs.save(update_fields=['custom_domain'])
        from django.core.cache import cache
        cache.clear()
        self.assertEqual(self.page.get_absolute_url(), self.page.url)

    def test_retour_confederal_absolu_sur_le_domaine(self):
        r = self.client.get('/', HTTP_HOST=self.HOST)
        self.assertContains(r, 'href="https://cnt-so.org/" class="subsite-back-btn"')
        self.assertContains(r, 'href="https://cnt-so.org/" class="footer-confed-link"')

    def test_retour_confederal_relatif_en_chemins(self):
        self.stucs.custom_domain = ''
        self.stucs.save(update_fields=['custom_domain'])
        from django.core.cache import cache
        cache.clear()
        r = self.client.get('/stucs/')
        self.assertContains(r, 'href="/" class="subsite-back-btn"')

    def test_sitemap_liste_url_canonique_de_la_page(self):
        r = self.client.get('/sitemap.xml', HTTP_HOST=self.HOST)
        self.assertEqual(r.status_code, 200)
        content = r.content.decode()
        self.assertIn(f'https://{self.HOST}/qui-sommes-nous/', content)
        self.assertNotIn('/page/qui-sommes-nous/', content)


class OutgoingUrlsWithDomainTest(TestCase):
    """Phase 3 domaines fédérations : URLs sortantes absolues quand la section
    a un domaine autonome, relatives sinon (comportement historique)."""

    def setUp(self):
        from django.core.cache import cache
        cache.clear()  # section_base_url est mis en cache 60 s
        self.site = _ensure_section_page(slug='dom-urls', name='Dom URLs', site_type='sectoral')
        self.article = make_article_page(title='Article domaine', section_slug='dom-urls')
        self.cat = make_cms_category(name='Cat domaine', section_slug='dom-urls')

    def _activate(self):
        from django.core.cache import cache
        self.site.custom_domain = 'dom-urls.cnt-so.org'
        self.site.save(update_fields=['custom_domain'])
        cache.clear()

    def test_urls_relatives_sans_domaine(self):
        self.assertEqual(self.article.get_absolute_url(), '/dom-urls/article/article-domaine/')
        self.assertEqual(self.cat.get_absolute_url(), '/dom-urls/categorie/cat-domaine/')
        self.assertEqual(self.site.get_absolute_url(), '/dom-urls/')

    def test_urls_absolues_avec_domaine(self):
        self._activate()
        self.assertEqual(self.article.get_absolute_url(),
                         'https://dom-urls.cnt-so.org/article/article-domaine/')
        self.assertEqual(self.cat.get_absolute_url(),
                         'https://dom-urls.cnt-so.org/categorie/cat-domaine/')
        self.site.refresh_from_db()
        self.assertEqual(self.site.get_absolute_url(), 'https://dom-urls.cnt-so.org/')

    def test_articles_principal_pointent_vers_le_site_principal(self):
        """Ce test exigeait l'inverse — que les articles confédéraux restent
        relatifs — décision du chantier des domaines. C'est elle qui cassait
        l'affichage croisé : un article confédéral au carrousel de STUCS
        pointait vers stucs.cnt-so.org (404). L'adresse d'un contenu porte
        désormais l'hôte de SA section, comme pour les sections à domaine."""
        from django.conf import settings
        self._activate()
        art = make_article_page(title='Article conf', section_slug='principal')
        url = art.get_absolute_url()
        self.assertEqual(url, f'{settings.MAIN_SITE_BASE_URL}/article/article-conf/')
        self.assertNotIn('dom-urls.cnt-so.org', url)

    def test_menu_item_vers_domaine_reste_interne(self):
        from content.models import MenuItem
        self._activate()
        item = MenuItem.objects.create(
            site=self.site, menu='main', title='Cat',
            link_type='category', category=self.cat,
        )
        self.assertTrue(item.get_url().startswith('https://dom-urls.cnt-so.org/'))
        self.assertFalse(item.should_open_new_tab)

    def test_menu_item_externe_ouvre_nouvel_onglet(self):
        from content.models import MenuItem
        item = MenuItem.objects.create(
            site=self.site, menu='main', title='Ext',
            link_type='url', url='https://exemple.org/x/',
        )
        self.assertTrue(item.should_open_new_tab)


@override_settings(ALLOWED_HOSTS=['testserver', 'seo-dom.cnt-so.org'],
                   MAIN_SITE_BASE_URL='https://cnt-so.org')
class DomainSeoTest(TestCase):
    """Phase 4 domaines fédérations : sitemaps, robots, canonicals par hôte."""

    HOST = 'seo-dom.cnt-so.org'

    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        self.site = _ensure_section_page(slug='seo-dom', name='SEO Dom', site_type='sectoral')
        self.site.custom_domain = self.HOST
        self.site.save(update_fields=['custom_domain'])
        self.article = make_article_page(title='Article SEO dom', section_slug='seo-dom')
        self.autre_article = make_article_page(title='Article SEO conf', section_slug='principal')

    def test_sitemap_du_domaine_ne_liste_que_la_section(self):
        r = self.client.get('/sitemap.xml', HTTP_HOST=self.HOST)
        self.assertEqual(r.status_code, 200)
        xml = r.content.decode()
        self.assertIn(f'https://{self.HOST}/article/article-seo-dom/', xml)
        self.assertIn(f'https://{self.HOST}/contact/', xml)
        self.assertNotIn('article-seo-conf', xml)

    def test_sitemap_principal_exclut_la_section_a_domaine(self):
        r = self.client.get('/sitemap.xml')
        self.assertEqual(r.status_code, 200)
        xml = r.content.decode()
        self.assertIn('article-seo-conf', xml)
        self.assertNotIn('article-seo-dom', xml)
        self.assertNotIn('/seo-dom/', xml)

    def test_robots_txt_pointe_vers_le_sitemap_de_l_hote(self):
        r = self.client.get('/robots.txt', HTTP_HOST=self.HOST)
        self.assertContains(r, f'http://{self.HOST}/sitemap.xml')

    def test_canonical_sur_le_domaine(self):
        r = self.client.get('/article/article-seo-dom/', HTTP_HOST=self.HOST)
        self.assertContains(
            r, f'<link rel="canonical" href="https://{self.HOST}/article/article-seo-dom/">')

    def test_canonical_sur_le_site_principal(self):
        r = self.client.get('/article/article-seo-conf/')
        self.assertContains(
            r, '<link rel="canonical" href="https://cnt-so.org/article/article-seo-conf/">')

    def test_feed_du_domaine_liens_absolus(self):
        r = self.client.get('/feed/', HTTP_HOST=self.HOST)
        self.assertEqual(r.status_code, 200)
        self.assertIn(f'https://{self.HOST}/article/article-seo-dom/', r.content.decode())


@override_settings(ALLOWED_HOSTS=['testserver', 'p5-dom.cnt-so.org'],
                   MAIN_SITE_BASE_URL='https://cnt-so.org')
class DomainFormsTest(TestCase):
    """Phase 5 domaines fédérations : formulaires et liens transactionnels."""

    HOST = 'p5-dom.cnt-so.org'

    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        self.site = _ensure_section_page(slug='p5-dom', name='P5 Dom', site_type='sectoral')
        self.site.custom_domain = self.HOST
        self.site.save(update_fields=['custom_domain'])

    @patch('hcaptcha.fields.hCaptchaField.validate')
    def test_inscription_newsletter_sur_le_domaine(self, _captcha):
        from content.models import Subscriber
        from django.core.cache import caches
        caches['limites'].clear()  # la limite par IP est partagée entre tests
        r = self.client.post('/newsletter/inscription/', {'email': 'fed@example.org'},
                             HTTP_HOST=self.HOST)
        self.assertEqual(r.status_code, 200)
        r = self.client.post('/newsletter/inscription/valider/',
                             {'email': 'fed@example.org', 'h-captcha-response': 'ok'},
                             HTTP_HOST=self.HOST)
        self.assertEqual(r.status_code, 200)
        sub = Subscriber.objects.get(email='fed@example.org')
        self.assertEqual(sub.site, self.site)

    def test_lien_confirmation_rebondit_vers_le_site_principal(self):
        # Le lien de confirmation généré sur le domaine (URL globale) doit
        # être renvoyé proprement vers le site principal, pas donner un 404.
        from content.models import Subscriber
        sub = Subscriber.objects.create(site=self.site, email='c@example.org')
        r = self.client.get(f'/newsletter/confirmer/{sub.token}/', HTTP_HOST=self.HOST)
        self.assertEqual(r.status_code, 301)
        self.assertEqual(r['Location'],
                         f'https://cnt-so.org/newsletter/confirmer/{sub.token}/')

    def test_contact_post_sur_le_domaine(self):
        # Le formulaire de contact du sous-site répond en POST sur le domaine
        # (pas de redirection qui perdrait les données)
        r = self.client.post('/contact/', {}, HTTP_HOST=self.HOST)
        self.assertNotIn(r.status_code, (301, 302, 404, 500))


class PromoteBodyImagesTest(TestCase):
    """Récupération des visuels : l'image du corps devient l'image « à la une ».

    Audit du 31/07/2026 : l'import WordPress n'a repris la vignette que pour
    les articles qui en déclaraient une côté WP. Les autres gardent leur visuel
    dans le corps (<img src="/media/…">), et les listes affichent un cadre vide.
    """

    def setUp(self):
        from wagtail.images.tests.utils import get_test_image_file
        from wagtail.images.models import Image

        self.site = _ensure_section_page(slug='poitiers', name='CNT-SO Poitiers')
        # Une image déjà connue de Wagtail, dont on réutilisera le fichier.
        self.image = Image.objects.create(title='Affiche', file=get_test_image_file())
        self.chemin = self.image.file.name          # ex. original_images/test.png

    def _appel(self, **opts):
        from django.core.management import call_command
        from io import StringIO
        out = StringIO()
        call_command('promote_body_images', stdout=out, **opts)
        return out.getvalue()

    def _article_avec_img(self, titre='Avec image', **kw):
        return make_article_page(
            section_slug='poitiers', title=titre,
            body=[('html', f'<p>Texte</p><img src="/media/{self.chemin}">')],
            **kw)

    def test_image_du_corps_promue_en_vignette(self):
        art = self._article_avec_img()
        self.assertIsNone(art.any_image_url)

        self._appel()

        art.refresh_from_db()
        self.assertTrue(art.featured_image_id)
        self.assertTrue(art.any_image_url)

    def test_l_article_reste_publie_et_sans_brouillon_en_attente(self):
        """La republication doit aligner la version en ligne et le brouillon,
        sinon la prochaine édition dans /cms/ effacerait la vignette."""
        art = self._article_avec_img()

        self._appel()

        art.refresh_from_db()
        self.assertTrue(art.live)
        self.assertFalse(art.has_unpublished_changes)

    def test_le_fichier_existant_est_reutilise_sans_doublon(self):
        from wagtail.images.models import Image
        self._article_avec_img()
        avant = Image.objects.count()

        self._appel()

        self.assertEqual(Image.objects.count(), avant,
                         "l'image existante doit être réutilisée, pas dupliquée")

    def test_dry_run_n_ecrit_rien(self):
        art = self._article_avec_img()

        sortie = self._appel(dry_run=True)

        art.refresh_from_db()
        self.assertFalse(art.featured_image_id)
        self.assertIn('DRY-RUN', sortie)

    def test_article_deja_pourvu_non_touche(self):
        art = self._article_avec_img()
        art.featured_image = self.image
        art.save()
        rev_avant = art.latest_revision_id

        self._appel()

        art.refresh_from_db()
        self.assertEqual(art.latest_revision_id, rev_avant,
                         "aucune révision ne doit être créée pour rien")

    def test_article_sans_image_ignore(self):
        art = make_article_page(section_slug='poitiers', title='Texte seul',
                                body=[('html', '<p>Aucun visuel ici</p>')])

        self._appel()

        art.refresh_from_db()
        self.assertFalse(art.featured_image_id)

    def test_fichier_absent_du_disque_ignore(self):
        art = make_article_page(
            section_slug='poitiers', title='Image fantome',
            body=[('html', '<img src="/media/original_images/inexistant-xyz.jpg">')])

        self._appel()

        art.refresh_from_db()
        self.assertFalse(art.featured_image_id)

    def test_filtre_par_syndicat(self):
        poitiers = self._article_avec_img(titre='Article Poitiers')
        autre = make_article_page(
            section_slug='auvergne', title='Article Auvergne',
            body=[('html', f'<img src="/media/{self.chemin}">')])

        self._appel(section='poitiers')

        poitiers.refresh_from_db()
        autre.refresh_from_db()
        self.assertTrue(poitiers.featured_image_id)
        self.assertFalse(autre.featured_image_id,
                         "les autres syndicats ne doivent pas être touchés")

    def test_page_avec_brouillon_en_attente_ignoree(self):
        """Republier une page qui a un brouillon en attente mettrait en ligne
        des modifications non validées : on la laisse tranquille."""
        art = self._article_avec_img(titre='Avec brouillon')
        art.title = 'Titre modifie non publie'
        art.save_revision()            # brouillon, non publié
        art.refresh_from_db()
        self.assertTrue(art.has_unpublished_changes)

        sortie = self._appel()

        art.refresh_from_db()
        self.assertFalse(art.featured_image_id)
        self.assertEqual(art.title, 'Avec brouillon', "la page ne doit pas être republiée")
        self.assertIn('brouillon en attente', sortie)


class SlugHeriteAdminTest(TestCase):
    """Côté rédaction : un syndicat dont le slug WordPress hérité diffère du
    slug Wagtail (Numérique « stnum », Éducation « fter ») ne doit pas se
    retrouver avec un espace de rédaction vide, ni produire des contenus
    invisibles côté public. Constaté à l'audit du 31/07/2026."""

    def setUp(self):
        self.site = _ensure_section_page(slug='numerique', name='CNT-SO Numérique')
        self.site.legacy_site_slug = 'stnum'
        self.site.save()

    def test_le_scoping_admin_voit_les_contenus_du_syndicat(self):
        from cms.site_context import scope_qs_slug
        from unittest.mock import MagicMock

        art = make_article_page(section_slug='numerique', title='Article numerique')
        requete = MagicMock()
        with patch('cms.site_context.get_current_site', return_value=self.site):
            visibles = scope_qs_slug(ArticlePage.objects.all(), requete)
        self.assertIn(art, visibles,
                      "le rédacteur doit voir les articles de son syndicat")

    def test_nouveau_contenu_recoit_le_slug_wagtail(self):
        """Un article créé sous la SectionPage doit porter « numerique » et non
        « stnum », sinon il est invisible sur le site public."""
        art = self.site.add_child(instance=ArticlePage(
            title='Nouvel article', slug='nouvel-article'))
        art.save()
        art.refresh_from_db()
        self.assertEqual(art.section_slug, 'numerique')

    def test_nouvelle_page_recoit_le_slug_wagtail(self):
        page = self.site.add_child(instance=ContentPage(
            title='Nouvelle page', slug='nouvelle-page'))
        page.save()
        page.refresh_from_db()
        self.assertEqual(page.section_slug, 'numerique')

    def test_le_groupe_provisionne_suit_le_slug_wagtail(self):
        """La prod a des groupes redacteur_numerique / redacteur_education :
        provisionner sur le slug hérité créerait des doublons."""
        from django.contrib.auth.models import Group
        from cms.provisioning import provision_section

        provision_section(self.site)
        self.assertTrue(Group.objects.filter(name='redacteur_numerique').exists())
        self.assertFalse(Group.objects.filter(name='redacteur_stnum').exists())

    def test_le_panneau_du_tableau_de_bord_compte_les_contenus(self):
        """Le panneau « Vous éditez le syndicat » affichait 0 article et
        0 page à un rédacteur qui en avait (constaté le 05/08/2026 sur le
        compte d'essai Numérique) : il filtrait sur le seul slug hérité."""
        from cms.wagtail_hooks import SiteDashboardPanel
        from unittest.mock import MagicMock

        make_article_page(section_slug='numerique', title='Article numerique')
        self.site.add_child(instance=ContentPage(
            title='Page numerique', slug='page-numerique')).save()

        requete = MagicMock()
        with patch('cms.wagtail_hooks.get_current_site', return_value=self.site):
            panneau = SiteDashboardPanel(requete)
            with patch('cms.wagtail_hooks.render_to_string') as rendu:
                panneau.render_html()
        stats = rendu.call_args[0][1]['stats']
        self.assertEqual(stats['articles'], 1)
        self.assertEqual(stats['pages'], 1)

    def test_le_tableau_des_syndicats_compte_les_articles(self):
        """Même bug côté chef, dans la vue « Syndicats »."""
        from cms.wagtail_hooks import ArticlePage as AP
        make_article_page(section_slug='numerique', title='Article numerique')
        self.assertEqual(
            AP.objects.filter(section_slug__in=self.site.slugs_contenu).count(), 1)

    def test_aucune_recopie_manuelle_des_deux_slugs(self):
        """Neuf fois le même bug depuis juillet, une fois par endroit où
        l'expression était recopiée. Elle vit maintenant dans
        SectionPage.slugs_contenu ; toute nouvelle recopie échoue ici."""
        import re
        from pathlib import Path

        racine = Path(__file__).resolve().parent.parent
        # Ensemble littéral à deux membres : `{x.slug, x.legacy_site_slug or …}`.
        # La virgule exclut les f-strings légitimes `{self.legacy_site_slug or …}`.
        motif = re.compile(r'\{[^{}]*,[^{}]*legacy_site_slug or[^{}]*\}')
        fautifs = []
        for chemin in list((racine / 'cms').rglob('*.py')) + \
                list((racine / 'content').rglob('*.py')):
            if 'migrations' in chemin.parts or chemin.name.startswith('tests'):
                continue
            for num, ligne in enumerate(
                    chemin.read_text().splitlines(), start=1):
                if motif.search(ligne) and '# source-unique' not in ligne:
                    fautifs.append(f'{chemin.relative_to(racine)}:{num}')
        self.assertEqual(
            fautifs, [],
            'Utiliser SectionPage.slugs_contenu plutôt que recopier '
            f'l\'expression : {fautifs}')

    def test_aucune_recopie_du_tri_ni_de_la_recherche_de_syndicat(self):
        """Le tri public vit dans `ArticlePage.objects…recents()`, la recherche
        d'un syndicat par ses deux slugs dans `SectionPage.par_slug`."""
        import re
        from pathlib import Path

        racine = Path(__file__).resolve().parent.parent
        motifs = {
            'recents()': re.compile(r"order_by\(\s*'-publication_date'"),
            'SectionPage.par_slug': re.compile(
                r'Q\((?:legacy_site_)?slug=[^)]*\)\s*\|\s*(?:models\.)?Q\((?:legacy_site_)?slug='),
        }
        fautifs = []
        for app in ('cms', 'content', 'cntso'):
            for chemin in (racine / app).rglob('*.py'):
                if 'migrations' in chemin.parts or chemin.name.startswith('tests'):
                    continue
                source = chemin.read_text()
                for remede, motif in motifs.items():
                    # Une seule définition légitime : celle de `par_slug`.
                    permis = int(remede == 'SectionPage.par_slug'
                                 and chemin == racine / 'cms' / 'models.py')
                    trouves = list(motif.finditer(source))
                    if len(trouves) > permis:
                        fautifs.append(f'{chemin.relative_to(racine)} → {remede}')
        self.assertEqual(fautifs, [])

    def test_par_slug_accepte_les_deux_slugs_et_refuse_le_vide(self):
        self.assertEqual(SectionPage.par_slug(self.site.slug).get(), self.site)
        self.assertEqual(
            SectionPage.par_slug(self.site.legacy_site_slug).get(), self.site)
        SectionPage.objects.filter(pk=self.site.pk).update(legacy_site_slug='')
        self.assertFalse(SectionPage.par_slug('').exists())


class CloisonnementEditionTest(TestCase):
    """Un rédacteur ne doit pas pouvoir ouvrir l'article d'un autre syndicat en
    tapant son URL. La liste le masquait déjà, mais le formulaire d'édition
    restait accessible en lecture (audit du 31/07/2026)."""

    MDP = 'test-cloisonnement'

    def setUp(self):
        from django.contrib.auth.models import User, Group

        self.mien = _ensure_section_page(slug='numerique', name='CNT-SO Numérique')
        self.mien.legacy_site_slug = 'stnum'
        self.mien.save()
        self.voisin = _ensure_section_page(slug='13', name='CNT-SO 13')

        self.a_moi = make_article_page(section_slug='numerique', title='Mon article')
        self.a_voisin = make_article_page(section_slug='13', title='Article du voisin')

        grp, _ = Group.objects.get_or_create(name='redacteur_numerique')
        self.user = User.objects.create_user('redac_num', 'r@n.fr', self.MDP)
        self.user.groups.set([grp])
        self.client.login(username='redac_num', password=self.MDP)

    def _edit(self, article):
        return self.client.get(
            f'/cms/snippets/cms/articlepage/edit/{article.pk}/', follow=False)

    def test_edition_de_son_propre_article_autorisee(self):
        self.assertEqual(self._edit(self.a_moi).status_code, 200)

    def test_edition_d_un_article_d_un_autre_syndicat_refusee(self):
        self.assertEqual(self._edit(self.a_voisin).status_code, 404)

    def test_le_chef_garde_l_acces_a_tout(self):
        from django.contrib.auth.models import Group
        chef, _ = Group.objects.get_or_create(name='redacteur_en_chef')
        self.user.groups.add(chef)
        self.assertEqual(self._edit(self.a_voisin).status_code, 200)


class CreationArticleDepuisCmsTest(TestCase):
    """Créer un article depuis /cms/ échouait en erreur 500.

    ArticlePage et ContentPage sont des pages Wagtail éditées via des
    SnippetViewSet : à la création, form.save() faisait un INSERT direct sans
    renseigner les champs d'arbre, et la base refusait l'enregistrement
    (« NOT NULL constraint failed: wagtailcore_page.depth »). Aucun rédacteur
    ne pouvait publier un article. Découvert à l'audit du 01/08/2026 en
    déroulant le parcours réel — les tests existants n'ouvraient que le
    formulaire, sans jamais le soumettre.
    """

    MDP = 'creation-test'

    def setUp(self):
        from django.contrib.auth.models import User, Group

        self.section = _ensure_section_page(slug='numerique', name='CNT-SO Numérique')
        grp, _ = Group.objects.get_or_create(name='redacteur_numerique')
        self.redacteur = User.objects.create_user('redac_creation', 'r@c.fr', self.MDP)
        self.redacteur.groups.set([grp])
        from content.tests import make_cms_category
        self.categorie = make_cms_category(name='Numérique', slug='cat-numerique',
                                           section_slug='numerique')

    def _creer(self, titre):
        self.client.login(username='redac_creation', password=self.MDP)
        return self.client.post('/cms/snippets/cms/articlepage/add/', {
            'title': titre,
            'body-count': '0',
            'section_slug': 'numerique',
            # Obligatoire depuis le 17/08/2026 : un article sans catégorie
            # n'apparaît dans aucune rubrique et devient introuvable.
            'cms_categories': [self.categorie.pk],
            'action-publish': 'action-publish',
        })

    def test_un_redacteur_peut_creer_et_publier_un_article(self):
        r = self._creer('Article créé depuis le CMS')

        self.assertEqual(r.status_code, 302, "la création doit aboutir, pas rejouer le formulaire")
        art = ArticlePage.objects.filter(title='Article créé depuis le CMS').first()
        self.assertIsNotNone(art, "l'article doit exister en base")
        self.assertTrue(art.live, "l'article doit être publié")

    def test_l_article_est_place_dans_l_arbre_sous_son_syndicat(self):
        self._creer('Article bien placé')
        art = ArticlePage.objects.filter(title='Article bien placé').first()

        self.assertIsNotNone(art)
        self.assertTrue(art.depth, "les champs d'arbre doivent être renseignés")
        self.assertEqual(art.get_parent().pk, self.section.pk)
        self.assertEqual(art.section_slug, 'numerique')

    def test_l_article_cree_est_visible_sur_le_site_public(self):
        self._creer('Article visible en ligne')
        art = ArticlePage.objects.filter(title='Article visible en ligne').first()
        self.assertIsNotNone(art)

        self.client.logout()
        r = self.client.get(f'/numerique/article/{art.slug}/')
        self.assertEqual(r.status_code, 200)


class UrlDeSectionResolvableTest(TestCase):
    """`SectionSlugConverter` (content/urls.py) n'accepte que `slug=`, jamais
    `legacy_site_slug`. `get_absolute_url()` émettait pourtant le slug hérité :
    l'adresse d'Éducation était `/fter/`, qui répond 404 — et elle était
    publiée jusque dans le sitemap (constaté en production le 05/08/2026).

    Dixième et dernière occurrence de la famille `legacy_site_slug`, celle-ci
    dans le générateur d'URL lui-même.
    """

    def setUp(self):
        self.site = _ensure_section_page(slug='education', name='CNT-SO Éducation')
        self.site.legacy_site_slug = 'fter'
        self.site.save()

    def test_l_adresse_de_la_section_porte_le_slug_wagtail(self):
        url = self.site.get_absolute_url()
        self.assertEqual(url, '/education/')
        self.assertNotIn('fter', url)

    def test_l_adresse_de_la_section_repond(self):
        r = self.client.get(self.site.get_absolute_url())
        self.assertEqual(r.status_code, 200,
                         f"{self.site.get_absolute_url()} ne répond pas")

    def test_le_slug_herite_ne_repond_pas(self):
        """Contrôle du diagnostic : c'est bien le convertisseur qui refuse."""
        self.assertEqual(self.client.get('/fter/').status_code, 404)

    def test_rejoindre_porte_aussi_le_slug_wagtail(self):
        self.assertNotIn('fter', self.site.get_rejoindre_url())

    def test_toute_section_produit_une_adresse_qui_repond(self):
        """Balayage : aucune section ne doit générer d'adresse morte."""
        from cms.models import SectionPage
        for section in SectionPage.objects.filter(live=True, custom_domain=''):
            with self.subTest(section=section.slug):
                url = section.get_absolute_url()
                if not url.startswith('/'):
                    continue    # site autonome hébergé ailleurs
                self.assertNotEqual(
                    self.client.get(url).status_code, 404,
                    f"{section.title} : {url} est une adresse morte")


class ContenuConfederalSurUnDomaineTest(TestCase):
    """Le contenu du site confédéral s'affiche aussi sur les domaines de
    fédération : un article conf mis au carrousel d'un sous-site, ou
    l'étiquette d'une catégorie conf portée par un article de sous-site
    (31 articles en production). Son adresse était relative — le navigateur
    la résolvait alors contre l'hôte du sous-site, donc un 404. Sept liens
    morts relevés au crawl des 286 liens internes, le 05/08/2026."""

    def setUp(self):
        from django.conf import settings
        self.base = settings.MAIN_SITE_BASE_URL

    def test_l_article_confederal_porte_l_hote_du_site_principal(self):
        art = make_article_page(section_slug='principal', title='Conf',
                                slug='art-conf')
        self.assertEqual(art.get_absolute_url(),
                         f'{self.base}/article/art-conf/')

    def test_la_categorie_confederale_porte_l_hote_du_site_principal(self):
        cat = make_cms_category(name='Luttes', slug='luttes-conf',
                                section_slug='principal')
        self.assertEqual(cat.get_absolute_url(),
                         f'{self.base}/categorie/luttes-conf/')

    def test_le_contenu_de_sous_site_n_est_pas_affecte(self):
        """Contrôle : la règle ne touche que le principal."""
        site = _ensure_section_page(slug='sous-site-x', name='Sous-site X')
        art = make_article_page(section_slug='sous-site-x', title='Local',
                                slug='art-local')
        self.assertNotIn(self.base, art.get_absolute_url())

    def test_aucune_adresse_confederale_ne_reste_relative(self):
        """Balayage : tout contenu du principal doit porter son hôte."""
        from cms.models import ArticlePage, CmsCategory
        make_article_page(section_slug='principal', title='A', slug='balayage-a')
        make_cms_category(name='B', slug='balayage-b', section_slug='principal')
        for modele in (ArticlePage.objects.filter(section_slug='principal'),
                       CmsCategory.objects.filter(section_slug='principal')):
            for obj in modele:
                with self.subTest(obj=str(obj)[:30]):
                    self.assertTrue(
                        obj.get_absolute_url().startswith('http'),
                        f'{obj} : adresse relative, elle viserait le mauvais '
                        f'hôte sur un domaine de fédération')


class EtiquetageCategoriesTest(TestCase):
    """STUCS était le seul syndicat dont AUCUN article ne portait de catégorie
    locale : ses 31 articles portent des catégories confédérales — ce qui est
    voulu, c'est ce qui les fait paraître sur le site national — et ses
    8 catégories propres étaient vides, d'où 7 entrées de menu vers du vide
    (audit du 05/08/2026).

    La règle qui compte : on AJOUTE l'étiquette locale, on ne retire jamais la
    confédérale.
    """

    def _lancer(self, **kw):
        from django.core.management import call_command
        from io import StringIO
        from unittest.mock import patch
        # La table de production est indexée par pk : on la rejoue sur
        # l'article de test plutôt que de forger un pk (l'arbre Wagtail
        # l'interdit).
        table = {self.art.pk: ('greve', 'Grève 6MIC')}
        with patch('cms.management.commands.fix_etiquetage_categories'
                   '.ETIQUETTES_STUCS', table):
            call_command('fix_etiquetage_categories', stdout=StringIO(), **kw)

    def setUp(self):
        _ensure_section_page(slug='stucs', name='CNT-SO STUCS')
        self.conf = make_cms_category(name='Culture', slug='culture-conf',
                                      section_slug='principal')
        self.greve = make_cms_category(name='Grève', slug='greve',
                                       section_slug='stucs')
        self.art = make_article_page(section_slug='stucs', title='Grève 6MIC',
                                     slug='greve-6mic')
        # ParentalManyToManyField : sans save(), add() ne persiste rien.
        self.art.cms_categories.add(self.conf)
        self.art.save()

    def test_l_etiquette_locale_est_ajoutee(self):
        self._lancer()
        slugs = {c.slug for c in ArticlePage.objects.get(pk=self.art.pk).cms_categories.all()}
        self.assertIn('greve', slugs)

    def test_la_categorie_confederale_est_conservee(self):
        """Sans elle, l'article disparaîtrait des rubriques du site national."""
        self._lancer()
        slugs = {c.slug for c in ArticlePage.objects.get(pk=self.art.pk).cms_categories.all()}
        self.assertIn('culture-conf', slugs)

    def test_la_commande_est_idempotente(self):
        self._lancer()
        self._lancer()
        cats = ArticlePage.objects.get(pk=self.art.pk).cms_categories.all()
        self.assertEqual(cats.filter(slug='greve').count(), 1)

    def test_une_categorie_absente_n_arrete_pas_la_commande(self):
        self.greve.delete()
        self._lancer()   # ne doit pas lever
        self.assertTrue(ArticlePage.objects.filter(pk=self.art.pk).exists())


class RepointageMenuVersCategoriePleineTest(TestCase):
    """Le 13 a des doublons créés à l'import : le menu vise une catégorie vide
    alors que la vraie, remplie, est juste à côté."""

    def _lancer(self):
        from django.core.management import call_command
        from io import StringIO
        call_command('fix_etiquetage_categories', stdout=StringIO())

    def setUp(self):
        from content.models import MenuItem
        self.site = _ensure_section_page(slug='13', name='CNT-SO 13')
        self.vide = make_cms_category(name='Transports', slug='transports',
                                      section_slug='13')
        self.pleine = make_cms_category(name='Luttes transports',
                                        slug='actualites-luttes-transports',
                                        section_slug='13')
        art = make_article_page(section_slug='13', title='Grève bus', slug='greve-bus')
        art.cms_categories.add(self.pleine)
        art.save()
        self.item = MenuItem.objects.create(site=self.site, menu='main',
                                            title='Transports',
                                            link_type='category',
                                            category=self.vide)

    def test_le_menu_vise_la_categorie_remplie(self):
        self._lancer()
        self.item.refresh_from_db()
        self.assertEqual(self.item.category_id, self.pleine.pk)

    def test_on_ne_repointe_pas_vers_une_categorie_elle_aussi_vide(self):
        """Le filet : repointer vers un autre vide ne réparerait rien."""
        from cms.models import ArticlePage
        ArticlePage.objects.filter(section_slug='13').delete()
        self._lancer()
        self.item.refresh_from_db()
        self.assertEqual(self.item.category_id, self.vide.pk,
                         "repointé vers une catégorie vide")


class AjoutMenuCategorieTest(TestCase):
    """Le pendant de `fix_menus_morts` : une catégorie remplie que le menu ne
    dessert pas. « Travailleur-euses de la terre » portait les deux numéros des
    *Croquants* sans qu'aucun lien de navigation n'y mène — on n'y arrivait
    qu'en cliquant l'étiquette sous un des deux articles (constat du
    15/08/2026, signalé par Arnaud)."""

    def _lancer(self, **kw):
        from django.core.management import call_command
        from io import StringIO
        from unittest.mock import patch
        table = [{'site': 'principal', 'rubrique': 'Syndicats',
                  'categorie': 'terre', 'libelle': 'Travailleurs de la Terre',
                  'ordre': 13}]
        sortie = StringIO()
        with patch('cms.management.commands.ajoute_menu_categorie.ENTREES', table):
            call_command('ajoute_menu_categorie', stdout=sortie, **kw)
        return sortie.getvalue()

    def setUp(self):
        from content.models import MenuItem
        self.site = _ensure_section_page(slug='principal', name='CNT-SO')
        self.cat = make_cms_category(name='Terre', slug='terre',
                                     section_slug='principal')
        art = make_article_page(section_slug='principal', title='Les croquants',
                                slug='les-croquants')
        art.cms_categories.add(self.cat)
        art.save()
        self.rubrique = MenuItem.objects.create(
            site=self.site, menu='main', title='Syndicats',
            link_type='url', url='#')

    def _entrees(self):
        from content.models import MenuItem
        return MenuItem.objects.filter(parent=self.rubrique, category=self.cat)

    def test_l_entree_est_creee_sous_la_rubrique(self):
        self._lancer()
        item = self._entrees().get()
        self.assertEqual(item.title, 'Travailleurs de la Terre')
        self.assertEqual(item.link_type, 'category')
        self.assertEqual(item.menu, 'main')

    def test_le_lien_mene_bien_a_la_categorie(self):
        """Un 'category' sans cible retombe sur '#' : c'est le bug d'origine."""
        self._lancer()
        item = self._entrees().get()
        self.assertEqual(item.get_url(), self.cat.get_absolute_url())
        self.assertFalse(item.est_impasse)

    def test_la_commande_est_idempotente(self):
        self._lancer()
        self._lancer()
        self.assertEqual(self._entrees().count(), 1)

    def test_dry_run_n_ecrit_rien(self):
        self._lancer(dry_run=True)
        self.assertFalse(self._entrees().exists())

    def test_la_place_deja_prise_ne_bouscule_personne(self):
        """L'ordre demandé est un souhait, pas une réquisition."""
        from content.models import MenuItem
        voisin = MenuItem.objects.create(site=self.site, menu='main',
                                         parent=self.rubrique, title='Commerce',
                                         link_type='url', url='/x/', order=13)
        self._lancer()
        voisin.refresh_from_db()
        self.assertEqual(voisin.order, 13)
        self.assertGreater(self._entrees().get().order, 13)

    def test_une_rubrique_absente_n_arrete_pas_la_commande(self):
        self.rubrique.delete()
        sortie = self._lancer()      # ne doit pas lever
        self.assertIn('ignoré', sortie)

    def test_plusieurs_noms_de_rubrique_acceptes(self):
        """La rubrique s'appelle « Secteurs » en production et « Syndicats » en
        base de développement : le premier `--dry-run` en prod n'a rien trouvé
        et n'a rien créé. On accepte donc une liste de noms."""
        from content.models import MenuItem
        from django.core.management import call_command
        from io import StringIO
        from unittest.mock import patch
        self.rubrique.title = 'Secteurs'
        self.rubrique.save()
        table = [{'site': 'principal', 'rubrique': ('Secteurs', 'Syndicats'),
                  'categorie': 'terre', 'libelle': 'Terre', 'ordre': 1}]
        with patch('cms.management.commands.ajoute_menu_categorie.ENTREES', table):
            call_command('ajoute_menu_categorie', stdout=StringIO())
        self.assertEqual(self._entrees().count(), 1)

    def test_la_rubrique_de_secteurs_reste_celle_de_la_production(self):
        """Verrou : si quelqu'un réduit RUBRIQUE_SECTEURS au seul nom de dev,
        la commande redeviendra sans effet en production — en silence, puisque
        « rubrique absente » est un avertissement, pas une erreur."""
        from cms.management.commands.ajoute_menu_categorie import RUBRIQUE_SECTEURS
        self.assertEqual(RUBRIQUE_SECTEURS[0], 'Secteurs')

    def test_la_table_reelle_ne_vise_pas_deux_fois_la_meme_categorie(self):
        """Les tests ci-dessus tournent sur une table forgée : celui-ci regarde
        celle qui sera jouée en production. Deux lignes vers la même catégorie
        passeraient l'idempotence de la commande (elle compare à la base, pas à
        la table) et poseraient deux entrées identiques au menu."""
        from cms.management.commands.ajoute_menu_categorie import ENTREES
        cibles = [(e['site'], e['rubrique'], e['categorie']) for e in ENTREES]
        self.assertEqual(len(cibles), len(set(cibles)), 'doublon dans ENTREES')
        for e in ENTREES:
            with self.subTest(cat=e['categorie']):
                self.assertTrue(e['libelle'].strip(), 'libellé vide')

    def test_une_categorie_vide_est_signalee(self):
        """Créer un menu vers du vide, c'est ce que l'audit a passé un mois à
        défaire : la commande le fait quand même, mais le dit."""
        ArticlePage.objects.filter(section_slug='principal').delete()
        self.assertIn('vide', self._lancer())


class SuppressionDoublonVideTest(TestCase):
    """« Syndicat national des transports et de l'aménagement du territoire »
    est un doublon vide de « Transport – Logistique » (confirmé par Arnaud le
    15/08/2026).

    Le point sensible : `MenuItem.category` est en `on_delete=SET_NULL` et
    `cms_categories` est un M2M. Rien dans Django n'empêche de supprimer une
    catégorie encore utilisée — elle viderait des liens en silence. D'où trois
    refus explicites."""

    def _lancer(self, **kw):
        from django.core.management import call_command
        from io import StringIO
        from unittest.mock import patch
        table = [{'site': 'principal', 'categorie': 'doublon',
                  'doublon_de': 'Transport'}]
        sortie = StringIO()
        cmd = 'cms.management.commands.ajoute_menu_categorie'
        with patch(f'{cmd}.DOUBLONS', table), patch(f'{cmd}.ENTREES', []):
            call_command('ajoute_menu_categorie', stdout=sortie, **kw)
        return sortie.getvalue()

    def setUp(self):
        self.site = _ensure_section_page(slug='principal', name='CNT-SO')
        self.cat = make_cms_category(name='Doublon', slug='doublon',
                                     section_slug='principal')

    def _existe(self):
        return CmsCategory.objects.filter(pk=self.cat.pk).exists()

    def test_le_doublon_inerte_est_supprime(self):
        self._lancer()
        self.assertFalse(self._existe())

    def test_dry_run_ne_supprime_rien(self):
        self._lancer(dry_run=True)
        self.assertTrue(self._existe())

    def test_refus_si_un_article_y_est_range(self):
        """Même un brouillon : `live()` ne suffirait pas comme critère."""
        art = make_article_page(section_slug='principal', title='A', slug='a-doublon')
        art.cms_categories.add(self.cat)
        art.save()
        art.unpublish()
        self.assertIn('pas inerte', self._lancer())
        self.assertTrue(self._existe())

    def test_refus_si_une_entree_de_menu_la_vise(self):
        """SET_NULL : la suppression ne lèverait pas, elle créerait une impasse."""
        from content.models import MenuItem
        MenuItem.objects.create(site=self.site, menu='main', title='X',
                                link_type='category', category=self.cat)
        self.assertIn('pas inerte', self._lancer())
        self.assertTrue(self._existe())

    def test_refus_si_elle_a_une_sous_categorie(self):
        enfant = make_cms_category(name='Fille', slug='fille-doublon',
                                   section_slug='principal')
        enfant.parent = self.cat
        enfant.save()
        self.assertIn('pas inerte', self._lancer())
        self.assertTrue(self._existe())

    def test_la_commande_est_idempotente(self):
        self._lancer()
        self.assertIn('déjà supprimée', self._lancer())


class LibelleCategorieAvecParentTest(TestCase):
    """L'import WordPress a gardé la hiérarchie dans `parent` mais pas dans le
    nom : le 13 a 20 catégories pour 4 libellés — sept « Revendiquons ! », six
    « Vos droits », cinq « Actualités - luttes », deux « Se syndiquer » —
    chacune sous un secteur différent, avec ses propres articles. La liste à
    cocher du formulaire d'article n'affichait que le nom : indiscernables
    (signalé par Arnaud le 05/08/2026)."""

    def setUp(self):
        self.site = _ensure_section_page(slug='13', name='CNT-SO 13')
        self.btp = make_cms_category(name='BTP', slug='btp', section_slug='13')
        self.nettoyage = make_cms_category(name='Nettoyage', slug='nettoyage',
                                           section_slug='13')

    def _sous(self, parent, nom, slug):
        cat = make_cms_category(name=nom, slug=slug, section_slug='13')
        cat.parent = parent
        cat.save()
        return cat

    def test_le_parent_apparait_dans_le_libelle(self):
        a = self._sous(self.btp, 'Revendiquons !', 'revendiquons')
        b = self._sous(self.nettoyage, 'Revendiquons !', 'revendiquons-nettoyage')
        self.assertEqual(str(a), 'BTP › Revendiquons !')
        self.assertEqual(str(b), 'Nettoyage › Revendiquons !')
        self.assertNotEqual(str(a), str(b),
                            'deux catégories distinctes restent indiscernables')

    def test_une_categorie_sans_parent_garde_son_nom(self):
        self.assertEqual(str(self.btp), 'BTP')

    def test_un_parent_de_meme_nom_ne_begaie_pas(self):
        """L'import a laissé des cas où le parent porte le même nom."""
        c = self._sous(self.btp, 'BTP', 'btp-bis')
        self.assertEqual(str(c), 'BTP')

    def test_les_gabarits_publics_ne_dependent_pas_de_str(self):
        """Le préfixe doit rester confiné au back-office : les pages publiques
        affichent `.name`."""
        from pathlib import Path
        import re
        racine = Path(__file__).resolve().parent.parent / 'templates'
        motif = re.compile(r'{{\s*(category|cat|categorie)\s*}}')
        fautifs = [str(p.relative_to(racine)) for p in racine.rglob('*.html')
                   if motif.search(p.read_text())]
        self.assertEqual(fautifs, [], f'gabarits affichant str(catégorie) : {fautifs}')

    def test_la_liste_a_cocher_ne_part_pas_en_n_plus_un(self):
        """Une requête par catégorie ferait 62 requêtes rien que pour le 13."""
        from django.test.utils import CaptureQueriesContext
        from django.db import connection
        from cms.models import CmsCategory

        for i in range(12):
            self._sous(self.btp, f'Rubrique {i}', f'rubrique-{i}')
        qs = (CmsCategory.objects.filter(section_slug='13')
              .select_related('parent').order_by('parent__name', 'name'))
        with CaptureQueriesContext(connection) as ctx:
            libelles = [str(c) for c in qs]
        self.assertEqual(len(ctx.captured_queries), 1,
                         f'{len(ctx.captured_queries)} requêtes pour '
                         f'{len(libelles)} catégories')


class CategoriesBorneesAuSyndicatTest(TestCase):
    """Le filtre des catégories ne s'appliquait qu'avec un syndicat
    sélectionné. Un superuser sans sélection voyait les 219 catégories des
    douze sections — « Non classé » six fois, « Nettoyage » trois fois : le
    même nom dans des syndicats différents (signalé par Arnaud le
    05/08/2026)."""

    def setUp(self):
        from django.contrib.auth import get_user_model
        self.treize = _ensure_section_page(slug='13', name='CNT-SO 13')
        self.conf = _ensure_section_page(slug='principal', name='Confédération')
        self.cat_13 = make_cms_category(name='Nettoyage', slug='nettoyage-13',
                                        section_slug='13')
        self.cat_conf = make_cms_category(name='Nettoyage', slug='nettoyage-conf',
                                          section_slug='principal')
        self.U = get_user_model()

    def _borner(self, current, section_slug=''):
        """Rejoue le bornage sur un formulaire minimal."""
        from django import forms as dj
        from cms.models import CmsCategory
        from cms.wagtail_hooks import _make_scoped_article_page_view

        class Faux:
            pass

        instance = Faux()
        instance.section_slug = section_slug

        class FauxForm:
            pass

        form = FauxForm()
        form.instance = instance
        form.fields = {'cms_categories': dj.ModelMultipleChoiceField(
            queryset=CmsCategory.objects.none())}
        vue = _make_scoped_article_page_view(object)
        vue._borner_categories(form, current)
        return form.fields['cms_categories']

    def test_avec_un_syndicat_selectionne_seules_ses_categories(self):
        champ = self._borner(self.treize)
        slugs = {c.slug for c in champ.queryset}
        self.assertEqual(slugs, {'nettoyage-13'})

    def test_sans_selection_on_se_rabat_sur_la_section_de_l_article(self):
        """Un superuser qui édite un article du 13 ne doit pas voir les 219."""
        champ = self._borner(None, section_slug='13')
        slugs = {c.slug for c in champ.queryset}
        self.assertEqual(slugs, {'nettoyage-13'})

    def test_section_inconnue_les_homonymes_sont_distingues(self):
        """Création par un superuser sans rien choisir : on n'ampute pas son
        choix, mais « Nettoyage » ne doit pas apparaître deux fois à
        l'identique."""
        champ = self._borner(None, section_slug='')
        libelles = [champ.label_from_instance(c) for c in champ.queryset]
        # Le provisionnement d'une section crée ses propres catégories : on ne
        # fige pas un total, on vérifie que les homonymes se distinguent.
        nettoyages = [l for l in libelles if l.endswith('Nettoyage')]
        self.assertEqual(len(nettoyages), 2, f'trouvé : {nettoyages}')
        self.assertEqual(len(set(nettoyages)), 2,
                         f'homonymes indiscernables : {nettoyages}')
        self.assertTrue(any(l.startswith('[13]') for l in nettoyages))

    def test_le_bornage_ne_part_pas_en_n_plus_un(self):
        from django.test.utils import CaptureQueriesContext
        from django.db import connection
        for i in range(10):
            c = make_cms_category(name=f'Sous {i}', slug=f'sous-{i}',
                                  section_slug='13')
            c.parent = self.cat_13
            c.save()
        from cms.models import CmsCategory
        n_cat = CmsCategory.objects.filter(section_slug='13').count()
        # La fenêtre doit couvrir le bornage LUI-MÊME : le groupement évalue
        # le queryset dès la construction des choix, et mesurer après ne
        # capturait plus rien (0 requête — le test passait pour rien).
        with CaptureQueriesContext(connection) as ctx:
            champ = self._borner(self.treize)
            [str(c) for c in champ.queryset]
        self.assertLess(
            len(ctx.captured_queries), n_cat,
            f'{len(ctx.captured_queries)} requêtes pour {n_cat} catégories : '
            f'une par catégorie, le select_related ne joue plus')
        self.assertLessEqual(len(ctx.captured_queries), 3,
                             f'{len(ctx.captured_queries)} requêtes')


class OrdreHierarchiqueCategoriesTest(TestCase):
    """Trier sur `parent__name` seul reléguait les catégories sans parent tout
    en bas : le 13 affichait ses 40 « Parent › Enfant », puis ses 22 parents
    isolés — « Vos droits » apparaissait donc en bas ET quatre fois plus haut
    sous ses enfants (constaté par Arnaud le 05/08/2026 avec le compte
    essai-13)."""

    def setUp(self):
        _ensure_section_page(slug='13', name='CNT-SO 13')
        self.btp = make_cms_category(name='BTP', slug='btp', section_slug='13')
        self.zebre = make_cms_category(name='Zèbre', slug='zebre', section_slug='13')
        for nom, slug in (('Vos droits', 'vd-btp'), ('Actualités', 'act-btp')):
            c = make_cms_category(name=nom, slug=slug, section_slug='13')
            c.parent = self.btp
            c.save()

    def _ordre(self):
        from django.db.models.functions import Coalesce
        from cms.models import CmsCategory
        from django.db.models import F
        qs = (CmsCategory.objects.filter(section_slug='13')
              .select_related('parent')
              .annotate(_groupe=Coalesce('parent__name', 'name'))
              .order_by('_groupe', F('parent__name').asc(nulls_first=True), 'name'))
        return [str(c) for c in qs]

    def test_le_parent_precede_immediatement_ses_enfants(self):
        ordre = self._ordre()
        i = ordre.index('BTP')
        self.assertEqual(ordre[i + 1], 'BTP › Actualités')
        self.assertEqual(ordre[i + 2], 'BTP › Vos droits')

    def test_les_groupes_ne_sont_pas_entremeles(self):
        """« Zèbre », sans parent, ne doit pas s'intercaler dans le groupe BTP."""
        ordre = self._ordre()
        indices = [i for i, l in enumerate(ordre) if l.startswith('BTP')]
        self.assertEqual(indices, list(range(min(indices), max(indices) + 1)),
                         f'groupe BTP entrecoupé : {ordre}')


class RenduGroupeCategoriesTest(TestCase):
    """Preuve par le HTML servi : le formulaire de création d'article doit
    présenter les catégories groupées par parent, pas en liste plate.

    Un test sur l'itérateur seul ne prouverait rien — c'est Wagtail qui rend
    le champ, et rien ne garantissait qu'il honore les groupes de Django.
    """

    MDP = 'test-rendu-groupes'

    def setUp(self):
        from django.contrib.auth.models import User, Group
        from cms.provisioning import provision_section

        self.site = _ensure_section_page(slug='13', name='CNT-SO 13')
        provision_section(self.site)
        self.btp = make_cms_category(name='BTP', slug='btp', section_slug='13')
        for nom, slug in (('Vos droits', 'vd-btp'), ('Revendiquons !', 'rev-btp')):
            c = make_cms_category(name=nom, slug=slug, section_slug='13')
            c.parent = self.btp
            c.save()

        grp = Group.objects.get(name='redacteur_13')
        self.user = User.objects.create_user('redac13', 'r@13.fr', self.MDP)
        self.user.groups.set([grp])
        self.client.login(username='redac13', password=self.MDP)

    def test_le_formulaire_presente_des_groupes(self):
        r = self.client.get('/cms/snippets/cms/articlepage/add/')
        self.assertEqual(r.status_code, 200)
        html = r.content.decode()
        # L'en-tête de groupe est rendu hors <label> : c'est ce qui distingue
        # une liste groupée d'une liste plate.
        self.assertIn('BTP', html)
        self.assertRegex(html, r'BTP\s*</?\w',
                         "aucun en-tête de groupe : la liste est restée plate")

    def test_les_etiquettes_ne_begaient_pas_dans_un_groupe(self):
        """Sous l'en-tête « BTP », l'étiquette doit être « Vos droits », pas
        « BTP › Vos droits »."""
        html = self.client.get('/cms/snippets/cms/articlepage/add/').content.decode()
        self.assertNotIn('BTP › Vos droits', html)
        self.assertIn('Vos droits', html)

    def test_le_balisage_attendu_par_le_css_est_bien_la(self):
        """Le CSS vise `#id_cms_categories > div > label:not([for])` pour les
        en-têtes. Si Wagtail change ce balisage, la mise en page redevient une
        liste plate sans que rien ne le signale — d'où ce verrou."""
        import re
        html = self.client.get('/cms/snippets/cms/articlepage/add/').content.decode()
        i = html.find('id="id_cms_categories"')
        self.assertGreater(i, 0, 'conteneur #id_cms_categories absent')
        bloc = html[i:i + 2500]
        # Un en-tête de groupe : un <label> SANS attribut for.
        self.assertRegex(bloc, r'<div>\s*<label>[^<]+</label>',
                         "aucun en-tête de groupe dans le balisage servi")
        # Et les cases, elles, ont bien un for=.
        self.assertRegex(bloc, r'<label for="id_cms_categories_\d+_\d+">')

    def test_aucune_categorie_d_un_autre_syndicat(self):
        autre = _ensure_section_page(slug='auvergne', name='CNT-SO Auvergne')
        make_cms_category(name='Secret auvergnat', slug='secret-auvergne',
                          section_slug='auvergne')
        html = self.client.get('/cms/snippets/cms/articlepage/add/').content.decode()
        self.assertNotIn('Secret auvergnat', html)


class FiltreParCategorieTest(TestCase):
    """La liste des articles n'offrait aucun filtre par catégorie. Ajouté à la
    demande d'Arnaud le 05/08/2026 — et borné au syndicat, sinon il
    proposerait les 219 catégories des douze sections."""

    MDP = 'test-filtre-cat'

    def setUp(self):
        from django.contrib.auth.models import User, Group
        from cms.provisioning import provision_section

        self.site = _ensure_section_page(slug='13', name='CNT-SO 13')
        provision_section(self.site)
        _ensure_section_page(slug='auvergne', name='CNT-SO Auvergne')
        self.luttes = make_cms_category(name='Luttes', slug='luttes-13',
                                        section_slug='13')
        make_cms_category(name='Secret auvergnat', slug='secret-av',
                          section_slug='auvergne')

        self.avec = make_article_page(section_slug='13', title='Avec catégorie',
                                      slug='avec-cat')
        self.avec.cms_categories.add(self.luttes)
        self.avec.save()
        self.sans = make_article_page(section_slug='13', title='Sans catégorie',
                                      slug='sans-cat')

        grp = Group.objects.get(name='redacteur_13')
        u = User.objects.create_user('r13f', 'a@b.fr', self.MDP)
        u.groups.set([grp])
        self.client.login(username='r13f', password=self.MDP)

    def test_le_filtre_est_propose(self):
        html = self.client.get('/cms/snippets/cms/articlepage/').content.decode()
        self.assertIn('cms_categories', html)

    def test_filtrer_ne_retient_que_les_articles_de_la_categorie(self):
        r = self.client.get('/cms/snippets/cms/articlepage/',
                            {'cms_categories': self.luttes.pk})
        html = r.content.decode()
        self.assertIn('Avec catégorie', html)
        self.assertNotIn('Sans catégorie', html)

    def test_le_filtre_ne_propose_pas_les_categories_des_autres(self):
        html = self.client.get('/cms/snippets/cms/articlepage/').content.decode()
        self.assertNotIn('Secret auvergnat', html)


class BoutonVoirLeSiteTest(TestCase):
    """Aucun renvoi vers le site public depuis le CMS (demande d'Arnaud,
    05/08/2026). Placé dans la barre du haut, à côté du sélecteur de syndicat,
    plutôt que dans la barre latérale où Arnaud ne l'a pas trouvé.

    L'URL suit le syndicat : un rédacteur du 13 arrive sur 13.cnt-so.org.
    """

    MDP = 'test-voir-site'

    def setUp(self):
        from django.contrib.auth.models import User, Group
        from cms.provisioning import provision_section
        self.site = _ensure_section_page(slug='13', name='CNT-SO 13')
        provision_section(self.site)
        grp = Group.objects.get(name='redacteur_13')
        self.user = User.objects.create_user('r13v', 'a@b.fr', self.MDP)
        self.user.groups.set([grp])
        self.client.login(username='r13v', password=self.MDP)

    def _barre(self):
        return self.client.get('/cms/current-site-fragment/').content.decode()

    @staticmethod
    def _href_du_lien(html):
        import re
        m = re.search(r'<a href="([^"]*)"[^>]*>\s*🌐 Voir le site', html)
        return m.group(1) if m else None

    def test_le_lien_est_dans_la_barre_du_haut(self):
        self.assertIn('Voir le site', self._barre())

    def test_l_url_suit_le_syndicat(self):
        html = self._barre()
        href = self._href_du_lien(html)
        self.assertIsNotNone(href, f'lien introuvable dans : {html[:300]}')
        self.assertEqual(href, self.site.get_absolute_url())

    def test_le_lien_s_ouvre_dans_un_nouvel_onglet(self):
        html = self._barre()
        i = html.find('Voir le site')
        bloc = html[max(0, i - 320):i]
        self.assertIn('target="_blank"', bloc)
        self.assertIn('rel="noopener"', bloc)

    def test_sur_un_domaine_autonome_l_url_est_celle_du_domaine(self):
        self.site.custom_domain = '13.cnt-so.org'
        self.site.save()
        self.assertIn('13.cnt-so.org', self._href_du_lien(self._barre()))


class ApercuSurDomaineAutonomeTest(TestCase):
    """L'aperçu d'un article d'un syndicat à domaine autonome affichait
    « Firefox ne peut pas ouvrir cette page » (Arnaud, 05/08/2026).

    Wagtail bâtit une requête factice à l'URL de la page et la fait traverser
    toute la chaîne de middlewares. `SectionDomainMiddleware` la redirigeait
    alors (301) vers le domaine du syndicat : le cadre d'aperçu chargeait une
    page d'une AUTRE origine, que `X-Frame-Options: SAMEORIGIN` refuse.
    Wagtail pose `request.is_dummy` pour qu'un middleware puisse s'abstenir.
    """

    MDP = 'test-apercu'

    def setUp(self):
        from django.contrib.auth.models import User, Group
        from cms.provisioning import provision_section

        self.site = _ensure_section_page(slug='stucs', name='CNT-SO STUCS')
        provision_section(self.site)
        self.site.custom_domain = 'stucs.cnt-so.org'
        self.site.save()
        self.article = make_article_page(section_slug='stucs', title='Test aperçu',
                                         slug='test-apercu')
        grp = Group.objects.get(name='redacteur_stucs')
        u = User.objects.create_user('rstucs', 'a@b.fr', self.MDP)
        u.groups.set([grp])
        self.client.login(username='rstucs', password=self.MDP)

    def test_l_apercu_ne_redirige_pas_hors_du_cms(self):
        """Contrôle de fumée seulement — il passe AUSSI sans le correctif.

        En base de test l'article n'occupe pas la même position d'arbre qu'en
        production, donc `page.url` ne déclenche pas la redirection. C'est
        `test_le_middleware_laisse_passer_une_requete_factice` qui verrouille
        le comportement ; celui-ci vérifie seulement que l'écran répond.
        """
        r = self.client.get(
            f'/cms/snippets/cms/articlepage/preview/{self.article.pk}/')
        self.assertNotIn(r.status_code, (301, 302),
                         f"aperçu redirigé vers {r.headers.get('Location')!r} : "
                         f"le cadre chargera une autre origine")
        self.assertEqual(r.status_code, 200)

    def test_l_apercu_reste_affichable_dans_le_cadre_du_cms(self):
        """Le site entier est en `X-Frame-Options: DENY` (10/12/2026) ; le cadre
        d'aperçu de l'éditeur, lui, charge une page du même site. Wagtail pose
        SAMEORIGIN sur ses vues d'aperçu — si ça cessait, l'aperçu serait blanc."""
        r = self.client.get(
            f'/cms/snippets/cms/articlepage/preview/{self.article.pk}/')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get('X-Frame-Options'), 'SAMEORIGIN')

    def test_le_middleware_laisse_passer_une_requete_factice(self):
        from cntso.middleware import SectionDomainMiddleware
        from django.test import RequestFactory

        temoin = {}

        def suite(request):
            temoin['vue'] = True
            from django.http import HttpResponse
            return HttpResponse('rendu')

        mw = SectionDomainMiddleware(suite)
        req = RequestFactory().get('/stucs/test-apercu/')
        req.is_dummy = True
        rep = mw(req)
        self.assertTrue(temoin.get('vue'), 'la requête factice a été détournée')
        self.assertEqual(rep.status_code, 200)

    def test_une_requete_normale_est_toujours_redirigee(self):
        """Contrôle : la garde ne doit pas désactiver le middleware."""
        from cntso.middleware import SectionDomainMiddleware
        from django.test import RequestFactory
        from django.http import HttpResponse

        mw = SectionDomainMiddleware(lambda r: HttpResponse('rendu'))
        req = RequestFactory().get('/stucs/test-apercu/')
        rep = mw(req)
        self.assertEqual(rep.status_code, 301)
        self.assertIn('stucs.cnt-so.org', rep['Location'])


class BrouillonNeDoitPasEtreEnLigneTest(TestCase):
    """« Enregistrer le brouillon » publiait l'article.

    `PageTreeCreateMixin.save_instance` surcharge celui de Wagtail, qui pose
    explicitement `live = False` à la création (« make sure the live field is
    set to False »). Sans cette ligne, `Page.live` valait son défaut — True — et
    l'article partait en ligne dès sa création. Trois essais du STUCS se sont
    ainsi retrouvés en tête du flux RSS public (constat du 15/08/2026).
    """

    def setUp(self):
        from django.contrib.auth.models import User
        self.site = _ensure_section_page(slug='13', name='CNT-SO 13')
        self.user = User.objects.create_superuser('chef-brouillon', 'c@x.fr', 'x')
        self.client.force_login(self.user)
        session = self.client.session
        session['cms_current_site_id'] = self.site.pk
        session.save()

    def _creer(self, titre, slug, publier):
        from content.tests import make_cms_category
        cat = (CmsCategory.objects.filter(slug='cat-13').first()
               or make_cms_category(name='Luttes', slug='cat-13', section_slug='13'))
        donnees = {'title': titre, 'slug': slug, 'body-count': '0',
                   'cms_tags': '', 'section_slug': '13',
                   'cms_categories': [cat.pk]}
        if publier:
            donnees['action-publish'] = 'action-publish'
        avant = set(ArticlePage.objects.values_list('pk', flat=True))
        self.client.post('/cms/snippets/cms/articlepage/add/', donnees)
        return ArticlePage.objects.exclude(pk__in=avant).first()

    def test_un_brouillon_n_est_pas_en_ligne(self):
        art = self._creer('Brouillon', 'brouillon-test', publier=False)
        self.assertIsNotNone(art, "l'article n'a pas été créé")
        self.assertFalse(art.live, "le brouillon est publié sur le site public")

    def test_un_brouillon_n_apparait_pas_dans_les_listes_publiques(self):
        """Le vrai enjeu : `live()` est le filtre de toutes les vues publiques."""
        art = self._creer('Brouillon 2', 'brouillon-test-2', publier=False)
        self.assertNotIn(art.pk, ArticlePage.objects.live().values_list('pk', flat=True))

    def test_publier_met_bien_en_ligne(self):
        """Contrôle positif : sans lui, `live = False` partout passerait le test."""
        art = self._creer('Publié', 'publie-test', publier=True)
        self.assertIsNotNone(art)
        self.assertTrue(art.live)


class DateDePublicationTest(TestCase):
    """Un article en ligne porte toujours une date.

    Tout le site trie sur `('-publication_date', '-first_published_at')`. En
    PostgreSQL — la production — un tri décroissant place les NULL **en tête** :
    un article sans date passe devant tout le reste. SQLite les place en queue,
    ce qui a rendu le défaut invisible en développement jusqu'au 15/08/2026, où
    trois essais occupaient les 3 premières places du flux RSS du STUCS.
    """

    def test_publier_pose_une_date(self):
        art = make_article_page(section_slug='principal', title='Daté',
                                slug='date-auto')
        self.assertIsNotNone(art.publication_date)

    def test_un_brouillon_ne_recoit_pas_de_date(self):
        """Une date, c'est une date de publication : pas avant."""
        art = make_article_page(section_slug='principal', title='Sans date',
                                slug='sans-date-auto')
        art.publication_date = None
        art.live = False
        art.save()
        self.assertIsNone(ArticlePage.objects.get(pk=art.pk).publication_date)

    def test_republier_ne_redate_pas_un_vieil_article(self):
        """`first_published_at` prime : republier un article de 2019 ne doit
        pas le faire remonter en tête des listes."""
        from django.utils import timezone
        import datetime
        art = make_article_page(section_slug='principal', title='Vieux',
                                slug='vieux-article')
        vieux = timezone.make_aware(datetime.datetime(2019, 3, 1, 12, 0))
        ArticlePage.objects.filter(pk=art.pk).update(
            publication_date=None, first_published_at=vieux)
        art.refresh_from_db()
        art.save()
        self.assertEqual(art.publication_date, vieux)

    def test_aucun_article_en_ligne_sans_date(self):
        """Balayage : c'est l'invariant qui compte, pas le chemin qui y mène."""
        sans = ArticlePage.objects.live().filter(publication_date__isnull=True)
        self.assertFalse(
            sans.exists(),
            f'{sans.count()} article(s) en ligne sans date : ils passeraient '
            f'devant tout le reste en PostgreSQL')


class UneSeuleDefinitionDePanneauxTest(TestCase):
    """`ArticlePage` s'édite par deux écrans — snippet et éditeur de pages.

    Leurs panneaux avaient été écrits séparément et avaient divergé :
    métadonnées en premier côté pages, ni `in_carousel` ni `featured_on_conf`,
    et un onglet « Contenu » imbriqué dans un onglet « Contenu » (audit du
    15/08/2026). Même remède que pour la famille `legacy_site_slug` en passe 7 :
    une source unique, et un test qui refuse la recopie.
    """

    @staticmethod
    def _champs(panneau):
        noms = set()
        for enfant in getattr(panneau, 'children', []):
            noms |= UneSeuleDefinitionDePanneauxTest._champs(enfant)
        nom = getattr(panneau, 'field_name', None)
        if nom:
            noms.add(nom)
        return noms

    def test_les_deux_ecrans_offrent_les_memes_champs(self):
        from cms.wagtail_hooks import ArticlePageViewSet
        du_viewset = set()
        for p in ArticlePageViewSet.panels:
            du_viewset |= self._champs(p)
        onglets = {c.heading: c for c in ArticlePage.edit_handler.children}
        self.assertEqual(du_viewset, self._champs(onglets['Contenu']))

    def test_le_contenu_vient_en_premier(self):
        """L'ordre n'est pas cosmétique : c'est là qu'un rédacteur commence."""
        self.assertEqual(ArticlePage.edit_handler.children[0].heading, 'Contenu')
        from cms.wagtail_hooks import ArticlePageViewSet
        ordre = [getattr(p, 'field_name', None) for p in ArticlePageViewSet.panels]
        self.assertLess(ordre.index('title'), ordre.index('body'))
        self.assertLess(ordre.index('body'), ordre.index('cms_categories'))

    def test_plus_d_onglet_metadonnees(self):
        """Les catégories y étaient cachées alors que `clean()` les exige :
        on écrivait, on enregistrait, et le refus portait sur un champ d'un
        onglet qu'aucun rédacteur n'ouvre (31/08/2026)."""
        titres = [c.heading for c in ArticlePage.edit_handler.children]
        self.assertNotIn('Métadonnées', titres)
        self.assertEqual(titres[0], 'Contenu')

    def test_les_categories_sont_sur_la_page_de_redaction(self):
        onglets = {c.heading: c for c in ArticlePage.edit_handler.children}
        champs = self._champs(onglets['Contenu'])
        for champ in ('body', 'excerpt', 'cms_categories'):
            self.assertIn(champ, champs)

    def test_les_classes_de_mise_en_page_sont_posees(self):
        """La grille CSS s'appuie dessus : sans elles, tout retombe en une
        colonne sans que rien ne le signale."""
        from cms.models import panneaux_article
        classes = {getattr(p, 'classname', '') for p in panneaux_article()}
        self.assertIn('cnt-reglages', classes)
        self.assertIn('cnt-categories', classes)

    def test_pas_d_onglet_dans_l_onglet(self):
        from wagtail.admin.panels import TabbedInterface
        for onglet in ArticlePage.edit_handler.children:
            with self.subTest(onglet=onglet.heading):
                self.assertFalse(
                    any(isinstance(e, TabbedInterface)
                        for e in getattr(onglet, 'children', [])),
                    f"l'onglet {onglet.heading!r} en contient d'autres")

    def test_les_cases_de_mise_en_avant_sont_editables(self):
        """Des cases déclarées avec leur aide, mais absentes de l'écran Pages :
        un rédacteur ne pouvait pas savoir qu'elles existaient.

        Elles sont trois depuis le 12/09/2026 : le diaporama du syndicat, sa
        manchette, et la une confédérale. Une case invisible ne vaut pas mieux
        qu'une case absente — c'est exactement pourquoi la manchette est restée
        automatique pendant des mois sans que personne ne le sache.
        """
        onglets = {c.heading: c for c in ArticlePage.edit_handler.children}
        champs = self._champs(onglets['Contenu'])
        self.assertIn('in_carousel', champs)
        self.assertIn('in_manchette', champs)
        self.assertIn('featured_on_conf', champs)


class BlocHtmlBrutHorsDuMenuTest(TestCase):
    """`RawHTMLBlock` laisse écrire du JavaScript sur une page publique depuis
    n'importe quel compte de syndicat, et son propre libellé dit « import
    legacy ». Il ne peut pas être retiré du modèle — 1060 articles sur 1709 en
    contiennent — donc on le retire du seul menu d'insertion."""

    def test_le_bloc_html_n_est_plus_proposable(self):
        proposes = set()
        for _, blocs in ArticlePage.body.field.stream_block.grouped_child_blocks():
            proposes |= {b.name for b in blocs}
        self.assertNotIn('html', proposes)

    def test_le_bloc_html_reste_connu_du_modele(self):
        """Sinon les 1060 articles importés cesseraient de s'afficher."""
        self.assertIn('html', ArticlePage.body.field.stream_block.child_blocks)

    def test_les_blocs_de_redaction_restent_proposes(self):
        """Contrôle positif : un filtre trop large passerait le test ci-dessus."""
        proposes = set()
        for _, blocs in ArticlePage.body.field.stream_block.grouped_child_blocks():
            proposes |= {b.name for b in blocs}
        for attendu in ('rich_text', 'image', 'gallery', 'quote'):
            with self.subTest(bloc=attendu):
                self.assertIn(attendu, proposes)


class RichTextLisibleParLEditeurTest(TestCase):
    """261 articles sur 1803 renvoyaient une 500 à l'ouverture pour modification.

    Les `<br>` non fermés laissés par l'import font échouer l'analyseur qui
    convertit le HTML stocké vers l'éditeur Draftail. Le site public les
    affichait sans broncher : le défaut ne vivait que dans le back-office, ce
    qui explique qu'il ait tenu si longtemps sans être signalé.
    """

    def _lisible(self, page):
        from wagtail.admin.rich_text.converters.contentstate import ContentstateConverter
        from cms.models import RICHTEXT_FEATURES
        conv = ContentstateConverter(RICHTEXT_FEATURES)
        try:
            for bloc in page.body:
                if bloc.block_type == 'rich_text':
                    conv.from_database_format(str(bloc.value))
            return True
        except Exception:
            return False

    def _casser(self, page):
        page.body = [('rich_text', '<p>Avant<br>Après</p>')]
        page.save()
        return page

    def _lancer(self, **kw):
        from django.core.management import call_command
        from io import StringIO
        sortie = StringIO()
        call_command('repare_richtext_illisible', stdout=sortie, **kw)
        return sortie.getvalue()

    def setUp(self):
        self.art = self._casser(make_article_page(
            section_slug='principal', title='Cassé', slug='casse-br'))

    def test_le_cas_est_bien_reproduit(self):
        """Sans ce contrôle, la réparation pourrait ne rien réparer du tout."""
        self.assertFalse(self._lisible(self.art))

    def test_la_reparation_rend_l_article_ouvrable(self):
        self._lancer()
        self.assertTrue(self._lisible(ArticlePage.objects.get(pk=self.art.pk)))

    def test_le_texte_affiche_est_inchange(self):
        """`<br>` et `<br/>` rendent le même saut de ligne : on répare
        l'éditeur, pas le contenu public."""
        self._lancer()
        corps = ArticlePage.objects.get(pk=self.art.pk).body.raw_data[0]['value']
        # Le texte EXACT, pas seulement la présence des mots : l'ancienne
        # version de ce test acceptait `Avant<br/>>Après`, et 1 486 « > »
        # sont passés en production (11/09/2026).
        self.assertEqual(corps, '<p>Avant<br/>Après</p>')

    def test_dry_run_n_ecrit_rien(self):
        self._lancer(dry_run=True)
        self.assertFalse(self._lisible(ArticlePage.objects.get(pk=self.art.pk)))

    def test_la_commande_est_idempotente(self):
        self._lancer()
        self.assertIn('rien à faire', self._lancer())

    def test_un_brouillon_en_attente_est_epargne(self):
        """Republier mettrait en ligne des modifications non validées."""
        self.art.save_revision()
        ArticlePage.objects.filter(pk=self.art.pk).update(has_unpublished_changes=True)
        self.assertIn('brouillon en attente', self._lancer())


class AlignementDesImagesTest(TestCase):
    """Le bloc Image offre « Gauche / Centre / Droite / Pleine largeur » depuis
    l'origine, mais aucune règle CSS ne visait `.article-image` : le choix du
    rédacteur ne produisait rien à l'écran (audit du 15/08/2026)."""

    def test_chaque_choix_du_bloc_a_une_regle_css(self):
        from cms.models import ImageBlock
        with open('templates/base.html', encoding='utf-8') as f:
            css = f.read()
        choix = [c[0] for c in ImageBlock().child_blocks['alignment'].field.choices]
        self.assertTrue(choix, 'aucun choix trouvé sur le bloc')
        for valeur in choix:
            with self.subTest(alignement=valeur):
                self.assertIn(f'.article-image.align-{valeur}', css,
                              f'« {valeur} » est proposé au rédacteur sans effet')

    def test_le_gabarit_emet_bien_la_classe_attendue(self):
        """Le lien entre le CSS et le HTML : si le gabarit changeait de nom de
        classe, le test ci-dessus continuerait de passer pour rien."""
        with open('templates/cms/blocks/image_block.html', encoding='utf-8') as f:
            gabarit = f.read()
        self.assertIn('article-image align-{{ value.alignment }}', gabarit)


class ErgonomieDuBlocImageTest(TestCase):
    """Deux listes déroulantes qui se contredisaient → vignettes et boutons
    (Arnaud, 03/10/2026). La position « Pleine largeur » faisait double emploi
    avec la largeur « Toute la largeur » : elle disparaît, et les articles qui
    la portent doivent continuer de s'afficher et de s'enregistrer."""

    def _bloc(self):
        from cms.models import ImageBlock
        return ImageBlock()

    def test_lancienne_pleine_largeur_est_relue_centree_sur_toute_la_largeur(self):
        brut = {'image': None, 'caption': '', 'alignment': 'full', 'largeur': '50'}
        for valeur in (self._bloc().to_python(brut),
                       self._bloc().bulk_to_python([brut])[0]):
            self.assertEqual((valeur['alignment'], valeur['largeur']),
                             ('center', '100'))

    def test_les_autres_positions_ne_bougent_pas(self):
        brut = {'image': None, 'caption': '', 'alignment': 'left', 'largeur': '33'}
        valeur = self._bloc().bulk_to_python([brut])[0]
        self.assertEqual((valeur['alignment'], valeur['largeur']), ('left', '33'))

    def test_plus_de_doublon_entre_position_et_largeur(self):
        choix = [c[0] for c in self._bloc().child_blocks['alignment'].field.choices]
        self.assertNotIn('full', choix)

    def test_toute_la_largeur_au_centre_a_sa_regle_css(self):
        """Sans elle, « Centrée, Tout » laissait une petite image à sa taille,
        là où l'ancienne « Pleine largeur » l'étirait."""
        with open('templates/base.html', encoding='utf-8') as f:
            css = f.read()
        self.assertIn('.article-image.align-center.l-100 img { width: 100%; }', css)

    def test_les_reglages_sont_des_boutons_et_non_des_listes(self):
        from django import forms
        bloc = self._bloc()
        for nom in ('alignment', 'largeur'):
            self.assertIsInstance(bloc.child_blocks[nom].field.widget,
                                  forms.RadioSelect, nom)


class BlocsDeMiseEnPageTest(TestCase):
    """Cinq blocs ajoutés le 15/08/2026 à la demande d'Arnaud : côte à côte,
    encadré, boutons, chiffres clés, séparateur.

    Ils vivent dans `ARTICLE_BODY_BLOCKS`, partagé par `ArticlePage` et
    `ContentPage` : « partout » était donc déjà acquis par construction. Le
    premier test verrouille ce partage — c'est lui qui casserait si quelqu'un
    dupliquait la liste pour un seul des deux modèles.
    """

    NOUVEAUX = {'duo', 'encadre', 'boutons', 'chiffres', 'separateur'}

    @staticmethod
    def _proposes(modele):
        noms = set()
        for _, blocs in modele.body.field.stream_block.grouped_child_blocks():
            noms |= {b.name for b in blocs}
        return noms

    def test_les_blocs_sont_proposes_dans_les_articles(self):
        self.assertTrue(self.NOUVEAUX <= self._proposes(ArticlePage))

    def test_les_blocs_sont_proposes_dans_les_pages_statiques(self):
        """« Nous rejoindre », « Ressources » en profitent autant."""
        from cms.models import ContentPage
        self.assertTrue(self.NOUVEAUX <= self._proposes(ContentPage))

    def test_articles_et_pages_offrent_exactement_les_memes_blocs(self):
        from cms.models import ContentPage
        self.assertEqual(self._proposes(ArticlePage), self._proposes(ContentPage))

    def _rendre(self, nom, valeur):
        art = make_article_page(section_slug='principal', title='Rendu',
                                slug=f'rendu-{nom}')
        art.body = [(nom, valeur)]
        art.save()
        return str(ArticlePage.objects.get(pk=art.pk).body)

    def test_l_encadre_porte_la_couleur_choisie(self):
        html = self._rendre('encadre', {
            'titre': 'AG jeudi', 'texte': '<p>Salle Clément.</p>',
            'couleur': '#1A7F37', 'fond': 'teinte'})
        self.assertIn('#1A7F37', html)
        self.assertIn('AG jeudi', html)

    def test_le_bouton_ouvre_bien_un_nouvel_onglet(self):
        html = self._rendre('boutons', {'boutons': [{
            'libelle': 'Signer', 'url': 'https://exemple.fr/',
            'style': 'plein', 'couleur': '#E81C24', 'nouvel_onglet': True}]})
        self.assertIn('target="_blank"', html)
        self.assertIn('rel="noopener"', html)

    def test_le_media_a_droite_ne_change_pas_l_ordre_du_html(self):
        """L'inversion est faite en CSS (`order`) : un lecteur d'écran doit
        rencontrer le média puis le texte, quel que soit le côté affiché."""
        from wagtail.images.tests.utils import get_test_image_file
        from wagtail.images.models import Image
        img = Image.objects.create(title='Photo', file=get_test_image_file())
        html = self._rendre('duo', {
            'media_position': 'right', 'repartition': '50', 'image': img,
            'caption': '', 'texte': '<p>Le texte.</p>'})
        self.assertLess(html.index('bloc-duo-media'), html.index('bloc-duo-texte'))
        self.assertIn('media-right', html)

    def test_le_separateur_points_est_masque_aux_lecteurs_d_ecran(self):
        """« • • • » lu à voix haute n'apporte rien."""
        html = self._rendre('separateur', {'type': 'points', 'couleur': '#000000'})
        self.assertIn('aria-hidden="true"', html)

    def test_un_duo_sans_media_est_refuse(self):
        """Sans image ni vidéo, le bloc rendrait une colonne vide."""
        from django.core.exceptions import ValidationError
        from cms.models import DuoBlock
        with self.assertRaises(ValidationError):
            DuoBlock().clean(DuoBlock().to_python({
                'media_position': 'left', 'repartition': '50',
                'image': None, 'video': None, 'caption': '',
                'texte': '<p>Seul.</p>'}))


class CouleurLibreEtLisibleTest(TestCase):
    """Arnaud a tranché contre le verrouillage des couleurs (15/08/2026).

    Deux conséquences à tenir : la couleur part dans un attribut `style`, donc
    elle doit être assainie au rendu ; et le texte posé dessus doit rester
    lisible sans qu'on impose de choix au rédacteur — il est déduit de la
    luminance relative WCAG.
    """

    def test_le_texte_est_noir_sur_une_couleur_claire(self):
        from cms.models import texte_lisible_sur
        self.assertEqual(texte_lisible_sur('#FFD400'), '#000000')

    def test_le_texte_est_blanc_sur_une_couleur_sombre(self):
        from cms.models import texte_lisible_sur
        self.assertEqual(texte_lisible_sur('#1A2E5A'), '#ffffff')

    def test_le_rouge_de_charte_reste_en_blanc(self):
        """Repère connu : c'est le rendu actuel des boutons du site."""
        from cms.models import texte_lisible_sur
        self.assertEqual(texte_lisible_sur('#E81C24'), '#ffffff')

    def test_le_contraste_obtenu_atteint_le_seuil_AA(self):
        """Le vrai critère n'est pas « noir ou blanc » mais le rapport obtenu.
        Sans cette vérification, un seuil mal placé passerait inaperçu."""
        from cms.models import texte_lisible_sur

        def luminance(hexa):
            c = [int(hexa.lstrip('#')[i:i + 2], 16) / 255 for i in (0, 2, 4)]
            c = [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
            return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]

        for fond in ('#FFD400', '#1A2E5A', '#E81C24', '#FFFFFF', '#000000',
                     '#7F7F7F', '#00A000'):
            with self.subTest(fond=fond):
                l1, l2 = luminance(fond), luminance(texte_lisible_sur(fond))
                haut, bas = max(l1, l2), min(l1, l2)
                rapport = (haut + 0.05) / (bas + 0.05)
                self.assertGreaterEqual(
                    rapport, 4.5,
                    f'contraste {rapport:.2f} sur {fond} : sous le seuil AA')

    def test_une_couleur_invalide_ne_sort_pas_dans_le_style(self):
        """`style="…{{ valeur }}"` avec une valeur libre est une injection CSS.
        Le bloc valide à la saisie ; ceci couvre les données déjà en base."""
        from content.templatetags.content_tags import couleur_sure
        for saisie in ('red; background: url(//x)', 'javascript:x', '',
                       '#GGGGGG', None, '#E81C2'):
            with self.subTest(saisie=saisie):
                self.assertEqual(couleur_sure(saisie), '#E81C24')

    def test_une_couleur_valide_passe_telle_quelle(self):
        """Contrôle positif : un filtre qui renvoie toujours le rouge de charte
        passerait le test ci-dessus."""
        from content.templatetags.content_tags import couleur_sure
        self.assertEqual(couleur_sure('#1A7F37'), '#1A7F37')


class LargeurDeLImageTest(TestCase):
    """L'alignement gauche/droite ne servait à rien sans réglage de taille :
    une photo de 2000 px poussée à droite occupait la moitié de l'écran quoi
    qu'il arrive (demande d'Arnaud, 15/08/2026)."""

    def test_chaque_largeur_proposee_a_une_regle_css(self):
        from cms.models import CHOIX_LARGEUR
        with open('templates/base.html', encoding='utf-8') as f:
            css = f.read()
        for valeur, libelle in CHOIX_LARGEUR:
            with self.subTest(largeur=libelle):
                self.assertIn(f'.article-image.align-right.l-{valeur}', css)

    def test_un_article_ecrit_avant_le_reglage_garde_une_largeur(self):
        """Les articles existants n'ont pas la clé `largeur` : sans défaut
        servi par StructBlock, ils rendraient `l-` et perdraient leur taille."""
        from wagtail.images.tests.utils import get_test_image_file
        from wagtail.images.models import Image
        img = Image.objects.create(title='Ancienne', file=get_test_image_file())
        art = make_article_page(section_slug='principal', title='Ancien',
                                slug='ancien-sans-largeur')
        art.body = [('image', {'image': img, 'caption': '', 'alignment': 'right'})]
        art.save()
        html = str(ArticlePage.objects.get(pk=art.pk).body)
        self.assertIn('align-right l-50', html)


class GestesFrequentsMisEnAvantTest(TestCase):
    """« Écrire un article » et la rubrique « Rédaction » se perdaient dans une
    interface où tout a le même poids (demande d'Arnaud, 15/08/2026)."""

    def setUp(self):
        from django.contrib.auth.models import User
        self.site = _ensure_section_page(slug='13', name='CNT-SO 13')
        self.user = User.objects.create_superuser('chef-gestes', 'g@x.fr', 'x')
        self.client.force_login(self.user)

    def _sans_css(self, html):
        import re
        return re.sub(r'<style>.*?</style>', '', html, flags=re.S)

    def test_le_bouton_dit_ecrire_un_article(self):
        """Wagtail fabrique « Ajouter un(e) Article » par gabarit."""
        html = self._sans_css(
            self.client.get('/cms/snippets/cms/articlepage/').content.decode())
        self.assertIn('Écrire un article', html)
        self.assertNotIn('Ajouter un(e)', html)

    def test_le_bouton_est_bien_grossi_par_la_feuille_de_style(self):
        html = self.client.get('/cms/snippets/cms/articlepage/').content.decode()
        self.assertIn('w-header-button[href$="/cms/snippets/cms/articlepage/add/"]',
                      html)

    def test_le_style_ne_grossit_pas_tous_les_boutons_d_ajout(self):
        """Grossir `.w-header-button` seul mettrait en avant les catégories et
        les abonnés autant que les articles — donc rien du tout."""
        import re
        html = self.client.get('/cms/snippets/cms/articlepage/').content.decode()
        style = '\n'.join(re.findall(r'<style>(.*?)</style>', html, flags=re.S))
        for regle in re.findall(r'([^{}]+)\{', style):
            if 'w-header-button' in regle:
                with self.subTest(regle=regle.strip()[:60]):
                    self.assertIn('articlepage/add/', regle)

    def test_la_rubrique_redaction_est_marquee_dans_le_menu(self):
        """La barre latérale est rendue par React : ses classes sont calculées
        côté navigateur. Le seul crochet stable est l'attribut recopié sur le
        bouton — `classname`, lui, n'est pas repris par ce composant."""
        html = self._sans_css(self.client.get('/cms/').content.decode())
        self.assertIn('"data-cnt-menu": "redaction"', html)

    def test_l_attribut_est_porte_par_la_rubruque_redaction_et_pas_une_autre(self):
        """Contrôle positif : marquer toutes les rubriques ne mettrait rien en
        avant. On vérifie que c'est bien « Rédaction » qui le porte."""
        import json, re
        html = self._sans_css(self.client.get('/cms/').content.decode())
        i = html.find('"data-cnt-menu"')
        contexte = html[max(0, i - 200):i]
        self.assertIn('redaction', contexte)
        self.assertEqual(html.count('"data-cnt-menu"'), 1)


class TailleDuMediaDansLeDuoTest(TestCase):
    """Le média remplit sa colonne : sa largeur affichée est celle de la
    colonne, fixée par `repartition`.

    Le bloc servait au départ une seule taille de fichier — 900 px, 207 Ko —
    quelle que soit la colonne et quel que soit l'écran, donc 900 px dans une
    colonne de 297 px et autant sur un téléphone (question d'Arnaud,
    15/08/2026). `sizes` décrit désormais la colonne réelle, sans quoi le
    navigateur retombe sur le plus gros fichier proposé.
    """

    def setUp(self):
        from wagtail.images.tests.utils import get_test_image_file
        from wagtail.images.models import Image
        self.img = Image.objects.create(title='Photo', file=get_test_image_file())

    def _rendre(self, repartition):
        art = make_article_page(section_slug='principal', title='Duo',
                                slug=f'duo-{repartition}')
        art.body = [('duo', {
            'media_position': 'left', 'repartition': repartition,
            'image': self.img, 'caption': '', 'texte': '<p>Texte.</p>'})]
        art.save()
        return str(ArticlePage.objects.get(pk=art.pk).body)

    def test_plusieurs_tailles_sont_proposees(self):
        import re
        srcset = re.search(r'srcset="([^"]+)"', self._rendre('50'))
        self.assertIsNotNone(srcset, 'aucun srcset : une seule taille servie')
        self.assertGreaterEqual(len(srcset.group(1).split(',')), 3)

    def test_chaque_repartition_decrit_sa_propre_colonne(self):
        """Sans `sizes` juste, le navigateur prend le plus gros fichier : le
        srcset ne servirait alors à rien."""
        import re
        largeurs = {}
        for repartition in ('33', '50', '66'):
            html = self._rendre(repartition)
            sizes = re.search(r'sizes="([^"]+)"', html)
            self.assertIsNotNone(sizes, f'sizes absent pour {repartition}')
            largeurs[repartition] = int(re.search(r'(\d+)px$', sizes.group(1)).group(1))
        self.assertLess(largeurs['33'], largeurs['50'])
        self.assertLess(largeurs['50'], largeurs['66'])

    def test_le_media_prend_toute_la_largeur_sur_mobile(self):
        """Le bloc s'empile sous 640 px : la colonne devient l'écran entier."""
        self.assertIn('(max-width: 640px) 100vw', self._rendre('33'))

    def test_l_image_garde_son_texte_alternatif(self):
        html = self._rendre('50')
        self.assertIn('alt="Photo"', html)

    def test_l_image_reste_en_chargement_differe(self):
        self.assertIn('loading="lazy"', self._rendre('50'))


class AvertissementArticleSansImageTest(TestCase):
    """Un article sans image n'entre pas tout seul à la une de l'accueil. Dans
    les listes il est à sa place, par date, depuis le 12/09/2026 : le message
    a pourtant annoncé « en bas de sa rubrique » jusqu'au 14/12/2026.

    Arnaud a tranché pour un avertissement très visible, pas un blocage : un
    communiqué urgent doit pouvoir partir sans qu'on cherche une photo.
    """

    def setUp(self):
        from django.contrib.auth.models import User
        self.site = _ensure_section_page(slug='13', name='CNT-SO 13')
        self.user = User.objects.create_superuser('chef-img', 'i@x.fr', 'x')
        self.client.force_login(self.user)
        session = self.client.session
        session['cms_current_site_id'] = self.site.pk
        session.save()

    def _creer(self, slug, publier, image=None):
        from content.tests import make_cms_category
        cat = (CmsCategory.objects.filter(slug='cat-13').first()
               or make_cms_category(name='Luttes', slug='cat-13', section_slug='13'))
        donnees = {'title': slug, 'slug': slug, 'body-count': '0',
                   'cms_tags': '', 'section_slug': '13',
                   'cms_categories': [cat.pk]}
        if image is not None:
            donnees['featured_image'] = image.pk
        if publier:
            donnees['action-publish'] = 'action-publish'
        avant = set(ArticlePage.objects.values_list('pk', flat=True))
        reponse = self.client.post('/cms/snippets/cms/articlepage/add/',
                                   donnees, follow=True)
        return (ArticlePage.objects.exclude(pk__in=avant).first(),
                reponse.content.decode())

    def test_publier_sans_image_avertit(self):
        _, html = self._creer('sans-image', publier=True)
        self.assertIn("n'a pas d'image", html)

    def test_l_avertissement_dit_la_consequence(self):
        """« Il manque une image » n'apprend rien. Ce qui compte, c'est ce que
        l'article perd vraiment, et rien de plus."""
        _, html = self._creer('sans-image-2', publier=True)
        self.assertIn("il n'entrera pas tout seul à la une", html)
        self.assertNotIn('en bas de sa rubrique', html)

    def test_le_site_fait_ce_que_dit_l_avertissement(self):
        """Le message et le site, comparés : c'est leur écart qui a duré."""
        from django.utils import timezone
        from wagtail.images.models import Image
        from wagtail.images.tests.utils import get_test_image_file
        SectionPage.objects.filter(pk=self.site.pk).update(section_type='regional')
        img = Image.objects.create(title='Vignette', file=get_test_image_file())
        ancien, _ = self._creer('illustre', publier=True, image=img)
        ArticlePage.objects.filter(pk=ancien.pk).update(
            publication_date=timezone.now() - timezone.timedelta(days=90))
        nu, _ = self._creer('nu', publier=True)
        r = self.client.get('/13/categorie/cat-13/')
        self.assertEqual([a.pk for a in r.context['articles']], [nu.pk, ancien.pk])
        r = self.client.get('/13/')
        self.assertEqual([a.pk for a in r.context['manchette_articles']], [ancien.pk])

    def test_publier_sans_image_reste_possible(self):
        """Avertir, pas bloquer : décision d'Arnaud."""
        art, _ = self._creer('sans-image-3', publier=True)
        self.assertIsNotNone(art)
        self.assertTrue(art.live)

    def test_un_brouillon_n_avertit_pas(self):
        """L'image viendra peut-être avant la publication : le dire à ce
        moment-là serait du bruit."""
        _, html = self._creer('brouillon-sans-image', publier=False)
        self.assertNotIn("n'a pas d'image", html)

    def test_avec_image_pas_d_avertissement(self):
        """Contrôle positif : un message affiché à tous les coups
        n'apprendrait rien et serait vite ignoré."""
        from wagtail.images.tests.utils import get_test_image_file
        from wagtail.images.models import Image
        img = Image.objects.create(title='Vignette', file=get_test_image_file())
        _, html = self._creer('avec-image', publier=True, image=img)
        self.assertNotIn("n'a pas d'image", html)

    def test_le_champ_image_explique_la_consequence(self):
        """L'avertissement arrive après coup ; le formulaire doit le dire avant."""
        champ = ArticlePage._meta.get_field('featured_image')
        self.assertIn('À LA UNE', champ.help_text)
        self.assertNotIn('DERRIÈRE', champ.help_text)


class ExtraitAutomatiqueTest(TestCase):
    """1677 articles sur 1785 n'avaient pas d'extrait. Il sert les cartes des
    listes, le référencement et le corps des newsletters. Arnaud a demandé de
    l'appliquer aussi aux articles déjà en ligne (15/08/2026)."""

    def _article(self, corps, extrait=''):
        art = make_article_page(section_slug='principal', title='Extrait',
                                slug=f'extrait-{abs(hash(str(corps))) % 10000}')
        art.excerpt = extrait
        art.body = corps
        art.save()
        return ArticlePage.objects.get(pk=art.pk)

    def test_l_extrait_est_repris_du_debut_de_l_article(self):
        art = self._article([('rich_text', '<p>La grève est reconduite ce jeudi.</p>')])
        self.assertIn('La grève est reconduite', art.excerpt)

    def test_une_saisie_a_la_main_n_est_jamais_ecrasee(self):
        art = self._article([('rich_text', '<p>Texte du corps assez long pour compter.</p>')],
                            extrait='Mon résumé à moi')
        self.assertEqual(art.excerpt, 'Mon résumé à moi')

    def test_le_html_herite_de_wordpress_est_lu_aussi(self):
        """1060 articles sur 1709 n'ont que des blocs `html` : ne lire que le
        texte riche laisserait sans extrait la majorité de ceux qui en ont
        besoin."""
        art = self._article([('html', '<p>Communiqué du syndicat des nettoyeurs.</p>')])
        self.assertIn('Communiqué du syndicat', art.excerpt)

    def test_les_balises_ne_ressortent_pas(self):
        art = self._article([('rich_text', '<p>Un <b>appel</b> à la <i>grève</i> générale.</p>')])
        self.assertNotIn('<', art.excerpt)
        self.assertIn('appel', art.excerpt)

    def test_l_extrait_est_coupe_au_mot(self):
        from cms.models import extrait_depuis_corps
        long = 'mobilisation ' * 40
        art = self._article([('rich_text', f'<p>{long}</p>')])
        self.assertTrue(art.excerpt.endswith('…'))
        self.assertLessEqual(len(art.excerpt), 225)
        self.assertNotIn('mobilis…', art.excerpt)   # jamais coupé en plein mot

    def test_un_article_sans_texte_n_invente_rien(self):
        """Un article fait d'images seules : mieux vaut pas d'extrait qu'un
        extrait vide de sens."""
        from cms.models import extrait_depuis_corps
        self.assertEqual(extrait_depuis_corps([]), '')

    def test_la_commande_remplit_les_articles_existants(self):
        from django.core.management import call_command
        from io import StringIO
        art = make_article_page(section_slug='principal', title='Ancien',
                                slug='ancien-sans-extrait')
        art.body = [('rich_text', '<p>Un vieil article importé de WordPress.</p>')]
        # `update` court-circuite `save()` : on reproduit l'état d'avant.
        art.save()
        ArticlePage.objects.filter(pk=art.pk).update(excerpt='')
        call_command('remplit_extraits', stdout=StringIO())
        self.assertIn('vieil article', ArticlePage.objects.get(pk=art.pk).excerpt)

    def test_la_commande_epargne_un_brouillon_en_attente(self):
        """Même garde-fou que promote_body_images et repare_richtext_illisible."""
        from django.core.management import call_command
        from io import StringIO
        art = make_article_page(section_slug='principal', title='Brouillon',
                                slug='brouillon-extrait')
        art.body = [('rich_text', '<p>Contenu non validé en attente.</p>')]
        art.save()
        ArticlePage.objects.filter(pk=art.pk).update(
            excerpt='', has_unpublished_changes=True)
        sortie = StringIO()
        call_command('remplit_extraits', stdout=sortie)
        self.assertEqual(ArticlePage.objects.get(pk=art.pk).excerpt, '')
        self.assertIn('brouillon en attente', sortie.getvalue())


class FiltreSansJargonTest(TestCase):
    """« Section slug » en champ texte libre, à un rédacteur qui n'a qu'un
    syndicat : inutile et incompréhensible. Retiré du formulaire d'article le
    matin du 15/08/2026, il avait survécu dans les filtres de la liste."""

    def setUp(self):
        from django.contrib.auth.models import User
        from django.contrib.auth.models import Group
        self.site = _ensure_section_page(slug='13', name='CNT-SO 13')
        self.chef = User.objects.create_superuser('chef-filtre', 'c@x.fr', 'x')
        self.redac = User.objects.create_user('redac-filtre', 'r@x.fr', 'x')
        self.redac.is_staff = True
        self.redac.save()
        for nom in ('redacteur', 'redacteur_13'):
            groupe, _ = Group.objects.get_or_create(name=nom)
            self.redac.groups.add(groupe)

    def _filtres(self, user):
        self.client.force_login(user)
        html = self.client.get('/cms/snippets/cms/articlepage/').content.decode()
        return 'name="section_slug"' in html

    def test_le_redacteur_ne_voit_plus_le_filtre_section_slug(self):
        self.assertFalse(self._filtres(self.redac))

    def test_le_chef_le_garde(self):
        """Contrôle positif : lui passe d'un syndicat à l'autre."""
        self.assertTrue(self._filtres(self.chef))


class PrevisualisationRetablieTest(TestCase):
    """La prévisualisation avait été coupée sur TOUS les types de page le
    18/06/2026 (b0b1a7c), puis rétablie le 12/07 pour les seuls articles
    (5b84c5d). Les pages statiques et les fiches syndicat étaient restées sans,
    et `serve_preview` y redirigeait vers l'adresse publique — donc vers la
    version DÉJÀ EN LIGNE, jamais le brouillon qu'on voulait relire.

    Ce qui bloquait en juin — le middleware qui interceptait les requêtes de
    prévisualisation — a été corrigé depuis (`request.is_dummy`).
    """

    def setUp(self):
        from django.contrib.auth.models import User
        self.user = User.objects.create_superuser('chef-prev', 'p@x.fr', 'x')
        self.client.force_login(self.user)

    def test_tous_les_types_de_page_sont_previsualisables(self):
        from cms.models import ContentPage, SectionPage, HomePage
        for modele in (ArticlePage, ContentPage, SectionPage, HomePage):
            objet = modele.objects.first()
            if objet is None:
                continue
            with self.subTest(modele=modele.__name__):
                self.assertTrue(objet.is_previewable(),
                                f'{modele.__name__} reste sans prévisualisation')

    def test_la_previsualisation_rend_la_page_et_pas_un_message_d_attente(self):
        """⚠️ Piège de mesure : un GET seul renvoie 200 avec « Prévisualisation
        indisponible » — Wagtail attend d'abord le POST du formulaire. Vérifier
        le code HTTP aurait conclu que tout allait bien alors que rien n'était
        rendu."""
        from cms.models import ContentPage
        page = make_content_page(section_slug='principal', title='Statique',
                                 slug='statique-preview')
        url = f'/cms/snippets/cms/contentpage/preview/{page.pk}/'
        post = self.client.post(url, {'title': page.title, 'slug': page.slug,
                                      'body-count': '0'})
        self.assertEqual(post.status_code, 200)
        self.assertTrue(post.json()['is_available'])

        html = self.client.get(url).content.decode()
        self.assertNotIn('Prévisualisation indisponible', html)
        self.assertIn('Statique', html)

    def test_sans_post_prealable_on_obtient_bien_le_message_d_attente(self):
        """Contrôle du piège lui-même : si ce test cessait d'échouer sans POST,
        c'est que la vérification ci-dessus ne prouverait plus rien."""
        from cms.models import ContentPage
        page = make_content_page(section_slug='principal', title='Autre',
                                 slug='autre-preview')
        html = self.client.get(
            f'/cms/snippets/cms/contentpage/preview/{page.pk}/').content.decode()
        self.assertIn('Prévisualisation indisponible', html)


class CaseMiseEnAvantHonneteTest(TestCase):
    """Une case doit dire de quel accueil elle parle.

    Il y en avait TROIS, dont deux qui alimentaient la même une par un OU :
    « Mis en avant sur l'accueil de la confédération » (`is_featured`) et
    « Mettre en avant sur la confédération » (`featured_on_conf`). Sur un
    article de la conf, cocher l'une ou l'autre donnait rigoureusement le même
    résultat — Arnaud, 31/08/2026 : « c'est quoi la différence entre le 1 et
    le 3 ? ». Aucune, et `is_featured` échappait en plus au verrou qui réserve
    la une aux chefs. Champ supprimé : 0 article sur 1710 le portait.
    """

    def setUp(self):
        from django.contrib.auth.models import User
        self.site = _ensure_section_page(slug='13', name='CNT-SO 13')
        self.user = User.objects.create_superuser('chef-vedette', 'v@x.fr', 'x')
        self.client.force_login(self.user)

    def test_le_champ_en_double_a_disparu(self):
        champs = {f.name for f in ArticlePage._meta.get_fields()}
        self.assertNotIn('is_featured', champs)

    def test_il_ne_reste_qu_une_case_pour_la_une_confederale(self):
        art = make_article_page(section_slug='principal', title='Conf',
                                slug='au-principal')
        html = self.client.get(
            f'/cms/snippets/cms/articlepage/edit/{art.pk}/').content.decode()
        self.assertNotIn('id_is_featured', html)
        self.assertIn('id_featured_on_conf', html)

    def test_chaque_case_nomme_son_accueil(self):
        """C'était toute la confusion : deux libellés parlant de « la
        confédération » sans dire lequel faisait quoi.

        Une TROISIÈME case est arrivée le 12/09/2026 (« À la une de mon
        syndicat », la manchette). Chacune doit nommer sa zone, sans quoi la
        même confusion recommence — et cette fois entre deux cases du même
        accueil.
        """
        conf = ArticlePage._meta.get_field('featured_on_conf')
        diaporama = ArticlePage._meta.get_field('in_carousel')
        une = ArticlePage._meta.get_field('in_manchette')
        self.assertIn('confédération', str(conf.verbose_name))
        self.assertIn('syndicat', str(diaporama.verbose_name))
        self.assertIn('syndicat', str(une.verbose_name))
        libelles = {str(conf.verbose_name), str(diaporama.verbose_name),
                    str(une.verbose_name)}
        self.assertEqual(len(libelles), 3, 'deux cases portent le même libellé')
        # Et chacune dit LAQUELLE des deux zones du syndicat elle pilote.
        self.assertIn('iaporama', str(diaporama.verbose_name))
        self.assertIn('une', str(une.verbose_name))

    def test_la_une_confederale_reste_reservee_aux_chefs(self):
        """Le verrou existait sur `featured_on_conf` seul : `is_featured`, lui,
        était offert à tout rédacteur de la conf et menait au même endroit."""
        from content.tests import make_redacteur, _setup_editorial_groups
        _setup_editorial_groups()
        conf = _ensure_section_page(slug='principal', name='CNT-SO',
                                    site_type='main')
        redac = make_redacteur(username='redac-une', site=conf)
        art = make_article_page(section_slug='principal', title='Par un rédacteur',
                                slug='par-un-redacteur')
        self.client.force_login(redac)
        html = self.client.get(
            f'/cms/snippets/cms/articlepage/edit/{art.pk}/').content.decode()
        self.assertNotIn('id_is_featured', html)


class CarrouselCompleteTest(TestCase):
    """Le diaporama n'affiche que les articles choisis : 5 au plus, aucun
    minimum (Arnaud, 03/10/2026 : « on supprime l'obligation de 5 articles,
    pas de min »).

    Il se complétait depuis le 16/08/2026 avec les récents illustrés, pour
    qu'épingler un article n'en retire pas quatre. Mais un article récent,
    décoché partout, restait alors au diaporama : « À partir du 29
    septembre » sur cnt-so.org, le 03/10/2026."""

    def _articles(self, n, prefixe):
        from wagtail.images.tests.utils import get_test_image_file
        from wagtail.images.models import Image
        faits = []
        for i in range(n):
            img = Image.objects.create(title=f'img{prefixe}{i}',
                                       file=get_test_image_file())
            art = make_article_page(section_slug='13', title=f'{prefixe} {i}',
                                    slug=f'{prefixe}-{i}')
            art.featured_image = img
            art.save()
            faits.append(art)
        return faits

    def setUp(self):
        self.site = _ensure_section_page(slug='13', name='CNT-SO 13')
        self.site.section_type = 'regional'
        self.site.save()
        self.tous = self._articles(7, 'art')

    def _carrousel(self):
        reponse = self.client.get('/13/')
        return [a.pk for a in reponse.context['carousel_articles']]

    def test_sans_choix_pas_de_carrousel(self):
        self.assertEqual(self._carrousel(), [])

    def test_un_article_epingle_est_seul(self):
        from cms.models import CarouselArticle
        CarouselArticle.objects.create(page=self.site, article=self.tous[0],
                                       sort_order=0)
        self.assertEqual(self._carrousel(), [self.tous[0].pk])

    def test_l_ordre_choisi_par_le_syndicat_est_conserve(self):
        from cms.models import CarouselArticle
        for rang, art in enumerate([self.tous[3], self.tous[1]]):
            CarouselArticle.objects.create(page=self.site, article=art,
                                           sort_order=rang)
        carrousel = self._carrousel()
        self.assertEqual(carrousel[:2], [self.tous[3].pk, self.tous[1].pk])

    def test_aucun_doublon_entre_epingles_et_complement(self):
        from cms.models import CarouselArticle
        CarouselArticle.objects.create(page=self.site, article=self.tous[0],
                                       sort_order=0)
        carrousel = self._carrousel()
        self.assertEqual(len(carrousel), len(set(carrousel)))

    def test_cinq_epingles_tiennent_tous(self):
        from cms.models import CarouselArticle
        for rang, art in enumerate(self.tous[:5]):
            CarouselArticle.objects.create(page=self.site, article=art,
                                           sort_order=rang)
        self.assertEqual(len(self._carrousel()), 5)


class ManchetteChoisieParLeSyndicatTest(TestCase):
    """La manchette se choisit, comme le diaporama — Arnaud, 12/09/2026.

    L'accueil d'un syndicat a DEUX zones et une seule case les désignait :
    « À la une de mon syndicat » pilotait en réalité le DIAPORAMA, tandis que la
    manchette — les cartes situées juste dessous — prenait mécaniquement les six
    derniers articles illustrés, sans commande possible. Arnaud : « il faut
    choisir les articles de la manchette et du carrousel ».

    Même règle que pour le diaporama, et c'est tout l'intérêt de passer par le
    même helper : les articles cochés tiennent la tête, le reste comble les
    places libres. Mettre un article à la une ne doit pas en chasser cinq — la
    leçon du 15/08/2026.
    """

    def _articles(self, n, prefixe):
        from wagtail.images.models import Image
        from wagtail.images.tests.utils import get_test_image_file
        faits = []
        for i in range(n):
            img = Image.objects.create(title=f'img{prefixe}{i}',
                                       file=get_test_image_file())
            art = make_article_page(section_slug='13', title=f'{prefixe} {i}',
                                    slug=f'{prefixe}-{i}')
            art.featured_image = img
            art.save()
            faits.append(art)
        return faits

    def setUp(self):
        self.site = _ensure_section_page(slug='13', name='CNT-SO 13')
        self.site.section_type = 'regional'
        self.site.save()
        self.tous = self._articles(12, 'art')

    def _zones(self):
        reponse = self.client.get('/13/')
        return ([a.pk for a in reponse.context['carousel_articles']],
                [a.pk for a in reponse.context['manchette_articles']])

    def test_sans_choix_la_manchette_se_remplit_toute_seule(self):
        _, manchette = self._zones()
        self.assertEqual(len(manchette), 6)

    def test_un_article_a_la_une_tient_la_tete(self):
        vieux = self.tous[0]          # le plus ancien : jamais là par défaut
        vieux.in_manchette = True
        vieux.save()
        _, manchette = self._zones()
        self.assertEqual(manchette[0], vieux.pk, "l'article choisi n'est pas en tête")

    def test_un_article_a_la_une_n_en_chasse_pas_cinq(self):
        """Le travers corrigé sur le diaporama le 15/08 ne doit pas renaître
        ici : cocher une case ne vide pas la zone."""
        self.tous[0].in_manchette = True
        self.tous[0].save()
        _, manchette = self._zones()
        self.assertEqual(len(manchette), 6, 'cocher un article a vidé la manchette')

    def test_coche_aux_deux_il_est_aux_deux(self):
        """Règle inversée le 24/09/2026 (décision d'Arnaud). Jusque-là, un
        article du diaporama était retiré de la une pour éviter les doublons
        (défaut constaté sur /13/ le 31/08) — mais un article COCHÉ pour la une
        disparaissait alors de la une : le « 29 septembre » d'Éducation.

        On coche les DEUX cases sur l'article — le geste réel d'un rédacteur —
        plutôt que de créer le `CarouselArticle` à la main : `ArticlePage.save()`
        synchronise les deux sens, si bien qu'un enregistrement avec
        `in_carousel=False` supprime l'épingle qu'on vient de poser. C'est ce
        qui faisait échouer ce test à l'écriture.
        """
        art = self.tous[0]
        art.in_carousel = True
        art.in_manchette = True
        art.save()
        carrousel, manchette = self._zones()
        self.assertIn(art.pk, carrousel)
        self.assertIn(art.pk, manchette)

    def test_aucun_doublon_dans_la_manchette(self):
        self.tous[1].in_manchette = True
        self.tous[1].save()
        _, manchette = self._zones()
        self.assertEqual(len(manchette), len(set(manchette)))


class AucunCompteExposeAuxRedacteursTest(TestCase):
    """Le champ « Compte utilisateur auteur » offrait à chaque rédacteur la
    liste de TOUS les comptes, superusers compris — le seul endroit du
    formulaire qui échappait au cloisonnement (relevé par Arnaud, 16/08/2026).

    Il n'était lu qu'à un endroit, en repli du flux RSS quand « Auteur » est
    vide : 0 article sur 1709 s'en servait, 1709 sur 1709 remplissaient
    « Auteur ». Supprimé plutôt que borné — deux champs pour désigner un auteur,
    c'était un de trop.
    """

    def setUp(self):
        from django.contrib.auth.models import User, Group
        self.site = _ensure_section_page(slug='13', name='CNT-SO 13')
        User.objects.create_superuser('patron-secret', 'p@x.fr', 'x')
        User.objects.create_user('redac-voisin-secret', 'v@x.fr', 'x')
        self.redac = User.objects.create_user('redac-13', 'r@x.fr', 'x')
        self.redac.is_staff = True
        self.redac.save()
        for nom in ('redacteur', 'redacteur_13'):
            groupe, _ = Group.objects.get_or_create(name=nom)
            self.redac.groups.add(groupe)
        self.client.force_login(self.redac)
        self.art = make_article_page(section_slug='13', title='Au 13',
                                     slug='au-13-auteur')

    def _formulaire(self):
        return self.client.get(
            f'/cms/snippets/cms/articlepage/edit/{self.art.pk}/').content.decode()

    def test_le_champ_a_disparu_du_formulaire(self):
        self.assertNotIn('author_user', self._formulaire())

    def test_aucun_nom_de_compte_ne_fuit(self):
        """Le vrai enjeu n'est pas le champ mais ce qu'il montrait."""
        html = self._formulaire()
        for compte in ('patron-secret', 'redac-voisin-secret'):
            with self.subTest(compte=compte):
                self.assertNotIn(compte, html)

    def test_plus_aucun_auteur_a_saisir(self):
        """Depuis le 24/09/2026, l'article est signé par son syndicat
        (`ArticlePage.signature`) : plus de champ « Auteur » à remplir, où
        traînaient des identifiants WordPress (décision d'Arnaud)."""
        self.assertNotIn('id_author_name', self._formulaire())

    def test_le_modele_n_a_plus_ce_champ(self):
        champs = {f.name for f in ArticlePage._meta.get_fields()}
        self.assertNotIn('author_user', champs)

    def test_le_flux_rss_donne_toujours_un_auteur(self):
        """Le repli supprimé ne doit pas laisser un flux sans auteur."""
        from content.feeds import LatestArticlesFeed
        art = make_article_page(section_slug='principal', title='Sans auteur',
                                slug='sans-auteur-rss')
        art.author_name = ''
        art.save()
        self.assertEqual(LatestArticlesFeed().item_author_name(art), 'CNT-SO')


class DeduplicationDesImagesImporteesTest(TestCase):
    """`migrate_images` recréait les mêmes images à chaque exécution.

    Il cherchait l'image déjà importée sur `file=<chemin relatif>`, mais
    `AbstractImage.get_upload_to()` passe le nom entier dans `get_valid_name()`
    et supprime donc les barres obliques : « uploads/2019/02/casque.png » est
    stocké « original_images/uploads201902casque.png ». La recherche ne pouvait
    jamais aboutir (relevé par Arnaud, 16/08/2026).
    """

    def setUp(self):
        import os
        import tempfile
        from wagtail.images.tests.utils import get_test_image_file
        self.media = tempfile.mkdtemp()
        # Un fichier posé dans une ARBORESCENCE : c'est elle qui déclenchait
        # l'aplatissement, donc un fichier à la racine ne prouverait rien.
        dossier = os.path.join(self.media, 'uploads', '2019', '02')
        os.makedirs(dossier, exist_ok=True)
        self.chemin = os.path.join(dossier, 'affiche-greve.png')
        with open(self.chemin, 'wb') as f:
            f.write(get_test_image_file().file.getvalue())
        self.url = '/media/uploads/2019/02/affiche-greve.png'

    def tearDown(self):
        import shutil
        shutil.rmtree(self.media, ignore_errors=True)

    def _importe(self):
        """Cache vidé à chaque appel : on simule une nouvelle exécution."""
        from cms.management.commands.migrate_images import _find_or_create_wagtail_image
        return _find_or_create_wagtail_image(self.url, self.media, {})

    def test_deux_executions_ne_creent_qu_une_image(self):
        from wagtail.images import get_image_model
        W = get_image_model()
        depart = W.objects.count()

        premiere = self._importe()
        self.assertIsNotNone(premiere, "l'image aurait dû être créée")
        self.assertEqual(W.objects.count(), depart + 1)

        seconde = self._importe()
        self.assertEqual(seconde.pk, premiere.pk,
                         "la seconde exécution doit retrouver la première image")
        self.assertEqual(W.objects.count(), depart + 1,
                         "aucun doublon ne doit être créé")

    def test_l_empreinte_est_memorisee_des_la_creation(self):
        """Sans elle, la recherche repartirait sur la présélection par nom —
        or Wagtail ne remplit `file_hash` qu'à la demande."""
        image = self._importe()
        self.assertTrue(image.file_hash)

    def test_le_chemin_stocke_est_bien_aplati(self):
        """Contrôle du diagnostic lui-même : si Wagtail cessait d'aplatir, la
        déduplication par nom redeviendrait possible et ce test le signalerait."""
        image = self._importe()
        self.assertNotIn('uploads/2019/02', image.file.name)
        self.assertIn('affiche-greve', image.file.name)


class CategorieFourreToutInterditeTest(TestCase):
    """« Non classé » ne doit plus pouvoir revenir.

    WordPress en collait une par site : la production en comptait six, portant
    45 articles publiés, étiquetés « NON CLASSÉ » sur le site et jusque dans la
    newsletter. L'import WordPress la saute déjà, mais un réimport des
    catégories est prévu au lancement et rien n'empêchait un autre script de la
    recréer (demandé par Arnaud, 17/08/2026).
    """

    def _refuse(self, **kwargs):
        from django.core.exceptions import ValidationError
        from cms.models import CmsCategory
        with self.assertRaises(ValidationError):
            CmsCategory.objects.create(section_slug='principal', **kwargs)

    def test_le_nom_est_refuse(self):
        self._refuse(name='Non classé', slug='fourre-tout')

    def test_les_variantes_daccent_et_de_casse_sont_refusees(self):
        self._refuse(name='NON CLASSEE', slug='autre')
        self._refuse(name='non classé', slug='encore-autre')

    def test_langlais_de_wordpress_est_refuse(self):
        self._refuse(name='Uncategorized', slug='uncat')

    def test_le_slug_seul_suffit_a_refuser(self):
        """Un import qui poserait un nom présentable sur le slug d'origine."""
        self._refuse(name='Divers', slug='non-classe')

    def test_une_categorie_normale_passe(self):
        from cms.models import CmsCategory
        c = CmsCategory.objects.create(name='Nettoyage', slug='nettoyage',
                                       section_slug='principal')
        self.assertEqual(c.name, 'Nettoyage')

    def test_renommer_une_categorie_existante_la_libere(self):
        """Les six catégories déjà en base doivent pouvoir être corrigées."""
        from cms.models import CmsCategory
        c = CmsCategory(name='Non classé', slug='non-classe', section_slug='principal')
        CmsCategory.objects.bulk_create([c])  # contourne save(), comme l'ancien import
        c = CmsCategory.objects.get(slug='non-classe')
        c.name, c.slug = 'Vie syndicale', 'vie-syndicale'
        c.save()
        self.assertEqual(CmsCategory.objects.get(pk=c.pk).name, 'Vie syndicale')


class ArticleSansCategorieTest(TestCase):
    """Un article sans catégorie est un article perdu.

    Il n'apparaît sur aucune page de rubrique, dans aucune colonne de
    l'accueil, dans aucun sommaire de newsletter : il ne reste joignable que
    par son adresse directe (demandé par Arnaud, 17/08/2026).
    """

    def setUp(self):
        from content.tests import make_cms_category, _get_article_parent
        self.cat = make_cms_category(name='Nettoyage', slug='nettoyage')
        self.parent = _get_article_parent()

    def _formulaire(self, categories):
        from cms.models import ArticlePage
        donnees = {
            'title': 'Grève au nettoyage',
            'slug': 'greve-nettoyage',
            'section_slug': 'principal',
            'body-count': '0',
            'cms_categories': [c.pk for c in categories],
        }
        # Le formulaire réellement servi dans /cms/, construit par Wagtail à
        # partir de l'edit_handler — `base_form_class` seule n'a pas de modèle.
        classe = ArticlePage.get_edit_handler().get_form_class()
        return classe(data=donnees, instance=ArticlePage(), parent_page=self.parent)

    def test_la_redaction_refuse_un_article_sans_categorie(self):
        form = self._formulaire([])
        self.assertFalse(form.is_valid())
        self.assertIn('cms_categories', form.errors)
        self.assertIn('Personne ne le retrouvera', str(form.errors['cms_categories']))

    def test_un_article_categorise_passe(self):
        form = self._formulaire([self.cat])
        form.is_valid()
        self.assertNotIn('cms_categories', form.errors)

    def test_les_scripts_dimport_restent_libres(self):
        """`Page.save()` de Wagtail appelle `full_clean()` : une règle posée
        sur le modèle aurait bloqué tout import, qui crée légitimement la page
        avant de lui attacher ses catégories."""
        from content.tests import make_article_page
        art = make_article_page(section_slug='principal', title='Import sans catégorie',
                                slug='import-sans-categorie')
        self.assertTrue(ArticlePage.objects.filter(pk=art.pk).exists())


class PagesDuSyndicatTest(TestCase):
    """« Je vais dans rédaction pages et c'est vide » (Arnaud, 18/08/2026).

    Le contact et l'adhésion ne sont pas des pages du CMS : le site les
    fabrique pour tous les syndicats. Leurs réglages restaient dispersés entre
    la fiche du syndicat et la configuration du formulaire — deux endroits où
    personne ne pense à chercher « une page ».
    """

    def setUp(self):
        self.client = Client()
        self.stucs = make_stucs_section()
        self.user = make_superuser()
        self.client.force_login(self.user)
        session = self.client.session
        session['cms_current_site_id'] = self.stucs.pk
        session.save()

    def _page(self):
        return self.client.get('/cms/pages-du-syndicat/')

    def test_la_page_repond(self):
        r = self._page()
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, f'Les pages de {self.stucs.title}')

    def test_elle_mene_a_la_fiche_pour_nous_rejoindre(self):
        r = self._page()
        self.assertContains(r, 'Nous rejoindre')
        self.assertContains(r, f'/cms/snippets/cms/sectionpage/edit/{self.stucs.pk}/')

    def test_elle_mene_a_la_config_du_formulaire_pour_le_contact(self):
        r = self._page()
        self.assertContains(r, '/cms/snippets/content/formulairecontact/')

    def test_elle_montre_les_pages_publiques(self):
        r = self._page()
        for chemin in ('/stucs/rejoindre/', '/stucs/contact/', '/stucs/ressources/'):
            self.assertContains(r, chemin)

    def test_elle_signale_un_contact_sans_destinataire(self):
        from content.models import FormulaireContact
        FormulaireContact.objects.filter(site=self.stucs).delete()
        r = self._page()
        self.assertContains(r, "n&#x27;est configuré")

    def test_domaine_autonome_ne_double_pas_le_slug(self):
        """Sans garde, on obtenait https://stucs.cnt-so.org/stucs/contact/ —
        servi au prix d'une redirection — voire le domaine écrit deux fois."""
        self.stucs.custom_domain = 'stucs.cnt-so.org'
        self.stucs.save(update_fields=['custom_domain'])
        r = self._page()
        html = r.content.decode()
        self.assertIn('https://stucs.cnt-so.org/contact/', html)
        self.assertNotIn('https://stucs.cnt-so.org/stucs/', html)
        self.assertNotIn('cnt-so.orghttps://', html)

    def test_entree_de_menu_presente(self):
        r = self.client.get('/cms/')
        self.assertContains(r, '/cms/pages-du-syndicat/')


class EcranDeRedactionTest(TestCase):
    """L'écran où l'on écrit un article — refonte du 31/08/2026.

    Arnaud : « l'interface de création des articles est catastrophique […]
    l'article lui-même est noyé sous les autres infos ». Mesuré au navigateur
    sur `/cms/snippets/cms/articlepage/add/` en 1440×900 : la zone d'écriture
    était un bouton « + » de trente pixels, sous une étiquette « Body », à
    513 px du haut, derrière 79 px de barre syndicat, une minimap et
    32 bulles de commentaire pour zéro commentaire en base.
    """

    def setUp(self):
        self.section = _ensure_section_page(slug='principal', name='CNT-SO',
                                            site_type='main')

    # ── Le champ s'annonce en français ────────────────────────────────────────

    def test_le_champ_du_corps_porte_un_nom_lisible(self):
        champ = ArticlePage._meta.get_field('body')
        self.assertEqual(str(champ.verbose_name), "L'article")
        self.assertIn('bouton +', str(champ.help_text))

    def test_le_corps_dune_page_aussi(self):
        self.assertEqual(str(ContentPage._meta.get_field('body').verbose_name),
                         "La page")

    def test_le_corps_dune_page_vient_en_premier(self):
        """Il arrivait quatrième, après l'extrait, l'image et l'auteur."""
        champs = [p.field_name for p in ContentPage.content_panels
                  if hasattr(p, 'field_name')]
        self.assertLess(champs.index('body'), champs.index('excerpt'))
        self.assertLess(champs.index('body'), champs.index('featured_image'))

    # ── Un cadre de saisie ouvert d'office ────────────────────────────────────

    @staticmethod
    def _classe_de_formulaire():
        """`ArticlePageForm` est une base sans Meta.model : la classe concrète
        est fabriquée par Wagtail à partir des panneaux."""
        return ArticlePage.get_edit_handler().get_form_class()

    def _form(self, **kwargs):
        return self._classe_de_formulaire()(instance=ArticlePage(), **kwargs)

    def test_un_article_neuf_souvre_sur_un_bloc_de_texte(self):
        corps = self._form().initial.get('body')
        self.assertIsNotNone(corps, "aucun bloc : l'écran s'ouvrirait sur un « + »")
        self.assertEqual([b.block_type for b in corps], ['rich_text'])

    def test_un_article_existant_nest_pas_touche(self):
        article = make_article_page(section_slug='principal', title='Déjà écrit',
                                    slug='deja-ecrit')
        form = self._classe_de_formulaire()(instance=article)
        self.assertEqual([b.block_type for b in (form.initial.get('body') or [])],
                         [b.block_type for b in article.body])

    # ── …et refermé si personne n'y écrit ─────────────────────────────────────

    @staticmethod
    def _saisie_riche(texte):
        """Ce que l'éditeur Draftail envoie réellement : du contentstate JSON,
        et non du HTML. Un cadre resté vide arrive avec un texte vide."""
        import json
        return json.dumps({
            'blocks': [{'key': 'aaaaa', 'text': texte, 'type': 'unstyled',
                        'depth': 0, 'inlineStyleRanges': [], 'entityRanges': []}],
            'entityMap': {},
        })

    def _poste(self, blocs, titre='Essai'):
        """Soumet le formulaire comme le fait le navigateur et rend le corps
        retenu. `blocs` : une liste de (type, {suffixe: valeur})."""
        categorie = make_cms_category(name='Actions', slug='actions-essai',
                                      section_slug='principal')
        donnees = {
            'title': titre,
            'slug': 'essai-corps',
            'cms_categories': [categorie.pk],
            'body-count': str(len(blocs)),
        }
        for i, (typ, champs) in enumerate(blocs):
            donnees[f'body-{i}-type'] = typ
            donnees[f'body-{i}-id'] = f'bloc{i}'
            donnees[f'body-{i}-order'] = str(i)
            donnees[f'body-{i}-deleted'] = ''
            for suffixe, valeur in champs.items():
                donnees[f'body-{i}-value{suffixe}'] = valeur
        form = self._classe_de_formulaire()(data=donnees, instance=ArticlePage())
        self.assertTrue(form.is_valid(), form.errors.as_text())
        return form.cleaned_data.get('body')

    def test_un_bloc_de_texte_laisse_vide_ne_senregistre_pas(self):
        """Sinon chaque article créé porterait un <div class="rich-text"></div>
        et un extrait faussé, `save()` reprenant l'extrait du début du corps."""
        corps = self._poste([('rich_text', {'': self._saisie_riche('')})])
        self.assertEqual(list(corps or []), [])

    def test_un_paragraphe_reduit_a_un_retour_ligne_compte_pour_vide(self):
        """Ce que l'ancien contenu WordPress porte parfois en base : <p><br/></p>.
        Testé sur le crible lui-même — Draftail, lui, n'envoie que du vide."""
        from cms.models import ArticlePageForm
        bloc = ArticlePage._meta.get_field('body').to_python(
            [{'type': 'rich_text', 'value': '<p><br/></p>', 'id': 'x'}])[0]
        self.assertTrue(ArticlePageForm._bloc_de_texte_vide(bloc))

    def test_un_espace_insecable_seul_compte_pour_vide(self):
        from cms.models import ArticlePageForm
        bloc = ArticlePage._meta.get_field('body').to_python(
            [{'type': 'rich_text', 'value': '<p>&nbsp;</p>', 'id': 'x'}])[0]
        self.assertTrue(ArticlePageForm._bloc_de_texte_vide(bloc))

    def test_un_bloc_de_texte_rempli_est_conserve(self):
        corps = self._poste([('rich_text',
                              {'': self._saisie_riche('Grève au nettoyage')})])
        self.assertEqual([b.block_type for b in corps], ['rich_text'])
        self.assertIn('Grève', str(corps[0].value))

    def test_seuls_les_blocs_de_texte_sont_nettoyes(self):
        """Un séparateur ne porte aucun texte : il ne doit pas passer pour vide."""
        corps = self._poste([
            ('separateur', {'-type': 'filet', '-couleur': ''}),
            ('rich_text', {'': self._saisie_riche('')}),
        ])
        self.assertEqual([b.block_type for b in corps], ['separateur'])


class DecorDeLecranDeRedactionTest(TestCase):
    """Ce que l'écran d'édition ne doit plus afficher.

    Test de gabarit : on vérifie que les règles partent bien dans la page —
    la preuve visuelle (0 ancre, 0 bulle, minimap masquée) a été relevée au
    navigateur, ces assertions gardent le CSS de disparaître par mégarde.
    """

    def setUp(self):
        _ensure_section_page(slug='principal', name='CNT-SO', site_type='main')
        self.article = make_article_page(section_slug='principal',
                                         title='À relire', slug='a-relire')
        self.client.force_login(make_superuser('decor-admin'))

    def _html(self):
        # L'écran que les rédacteurs ouvrent réellement. L'éditeur de pages de
        # Wagtail, que ce test visait, renvoie désormais vers lui (11/09/2026) —
        # et le test du panneau de commentaires passait alors sur une page vide.
        r = self.client.get(f'/cms/snippets/cms/articlepage/edit/{self.article.pk}/')
        self.assertEqual(r.status_code, 200)
        return r.content.decode()

    def test_la_minimap_et_son_bouton_tout_replier_sont_retires(self):
        # « Tout replier » est rendu PAR la minimap : masquer le conteneur
        # retire les deux (vérifié dans le DOM le 31/08/2026).
        self.assertIn('[data-minimap-container] { display: none; }', self._html())

    def test_les_ancres_de_panneau_sont_retirees(self):
        self.assertIn('[data-panel-anchor] { display: none !important; }', self._html())

    def test_le_panneau_de_commentaires_a_disparu(self):
        """0 commentaire en base pour 1710 articles : le réglage Wagtail retire
        les bulles ET le panneau latéral."""
        self.assertNotIn('data-side-panel="comments"', self._html())


class RegroupementDesCategoriesTest(TestCase):
    """Un groupe ne se justifie que s'il distingue quelque chose.

    Arnaud, 31/08/2026 : « tu mets des titres avec une seule catégorie en
    dessous, ça fait doublon et n'a pas de sens ». Douze des quinze en-têtes de
    la confédération étaient dans ce cas.

    Mais le regroupement reste indispensable là où il porte du sens : le 13 a
    sept catégories « Actualités - luttes », une par secteur, dont cinq portent
    exactement le même nom. Les deux besoins tiennent dans une seule règle.
    """

    def setUp(self):
        _ensure_section_page(slug='principal', name='CNT-SO', site_type='main')

    def _choix(self, categories_du_champ):
        from django import forms
        from cms.models import CmsCategory
        from cms.wagtail_hooks import IterateurCategoriesGroupees
        champ = forms.ModelMultipleChoiceField(queryset=categories_du_champ)
        champ.iterator = IterateurCategoriesGroupees
        champ.queryset = categories_du_champ  # c'est l'affectation qui recharge
        return list(champ.choices)

    def test_une_categorie_sans_enfant_n_a_pas_de_titre(self):
        make_cms_category(name='Culture', slug='culture')
        make_cms_category(name='Droit', slug='droit')
        from cms.models import CmsCategory
        choix = self._choix(CmsCategory.objects.all())
        titres = [nom for nom, _ in choix if nom]
        self.assertEqual(titres, [], f"titres en doublon : {titres}")

    def test_un_parent_avec_plusieurs_enfants_garde_son_titre(self):
        from cms.models import CmsCategory
        parent = make_cms_category(name='Syndicalisme', slug='syndicalisme')
        make_cms_category(name='Nettoyage', slug='nettoyage', parent=parent)
        make_cms_category(name='Commerce', slug='commerce', parent=parent)
        choix = self._choix(CmsCategory.objects.all())
        titres = [nom for nom, _ in choix if nom]
        self.assertEqual(titres, ['Syndicalisme'])

    def test_des_homonymes_restent_discernables_par_leur_parent(self):
        """Le cas du 13 : sans le groupe, deux cases identiques côte à côte."""
        from cms.models import CmsCategory
        educ = make_cms_category(name='Education', slug='educ')
        net = make_cms_category(name='Nettoyage', slug='net')
        for parent, slug in ((educ, 'al-educ'), (net, 'al-net')):
            make_cms_category(name='Actualités - luttes', slug=slug, parent=parent)
            make_cms_category(name='Brèves', slug=f'br-{slug}', parent=parent)
        choix = self._choix(CmsCategory.objects.all())
        titres = [nom for nom, _ in choix if nom]
        self.assertEqual(sorted(titres), ['Education', 'Nettoyage'])

    def test_les_categories_seules_viennent_avant_les_arbres(self):
        from cms.models import CmsCategory
        parent = make_cms_category(name='Syndicalisme', slug='syndicalisme')
        make_cms_category(name='Nettoyage', slug='nettoyage', parent=parent)
        make_cms_category(name='Commerce', slug='commerce', parent=parent)
        make_cms_category(name='Droit', slug='droit')
        choix = self._choix(CmsCategory.objects.all())
        self.assertEqual(choix[0][0], '', "les catégories simples ne sont pas en tête")


class SitesOuLonEcritTest(TestCase):
    """STAA et TAS ont leur propre site : on ne rédige pas chez eux.

    Leur fiche doit rester — elle porte l'`external_url` qui alimente le menu
    et le cartouche « réseau ». Seul le sélecteur de syndicat les écarte.
    """

    def setUp(self):
        self.conf = _ensure_section_page(slug='principal', name='CNT-SO',
                                         site_type='main')
        self.staa = _ensure_section_page(slug='staa', name='STAA')
        self.staa.external_url = 'https://staa-cnt-so.org/'
        self.staa.save(update_fields=['external_url'])

    def test_un_site_externe_n_est_pas_proposé_a_la_redaction(self):
        from cms.site_context import sites_de_redaction
        slugs = set(sites_de_redaction().values_list('slug', flat=True))
        self.assertIn('principal', slugs)
        self.assertNotIn('staa', slugs)

    def test_la_fiche_du_site_externe_survit(self):
        """Le menu et le flux réseau en dépendent : on cache, on ne supprime pas."""
        from cms.models import SectionPage
        self.assertTrue(SectionPage.objects.filter(slug='staa').exists())
        self.assertEqual(SectionPage.objects.get(slug='staa').external_url,
                         'https://staa-cnt-so.org/')

    def test_le_selecteur_du_chef_les_ecarte_aussi(self):
        from django.test import RequestFactory
        from cms.site_context import get_available_sites
        req = RequestFactory().get('/')
        req.user = make_superuser('selecteur-admin')
        req.session = {}
        slugs = set(get_available_sites(req).values_list('slug', flat=True))
        self.assertNotIn('staa', slugs)


class RangeCategoriesConfTest(TestCase):
    """Trois défauts francs de l'arbre confédéral, et rien d'autre.

    La note de chantier annonçait « 64 recopies à dédoublonner ». Vérification
    faite sur les données de production le 01/09/2026, c'était faux : les cinq
    groupes homonymes du 13 (« Vos droits » ×6, « Revendiquons ! » ×7…) sont sa
    taxonomie par secteur, pas des doublons. Les fusionner aurait détruit
    l'organisation du plus gros syndicat du réseau. La commande n'y touche pas,
    et un test le vérifie.
    """

    def setUp(self):
        _ensure_section_page(slug='principal', name='CNT-SO', site_type='main')
        self.syndicalisme = make_cms_category(name='Syndicalisme',
                                              slug='syndicalisme')
        self.occitanie = make_cms_category(name='CNT-SO Occitanie',
                                           slug='cnt-so-occitanie')

    def _cat(self, **kw):
        return make_cms_category(section_slug='principal', **kw)

    def _articles(self, categorie, n, prefixe):
        return [make_article_page(section_slug='principal', title=f'{prefixe}{i}',
                                  slug=f'{prefixe}-{i}', categories=[categorie])
                for i in range(n)]

    def _lancer(self, appliquer=False):
        from django.core.management import call_command
        from io import StringIO
        sortie = StringIO()
        args = ['range_categories_conf'] + (['--appliquer'] if appliquer else [])
        call_command(*args, stdout=sortie)
        return sortie.getvalue()

    # ── 1. les deux Gard ─────────────────────────────────────────────────────

    def _poser_les_deux_gard(self):
        gros = self._cat(name='Gard', slug='gard', parent=self.syndicalisme)
        petit = self._cat(name='Gard', slug='gard-cnt-so-occitanie',
                          parent=self.occitanie)
        self._articles(gros, 4, 'g')
        self._articles(petit, 1, 'p')
        return gros, petit

    def test_a_blanc_la_commande_n_ecrit_rien(self):
        from cms.models import CmsCategory
        self._poser_les_deux_gard()
        avant = CmsCategory.objects.count()
        sortie = self._lancer()
        self.assertIn('constat seul', sortie)
        self.assertEqual(CmsCategory.objects.count(), avant)

    def test_les_deux_gard_fusionnent_sans_perdre_d_article(self):
        from cms.models import CmsCategory
        gros, petit = self._poser_les_deux_gard()
        liens_avant = CmsCategory.articles.through.objects.count()
        self._lancer(appliquer=True)
        self.assertFalse(CmsCategory.objects.filter(pk=petit.pk).exists())
        gros.refresh_from_db()
        self.assertEqual(gros.articles.count(), 5, "un article a été perdu")
        self.assertEqual(CmsCategory.articles.through.objects.count(), liens_avant)

    def test_le_gard_survivant_passe_sous_occitanie(self):
        """Le Gard est un département, pas un secteur d'activité."""
        gros, _ = self._poser_les_deux_gard()
        self._lancer(appliquer=True)
        gros.refresh_from_db()
        self.assertEqual(gros.parent_id, self.occitanie.pk)

    def test_un_article_rattache_aux_deux_ne_produit_pas_de_doublon(self):
        """La contrainte d'unicité de la table de liaison refuserait la ligne."""
        from cms.models import CmsCategory
        gros, petit = self._poser_les_deux_gard()
        commun = make_article_page(section_slug='principal', title='Les deux',
                                   slug='les-deux', categories=[gros, petit])
        self._lancer(appliquer=True)
        self.assertEqual(
            CmsCategory.articles.through.objects.filter(
                articlepage_id=commun.pk, cmscategory_id=gros.pk).count(), 1)

    # ── 2. le niveau vide des transports ─────────────────────────────────────

    def test_le_niveau_vide_disparait_et_son_enfant_remonte(self):
        from cms.models import CmsCategory
        niveau = self._cat(name="Syndicat national des transports et de l'aménagement",
                           slug='snt', parent=self.syndicalisme)
        enfant = self._cat(name='Transport - logistique', slug='transport-log',
                           parent=niveau)
        self._articles(enfant, 4, 't')
        self._lancer(appliquer=True)
        self.assertFalse(CmsCategory.objects.filter(pk=niveau.pk).exists())
        enfant.refresh_from_db()
        self.assertEqual(enfant.parent_id, self.syndicalisme.pk)
        self.assertEqual(enfant.articles.count(), 4)

    def test_un_niveau_qui_porte_des_articles_n_est_pas_supprime(self):
        """Garde-fou : on ne retire qu'un niveau réellement vide."""
        from cms.models import CmsCategory
        niveau = self._cat(name="Syndicat national des transports et de l'aménagement",
                           slug='snt', parent=self.syndicalisme)
        self._articles(niveau, 2, 'x')
        sortie = self._lancer(appliquer=True)
        self.assertTrue(CmsCategory.objects.filter(pk=niveau.pk).exists())
        self.assertIn('porte des articles', sortie)

    # ── 3. le STAA sous le STUCS ─────────────────────────────────────────────

    def test_le_staa_sort_de_sous_le_stucs(self):
        stucs = self._cat(name='Syndicat des travailleur·euses uni·es (STUCS)',
                          slug='stucs-cat', parent=self.syndicalisme)
        staa = self._cat(name='Syndicat des Travailleur.euse.s Artistes-Auteurs (STAA)',
                         slug='staa-cat', parent=stucs)
        self._lancer(appliquer=True)
        staa.refresh_from_db()
        self.assertEqual(staa.parent_id, self.syndicalisme.pk)

    # ── ce à quoi la commande ne doit PAS toucher ────────────────────────────

    def test_la_commande_ne_touche_a_aucun_autre_syndicat(self):
        """Elle est confédérale, et doit le rester.

        « Vos droits » existe six fois sur le 13, une par secteur : ce ne sont
        pas des doublons mais sa taxonomie, et une fusion générique la
        détruirait. On pose en plus DEUX « Gard » sur le 13 — le motif même que
        la commande recherche — pour que le test morde si elle élargissait un
        jour sa portée : la première version se contentait de compter les
        catégories du 13 et passait même en retirant le filtre
        `section_slug='principal'`.
        """
        from cms.models import CmsCategory
        _ensure_section_page(slug='13', name='CNT-SO 13')
        secteurs = [make_cms_category(name=n, slug=n.lower(), section_slug='13')
                    for n in ('Nettoyage', 'BTP', 'Interpro')]
        for s in secteurs:
            make_cms_category(name='Vos droits', slug=f'vos-droits-{s.slug}',
                              section_slug='13', parent=s)
        make_cms_category(name='Gard', slug='gard-13', section_slug='13',
                          parent=secteurs[0])
        make_cms_category(name='Gard', slug='gard-13-bis', section_slug='13',
                          parent=secteurs[1])
        self._poser_les_deux_gard()   # le vrai défaut, sur la conf

        def empreinte():
            return sorted(CmsCategory.objects.exclude(section_slug='principal')
                          .values_list('pk', 'name', 'slug', 'parent_id'))

        avant = empreinte()
        self._lancer(appliquer=True)
        self.assertEqual(empreinte(), avant,
                         "la commande a modifié un syndicat qui n'est pas la conf")

    def test_relancee_deux_fois_elle_ne_fait_rien_de_plus(self):
        from cms.models import CmsCategory
        self._poser_les_deux_gard()
        self._lancer(appliquer=True)
        apres_un = CmsCategory.objects.count()
        sortie = self._lancer(appliquer=True)
        self.assertEqual(CmsCategory.objects.count(), apres_un)
        self.assertIn('déjà rangé', sortie)


class HarmoniseEcritureInclusiveTest(TestCase):
    """Une seule graphie inclusive, et rien d'autre ne bouge.

    Six graphies cohabitaient en production pour le même mot (relevé le
    01/09/2026). Arbitrage d'Arnaud : le point médian partout.

    Deux garanties tiennent tout le reste : **les slugs ne changent pas** —
    sinon toutes les adresses de catégorie casseraient — et **les mots ne
    changent pas** : « Livreurs » reste au masculin, « Auteur.e.s » devient
    « Auteur·es » et non « auteur·ices ». Passer d'un mot à un autre serait un
    choix éditorial distinct, qui n'a pas été fait.
    """

    def setUp(self):
        _ensure_section_page(slug='principal', name='CNT-SO', site_type='main')
        _ensure_section_page(slug='auvergne', name='CNT-SO Auvergne')

    def _lancer(self, appliquer=False):
        from django.core.management import call_command
        from io import StringIO
        sortie = StringIO()
        args = ['harmonise_ecriture_inclusive'] + (['--appliquer'] if appliquer else [])
        call_command(*args, stdout=sortie)
        return sortie.getvalue()

    def test_a_blanc_rien_n_est_ecrit(self):
        cat = make_cms_category(name='Travailleurs.euses sans-papiers',
                                slug='sans-papiers', section_slug='principal')
        self._lancer()
        cat.refresh_from_db()
        self.assertEqual(cat.name, 'Travailleurs.euses sans-papiers')

    def test_les_points_deviennent_des_points_medians(self):
        cat = make_cms_category(name='Travailleurs.euses sans-papiers',
                                slug='sans-papiers', section_slug='principal')
        self._lancer(appliquer=True)
        cat.refresh_from_db()
        self.assertEqual(cat.name, 'Travailleur·euses sans-papiers')

    def test_le_trait_d_union_aussi(self):
        cat = make_cms_category(name='Travailleur-euses de la terre',
                                slug='terre', section_slug='principal')
        self._lancer(appliquer=True)
        cat.refresh_from_db()
        self.assertEqual(cat.name, 'Travailleur·euses de la terre')

    def test_le_slug_ne_bouge_jamais(self):
        """C'est la garantie qui protège toutes les adresses de catégorie."""
        cat = make_cms_category(name='Étudiant-es', slug='etudiant-es',
                                section_slug='principal')
        self._lancer(appliquer=True)
        cat.refresh_from_db()
        self.assertEqual(cat.slug, 'etudiant-es')
        self.assertEqual(cat.name, 'Étudiant·es')

    def test_les_mots_masculins_sont_laisses_tels_quels(self):
        """« Livreurs » n'est pas féminisé : ce serait un autre arbitrage."""
        cat = make_cms_category(
            name='Livreurs & travailleurs.euses des plateformes',
            slug='plateformes', section_slug='principal')
        self._lancer(appliquer=True)
        cat.refresh_from_db()
        self.assertEqual(cat.name,
                         'Livreurs & travailleur·euses des plateformes')
        self.assertTrue(cat.name.startswith('Livreurs '))

    def test_auteur_reste_auteur(self):
        cat = make_cms_category(name='Artistes et Auteur.e.s', slug='auteurs',
                                section_slug='auvergne')
        self._lancer(appliquer=True)
        cat.refresh_from_db()
        self.assertEqual(cat.name, 'Artistes et Auteur·es')
        self.assertNotIn('ices', cat.name)

    def test_une_categorie_hors_table_est_signalee_pas_modifiee(self):
        """Une catégorie créée depuis mon relevé ne doit pas être touchée en
        silence : la commande la nomme et passe son chemin."""
        cat = make_cms_category(name='Adhérent.e.s inconnus', slug='adherents',
                                section_slug='principal')
        sortie = self._lancer(appliquer=True)
        cat.refresh_from_db()
        self.assertEqual(cat.name, 'Adhérent.e.s inconnus')
        self.assertIn('hors table', sortie)

    def test_un_nom_attendu_mais_absent_est_signale(self):
        sortie = self._lancer()
        self.assertIn('introuvable', sortie)

    def test_relancee_elle_ne_fait_rien_de_plus(self):
        cat = make_cms_category(name='Travailleurs.euses sans-papiers',
                                slug='sans-papiers', section_slug='principal')
        self._lancer(appliquer=True)
        sortie = self._lancer(appliquer=True)
        cat.refresh_from_db()
        self.assertEqual(cat.name, 'Travailleur·euses sans-papiers')
        self.assertIn('déjà au point médian', sortie)

    def test_aucun_article_n_est_touche(self):
        cat = make_cms_category(name='Travailleurs.euses sans-papiers',
                                slug='sans-papiers', section_slug='principal')
        art = make_article_page(section_slug='principal', title='Un article',
                                slug='un-article', categories=[cat])
        self._lancer(appliquer=True)
        art.refresh_from_db()
        self.assertEqual(art.title, 'Un article')
        self.assertEqual(art.cms_categories.count(), 1)


class ImportSansDoublonInterSyndicatsTest(TestCase):
    """Le site WordPress confédéral relayait les articles de ses syndicats.

    Mesuré sur la production le 06/09/2026 : sur les 80 articles que l'ancien
    site propose encore, 30 existent déjà chez nous, rangés sous « stucs »,
    « auvergne », « 13 » ou « poitiers ». La commande d'import ne cherchait le
    doublon que dans la section visée : les relancer aurait fabriqué 30 copies
    sous « principal ».

    `--tous-syndicats` élargit la recherche à tout le site.
    """

    def setUp(self):
        _ensure_section_page(slug='principal', name='CNT-SO', site_type='main')
        _ensure_section_page(slug='stucs', name='STUCS', site_type='sectoral')
        # L'article existe déjà, mais sous le syndicat qui l'a écrit.
        make_article_page(section_slug='stucs', title='Grève au théâtre',
                          slug='greve-au-theatre')

    def _lancer(self, tous_syndicats):
        """Import à blanc d'un unique article dont le slug existe sous stucs."""
        from django.core.management import call_command
        from io import StringIO

        post = {
            'id': 999, 'slug': 'greve-au-theatre', 'date': '2026-08-01T10:00:00',
            'title': {'rendered': 'Grève au théâtre'},
            'content': {'rendered': '<p>x</p>'}, 'excerpt': {'rendered': ''},
            'categories': [], 'featured_media': 0,
        }

        def faux_fetch(chemin, params=None):
            return [post] if chemin == '/posts' else []

        sortie = StringIO()
        args = ['import_from_wp_api', '--url', 'https://exemple.test',
                '--section', 'principal', '--dry-run']
        if tous_syndicats:
            args.append('--tous-syndicats')
        with patch('cms.management.commands.import_from_wp_api.Command._fetch_all',
                   side_effect=faux_fetch):
            call_command(*args, stdout=sortie)
        return sortie.getvalue()

    def test_sans_option_larticle_dun_autre_syndicat_serait_recopie(self):
        """Le comportement d'origine, qu'on garde par défaut : c'est un import neuf."""
        self.assertIn('1 créés', self._lancer(tous_syndicats=False))

    def test_avec_option_il_est_reconnu_comme_doublon(self):
        sortie = self._lancer(tous_syndicats=True)
        self.assertIn('0 créés', sortie)
        self.assertIn('1 existants', sortie)


class RepareEntitesHtmlTest(TestCase):
    """54 articles affichaient « Contre l&rsquo;austérité » en toutes lettres.

    `import_from_wp_api._clean_html` retirait les balises sans décoder les
    entités. Le titre étant du texte, Django échappe l'esperluette au rendu :
    le lecteur voyait le code source. Constaté sur la production le 06/09/2026,
    corrigé à la source et réparé en base par cette commande.
    """

    def setUp(self):
        _ensure_section_page(slug='principal', name='CNT-SO', site_type='main')

    def _lancer(self, appliquer=False):
        from django.core.management import call_command
        from io import StringIO
        sortie = StringIO()
        args = ['repare_entites_html'] + ([] if appliquer else ['--dry-run'])
        call_command(*args, stdout=sortie)
        return sortie.getvalue()

    def test_le_titre_est_decode(self):
        art = make_article_page(section_slug='principal', slug='austerite',
                                title='Contre l&rsquo;austérité')
        self._lancer(appliquer=True)
        art.refresh_from_db()
        self.assertEqual(art.title, 'Contre l’austérité')

    def test_les_entites_numeriques_aussi(self):
        art = make_article_page(section_slug='principal', slug='greve',
                                title='Grève le 13 mai &#8211; austérité')
        self._lancer(appliquer=True)
        art.refresh_from_db()
        self.assertEqual(art.title, 'Grève le 13 mai – austérité')

    def test_un_titre_sain_nest_pas_touche(self):
        art = make_article_page(section_slug='principal', slug='sain',
                                title='Grève & solidarité')
        self._lancer(appliquer=True)
        art.refresh_from_db()
        self.assertEqual(art.title, 'Grève & solidarité')

    def test_le_corps_de_larticle_nest_jamais_touche(self):
        """Le corps est du HTML : y décoder les entités créerait des balises."""
        art = make_article_page(section_slug='principal', slug='corps',
                                title='Titre sain',
                                body=[('rich_text',
                                       RichText('<p>Comparer &lt;b&gt; et &amp;</p>'))])
        avant = str(art.body)
        self._lancer(appliquer=True)
        art.refresh_from_db()
        self.assertEqual(str(art.body), avant)

    def test_le_nom_dune_categorie_est_decode(self):
        """Neuf catégories « Actualité &amp; luttes » sont nées le 06/09/2026."""
        cat = make_cms_category(section_slug='principal',
                                name='Actualité &amp; luttes',
                                slug='actualite-luttes-btp')
        self._lancer(appliquer=True)
        cat.refresh_from_db()
        self.assertEqual(cat.name, 'Actualité & luttes')

    def test_lessai_a_blanc_ne_modifie_rien(self):
        art = make_article_page(section_slug='principal', slug='blanc',
                                title='Contre l&rsquo;austérité')
        sortie = self._lancer(appliquer=False)
        art.refresh_from_db()
        self.assertEqual(art.title, 'Contre l&rsquo;austérité')
        self.assertIn('pages corrigées : 1', sortie)


class NettoyageDesChampsWordPressTest(TestCase):
    """`_clean_html` retirait les balises sans décoder les entités.

    C'est la source des 54 titres abîmés. Le test tient les deux moitiés du
    contrat, et l'ordre entre elles.
    """

    def _nettoyer(self, brut):
        from cms.management.commands.import_from_wp_api import Command
        return Command()._clean_html(brut)

    def test_les_balises_sont_retirees(self):
        self.assertEqual(self._nettoyer('<b>Grève</b> générale'), 'Grève générale')

    def test_les_entites_sont_decodees(self):
        self.assertEqual(self._nettoyer('Contre l&rsquo;austérité'),
                         'Contre l’austérité')
        self.assertEqual(self._nettoyer('13 mai &#8211; grève'), '13 mai – grève')

    def test_une_balise_ecrite_par_lauteur_survit(self):
        """L'ordre compte : décoder d'abord transformerait ceci en balise."""
        self.assertEqual(self._nettoyer('Employer &lt;b&gt; en HTML'),
                         'Employer <b> en HTML')


# ── Articles importés : du HTML brut vers un article modifiable ───────────────

class ConversionHtmlModifiableTest(TestCase):
    """L'import rangeait tout l'article dans un unique bloc « HTML brut ».

    Ce bloc est masqué du menu de l'éditeur (`CorpsBlock.BLOCS_MASQUES`) : le
    rédacteur qui ouvrait un article importé tombait sur une zone de code
    source, sans pouvoir corriger une faute ni déplacer une image. Ces tests
    tiennent les deux promesses du convertisseur : ce qui sort est ouvrable
    dans l'éditeur, et rien n'est jamais perdu.
    """

    def setUp(self):
        from wagtail.images import get_image_model
        from wagtail.images.tests.utils import get_test_image_file
        self.Image = get_image_model()
        self.image = self.Image.objects.create(
            title='Affiche', file=get_test_image_file())
        self.src = f'/media/{self.image.file.name}'

    # ── Le convertisseur ──────────────────────────────────────────────────────

    def test_paragraphes_deviennent_du_texte_modifiable(self):
        from cms.conversion_html import html_vers_blocs
        blocs, stats = html_vers_blocs(
            '<p>Premier paragraphe.</p><p>Second <strong>appuyé</strong>.</p>')
        self.assertEqual([b['type'] for b in blocs], ['rich_text'])
        self.assertIn('Premier paragraphe.', blocs[0]['value'])
        self.assertIn('<strong>appuyé</strong>', blocs[0]['value'])
        self.assertEqual(stats['rich_text'], 1)

    def test_tout_texte_produit_s_ouvre_dans_l_editeur(self):
        """La promesse du convertisseur, sur du HTML volontairement sale.

        C'est le défaut du 15/08/2026 : 261 articles s'affichaient en public et
        renvoyaient une erreur 500 dès qu'un rédacteur cliquait « Modifier ».
        """
        from cms.conversion_html import html_vers_blocs, texte_riche_ouvrable
        sales = [
            '<p>Une ligne<br>et la suite</p>',
            '<p>Paragraphe jamais fermé',
            '<ul><li>un<li>deux</ul>',
            '<p>Imbriqué <strong>gras <em>et penché</strong> encore</em></p>',
            '<p>Entités&nbsp;: l&rsquo;aust&eacute;rit&eacute; &amp; le reste</p>',
            '<h3>Titre</h3><p>Texte</p><hr><blockquote>Citation</blockquote>',
        ]
        for html in sales:
            with self.subTest(html=html[:40]):
                for bloc in html_vers_blocs(html)[0]:
                    if bloc['type'] == 'rich_text':
                        self.assertTrue(texte_riche_ouvrable(bloc['value']),
                                        f"bloc inouvrable : {bloc['value']!r}")

    def test_texte_inouvrable_retombe_en_html_brut(self):
        """Plutôt un fragment non modifiable qu'un article qui casse l'éditeur."""
        from unittest.mock import patch
        from cms.conversion_html import html_vers_blocs
        with patch('cms.conversion_html.texte_riche_ouvrable', return_value=False):
            blocs, stats = html_vers_blocs('<p>Un texte que l\'éditeur refuse.</p>')
        self.assertEqual([b['type'] for b in blocs], ['html'])
        self.assertIn("Un texte que l'éditeur refuse.", blocs[0]['value'])
        self.assertEqual(stats['html_conserve'], 1)

    def test_image_sortie_en_bloc_image(self):
        from cms.conversion_html import html_vers_blocs
        blocs, stats = html_vers_blocs(
            f'<p>Avant.</p><img src="{self.src}" alt="Notre affiche"/>'
            f'<p>Après.</p>')
        self.assertEqual([b['type'] for b in blocs],
                         ['rich_text', 'image', 'rich_text'])
        self.assertEqual(blocs[1]['value']['image'], self.image.pk)
        self.assertEqual(blocs[1]['value']['caption'], 'Notre affiche')
        self.assertEqual(stats['image'], 1)
        self.assertEqual(stats['images_perdues'], 0)

    def test_legende_de_figure_reprise(self):
        from cms.conversion_html import html_vers_blocs
        blocs, _ = html_vers_blocs(
            f'<figure><img src="{self.src}"/>'
            f'<figcaption>Manifestation du 1er mai</figcaption></figure>')
        self.assertEqual([b['type'] for b in blocs], ['image'])
        self.assertEqual(blocs[0]['value']['caption'], 'Manifestation du 1er mai')

    def test_image_dans_un_paragraphe_est_sortie_du_texte(self):
        """Un bloc image ne peut pas vivre à l'intérieur d'un texte riche."""
        from cms.conversion_html import html_vers_blocs
        blocs, _ = html_vers_blocs(
            f'<p>Le tract : <img src="{self.src}"/> à diffuser.</p>')
        self.assertEqual([b['type'] for b in blocs], ['rich_text', 'image'])
        self.assertIn('Le tract', blocs[0]['value'])
        self.assertIn('à diffuser', blocs[0]['value'])

    def test_image_d_un_tableau_reste_dans_le_tableau(self):
        """Un morceau gardé en HTML brut garde ses images.

        Les en sortir les ferait paraître deux fois : une dans le tableau
        conservé, une en bloc image juste après.
        """
        from cms.conversion_html import html_vers_blocs
        blocs, _ = html_vers_blocs(
            f'<table><tr><td>Grille</td><td><img src="{self.src}"/></td></tr>'
            f'</table>')
        self.assertEqual([b['type'] for b in blocs], ['html'])
        self.assertIn('<table>', blocs[0]['value'])
        self.assertIn('<img', blocs[0]['value'])

    def test_image_introuvable_jamais_perdue(self):
        from cms.conversion_html import html_vers_blocs
        blocs, stats = html_vers_blocs(
            '<p>Texte.</p><img src="https://ailleurs.example/photo.jpg"/>')
        self.assertEqual([b['type'] for b in blocs], ['rich_text', 'html'])
        self.assertIn('https://ailleurs.example/photo.jpg', blocs[1]['value'])
        self.assertEqual(stats['images_perdues'], 1)

    def test_tableau_a_cases_fusionnees_garde_en_html_brut(self):
        """Le bloc tableau ne sait pas fusionner des cases : déplié, ce
        tableau ne se lirait plus. On le garde tel quel."""
        from cms.conversion_html import html_vers_blocs
        tableau = ('<table><tr><td colspan="2">Salaire</td></tr>'
                   '<tr><td>Brut</td><td>1 800 €</td></tr></table>')
        blocs, stats = html_vers_blocs(tableau)
        self.assertEqual([b['type'] for b in blocs], ['html'])
        # Le balisage est conservé au caractère près — c'est ce qui tombe si
        # l'on retire la garde INCOMPATIBLES.
        self.assertIn('<td colspan="2">Salaire</td>', blocs[0]['value'])
        self.assertIn('<td>1 800 €</td>', blocs[0]['value'])
        self.assertEqual(stats['html_conserve'], 1)

    def test_un_tableau_ne_fige_pas_les_paragraphes_voisins(self):
        """« Canicule et travail » (12/10/2026) : un seul tableau parmi 63
        paragraphes laissait tout l'article en HTML brut, non modifiable."""
        from cms.conversion_html import html_vers_blocs
        blocs, stats = html_vers_blocs(
            '<p>Avant le tableau.</p>'
            '<table><tr><td colspan="2">Vigilance rouge</td></tr></table>'
            '<p>Après le tableau.</p>')
        self.assertEqual([b['type'] for b in blocs],
                         ['rich_text', 'html', 'rich_text'])
        self.assertIn('Avant le tableau', blocs[0]['value'])
        self.assertNotIn('Avant', blocs[1]['value'])
        self.assertIn('Vigilance rouge', blocs[1]['value'])
        self.assertIn('Après le tableau', blocs[2]['value'])
        self.assertEqual(stats['html_conserve'], 1)

    def test_grille_devient_un_tableau_modifiable(self):
        """Grille HCR (12/10/2026) : en-têtes de colonnes, cases d'en-tête de
        ligne, gras dans les cases. Tout doit survivre, et rouvrir."""
        from cms.conversion_html import html_vers_blocs
        from cms.models import ArticlePage
        blocs, stats = html_vers_blocs(
            '<figure class="wp-block-table"><table style="background:#1e8ce6">'
            '<tr><th></th><th>Niveau I</th><th>Niveau II</th></tr>'
            '<tr><th>Échelon 1</th><td>12,31 €*</td><td><strong>Oui</strong></td></tr>'
            '<tr><th>Échelon 2</th><td>12,55 €</td><td><a href="/x/">voir</a></td></tr>'
            '</table></figure>')
        self.assertEqual([b['type'] for b in blocs], ['tableau'])
        self.assertEqual(stats['tableau'], 1)
        self.assertEqual(stats['html_conserve'], 0)
        valeur = blocs[0]['value']
        self.assertEqual([c['heading'] for c in valeur['columns']],
                         ['', 'Niveau I', 'Niveau II'])
        self.assertEqual(len(valeur['rows']), 2)
        ligne = valeur['rows'][0]['values']
        self.assertEqual(ligne[0], '<p><strong>Échelon 1</strong></p>')
        self.assertEqual(ligne[1], '<p>12,31 €*</p>')
        self.assertEqual(ligne[2], '<p><strong>Oui</strong></p>')
        self.assertIn('<a href="/x/">voir</a>', valeur['rows'][1]['values'][2])
        # Le bloc doit se recharger tel quel : c'est ce que fait l'éditeur.
        bloc = ArticlePage.body.field.stream_block.child_blocks['tableau']
        table = bloc.to_python(valeur)
        self.assertEqual(bloc.get_prep_value(table), valeur)

    def test_grille_sans_entete(self):
        from cms.conversion_html import html_vers_blocs
        blocs, _ = html_vers_blocs(
            '<table><tr><td>Salaire</td><td>1 800 €</td></tr></table>')
        self.assertEqual([b['type'] for b in blocs], ['tableau'])
        self.assertEqual([c['heading'] for c in blocs[0]['value']['columns']],
                         ['', ''])
        self.assertEqual(blocs[0]['value']['rows'][0]['values'],
                         ['<p>Salaire</p>', '<p>1 800 €</p>'])

    def test_case_unique_devient_un_encadre(self):
        """WordPress se servait d'un tableau à une case comme d'un encadré
        coloré (Saisonniers, Canicule) : l'intertitre en devient le titre."""
        from cms.conversion_html import html_vers_blocs
        blocs, stats = html_vers_blocs(
            '<table style="background-color:#f0aaec"><tbody><tr><td>'
            '<h4>Les heures sup</h4><p>Elles sont <strong>majorées</strong>.</p>'
            '</td></tr></tbody></table>')
        self.assertEqual([b['type'] for b in blocs], ['encadre'])
        valeur = blocs[0]['value']
        self.assertEqual(valeur['titre'], 'Les heures sup')
        self.assertEqual(valeur['texte'],
                         '<p>Elles sont <strong>majorées</strong>.</p>')
        self.assertEqual(stats['tableau'], 1)

    def test_emoji_wordpress_redevient_un_caractere(self):
        from cms.conversion_html import html_vers_blocs
        blocs, stats = html_vers_blocs(
            '<p>Le guide <img class="emoji" alt="👇" '
            'src="https://s.w.org/images/core/emoji/13.1.0/svg/1f447.svg"/></p>')
        self.assertEqual([b['type'] for b in blocs], ['rich_text'])
        self.assertIn('👇', blocs[0]['value'])
        self.assertEqual(stats['images_perdues'], 0)

    def test_attributs_wordpress_nettoyes(self):
        from cms.conversion_html import html_vers_blocs
        blocs, _ = html_vers_blocs(
            '<div class="wp-block-group"><h1 style="color:red" id="t">Titre</h1>'
            '<p class="has-large-font-size">Texte <b>gras</b> et '
            '<a href="/page/" target="_blank" rel="noopener">un lien</a>.</p></div>')
        valeur = blocs[0]['value']
        self.assertNotIn('class=', valeur)
        self.assertNotIn('style=', valeur)
        self.assertNotIn('target=', valeur)
        # Le titre de niveau 1 est déjà celui de la page.
        self.assertNotIn('<h1', valeur)
        self.assertIn('<h2>Titre</h2>', valeur)
        self.assertIn('<strong>gras</strong>', valeur)
        self.assertIn('href="/page/"', valeur)

    def test_apercu_pdf_wordpress_retire(self):
        """Le bloc fichier de WordPress double son lien d'un aperçu inerte.

        Mesuré le 10/09/2026 : présent dans 17 articles sur 20. Le garder
        condamnait l'article entier à rester en HTML brut, pour un greffon
        masqué d'office et piloté par un moteur JavaScript absent d'ici.
        """
        from cms.conversion_html import html_vers_blocs
        blocs, stats = html_vers_blocs(
            '<div class="wp-block-file">'
            '<object class="wp-block-file__embed" data="/media/tract.pdf" '
            'type="application/pdf" hidden=""></object>'
            '<a href="/media/tract.pdf">Le tract</a></div>')
        self.assertEqual([b['type'] for b in blocs], ['rich_text'])
        # Le lien de téléchargement, lui, ne bouge pas.
        self.assertIn('href="/media/tract.pdf"', blocs[0]['value'])
        self.assertNotIn('<object', blocs[0]['value'])
        self.assertEqual(stats['widgets_retires'], 1)

    def test_script_tiers_retire_mais_le_repli_reste(self):
        """La politique de sécurité du 09/09/2026 les bloque déjà."""
        from cms.conversion_html import html_vers_blocs
        blocs, _ = html_vers_blocs(
            '<blockquote>Le message d\'origine</blockquote>'
            '<script async src="https://embed.bsky.app/static/embed.js"></script>')
        self.assertEqual([b['type'] for b in blocs], ['rich_text'])
        self.assertIn("Le message d'origine", blocs[0]['value'])
        self.assertNotIn('bsky', blocs[0]['value'])

    def test_object_inconnu_garde_le_morceau_en_html(self):
        """On ne retire que le greffon WordPress identifié, pas tous les
        `<object>` : le reste vaut mieux intact que deviné."""
        from cms.conversion_html import html_vers_blocs
        blocs, _ = html_vers_blocs(
            '<div><object data="/media/carte.svg" type="image/svg+xml">'
            '</object></div>')
        self.assertEqual([b['type'] for b in blocs], ['html'])
        self.assertIn('carte.svg', blocs[0]['value'])

    def test_html_vide_ne_produit_rien(self):
        from cms.conversion_html import html_vers_blocs
        self.assertEqual(html_vers_blocs('')[0], [])
        self.assertEqual(html_vers_blocs('   ')[0], [])

    # ── La commande de reprise ────────────────────────────────────────────────

    def _article_importe(self, html, **kwargs):
        import json
        return make_article_page(
            title=kwargs.pop('title', 'Article importé'),
            body=json.dumps([{'type': 'html', 'value': html,
                              'id': 'aaaaaaaa-0000-0000-0000-000000000001'}]),
            **kwargs)

    def test_commande_convertit_et_est_idempotente(self):
        from django.core.management import call_command
        from io import StringIO
        art = self._article_importe(
            f'<p>Le texte.</p><img src="{self.src}" alt="Affiche"/>')
        call_command('convertit_html_modifiable', stdout=StringIO())
        art.refresh_from_db()
        self.assertEqual([b['type'] for b in art.body.raw_data],
                         ['rich_text', 'image'])
        # Les blocs produits doivent se charger réellement, pas seulement
        # ressembler à des blocs : l'image doit se résoudre en objet.
        blocs = list(art.body)
        self.assertEqual(blocs[1].value['image'].pk, self.image.pk)

        sortie = StringIO()
        call_command('convertit_html_modifiable', stdout=sortie)
        self.assertIn('rien à faire', sortie.getvalue())

    def test_commande_ignore_un_brouillon_en_attente(self):
        """Republier écraserait des modifications non validées."""
        from django.core.management import call_command
        from io import StringIO
        art = self._article_importe('<p>Texte.</p>')
        art.has_unpublished_changes = True
        art.save(update_fields=['has_unpublished_changes'])
        sortie = StringIO()
        call_command('convertit_html_modifiable', stdout=sortie)
        art.refresh_from_db()
        self.assertEqual([b['type'] for b in art.body.raw_data], ['html'])
        self.assertIn('brouillon en attente', sortie.getvalue())

    def test_commande_aligne_la_revision(self):
        """L'éditeur ouvre la dernière révision quand il y en a une."""
        from django.core.management import call_command
        from io import StringIO
        art = self._article_importe('<p>Texte.</p>')
        art.save_revision(changed=False, clean=False)
        call_command('convertit_html_modifiable', stdout=StringIO())
        art.refresh_from_db()
        revision = art.latest_revision
        self.assertIn('rich_text', revision.content['body'])
        self.assertNotIn('"type": "html"', revision.content['body'])

    def test_dry_run_n_ecrit_rien(self):
        from django.core.management import call_command
        from io import StringIO
        art = self._article_importe('<p>Texte.</p>')
        call_command('convertit_html_modifiable', '--dry-run', stdout=StringIO())
        art.refresh_from_db()
        self.assertEqual([b['type'] for b in art.body.raw_data], ['html'])

    def test_import_produit_des_blocs_modifiables(self):
        """L'import lui-même ne doit plus fabriquer de bloc HTML brut."""
        from cms.management.commands.import_from_wp_api import Command
        cmd = Command()
        cmd.base_url = 'https://cnt-so.org'
        cmd.conv_stats = {'rich_text': 0, 'image': 0,
                          'html_conserve': 0, 'images_perdues': 0}
        cmd._download_inline_images = lambda html: html
        cmd._download_inline_docs = lambda html: (html, [])
        import json
        body_json, _ = cmd._process_content(
            '<!-- wp:paragraph --><p>Un communiqué.</p>')
        blocs = json.loads(body_json)
        self.assertEqual([b['type'] for b in blocs], ['rich_text'])
        self.assertIn('Un communiqué.', blocs[0]['value'])


class ImportAiguillageVersLeSyndicatTest(TestCase):
    """Le site confédéral relayait les articles de ses syndicats.

    Mesuré le 10/09/2026 : sur les 26 articles du site confédéral encore
    absents de chez nous, **17 portent la catégorie du STUCS**
    (`communication-culture-spectacle`, id 155). Importés tels quels, ils
    seraient rangés sous la conf — le STUCS serait privé de ses propres textes.
    """

    def setUp(self):
        self.conf = _ensure_section_page(slug='principal', name='CNT-SO',
                                         site_type='main')
        self.stucs = _ensure_section_page(slug='stucs', name='STUCS',
                                          site_type='sectoral')

    def _importer(self, *extra):
        from django.core.management import call_command
        from io import StringIO

        post = {
            'id': 4242, 'slug': 'greve-des-intermittents',
            'date': '2025-10-08T10:00:00',
            'title': {'rendered': 'Grève des intermittent-es'},
            'content': {'rendered': '<p>Le communiqué.</p>'},
            'excerpt': {'rendered': ''},
            'categories': [155, 182], 'featured_media': 0,
        }
        categories = [
            {'id': 155, 'slug': 'communication-culture-spectacle',
             'name': 'Syndicat des travailleur·euses'},
            {'id': 182, 'slug': 'culture', 'name': 'Culture'},
        ]

        def faux_fetch(chemin, params=None):
            return [post] if chemin == '/posts' else categories

        sortie = StringIO()
        with patch('cms.management.commands.import_from_wp_api.Command._fetch_all',
                   side_effect=faux_fetch):
            call_command('import_from_wp_api', '--url', 'https://exemple.test',
                         '--section', 'principal', *extra, stdout=sortie)
        return sortie.getvalue()

    def test_sans_aiguillage_larticle_atterrit_sous_la_conf(self):
        self._importer()
        art = ArticlePage.objects.get(slug='greve-des-intermittents')
        self.assertEqual(art.section_slug, 'principal')

    def test_avec_aiguillage_il_est_rendu_au_stucs(self):
        sortie = self._importer('--section-si-categorie', 'stucs=155')
        art = ArticlePage.objects.get(slug='greve-des-intermittents')
        self.assertEqual(art.section_slug, 'stucs')
        # Et physiquement rangé sous le syndicat, pas seulement étiqueté.
        self.assertEqual(art.get_parent().id, self.stucs.id)
        self.assertIn('rendu(s) à leur syndicat', sortie)

    def test_ses_rubriques_le_suivent_si_le_syndicat_les_a(self):
        make_cms_category(name='Culture', slug='culture', section_slug='stucs')
        self._importer('--section-si-categorie', 'stucs=155')
        art = ArticlePage.objects.get(slug='greve-des-intermittents')
        rubriques = list(art.cms_categories.all())
        self.assertEqual([(c.slug, c.section_slug) for c in rubriques],
                         [('culture', 'stucs')])

    def test_aucune_rubrique_n_est_creee(self):
        """L'import du 11/09/2026 en avait recréé quarante, vides, dans un
        arbre rangé à la main. Ni sous la conf, ni chez le syndicat."""
        avant = CmsCategory.objects.count()
        sortie = self._importer('--section-si-categorie', 'stucs=155')
        self.assertEqual(CmsCategory.objects.count(), avant)
        # Et on le dit, plutôt que de le taire.
        self.assertIn('sans équivalent', sortie)
        self.assertIn('stucs : Culture', sortie)

    def test_regle_mal_formee_refusee(self):
        from django.core.management import call_command
        from io import StringIO
        err = StringIO()
        with patch('cms.management.commands.import_from_wp_api.Command._fetch_all',
                   side_effect=lambda c, p=None: []):
            call_command('import_from_wp_api', '--url', 'https://exemple.test',
                         '--section', 'principal',
                         '--section-si-categorie', 'stucs',
                         stdout=StringIO(), stderr=err)
        self.assertIn('mal formée', err.getvalue())
        self.assertFalse(ArticlePage.objects.filter(
            slug='greve-des-intermittents').exists())


class ImportRafraichitArticleReecritTest(TestCase):
    """L'article HCR a été réécrit sur place sur WordPress le 25/06/2026 :
    même adresse, nouveau titre, nouvelle grille, nouveau PDF. L'import saute
    les articles existants : le site montrait toujours la grille 2025
    (constaté le 12/10/2026). `--rafraichir` reprend la version actuelle."""

    def setUp(self):
        _ensure_section_page(slug='principal', name='CNT-SO', site_type='main')
        self.droit = make_cms_category(name='Droit', slug='droit',
                                       section_slug='principal')
        self.art = make_article_page(
            title='Convention HCR : grilles 2024-2025', slug='convention-hcr',
            legacy_wp_id=9416, categories=[self.droit],
            publication_date=timezone.make_aware(timezone.datetime(2025, 6, 25)))

    def _rafraichir(self, *extra):
        from django.core.management import call_command
        from io import StringIO

        reponse = MagicMock(status_code=200)
        reponse.json.return_value = {
            'id': 9416, 'slug': 'convention-hcr', 'date': '2026-06-25T18:23:21',
            'title': {'rendered': 'Convention HCR : grilles 2024-2026'},
            'content': {'rendered': '<p>Rattrapée par le SMIC du 1er juin 2026.</p>'},
            'excerpt': {'rendered': '<p>Rattrapée par le SMIC.</p>'},
            'featured_media': 0,
        }
        sortie, erreurs = StringIO(), StringIO()
        with patch('requests.Session.get', return_value=reponse):
            call_command('import_from_wp_api', '--url', 'https://exemple.test',
                         '--section', 'principal', '--rafraichir', '9416', *extra,
                         stdout=sortie, stderr=erreurs)
        self.art.refresh_from_db()
        return sortie.getvalue() + erreurs.getvalue()

    def test_reprend_la_version_actuelle(self):
        self._rafraichir()
        self.assertEqual(self.art.title, 'Convention HCR : grilles 2024-2026')
        self.assertEqual(self.art.publication_date.date(), date(2026, 6, 25))
        self.assertIn('SMIC du 1er juin 2026', str(self.art.body))
        self.assertEqual(self.art.body[0].block_type, 'rich_text')
        self.assertEqual(self.art.excerpt, 'Rattrapée par le SMIC.')

    def test_garde_adresse_et_rubriques_et_publie_une_revision(self):
        self._rafraichir()
        self.assertEqual(self.art.slug, 'convention-hcr')
        self.assertEqual(list(self.art.cms_categories.all()), [self.droit])
        self.assertTrue(self.art.live)
        self.assertFalse(self.art.has_unpublished_changes)
        self.assertEqual(self.art.revisions.count(), 1)

    def test_a_blanc_rien_ne_change(self):
        sortie = self._rafraichir('--dry-run')
        self.assertIn('grilles 2024-2026', sortie)
        self.assertEqual(self.art.title, 'Convention HCR : grilles 2024-2025')

    def test_un_article_retouche_dans_le_cms_nest_pas_ecrase(self):
        from django.contrib.auth import get_user_model
        redac = get_user_model().objects.create_user('redac', password='x')
        self.art.title = 'Retouché par un rédacteur'
        self.art.save_revision(user=redac).publish()
        sortie = self._rafraichir()
        self.art.refresh_from_db()
        self.assertEqual(self.art.title, 'Retouché par un rédacteur')
        self.assertIn('retouché dans le CMS', sortie)

    def test_un_brouillon_en_attente_nest_pas_publie(self):
        self.art.title = 'Brouillon'
        self.art.save_revision()
        sortie = self._rafraichir()
        self.assertEqual(self.art.title, 'Convention HCR : grilles 2024-2025')
        self.assertIn('brouillon en attente', sortie)


class VersAncienServeurTest(TestCase):
    """Depuis la bascule, cnt-so.org mène au nouveau site : l'ancien WordPress
    ne se joint plus que par son adresse IP."""

    def test_seul_l_hote_vise_est_detourne_et_tout_est_restaure(self):
        import urllib3.util.connection as connexion
        from cms.management.commands.import_from_wp_api import vers_ancien_serveur
        origine = connexion.create_connection
        appels = []
        with patch.object(connexion, 'create_connection',
                          side_effect=lambda adresse, *a, **k: appels.append(adresse)):
            espion = connexion.create_connection
            with vers_ancien_serveur('192.0.2.7', 'cnt-so.org'):
                connexion.create_connection(('cnt-so.org', 443))
                connexion.create_connection(('legifrance.gouv.fr', 443))
            self.assertIs(connexion.create_connection, espion)
        self.assertEqual(appels, [('192.0.2.7', 443), ('legifrance.gouv.fr', 443)])
        self.assertIs(connexion.create_connection, origine)


class ImportRubriquesRangeesTest(TestCase):
    """L'import ne défait plus l'arbre des rubriques.

    Le 11/09/2026, un article de la catégorie WordPress « Actualités - luttes »
    a été rangé dans une rubrique recréée pour l'occasion, au lieu de
    « Actions » — le nom qu'elle porte depuis le 16/08.
    """

    def setUp(self):
        _ensure_section_page(slug='principal', name='CNT-SO', site_type='main')
        # Une migration de données la crée déjà dans la base de test.
        self.actions, _ = CmsCategory.objects.get_or_create(
            slug='actions-et-actualites', section_slug='principal',
            defaults={'name': 'Actions et actualités'})

    def _importer(self):
        from django.core.management import call_command
        from io import StringIO
        post = {
            'id': 7, 'slug': 'non-a-la-repression', 'date': '2026-09-07T08:00:00',
            'title': {'rendered': 'Non à la répression'},
            'content': {'rendered': '<p>Rassemblement.</p>'},
            'excerpt': {'rendered': ''}, 'categories': [159], 'featured_media': 0,
        }
        categories = [{'id': 159, 'slug': 'actualites-luttes',
                       'name': 'Actualités - luttes'}]
        with patch('cms.management.commands.import_from_wp_api.Command._fetch_all',
                   side_effect=lambda c, p=None: [post] if c == '/posts' else categories):
            call_command('import_from_wp_api', '--url', 'https://exemple.test',
                         '--section', 'principal', stdout=StringIO())
        return ArticlePage.objects.get(slug='non-a-la-repression')

    def test_actualites_luttes_va_dans_actions(self):
        art = self._importer()
        self.assertEqual([c.pk for c in art.cms_categories.all()], [self.actions.pk])

    def test_le_doublon_n_est_pas_recree(self):
        self._importer()
        self.assertFalse(CmsCategory.objects.filter(
            slug='actualites-luttes', section_slug='principal').exists())


class ImportDocumentsTest(TestCase):
    """Les PDF des articles importés."""

    def test_nom_trop_long_raccourci(self):
        """Le PDF du rassemblement du 15/09 échouait : 130 caractères pour 100."""
        from cms.management.commands.import_from_wp_api import nom_qui_tient
        rel = ('uploads/sites/9/imported/Communique-mobilisation-15.09.26-CAP-'
               'disciplinaire-de-Pierre-et-Benoit-Ministere-du-travail.pdf')
        court = nom_qui_tient(rel, 'documents/')
        # Place laissée au suffixe que Django ajoute si le nom est pris.
        self.assertLessEqual(len('documents/' + court) + 8, 100)
        self.assertTrue(court.startswith('uploads/sites/9/imported/Communique-'))
        self.assertTrue(court.endswith('.pdf'))

    def test_nom_court_intact(self):
        from cms.management.commands.import_from_wp_api import nom_qui_tient
        rel = 'uploads/sites/9/imported/Appel-15-septembre.pdf'
        self.assertEqual(nom_qui_tient(rel, 'documents/'), rel)

    def test_le_bouton_telecharger_en_doublon_est_retire(self):
        """Il pointait l'ancien serveur : un lien mort le jour de la bascule."""
        from django.core.files.base import ContentFile
        from wagtail.documents.models import Document
        from cms.management.commands.import_from_wp_api import Command
        doc = Document.objects.create(title='Tract',
                                      file=ContentFile(b'%PDF', name='tract.pdf'))
        cmd = Command()
        cmd.base_url = 'https://cnt-so.org'
        cmd._download_file = lambda url, is_image=True, title='': doc
        url = 'https://cnt-so.org/wp-content/uploads/2026/09/tract.pdf'
        html, blocs = cmd._download_inline_docs(
            f'<div class="wp-block-file"><a href="{url}">Le tract</a>'
            f'<a href="{url}" class="wp-block-file__button" download>Télécharger</a></div>')
        self.assertEqual(len(blocs), 1)
        self.assertNotIn(url, html)


class NormaliseUrlsHeriteesTest(TestCase):
    """La commande tombait à la première page relue en base (11/09/2026)."""

    def test_tourne_sur_une_page_relue_en_base(self):
        import json, os, tempfile
        from django.core.management import call_command
        from django.test import override_settings
        from io import StringIO
        with tempfile.TemporaryDirectory() as media:
            os.makedirs(os.path.join(media, 'uploads', '2026', '01'))
            open(os.path.join(media, 'uploads', '2026', '01', 'affiche.png'), 'wb').close()
            art = make_article_page(title='Affiche', body=json.dumps([{
                'type': 'rich_text', 'id': 'bbbbbbbb-0000-0000-0000-000000000001',
                'value': '<p><a href="https://testwp.cnt-so.org/wp-content/uploads/'
                         '2026/01/affiche.png">affiche</a></p>'}]))
            with override_settings(MEDIA_ROOT=media):
                call_command('normalise_urls_heritees', stdout=StringIO())
            art.refresh_from_db()
            valeur = art.body.raw_data[0]['value']
            self.assertIn('href="/media/uploads/2026/01/affiche.png"', valeur)
            self.assertNotIn('testwp', valeur)


class RendAuSyndicatTest(TestCase):
    """Cinq articles STUCS vivaient sous la conf (mesuré le 11/09/2026)."""

    def setUp(self):
        import json
        self.conf = _ensure_section_page(slug='principal', name='CNT-SO', site_type='main')
        self.stucs = _ensure_section_page(slug='stucs', name='STUCS', site_type='sectoral')
        self.cat_conf = make_cms_category(name='STUCS', slug='communication-culture-spectacle',
                                          section_slug='principal')
        self.greve_conf = make_cms_category(name='Grève', slug='greve',
                                            section_slug='principal')
        self.greve_stucs = make_cms_category(name='Grève', slug='greve',
                                             section_slug='stucs')
        self.art = self.conf.add_child(instance=ArticlePage(
            title='Le roi est nu', slug='le-roi-est-nu', section_slug='principal',
            live=True, body=json.dumps([])))
        through = ArticlePage.cms_categories.through
        for c in (self.cat_conf, self.greve_conf):
            through.objects.create(articlepage=self.art, cmscategory=c)

    def _lancer(self, *extra):
        from django.core.management import call_command
        from io import StringIO
        sortie = StringIO()
        call_command('rend_au_syndicat', '--section', 'stucs',
                     '--slug', 'le-roi-est-nu', *extra, stdout=sortie)
        return sortie.getvalue()

    def test_l_article_change_de_parent_et_de_section(self):
        self._lancer()
        art = ArticlePage.objects.get(pk=self.art.pk)
        self.assertEqual(art.get_parent().pk, self.stucs.pk)
        self.assertEqual(art.section_slug, 'stucs')

    def test_ses_rubriques_deviennent_celles_du_syndicat(self):
        sortie = self._lancer()
        art = ArticlePage.objects.get(pk=self.art.pk)
        self.assertEqual([c.pk for c in art.cms_categories.all()], [self.greve_stucs.pk])
        self.assertIn('communication-culture-spectacle', sortie)   # nommée, pas tue

    def test_la_revision_suit(self):
        """Sinon la prochaine publication défait le déplacement."""
        self.art.save_revision(changed=False, clean=False)
        self._lancer()
        art = ArticlePage.objects.get(pk=self.art.pk)
        self.assertEqual(art.latest_revision.content['section_slug'], 'stucs')
        self.assertEqual(art.latest_revision.content['cms_categories'],
                         [self.greve_stucs.pk])

    def test_un_brouillon_en_attente_n_est_pas_deplace(self):
        ArticlePage.objects.filter(pk=self.art.pk).update(has_unpublished_changes=True)
        sortie = self._lancer()
        art = ArticlePage.objects.get(pk=self.art.pk)
        self.assertEqual(art.section_slug, 'principal')
        self.assertIn('brouillon en attente', sortie)

    def test_simulation_n_ecrit_rien(self):
        self._lancer('--dry-run')
        art = ArticlePage.objects.get(pk=self.art.pk)
        self.assertEqual(art.section_slug, 'principal')
        self.assertEqual(art.get_parent().pk, self.conf.pk)

    def test_l_ancienne_adresse_mene_au_syndicat(self):
        self._lancer()
        r = self.client.get('/article/le-roi-est-nu/')
        self.assertEqual(r.status_code, 302)
        self.assertIn('/stucs/', r['Location'])


class ResolveurImagesTest(TestCase):
    """Le convertisseur retrouve les images que Wagtail a renommées.

    Mesuré en production le 11/09/2026 : 497 images déjà en médiathèque
    restaient en HTML brut, parce qu'on les cherchait par chemin exact et que
    Wagtail range `uploads/2024/06/x.png` sous `original_images/uploads202406x.png`.
    """

    def setUp(self):
        import tempfile
        from django.test import override_settings
        self.media = tempfile.mkdtemp()
        self.legacy = tempfile.mkdtemp()
        reglages = override_settings(MEDIA_ROOT=self.media, LEGACY_UPLOADS_ROOT=self.legacy)
        reglages.enable()
        self.addCleanup(reglages.disable)
        import shutil
        self.addCleanup(shutil.rmtree, self.media, True)
        self.addCleanup(shutil.rmtree, self.legacy, True)
        from wagtail.images import get_image_model
        self.Image = get_image_model()

    def _ecrit(self, racine, rel, couleur='white'):
        import os
        from wagtail.images.tests.utils import get_test_image_file
        chemin = os.path.join(racine, rel)
        os.makedirs(os.path.dirname(chemin), exist_ok=True)
        with open(chemin, 'wb') as f:
            f.write(get_test_image_file(colour=couleur).file.getvalue())
        return chemin

    def _en_mediatheque(self, chemin, nom):
        from django.core.files.images import ImageFile
        with open(chemin, 'rb') as fh:
            return self.Image.objects.create(title=nom, file=ImageFile(fh, name=nom))

    def test_retrouve_une_image_renommee_par_wagtail(self):
        from cms.conversion_html import ResolveurImages
        chemin = self._ecrit(self.media, 'uploads/2024/06/affiche.png')
        connue = self._en_mediatheque(chemin, 'affiche.png')
        avant = self.Image.objects.count()
        r = ResolveurImages(creer=True)
        self.assertEqual(r.resoudre('/media/uploads/2024/06/affiche.png').pk, connue.pk)
        self.assertEqual(self.Image.objects.count(), avant)     # rien de dupliqué

    def test_reduction_wordpress_ramenee_a_l_original(self):
        from cms.conversion_html import ResolveurImages
        original = self._ecrit(self.media, 'uploads/2024/06/tract.png', 'white')
        self._ecrit(self.media, 'uploads/2024/06/tract-724x1024.png', 'red')
        connue = self._en_mediatheque(original, 'tract.png')
        r = ResolveurImages(creer=True)
        self.assertEqual(r.resoudre('/media/uploads/2024/06/tract-724x1024.png').pk, connue.pk)

    def test_image_absente_versee_dans_la_collection_du_syndicat(self):
        from wagtail.models import Collection
        from cms.conversion_html import ResolveurImages
        stucs = Collection.get_first_root_node().add_child(name='STUCS')
        self._ecrit(self.media, 'uploads/2024/06/inedite.png')
        r = ResolveurImages(creer=True)
        image = r.resoudre('/media/uploads/2024/06/inedite.png', stucs)
        self.assertIsNotNone(image.pk)
        self.assertEqual(image.collection_id, stucs.pk)
        self.assertTrue(image.file_hash)
        self.assertEqual(r.stats['versees'], 1)

    def test_on_verse_l_original_plutot_que_la_reduction(self):
        from cms.conversion_html import ResolveurImages
        self._ecrit(self.media, 'uploads/2024/06/grand.png', 'white')
        self._ecrit(self.media, 'uploads/2024/06/grand-300x200.png', 'red')
        image = ResolveurImages(creer=True).resoudre('/media/uploads/2024/06/grand-300x200.png')
        self.assertIn('grand', image.file.name)
        self.assertNotIn('300x200', image.file.name)

    def test_la_simulation_n_ecrit_aucun_fichier(self):
        """Le piège de migrate_images : sa simulation laisse des fichiers."""
        import os
        from cms.conversion_html import ResolveurImages
        self._ecrit(self.media, 'uploads/2024/06/inedite.png')
        avant = self.Image.objects.count()
        r = ResolveurImages(creer=False)
        leurre = r.resoudre('/media/uploads/2024/06/inedite.png')
        self.assertIsNone(leurre.pk)
        self.assertEqual(self.Image.objects.count(), avant)
        self.assertFalse(os.path.exists(os.path.join(self.media, 'original_images')))
        self.assertEqual(r.stats['a_verser'], 1)

    def test_adresse_wordpress_reprise_depuis_legacy(self):
        from cms.conversion_html import ResolveurImages
        self._ecrit(self.legacy, '13/wp-content/uploads/sites/2/2023/01/visuel.png')
        image = ResolveurImages(creer=True).resoudre(
            'https://cnt-so.org//13/wp-content/uploads/sites/2/2023/01/visuel.png')
        self.assertIsNotNone(image.pk)

    def test_adresse_etrangere_ignoree(self):
        from cms.conversion_html import ResolveurImages
        self.assertIsNone(ResolveurImages(creer=True).resoudre('https://pbs.twimg.com/media/x.jpg'))

    def test_la_commande_rend_modifiable_un_article_mixte(self):
        """Le cas des 970 : du texte déjà modifiable, et un bloc image en HTML brut."""
        import json
        from django.core.management import call_command
        from io import StringIO
        chemin = self._ecrit(self.media, 'uploads/2024/06/radisson.png')
        connue = self._en_mediatheque(chemin, 'radisson.png')
        art = make_article_page(title='Radisson Blu', body=json.dumps([
            {'type': 'rich_text', 'value': '<p>La grève continue.</p>',
             'id': 'cccccccc-0000-0000-0000-000000000001'},
            {'type': 'html', 'value': '<p><img src="/media/uploads/2024/06/radisson.png" '
                                      'alt="Le tract"/></p>',
             'id': 'cccccccc-0000-0000-0000-000000000002'}]))
        call_command('convertit_html_modifiable', stdout=StringIO())
        art.refresh_from_db()
        self.assertEqual([b['type'] for b in art.body.raw_data], ['rich_text', 'image'])
        self.assertEqual(art.body.raw_data[1]['value']['image'], connue.pk)

    def test_la_commande_verse_l_image_absente_chez_son_syndicat(self):
        """Et sa simulation n'en verse aucune."""
        import json
        from io import StringIO
        from django.core.management import call_command
        from wagtail.models import Collection
        _ensure_section_page(slug='stucs', name='STUCS', site_type='sectoral')
        # Pas de collection créée ici : le provisionnement du syndicat s'en
        # charge à la création de sa page, comme en production.
        self._ecrit(self.media, 'uploads/2025/10/greve.png')
        art = make_article_page(title='Grève des intermittents', section_slug='stucs',
                                body=json.dumps([{'type': 'html', 'id': 'dddddddd-0000-0000-0000-000000000001',
                                                  'value': '<img src="/media/uploads/2025/10/greve.png"/>'}]))
        avant = self.Image.objects.count()
        call_command('convertit_html_modifiable', '--dry-run', stdout=StringIO())
        self.assertEqual(self.Image.objects.count(), avant)
        call_command('convertit_html_modifiable', stdout=StringIO())
        art.refresh_from_db()
        self.assertEqual([b['type'] for b in art.body.raw_data], ['image'])
        versee = self.Image.objects.get(pk=art.body.raw_data[0]['value']['image'])
        self.assertEqual(versee.collection.name, 'STUCS')
        self.assertNotEqual(versee.collection_id, Collection.get_first_root_node().pk)


class ImagesExterieuresTest(TestCase):
    """12/10/2026 : 19 images de 12 articles restaient en HTML brut, liées
    depuis Twitter, Facebook ou de vieilles adresses du site. Celles qui
    répondent sont versées ; celles qui sont mortes, retirées."""

    URL = 'https://pbs.twimg.com/media/EGdARj8WkAEKaQP?format=jpg&name=small'

    def setUp(self):
        import shutil
        import tempfile
        from wagtail.images import get_image_model
        self.media = tempfile.mkdtemp()
        reglages = override_settings(MEDIA_ROOT=self.media)
        reglages.enable()
        self.addCleanup(reglages.disable)
        self.addCleanup(shutil.rmtree, self.media, True)
        self.Image = get_image_model()

    def _reponse(self, contenu, statut=200):
        reponse = MagicMock(status_code=statut)
        reponse.content = contenu
        return reponse

    def _png(self, couleur='red'):
        from wagtail.images.tests.utils import get_test_image_file
        return get_test_image_file(colour=couleur).file.getvalue()

    def test_une_image_exterieure_qui_repond_est_versee(self):
        from cms.conversion_html import ResolveurImages
        with patch('requests.get', return_value=self._reponse(self._png())):
            image = ResolveurImages(creer=True, telecharger=True).resoudre(self.URL)
        self.assertIsNotNone(image.pk)
        self.assertEqual(image.title, 'EGdARj8WkAEKaQP.png')
        self.assertGreater(image.width, 0)
        self.assertTrue(image.file_hash)

    def test_sans_option_rien_n_est_telecharge(self):
        from cms.conversion_html import ResolveurImages
        with patch('requests.get') as get:
            self.assertIsNone(ResolveurImages(creer=True).resoudre(self.URL))
        get.assert_not_called()

    def test_la_simulation_n_ecrit_rien(self):
        from cms.conversion_html import ResolveurImages
        avant = self.Image.objects.count()
        with patch('requests.get', return_value=self._reponse(self._png())):
            r = ResolveurImages(creer=False, telecharger=True)
            self.assertIsNotNone(r.resoudre(self.URL))
        self.assertEqual(self.Image.objects.count(), avant)
        self.assertEqual(r.stats['a_telecharger'], 1)

    def test_la_meme_image_n_est_versee_qu_une_fois(self):
        from cms.conversion_html import ResolveurImages
        png = self._png()
        with patch('requests.get', return_value=self._reponse(png)):
            a = ResolveurImages(creer=True, telecharger=True).resoudre(self.URL)
            b = ResolveurImages(creer=True, telecharger=True).resoudre(
                'https://ailleurs.example/autre-nom.png')
        self.assertEqual(a.pk, b.pk)

    def test_une_page_web_n_est_pas_une_image(self):
        """La « image » d'un article de Poitiers était une redirection Google."""
        from cms.conversion_html import ResolveurImages
        with patch('requests.get', return_value=self._reponse(b'<html>Google</html>')):
            self.assertIsNone(ResolveurImages(creer=True, telecharger=True)
                              .resoudre('https://www.google.com/url?sa=i&url=x'))
        self.assertEqual(self.Image.objects.count(), 0)

    def test_une_image_morte_est_retiree_seulement_sur_demande(self):
        from cms.conversion_html import html_vers_blocs
        html = '<p>Le tract :</p><img src="https://cnt-so.org/IMG/png/tract.png"/>'
        morte = lambda src: None  # noqa: E731
        blocs, stats = html_vers_blocs(html, morte)
        self.assertEqual([b['type'] for b in blocs], ['rich_text', 'html'])
        blocs, stats = html_vers_blocs(html, morte, retire_introuvables=True)
        self.assertEqual([b['type'] for b in blocs], ['rich_text'])
        self.assertEqual(stats['images_retirees'], 1)
        self.assertEqual(stats['html_conserve'], 0)

    def test_la_commande_verse_et_retire(self):
        import json
        from io import StringIO
        from django.core.management import call_command
        _ensure_section_page(slug='principal', name='CNT-SO', site_type='main')
        art = make_article_page(title='Revendications', slug='revendications')
        art.body = json.dumps([
            {'type': 'rich_text', 'value': '<p>Texte.</p>', 'id': 'a'},
            {'type': 'html', 'value': f'<img src="{self.URL}"/>', 'id': 'b'},
            {'type': 'html', 'value': '<img src="/IMG/png/morte.png"/>', 'id': 'c'},
        ])
        art.save()

        def faux_get(url, **kwargs):
            return (self._reponse(self._png()) if 'twimg' in url
                    else self._reponse(b'introuvable', 404))

        with patch('requests.get', side_effect=faux_get):
            call_command('convertit_html_modifiable', '--telecharge-images-externes',
                         '--retire-images-introuvables', stdout=StringIO())
        art.refresh_from_db()
        self.assertEqual([b['type'] for b in art.body.raw_data], ['rich_text', 'image'])


class BasculeVersLeSyndicatDeLObjetTest(TestCase):
    """Arnaud, 11/09/2026 : une 404 muette en ouvrant un article de la conf,
    parce que son site courant était resté sur le STUCS.

    Qui a le droit de sélectionner le syndicat de l'objet y est basculé, avec
    un message ; un rédacteur ordinaire reste dehors, comme avant.
    """

    def setUp(self):
        self.conf = _ensure_section_page(slug='principal', name='CNT-SO', site_type='main')
        self.stucs = _ensure_section_page(slug='stucs', name='STUCS', site_type='sectoral')
        self.article_conf = make_article_page(section_slug='principal',
                                              title='Non à la répression',
                                              slug='non-a-la-repression')

    def _edit(self, client, article):
        return client.get(f'/cms/snippets/cms/articlepage/edit/{article.pk}/')

    def test_le_superutilisateur_bascule_au_lieu_d_une_404(self):
        from django.contrib.auth.models import User
        from django.contrib.messages import get_messages
        from cms.site_context import SESSION_KEY
        admin = User.objects.create_superuser('admin_bascule', 'a@b.fr', 'x')
        c = _client_with_site(admin, self.stucs)
        r = self._edit(c, self.article_conf)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(c.session[SESSION_KEY], self.conf.pk)
        # Et il le sait : la bascule n'est pas silencieuse.
        self.assertTrue(any('a basculé' in str(m) for m in get_messages(r.wsgi_request)))

    def test_le_redacteur_d_un_autre_syndicat_reste_dehors(self):
        """La garde de sécurité : le cloisonnement des rédacteurs est intact."""
        from django.contrib.auth.models import User, Group
        from cms.site_context import SESSION_KEY
        groupe, _ = Group.objects.get_or_create(name='redacteur_stucs')
        redacteur = User.objects.create_user('redac_bascule', 'r@b.fr', 'x')
        redacteur.groups.set([groupe])
        c = _client_with_site(redacteur, self.stucs)
        self.assertEqual(self._edit(c, self.article_conf).status_code, 404)
        self.assertEqual(c.session[SESSION_KEY], self.stucs.pk)



class RetireChevronsBrTest(TestCase):
    """Arnaud, 11/09/2026 : « je vois des > partout ».

    La réparation du 15/08 transformait `<br>` en `<br/>>` : 1 486 « > » en
    tête de ligne dans 261 articles.
    """

    def setUp(self):
        import json
        self.art = make_article_page(title='Chevrons', slug='chevrons', body=json.dumps([
            {'type': 'rich_text', 'id': 'eeeeeeee-0000-0000-0000-000000000001',
             'value': '<p>Ligne un<br/>>Ligne deux<br/>>Ligne trois</p>'}]))

    def _lancer(self, *args):
        from django.core.management import call_command
        from io import StringIO
        sortie = StringIO()
        call_command('retire_chevrons_br', *args, stdout=sortie)
        return sortie.getvalue()

    def _valeur(self):
        return ArticlePage.objects.get(pk=self.art.pk).body.raw_data[0]['value']

    def test_les_chevrons_disparaissent(self):
        self._lancer()
        self.assertEqual(self._valeur(), '<p>Ligne un<br/>Ligne deux<br/>Ligne trois</p>')

    def test_un_chevron_de_texte_legitime_reste(self):
        """Un « > » écrit par un rédacteur est stocké `&gt;` : on n'y touche pas."""
        import json
        art = make_article_page(title='Flèche', slug='fleche', body=json.dumps([
            {'type': 'rich_text', 'id': 'eeeeeeee-0000-0000-0000-000000000002',
             'value': '<p>Salaires &gt; inflation<br/>et après</p>'}]))
        self._lancer()
        self.assertEqual(ArticlePage.objects.get(pk=art.pk).body.raw_data[0]['value'],
                         '<p>Salaires &gt; inflation<br/>et après</p>')

    def test_la_revision_suit(self):
        """Sinon une publication depuis l'éditeur réintroduirait le défaut."""
        self.art.save_revision(changed=False, clean=False)
        self._lancer()
        corps = ArticlePage.objects.get(pk=self.art.pk).latest_revision.content['body']
        self.assertNotIn('<br/>>', corps if isinstance(corps, str) else str(corps))

    def test_simulation_n_ecrit_rien(self):
        self._lancer('--dry-run')
        self.assertIn('<br/>>', self._valeur())

    def test_un_brouillon_en_attente_est_epargne(self):
        ArticlePage.objects.filter(pk=self.art.pk).update(has_unpublished_changes=True)
        self.assertIn('brouillon en attente', self._lancer())
        self.assertIn('<br/>>', self._valeur())

    def test_idempotente(self):
        self._lancer()
        self.assertIn('rien à faire', self._lancer())

    def test_le_paragraphe_reduit_a_un_chevron_disparait(self):
        """La seconde forme, relevée une fois en production (page 1107)."""
        import json
        art = make_article_page(title='Communiqué', slug='communique-chevron', body=json.dumps([
            {'type': 'rich_text', 'id': 'eeeeeeee-0000-0000-0000-000000000003',
             'value': '<p>Avant</p><p>></p><p>Après</p>'}]))
        self._lancer()
        self.assertEqual(ArticlePage.objects.get(pk=art.pk).body.raw_data[0]['value'],
                         '<p>Avant</p><p>Après</p>')


class UnSeulEcranDEditionTest(TestCase):
    """L'éditeur de pages proposait les rubriques de tous les syndicats.

    Arnaud, 11/09/2026 : « c'est toujours autant le bordel les catégories » —
    216 rubriques de huit syndicats, sur `/cms/pages/1803/edit/`, là où l'écran
    snippet de l'article en proposait 23, les siennes.
    """

    def setUp(self):
        from django.contrib.auth.models import User
        self.client.force_login(User.objects.create_superuser('admin_ecran', 'a@e.fr', 'x'))
        self.section = _ensure_section_page(slug='principal', name='CNT-SO', site_type='main')
        self.art = make_article_page(title='Un article', slug='un-article-ecran')
        self.page = make_content_page(title='Une page', slug='une-page-ecran')

    def test_l_editeur_de_pages_renvoie_vers_l_ecran_de_l_article(self):
        r = self.client.get(f'/cms/pages/{self.art.pk}/edit/')
        self.assertRedirects(r, f'/cms/snippets/cms/articlepage/edit/{self.art.pk}/',
                             fetch_redirect_response=False)

    def test_de_meme_pour_une_page_de_contenu(self):
        r = self.client.get(f'/cms/pages/{self.page.pk}/edit/')
        self.assertRedirects(r, f'/cms/snippets/cms/contentpage/edit/{self.page.pk}/',
                             fetch_redirect_response=False)

    def test_la_creation_est_renvoyee_aussi(self):
        r = self.client.get(f'/cms/pages/add/cms/articlepage/{self.section.pk}/')
        self.assertRedirects(r, '/cms/snippets/cms/articlepage/add/',
                             fetch_redirect_response=False)

    def test_la_fiche_syndicat_renvoie_aussi_vers_son_ecran(self):
        """Ajouté à l'audit du 17/09/2026, pour une raison de sécurité.

        `SectionPage` porte des champs réservés aux superutilisateurs
        (`custom_domain`, et les trois champs de listes OVH qui servent de
        source d'autorité à « Listes mails »). Le formulaire du VIEWSET les
        retire vraiment — `permissionedforms` fait `del self.fields[nom]`. Mais
        celui de l'éditeur de PAGES a `field_permissions` à None : il se
        contentait de les masquer, et un POST forgé sur `/cms/pages/<pk>/edit/`
        les écrivait encore. D'où ce renvoi vers l'écran qui protège.
        """
        r = self.client.get(f'/cms/pages/{self.section.pk}/edit/')
        self.assertRedirects(r, f'/cms/snippets/cms/sectionpage/edit/{self.section.pk}/',
                             fetch_redirect_response=False)

    def test_les_autres_pages_gardent_l_editeur_de_wagtail(self):
        """Contrôle positif : un crochet trop large fermerait tout.

        On prend la HomePage — l'exemple d'origine était la fiche syndicat, qui
        est désormais renvoyée elle aussi (cf. le test ci-dessus).
        """
        accueil = self.section.get_parent()
        self.assertEqual(self.client.get(f'/cms/pages/{accueil.pk}/edit/').status_code, 200)


class RangeCategoriesEducationTest(TestCase):
    """Le syndicat Éducation : 91 articles sur 102 portaient « Premiere Page ».

    Cette rubrique est un résidu WordPress — elle n'apparaît nulle part dans le
    code, mais `article_detail.html` affiche TOUTES les rubriques d'un article,
    donc elle s'imprimait sous 91 articles. À côté, vingt rubriques
    thématiques n'avaient qu'un article chacune, d'où un menu qui pointait onze
    fois un article unique au lieu d'une liste.

    Les `pk` sont ceux de la production : la commande refuse d'écrire si le
    titre ne correspond plus, faute de quoi un futur import ferait ranger
    n'importe quoi n'importe où, en silence.
    """

    def setUp(self):
        from content.models import MenuItem
        self.educ = _ensure_section_page(slug='education', name='CNT-SO Éducation')

        def cat(nom, slug):
            return make_cms_category(name=nom, slug=slug, section_slug='education')

        self.residu = cat('Premiere Page', 'premiere-page')
        self.generique = cat('Actualités - Luttes', 'actualites-luttes')
        self.voie_pro = cat('Voie professionnelle', 'voie-pro')
        self.superieur = cat('Supérieur', 'superieur')
        self.vie_sco = cat('Vie scolaire - AESH', 'vie-sco-aesh')
        self.aed = cat('AED - ASH', 'aed-ash')
        self.primaire = cat('Primaire', 'primaire')

        def art(cle, titre, rubriques):
            # Pas de `pk` imposé : `Page.__init__` ne renseigne `content_type`
            # que pour un objet sans identifiant, si bien qu'un pk passé au
            # constructeur fait échouer la validation Wagtail. Les vrais pk de
            # production sont donc injectés dans la table, pas dans les pages.
            return make_article_page(section_slug='education', title=titre,
                                     slug=cle, categories=rubriques)

        base = [self.residu, self.generique]
        self.lp1 = art('lp1', 'Le ministère recule sur les examens de terminale '
                              'mais la casse du lycée pro public se poursuit !', base)
        self.lp2 = art('lp2', 'La voie pro dans le viseur, défendons-la !', base)
        self.lp3 = art('lp3', 'Macron revient à la charge contre la voie pro ! '
                              'Mobilisons-nous !', base)
        self.sup = art('sup', 'La sélection à l’université, c’est quoi ?', base)
        self.aesh = art('aesh', 'AESH,  AED, des missions différentes mais les '
                                'mêmes galères : toutes et tous en grève !', base)
        # Celui-là ne porte QUE le résidu : le retirer le laisserait sans
        # rubrique, ce que le formulaire d'article refuse.
        self.nu = art('nu', 'Communiqué de rentrée', [self.residu])

        def entree(titre, url):
            return MenuItem.objects.create(site=self.educ, menu='main',
                                           title=titre, url=url, order=1)

        self.menu_voie_pro = entree(
            'Voie professionnelle', '/education/revendications-voie-professionnelle/')
        self.menu_superieur = entree(
            'Supérieur', '/education/travailleureuse-du-superieur/')
        self.menu_primaire = entree('Primaire', '/education/motion-de-la-ris/')

    def _lancer(self, appliquer=False):
        """Même table que la production, bâtie sur les pk du bac d'essai.

        Les fragments de titre et les slugs sont ceux du vrai fichier : le
        garde-fou du titre, le seuil de repointage et l'alignement de révision
        sont donc exercés tels quels.
        """
        from django.core.management import call_command
        from io import StringIO
        from cms.management.commands import range_categories_education as commande

        classement = [
            (self.lp1.pk, 'casse du lycée pro public', ['voie-pro']),
            (self.lp2.pk, 'La voie pro dans le viseur', ['voie-pro']),
            (self.lp3.pk, 'contre la voie pro', ['voie-pro']),
            (self.sup.pk, 'La sélection à l', ['superieur']),
            (self.aesh.pk, 'des missions différentes mais les mêmes galères',
             ['vie-sco-aesh', 'aed-ash']),
        ]
        menu = [
            (self.menu_voie_pro.pk, 'Voie professionnelle', 'voie-pro'),
            (self.menu_superieur.pk, 'Supérieur', 'superieur'),
            (self.menu_primaire.pk, 'Primaire', 'primaire'),
        ]
        s = StringIO()
        with patch.object(commande, 'CLASSEMENT', classement), \
             patch.object(commande, 'MENU_VERS_RUBRIQUE', menu):
            call_command('range_categories_education',
                         *(['--appliquer'] if appliquer else []), stdout=s)
        return s.getvalue()

    def test_la_table_de_production_n_a_ni_doublon_ni_rubrique_inconnue(self):
        """La table est de la donnée : une faute de frappe dans un slug y
        passerait inaperçue, et l'article ne serait rangé nulle part."""
        from cms.management.commands import range_categories_education as commande
        pks = [pk for pk, _, _ in commande.CLASSEMENT]
        self.assertEqual(len(pks), len(set(pks)), 'un article rangé deux fois')
        # Les rubriques que le menu du syndicat nomme — et elles seules.
        connues = {'voie-pro', 'superieur', 'vie-sco-aesh', 'aed-ash',
                   'secondaire', '2nd-degre', 'pedagogie', 'primaire',
                   '1er-degre', 'pers-medicaux-sociaux'}
        for _, _, slugs in commande.CLASSEMENT:
            for slug in slugs:
                self.assertIn(slug, connues)
        for _, _, slug in commande.MENU_VERS_RUBRIQUE:
            self.assertIn(slug, connues)

    def _rubriques(self, page):
        page.refresh_from_db()
        return {c.slug for c in page.cms_categories.all()}

    # ── 1. le résidu WordPress ───────────────────────────────────────────────

    def test_a_blanc_rien_n_est_ecrit(self):
        sortie = self._lancer()
        self.assertIn('constat seul', sortie)
        self.assertIn('premiere-page', self._rubriques(self.lp1))
        self.menu_voie_pro.refresh_from_db()
        self.assertEqual(self.menu_voie_pro.link_type, 'url')

    def test_le_constat_annonce_le_repointage_qu_il_ne_fait_pas(self):
        """Un constat qui ne montre pas ce que `--appliquer` fera ne sert à rien.

        `ParentalManyToManyField.add()` ne travaille qu'en mémoire jusqu'au
        `save()`. Tant que les étapes n'écrivaient pas en mode constat,
        l'étape 3 comptait les articles dans une base où l'étape 2 n'avait rien
        rangé : elle annonçait « rubrique trop maigre » pour les dix entrées,
        l'exact inverse de ce que l'écriture allait produire (relevé sur la
        production le 12/09/2026). Ce qui distingue le constat, c'est le
        `rollback` de la fin — pas l'absence d'écriture.
        """
        sortie = self._lancer()
        self.assertIn('→ rubrique « Voie professionnelle »', sortie)
        self.assertNotIn('Voie professionnelle (3 article·s)', sortie)
        # …et pourtant la base n'a pas bougé.
        self.menu_voie_pro.refresh_from_db()
        self.assertEqual(self.menu_voie_pro.link_type, 'url')
        self.assertIn('premiere-page', self._rubriques(self.lp1))

    def test_le_residu_wordpress_quitte_les_articles(self):
        self._lancer(appliquer=True)
        for page in (self.lp1, self.lp2, self.sup, self.aesh):
            self.assertNotIn('premiere-page', self._rubriques(page))

    def test_un_article_qui_ne_portait_que_le_residu_n_est_pas_laisse_nu(self):
        """Le formulaire d'article exige une rubrique : zéro le rendrait
        impossible à réenregistrer par un rédacteur."""
        self._lancer(appliquer=True)
        self.assertEqual(self._rubriques(self.nu), {'actualites-luttes'})

    def test_la_rubrique_videe_existe_toujours(self):
        """« Une catégorie vide n'est pas un déchet » (Arnaud, 31/08/2026)."""
        from cms.models import CmsCategory
        self._lancer(appliquer=True)
        self.assertTrue(CmsCategory.objects.filter(pk=self.residu.pk).exists())
        self.assertEqual(self.residu.articles.count(), 0)

    # ── 2. le classement ─────────────────────────────────────────────────────

    def test_les_articles_rejoignent_la_rubrique_que_leur_titre_annonce(self):
        self._lancer(appliquer=True)
        for page in (self.lp1, self.lp2, self.lp3):
            self.assertIn('voie-pro', self._rubriques(page))

    def test_un_article_peut_recevoir_deux_rubriques(self):
        """« AESH, AED » parle des deux métiers : il va dans les deux."""
        self._lancer(appliquer=True)
        self.assertTrue({'vie-sco-aesh', 'aed-ash'} <= self._rubriques(self.aesh))

    def test_un_pk_dont_le_titre_a_change_n_est_pas_touche(self):
        """Garde-fou : un `pk` réattribué par un import ne doit rien déclencher."""
        self.lp2.title = 'Tout autre chose'
        self.lp2.save(update_fields=['title'])
        sortie = self._lancer(appliquer=True)
        self.assertNotIn('voie-pro', self._rubriques(self.lp2))
        self.assertIn('non touché', sortie)

    def test_une_espace_insecable_n_empeche_pas_le_rangement(self):
        """Douze des titres visés portent U+00A0 devant « : » ou « ! », legs de
        la typographie française de WordPress. Un fragment tapé avec une espace
        ordinaire doit viser quand même — sans quoi le garde-fou refuserait un
        article parfaitement identifié."""
        # L'espace entre « pro » et « dans » ci-dessous est une VRAIE
        # U+00A0, invisible à la lecture : c'est tout l'objet du test.
        self.lp2.title = 'La voie pro dans le viseur, défendons-la !'
        self.lp2.save(update_fields=['title'])
        self._lancer(appliquer=True)
        self.assertIn('voie-pro', self._rubriques(self.lp2))

    def test_la_revision_suit_le_cochage(self):
        """Sans ça, le rédacteur qui rouvre l'article voit l'ancien cochage et
        le réécrit au premier enregistrement."""
        revision = self.lp1.save_revision()
        self._lancer(appliquer=True)
        # `page.latest_revision` rend l'objet mis en cache à l'assignation : le
        # relire depuis la base est ce qui distingue un test qui observe d'un
        # test qui se contente de son propre souvenir.
        revision.refresh_from_db()
        self.assertIn(self.voie_pro.pk, revision.content['cms_categories'])
        self.assertNotIn(self.residu.pk, revision.content['cms_categories'])

    # ── 3. le menu ───────────────────────────────────────────────────────────

    def test_l_entree_de_menu_vise_la_rubrique_et_non_une_adresse_tapee(self):
        """Une clé survit à un changement de slug et au domaine autonome ;
        une adresse tapée ne survit ni à l'un ni à l'autre."""
        self._lancer(appliquer=True)
        self.menu_voie_pro.refresh_from_db()
        self.assertEqual(self.menu_voie_pro.link_type, 'category')
        self.assertEqual(self.menu_voie_pro.category_id, self.voie_pro.pk)
        self.assertEqual(self.menu_voie_pro.url, '')

    def test_une_rubrique_trop_maigre_garde_son_article(self):
        """Remplacer un article par une liste d'un seul article serait pire."""
        sortie = self._lancer(appliquer=True)
        self.menu_superieur.refresh_from_db()
        self.assertEqual(self.menu_superieur.link_type, 'url')
        self.assertIn('Supérieur', sortie)

    def test_une_rubrique_vide_ne_recoit_aucune_entree(self):
        self._lancer(appliquer=True)
        self.menu_primaire.refresh_from_db()
        self.assertEqual(self.menu_primaire.link_type, 'url')


class CreeRubriquesLuttesEducationTest(TestCase):
    """Les quatre thèmes de lutte que le fil d'actualité contenait sans le dire.

    Après le rangement du 12/09, 60 articles restaient dans le seul fil
    « Actualités - Luttes » — à raison : appels à la grève et communiqués. Mais
    quatre thèmes y revenaient assez pour mériter leur rubrique. Arnaud les a
    demandées le 12/09/2026.

    La commande supprime aussi « Premiere Page », le résidu WordPress vidé le
    même jour — et seulement si elle le trouve inerte : `MenuItem.category` est
    en SET_NULL et `cms_categories` est un M2M, donc une suppression hâtive ne
    lèverait rien, elle viderait un lien ou détacherait des articles en silence.
    """

    def setUp(self):
        self.educ = _ensure_section_page(slug='education', name='CNT-SO Éducation')
        self.generique = make_cms_category(
            name='Actualités - Luttes', slug='actualites-luttes',
            section_slug='education')
        self.residu = make_cms_category(
            name='Premiere Page', slug='premiere-page', section_slug='education')

        def art(cle, titre):
            return make_article_page(section_slug='education', title=titre,
                                     slug=cle, categories=[self.generique])

        self.budget = art('budget', 'Budget austéritaire, moyens insuffisants : '
                                    'la lutte a commencé, généralisons-la !')
        self.double = art('double', 'Contre l’austérité et la militarisation : '
                                    'notre lutte est internationale !')
        self.femmes = art('femmes', '8 mars 2025 : grève féministe !')
        self.fasciste = art('fasciste', 'Contre le fascisme : mobilisons-nous, '
                                        'luttons !')

    def _lancer(self, appliquer=False):
        """Même table que la production, bâtie sur les pk du bac d'essai."""
        from django.core.management import call_command
        from io import StringIO
        from cms.management.commands import cree_rubriques_luttes_education as cmd

        classement = [
            (self.budget.pk, 'Budget austéritaire', ['austerite-budget']),
            (self.double.pk, 'notre lutte est internationale',
             ['austerite-budget', 'militarisation-snu']),
            (self.femmes.pk, '8 mars 2025 : grève féministe', ['feminisme']),
            (self.fasciste.pk, 'Contre le fascisme', ['antifascisme-antiracisme']),
        ]
        s = StringIO()
        with patch.object(cmd, 'CLASSEMENT', classement):
            call_command('cree_rubriques_luttes_education',
                         *(['--appliquer'] if appliquer else []), stdout=s)
        return s.getvalue()

    def _rubriques(self, page):
        page.refresh_from_db()
        return {c.slug for c in page.cms_categories.all()}

    def _existe(self, slug):
        from cms.models import CmsCategory
        return CmsCategory.objects.filter(
            section_slug='education', slug=slug).exists()

    # ── 1. les rubriques ─────────────────────────────────────────────────────

    def test_a_blanc_rien_n_est_ecrit(self):
        sortie = self._lancer()
        self.assertIn('constat seul', sortie)
        self.assertFalse(self._existe('feminisme'))
        self.assertTrue(self._existe('premiere-page'))

    def test_le_constat_annonce_ce_qu_il_ne_fait_pas(self):
        """Un constat qui ne montre pas ce que l'écriture fera ne sert à rien.

        L'étape 2 range dans les rubriques que l'étape 1 vient de créer : si le
        constat n'écrivait pas, elle n'aurait rien où ranger et annoncerait zéro.
        """
        sortie = self._lancer()
        self.assertIn('Féminisme', sortie)
        self.assertIn('4 article(s) rangé(s)', sortie)
        self.assertIn('supprimée', sortie)
        # …et pourtant la base n'a pas bougé.
        self.assertFalse(self._existe('feminisme'))
        self.assertTrue(self._existe('premiere-page'))

    def test_les_quatre_rubriques_sont_creees(self):
        self._lancer(appliquer=True)
        for slug in ('austerite-budget', 'militarisation-snu', 'feminisme',
                     'antifascisme-antiracisme'):
            self.assertTrue(self._existe(slug), f'{slug} manquante')

    def test_relancee_elle_ne_cree_pas_de_doublon(self):
        from cms.models import CmsCategory
        self._lancer(appliquer=True)
        avant = CmsCategory.objects.filter(section_slug='education').count()
        self._lancer(appliquer=True)
        self.assertEqual(
            CmsCategory.objects.filter(section_slug='education').count(), avant)

    # ── 2. le classement ─────────────────────────────────────────────────────

    def test_les_articles_rejoignent_leur_lutte(self):
        self._lancer(appliquer=True)
        self.assertIn('austerite-budget', self._rubriques(self.budget))
        self.assertIn('feminisme', self._rubriques(self.femmes))

    def test_un_article_peut_relever_de_deux_luttes(self):
        """« Contre l'austérité ET la militarisation » parle des deux."""
        self._lancer(appliquer=True)
        self.assertTrue(
            {'austerite-budget', 'militarisation-snu'} <= self._rubriques(self.double))

    def test_le_fil_d_actualite_n_est_pas_retire(self):
        """On ajoute la lutte, on ne sort pas l'article du fil."""
        self._lancer(appliquer=True)
        self.assertIn('actualites-luttes', self._rubriques(self.budget))

    def test_un_titre_qui_a_change_n_est_pas_touche(self):
        self.femmes.title = 'Tout autre chose'
        self.femmes.save(update_fields=['title'])
        sortie = self._lancer(appliquer=True)
        self.assertNotIn('feminisme', self._rubriques(self.femmes))
        self.assertIn('non touché', sortie)

    # ── 3. la suppression du résidu ──────────────────────────────────────────

    def test_le_residu_wordpress_est_supprime(self):
        self._lancer(appliquer=True)
        self.assertFalse(self._existe('premiere-page'))

    def test_un_residu_encore_porte_par_un_article_est_conserve(self):
        """`cms_categories` est un M2M : la suppression ne lèverait rien, elle
        détacherait l'article en silence."""
        self.budget.cms_categories.add(self.residu)
        self.budget.save()
        sortie = self._lancer(appliquer=True)
        self.assertTrue(self._existe('premiere-page'))
        self.assertIn('pas inerte', sortie)

    def test_une_entree_de_menu_visant_le_residu_le_protege(self):
        """`MenuItem.category` est en SET_NULL : le lien se viderait sans un mot
        — exactement la panne que `fix_menus_morts` a mis un mois à réparer."""
        from content.models import MenuItem
        MenuItem.objects.create(site=self.educ, menu='main', title='Une Page',
                                link_type='category', category=self.residu, order=1)
        sortie = self._lancer(appliquer=True)
        self.assertTrue(self._existe('premiere-page'))
        self.assertIn('pas inerte', sortie)

    # ── 4. cohérence des tables de production ────────────────────────────────

    def test_la_table_de_production_n_a_ni_doublon_ni_rubrique_inconnue(self):
        from cms.management.commands import cree_rubriques_luttes_education as cmd
        pks = [pk for pk, _, _ in cmd.CLASSEMENT]
        self.assertEqual(len(pks), len(set(pks)), 'un article rangé deux fois')
        connues = {slug for slug, _ in cmd.RUBRIQUES}
        for _, _, slugs in cmd.CLASSEMENT:
            for slug in slugs:
                self.assertIn(slug, connues)

    def test_le_menu_vise_exactement_les_rubriques_creees(self):
        """Les deux commandes vivent dans deux fichiers : rien ne garantit
        qu'elles parlent des mêmes rubriques, sinon ce test."""
        from cms.management.commands import ajoute_menu_categorie as menu
        from cms.management.commands import cree_rubriques_luttes_education as cmd
        creees = {slug for slug, _ in cmd.RUBRIQUES}
        au_menu = {e['categorie'] for e in menu.ENTREES if e['site'] == 'education'}
        self.assertEqual(au_menu, creees)


class CreeComptesRedacteursTest(TestCase):
    """Le site tournait avec UN seul compte ; les fiches étaient inutilisables.

    WordPress n'a laissé que des noms et des adresses — aucun mot de passe,
    le modèle `Author` n'a pas le champ. On ne récupère donc pas les anciens
    comptes : on les recrée, en gardant le lien avec ce que chacun a écrit.
    """

    def setUp(self):
        from django.contrib.auth.models import Group
        from content.models import Author

        self.principal = _ensure_section_page(slug='principal', name='CNT-SO',
                                              site_type='main')
        self.educ = _ensure_section_page(slug='educ-test', name='Éducation test')
        # Slug hérité DIVERGENT, comme l'Éducation (« fter ») et le Numérique
        # (« stnum ») en production : c'est là que le rattachement se trompait.
        self.educ.legacy_site_slug = 'fter-test'
        self.educ.save(update_fields=['legacy_site_slug'])

        for nom in ('redacteur_en_chef', 'redacteur_principal',
                    'redacteur_educ-test'):
            Group.objects.get_or_create(name=nom)

        self.auteur_chef = Author.objects.create(
            username='auteur-chef', email='vieux-chef@example.org')
        self.auteur_educ = Author.objects.create(
            username='auteur-educ', email='vieux-educ@example.org')

    def _lancer(self, appliquer=False, table=None):
        from django.core.management import call_command
        from io import StringIO
        from cms.management.commands import cree_comptes_redacteurs as cmd

        table = table if table is not None else [
            ('t-chef', 'chef@example.org', 'principal', True, 'auteur-chef'),
            ('t-educ', 'educ@example.org', 'educ-test', False, 'auteur-educ'),
        ]
        s = StringIO()
        with patch.object(cmd, 'COMPTES', table):
            call_command('cree_comptes_redacteurs',
                         *(['--appliquer'] if appliquer else []), stdout=s)
        return s.getvalue()

    def _compte(self, nom):
        from django.contrib.auth.models import User
        return User.objects.filter(username=nom).first()

    # ── Le constat ───────────────────────────────────────────────────────────

    def test_a_blanc_rien_n_est_ecrit(self):
        sortie = self._lancer()
        self.assertIn('constat seul', sortie)
        self.assertIsNone(self._compte('t-chef'))
        self.auteur_educ.refresh_from_db()
        self.assertIsNone(self.auteur_educ.user_id)

    def test_le_constat_annonce_ce_qu_il_ne_fait_pas(self):
        sortie = self._lancer()
        self.assertIn('t-chef', sortie)
        self.assertIn('2 compte(s) créé(s)', sortie)
        self.assertIsNone(self._compte('t-chef'))

    # ── La création ──────────────────────────────────────────────────────────

    def test_le_mot_de_passe_est_aleatoire_mais_utilisable(self):
        """Le piège : `PasswordResetForm.get_users()` écarte les comptes sans
        mot de passe utilisable. Créé avec `set_unusable_password()`, le compte
        ne recevrait JAMAIS le courriel de réinitialisation — inaccessible à
        vie, et sans le moindre message d'erreur."""
        self._lancer(appliquer=True)
        compte = self._compte('t-educ')
        self.assertTrue(compte.has_usable_password())
        # …et personne ne le connaît : aucun mot de passe évident ne passe.
        for essai in ('t-educ', 'motdepasse', 'cnt-so', ''):
            self.assertFalse(compte.check_password(essai))

    def test_le_compte_rejoint_le_groupe_de_son_syndicat(self):
        """Le groupe se déduit du slug WAGTAIL, jamais du slug hérité :
        `provision_section` les nomme ainsi. Prendre le slug hérité chercherait
        `redacteur_fter-test`, qui n'existe pas — et le compte se retrouverait
        sans aucun droit, en silence."""
        self._lancer(appliquer=True)
        groupes = {g.name for g in self._compte('t-educ').groups.all()}
        self.assertIn('redacteur_educ-test', groupes)

    def test_le_chef_va_dans_le_groupe_des_chefs(self):
        self._lancer(appliquer=True)
        groupes = {g.name for g in self._compte('t-chef').groups.all()}
        self.assertEqual(groupes, {'redacteur_en_chef'})

    def test_l_auteur_herite_est_rattache_au_compte_et_au_syndicat(self):
        """Sans `Author.site`, le CMS ne sait pas de quel syndicat relève le
        compte ; sans `Author.user`, les signatures perdent leur propriétaire."""
        self._lancer(appliquer=True)
        self.auteur_educ.refresh_from_db()
        self.assertEqual(self.auteur_educ.user_id, self._compte('t-educ').pk)
        self.assertEqual(self.auteur_educ.site_id, self.educ.pk)

    def test_relancee_elle_ne_cree_pas_de_doublon(self):
        from django.contrib.auth.models import User
        self._lancer(appliquer=True)
        avant = User.objects.count()
        sortie = self._lancer(appliquer=True)
        self.assertEqual(User.objects.count(), avant)
        self.assertIn('existait déjà', sortie)

    # ── Les refus ────────────────────────────────────────────────────────────

    def test_un_syndicat_introuvable_est_refuse_et_non_devine(self):
        sortie = self._lancer(appliquer=True, table=[
            ('t-perdu', 'perdu@example.org', 'syndicat-fantome', False, 'auteur-educ'),
        ])
        self.assertIsNone(self._compte('t-perdu'))
        self.assertIn('introuvable', sortie)

    def test_un_groupe_absent_est_refuse(self):
        """Mieux vaut pas de compte qu'un compte sans droits : la personne
        signalerait le premier, jamais le second."""
        from django.contrib.auth.models import Group
        Group.objects.filter(name='redacteur_educ-test').delete()
        sortie = self._lancer(appliquer=True)
        self.assertIsNone(self._compte('t-educ'))
        self.assertIn('absent', sortie)

    # ── La table de production ───────────────────────────────────────────────

    def test_la_table_de_production_est_coherente(self):
        from cms.management.commands import cree_comptes_redacteurs as cmd
        identifiants = [c[0] for c in cmd.COMPTES]
        self.assertEqual(len(identifiants), len(set(identifiants)),
                         'deux comptes porteraient le même identifiant')
        courriels = [c[1] for c in cmd.COMPTES]
        self.assertEqual(len(courriels), len(set(courriels)),
                         'deux comptes partageraient une adresse : la '
                         'réinitialisation deviendrait ambiguë')
        chefs = [c[0] for c in cmd.COMPTES if c[3]]
        self.assertEqual(chefs, ['media'],
                         'un seul chef était décidé le 12/09/2026 : media')


class RepareLiensFichiersTest(TestCase):
    """Les liens de téléchargement perdus au premier import (14/09/2026).

    205 articles en production affichaient `<p>cnt_so_tpe_2021_btp</p>` à la
    place du lien vers le PDF. On ne relie que ce qui est sûr.
    """

    def setUp(self):
        import shutil, tempfile
        from django.test import override_settings
        self.media = tempfile.mkdtemp()
        self.legacy = tempfile.mkdtemp()
        self.miroir = tempfile.mkdtemp()
        reglages = override_settings(MEDIA_ROOT=self.media, LEGACY_UPLOADS_ROOT=self.legacy)
        reglages.enable()
        self.addCleanup(reglages.disable)
        for d in (self.media, self.legacy, self.miroir):
            self.addCleanup(shutil.rmtree, d, True)

    def _fichier(self, rel, contenu=b'%PDF-1.4 tract'):
        import os
        chemin = os.path.join(self.legacy, 'wp-content', 'uploads', rel)
        os.makedirs(os.path.dirname(chemin), exist_ok=True)
        with open(chemin, 'wb') as f:
            f.write(contenu)
        return chemin

    def _article(self, html, slug='tpe', publication=None, **kwargs):
        import json
        import uuid
        from datetime import datetime
        return make_article_page(
            title=slug, slug=slug,
            publication_date=publication or timezone.make_aware(datetime(2021, 3, 1)),
            body=json.dumps([{'type': 'rich_text', 'id': str(uuid.uuid4()), 'value': html}]),
            **kwargs)

    def _lancer(self, *args):
        from io import StringIO
        from django.core.management import call_command
        sortie = StringIO()
        call_command('repare_liens_fichiers', *args, '--miroir', self.miroir, stdout=sortie)
        return sortie.getvalue()

    def _types(self, page):
        page.refresh_from_db()
        return [b['type'] for b in page.body.raw_data]

    def test_nom_unique_devient_un_bloc_fichier(self):
        from wagtail.documents import get_document_model
        self._fichier('2021/02/cnt_so_tpe_2021_btp.pdf')
        art = self._article('<h2>BTP</h2><p>cnt_so_tpe_2021_btp</p><p>Votez !</p>')
        self._lancer('--appliquer')
        self.assertEqual(self._types(art), ['rich_text', 'file', 'rich_text'])
        blocs = art.body.raw_data
        self.assertEqual(blocs[0]['value'], '<h2>BTP</h2>')
        self.assertEqual(blocs[2]['value'], '<p>Votez !</p>')
        document = get_document_model().objects.get(pk=blocs[1]['value']['document'])
        self.assertTrue(document.file_hash)
        self.assertFalse(art.has_unpublished_changes)

    def test_la_simulation_n_ecrit_rien(self):
        from wagtail.documents import get_document_model
        self._fichier('2021/02/cnt_so_tpe_2021_btp.pdf')
        art = self._article('<p>cnt_so_tpe_2021_btp</p>')
        sortie = self._lancer()
        self.assertIn('1  reliés par nom exact', sortie)
        self.assertEqual(self._types(art), ['rich_text'])
        self.assertFalse(get_document_model().objects.exists())
        self.assertEqual(art.get_latest_revision(), art.live_revision)

    def test_homonymes_differents_laisses_tels_quels(self):
        self._fichier('2019/03/appel_18_mars.pdf', b'appel 2019')
        self._fichier('sites/5/2020/03/appel_18_mars.pdf', b'appel 2020')
        art = self._article('<p>appel_18_mars.pdf</p>')
        sortie = self._lancer('--appliquer')
        self.assertIn('1  douteux', sortie)
        self.assertEqual(self._types(art), ['rich_text'])

    def test_copies_identiques_reliees(self):
        self._fichier('2020/11/tract_noz.pdf', b'meme contenu')
        self._fichier('sites/7/2020/11/tract_noz.pdf', b'meme contenu')
        art = self._article('<p>tract_noz</p>')
        self._lancer('--appliquer')
        self.assertEqual(self._types(art), ['file'])

    def test_fichier_envoye_apres_l_article_ecarte(self):
        self._fichier('2025/04/tract_1er_mai.pdf')
        art = self._article('<p>tract_1er_mai</p>')
        self._lancer('--appliquer')
        self.assertEqual(self._types(art), ['rich_text'])

    def test_debut_de_nom_ne_suffit_pas_sans_le_miroir(self):
        self._fichier('2020/11/cnt_so_tpe_2021_btp_25022021-2.pdf')
        art = self._article('<p>cnt_so_tpe_2021_btp</p>')
        self._lancer('--appliquer')
        self.assertEqual(self._types(art), ['rich_text'])

    def test_le_miroir_donne_l_adresse_exacte(self):
        import os
        self._fichier('2020/11/cnt_so_tpe_2021_btp_25022021-2.pdf')
        os.makedirs(os.path.join(self.miroir, 'tpe'))
        with open(os.path.join(self.miroir, 'tpe', 'index.html'), 'w') as f:
            f.write('<p><a href="https://testwp.cnt-so.org/wp-content/uploads/2020/11/'
                    'cnt_so_tpe_2021_btp_25022021-2.pdf">cnt_so_tpe_2021_btp</a></p>')
        art = self._article('<p>cnt_so_tpe_2021_btp</p>')
        sortie = self._lancer('--appliquer')
        self.assertIn("reliés d'après le miroir", sortie)
        self.assertEqual(self._types(art), ['file'])

    def test_brouillon_en_cours_respecte(self):
        self._fichier('2021/02/cnt_so_tpe_2021_btp.pdf')
        art = self._article('<p>cnt_so_tpe_2021_btp</p><p>ancien</p>')
        art.title = 'Brouillon de quelqu’un'
        art.save_revision()
        sortie = self._lancer('--appliquer')
        self.assertIn('brouillon en cours', sortie)
        self.assertEqual(self._types(art), ['rich_text'])

    def test_document_deja_en_mediatheque_reutilise(self):
        from django.core.files.base import ContentFile
        from wagtail.documents import get_document_model
        Document = get_document_model()
        self._fichier('2021/02/cnt_so_tpe_2021_btp.pdf', b'le tract')
        connu = Document(title='Tract BTP')
        connu.file.save('tract.pdf', ContentFile(b'le tract'), save=False)
        connu._set_file_hash()
        connu.save()
        art = self._article('<p>cnt_so_tpe_2021_btp</p>')
        self._lancer('--appliquer')
        art.refresh_from_db()
        self.assertEqual(art.body.raw_data[0]['value']['document'], connu.pk)
        self.assertEqual(Document.objects.count(), 1)

    def test_page_publique_affiche_le_telechargement(self):
        self._fichier('2021/02/cnt_so_tpe_2021_btp.pdf')
        _ensure_section_page(slug='principal', name='CNT-SO')
        self._article('<p>cnt_so_tpe_2021_btp</p>')
        self._lancer('--appliquer')
        r = self.client.get('/article/tpe/')
        self.assertContains(r, 'bloc-document')
        self.assertContains(r, 'Télécharger')
        self.assertNotContains(r, '<p>cnt_so_tpe_2021_btp</p>', html=False)


class AncienneAdresseArticleTest(TestCase):
    """`cnt-so.org/<slug>/` répondait 404 pour 38 articles récents (14/09/2026).

    Repris le 06/09, ils sont rangés sous la section `principal` : Wagtail les
    sert à `/principal/<slug>/`, plus à l'adresse que WordPress avait diffusée.
    """

    def setUp(self):
        from wagtail.models import Site
        from content.tests import _get_article_parent
        self.home = _get_article_parent()
        # Comme en production : l'accueil est la racine du site servi.
        Site.objects.update(root_page=self.home)
        self.conf = _ensure_section_page(slug='principal', name='CNT-SO', site_type='main')

    def _sous(self, parent, slug, section_slug='principal', live=True):
        return parent.add_child(instance=ArticlePage(
            title=slug, slug=slug, section_slug=section_slug, live=live))

    def test_article_range_sous_la_section_redirige(self):
        self._sous(self.conf, 'bourses-du-travail')
        r = self.client.get('/bourses-du-travail/')
        self.assertEqual(r.status_code, 301)
        self.assertTrue(r['Location'].endswith('cnt-so.org/article/bourses-du-travail/'), r['Location'])

    def test_article_a_la_racine_reste_servi_par_wagtail(self):
        self._sous(self.home, 'canicule-et-travail')
        r = self.client.get('/canicule-et-travail/')
        self.assertEqual(r.status_code, 200)

    def test_slug_inconnu_reste_404(self):
        self.assertEqual(self.client.get('/rien-de-tel/').status_code, 404)

    def test_article_hors_ligne_reste_404(self):
        self._sous(self.conf, 'brouillon-secret', live=False)
        self.assertEqual(self.client.get('/brouillon-secret/').status_code, 404)

    def test_la_confederation_l_emporte_a_slug_egal(self):
        # Dans les deux ordres de création : un simple « premier trouvé » passerait l'un des deux.
        treize = _ensure_section_page(slug='13', name='CNT-SO 13')
        self._sous(treize, 'appel-avant', section_slug='13')
        self._sous(self.conf, 'appel-avant')
        self._sous(self.conf, 'appel-apres')
        self._sous(treize, 'appel-apres', section_slug='13')
        for slug in ('appel-avant', 'appel-apres'):
            r = self.client.get(f'/{slug}/')
            self.assertTrue(r['Location'].endswith(f'cnt-so.org/article/{slug}/'), r['Location'])
            self.assertNotIn('13', r['Location'])

    def test_les_sections_ne_sont_pas_interceptees(self):
        self.assertEqual(self.client.get('/principal/').status_code, 200)


class RepareLiensMortsTest(TestCase):
    """Les liens internes morts hérités de SPIP et WordPress (14/09/2026)."""

    def setUp(self):
        import shutil, tempfile
        from datetime import datetime
        from django.test import override_settings
        self.media = tempfile.mkdtemp()
        self.legacy = tempfile.mkdtemp()
        reglages = override_settings(MEDIA_ROOT=self.media, LEGACY_UPLOADS_ROOT=self.legacy)
        reglages.enable()
        self.addCleanup(reglages.disable)
        for d in (self.media, self.legacy):
            self.addCleanup(shutil.rmtree, d, True)
        self.conf = _ensure_section_page(slug='principal', name='CNT-SO', site_type='main')
        self.treize = _ensure_section_page(slug='13', name='CNT-SO 13')
        self.en_2020 = timezone.make_aware(datetime(2020, 6, 1))
        self.en_2021 = timezone.make_aware(datetime(2021, 6, 1))
        # Par défaut, tout lien répond 404 ; un test peut en déclarer d'autres.
        self.codes = {}
        patcheur = patch('cms.management.commands.repare_liens_morts.statut_http',
                         side_effect=lambda a: self.codes.get(a, 404))
        patcheur.start()
        self.addCleanup(patcheur.stop)

    def _article(self, slug, html='<p>texte</p>', section=None, date=None, live=True):
        import json, uuid
        section = section or self.conf
        return section.add_child(instance=ArticlePage(
            title=slug, slug=slug, section_slug=section.slug, live=live,
            publication_date=date or self.en_2020,
            body=json.dumps([{'type': 'rich_text', 'id': str(uuid.uuid4()), 'value': html}])))

    def _citant(self, lien, **kwargs):
        kwargs.setdefault('date', self.en_2021)
        return self._article('citant', f'<p><a href="{lien}">voir</a></p>', **kwargs)

    def _lancer(self, *args):
        from io import StringIO
        from django.core.management import call_command
        sortie = StringIO()
        call_command('repare_liens_morts', *args, stdout=sortie)
        return sortie.getvalue()

    def _href(self, page):
        import re
        page.refresh_from_db()
        return re.search(r'href="([^"]*)"', json_du_corps(page)).group(1)

    def test_titre_spip_tronque_retrouve_l_article(self):
        self._article('covid-19-autotests-gratuits-pour-les-intervenants')
        citant = self._citant('http://www.cnt-so.org/COVID-19-Autotests-gratuits-pour')
        self._lancer('--appliquer')
        self.assertTrue(self._href(citant).endswith('/article/covid-19-autotests-gratuits-pour-les-intervenants/'))

    def test_deux_articles_differents_laisses_tels_quels(self):
        # Un dans chaque syndicat : la préférence de syndicat ne doit pas trancher
        # entre deux textes différents.
        self._article('elections-professionnelles-tpe-2021-mode-demploi', section=self.treize)
        self._article('elections-professionnelles-tpe-2021-cest-nous')
        lien = 'http://www.cnt-so.org/Elections-professionnelles-TPE973'
        citant = self._citant(lien)
        self._lancer('--appliquer')
        self.assertEqual(self._href(citant), lien)

    def test_meme_texte_publie_par_deux_syndicats_prend_celui_du_citant(self):
        self._article('large-victoire-des-grevistes-hemera')
        self._article('large-victoire-des-grevistes-hemera', section=self.treize)
        citant = self._citant('http://www.cnt-so.org/LARGE-VICTOIRE-DES-GREVISTES', section=self.treize)
        self._lancer('--appliquer')
        self.assertIn('/13/article/large-victoire-des-grevistes-hemera/', self._href(citant))

    def test_article_publie_apres_le_citant_ecarte(self):
        self._article('covid-19-autotests-gratuits-pour-les-intervenants', date=self.en_2021)
        lien = 'http://www.cnt-so.org/COVID-19-Autotests-gratuits-pour'
        citant = self._citant(lien, date=self.en_2020)
        self._lancer('--appliquer')
        self.assertEqual(self._href(citant), lien)

    def test_un_lien_qui_marche_n_est_jamais_touche(self):
        self._article('covid-19-autotests-gratuits-pour-les-intervenants')
        lien = 'http://www.cnt-so.org/COVID-19-Autotests-gratuits-pour'
        self.codes[lien] = 200
        citant = self._citant(lien)
        self._lancer('--appliquer')
        self.assertEqual(self._href(citant), lien)

    def test_site_injoignable_rien_n_est_touche(self):
        self._article('covid-19-autotests-gratuits-pour-les-intervenants')
        lien = 'http://www.cnt-so.org/COVID-19-Autotests-gratuits-pour'
        self.codes[lien] = None
        citant = self._citant(lien)
        self._lancer('--appliquer')
        self.assertEqual(self._href(citant), lien)

    def test_categorie_wordpress_d_un_syndicat(self):
        make_cms_category(name='Sans-papiers', slug='sans-papiers', section_slug='13')
        citant = self._citant('https://cnt-so.org/13/category/luttes/sans-papiers/')
        self._lancer('--appliquer')
        self.assertIn('/13/categorie/sans-papiers/', self._href(citant))

    def test_courriel_colle_a_l_adresse_devient_mailto(self):
        citant = self._citant('https://cnt-so.org/brevets-vaccins/contact@exemple.org')
        self._lancer('--appliquer')
        self.assertEqual(self._href(citant), 'mailto:contact@exemple.org')

    def test_fichier_spip_verse_en_mediatheque(self):
        import os
        from wagtail.documents import get_document_model
        chemin = os.path.join(self.legacy, 'wp-content', 'uploads', '2017', '09', 'cnt_so_21_09_17.pdf')
        os.makedirs(os.path.dirname(chemin))
        with open(chemin, 'wb') as f:
            f.write(b'%PDF tract')
        citant = self._citant('http://www.cnt-so.org/IMG/pdf/cnt_so_21_09_17.pdf')
        self._lancer('--appliquer')
        document = get_document_model().objects.get()
        self.assertEqual(self._href(citant), document.url)

    def test_la_simulation_n_ecrit_rien(self):
        self._article('covid-19-autotests-gratuits-pour-les-intervenants')
        lien = 'http://www.cnt-so.org/COVID-19-Autotests-gratuits-pour'
        citant = self._citant(lien)
        sortie = self._lancer()
        self.assertIn('pages à modifier : 1', sortie)
        self.assertEqual(self._href(citant), lien)

    def test_brouillon_en_cours_respecte(self):
        self._article('covid-19-autotests-gratuits-pour-les-intervenants')
        lien = 'http://www.cnt-so.org/COVID-19-Autotests-gratuits-pour'
        citant = self._citant(lien)
        citant.title = 'Brouillon en cours'
        citant.save_revision()
        self._lancer('--appliquer')
        self.assertEqual(self._href(citant), lien)

    def test_spip_numerique_irreparable(self):
        import csv, os, tempfile
        lien = 'http://www.cnt-so.org/13/spip.php?article124'
        citant = self._citant(lien)
        rapport = os.path.join(self.media, 'rapport.csv')
        self._lancer('--appliquer', '--rapport', rapport)
        self.assertEqual(self._href(citant), lien)
        with open(rapport, encoding='utf-8') as f:
            ligne, = list(csv.DictReader(f))
        self.assertEqual((ligne['famille'], ligne['statut']), ('irreparable', 'laisse'))

    # Deux pièges vus sur les vraies données le 14/09/2026.

    def test_article_redate_par_l_import_reste_relie(self):
        from datetime import datetime
        # La profession de foi TPE : datée du 10/02/2021, citée le 14/11/2020.
        self._article('election-tpe-tpa-2021-profession-de-foi-de-la-cnt-so',
                      date=timezone.make_aware(datetime(2021, 2, 10)))
        citant = self._citant('http://www.cnt-so.org/Election-TPE-TPA-2021-profession',
                              date=timezone.make_aware(datetime(2020, 11, 14)))
        self._lancer('--appliquer')
        self.assertIn('/article/election-tpe-tpa-2021-profession-de-foi-de-la-cnt-so/', self._href(citant))

    def test_titre_spip_numerote_jamais_relie(self):
        import json, uuid
        self._article('nettoyage-grilles-des-salaires-2018')
        # Les deux variantes, citées par deux pages : SPIP avait deux homonymes.
        simple = 'http://www.cnt-so.org/Nettoyage-grilles-des-salaires'
        numerote = 'http://www.cnt-so.org/Nettoyage-grilles-des-salaires653'
        citant = self._citant(simple)
        autre = self.conf.add_child(instance=ArticlePage(
            title='autre', slug='autre', section_slug='principal', publication_date=self.en_2021,
            body=json.dumps([{'type': 'rich_text', 'id': str(uuid.uuid4()),
                              'value': f'<p><a href="{numerote}">voir</a></p>'}])))
        self._lancer('--appliquer')
        self.assertEqual(self._href(citant), simple)
        self.assertEqual(self._href(autre), numerote)

    # --delier : retirer le lien, garder le texte (17/09/2026).

    def test_delier_retire_le_lien_et_garde_le_texte(self):
        lien = 'http://www.cnt-so.org/13/spip.php?article124'
        citant = self._citant(lien)
        sortie = self._lancer('--appliquer', '--delier')
        corps = json_du_corps(citant)
        self.assertNotIn('<a ', corps)
        self.assertIn('voir', corps)
        self.assertIn('déliés', sortie)

    def test_delier_garde_la_mise_en_forme_du_texte(self):
        lien = 'http://www.cnt-so.org/13/spip.php?article124'
        citant = self._article('citant', f'<p><a href="{lien}"><strong>notre appel</strong></a></p>',
                               date=self.en_2021)
        self._lancer('--appliquer', '--delier')
        self.assertIn('<p><strong>notre appel</strong></p>', json_du_corps(citant))

    def test_sans_delier_le_lien_mort_reste(self):
        lien = 'http://www.cnt-so.org/13/spip.php?article124'
        citant = self._citant(lien)
        self._lancer('--appliquer')
        self.assertEqual(self._href(citant), lien)

    def test_delier_ne_touche_pas_un_lien_qui_marche(self):
        lien = 'https://cnt-so.org/13/'
        self.codes[lien] = 200
        citant = self._citant(lien)
        self._lancer('--appliquer', '--delier')
        self.assertEqual(self._href(citant), lien)

    def test_delier_repare_quand_meme_ce_qui_est_reparable(self):
        self._article('covid-19-autotests-gratuits-pour-les-intervenants')
        citant = self._citant('http://www.cnt-so.org/COVID-19-Autotests-gratuits-pour')
        self._lancer('--appliquer', '--delier')
        self.assertIn('/article/covid-19-autotests-gratuits-pour-les-intervenants/', self._href(citant))

    def test_delier_respecte_les_brouillons(self):
        import csv, os
        lien = 'http://www.cnt-so.org/13/spip.php?article124'
        citant = self._citant(lien)
        citant.title = 'Brouillon en cours'
        citant.save_revision()
        rapport = os.path.join(self.media, 'rapport.csv')
        self._lancer('--appliquer', '--delier', '--rapport', rapport)
        self.assertEqual(self._href(citant), lien)
        with open(rapport, encoding='utf-8') as f:
            ligne, = list(csv.DictReader(f))
        # Le rapport doit dire POURQUOI le lien est resté.
        self.assertEqual(ligne['statut'], 'brouillon')

    def test_delier_ne_fait_rien_en_simulation(self):
        lien = 'http://www.cnt-so.org/13/spip.php?article124'
        citant = self._citant(lien)
        self._lancer('--delier')
        self.assertEqual(self._href(citant), lien)


def json_du_corps(page):
    import json
    # Relire en base : la commande a écrit une révision, l'objet en mémoire est
    # resté sur l'ancien corps — deux tests de `--delier` passaient à côté.
    page.refresh_from_db()
    return json.dumps(list(page.body.raw_data), ensure_ascii=False).replace('\\"', '"')



class ListesMailsCloisonnementTest(TestCase):
    """Personne ne gardait la porte des listes OVH (constaté le 17/09/2026).

    Le code cloisonnait déjà — un rédacteur ne voit que la liste de son
    syndicat —, mais aucun test ne le vérifiait. Vu les 5 895 adresses qui
    vivent chez OVH et qu'un écran suffit à retirer, c'est ici que ça se garde.
    """

    def setUp(self):
        from django.contrib.auth.models import Group, User
        self.conf = _ensure_section_page(slug='principal', name='CNT-SO', site_type='main')
        self.stucs = _ensure_section_page(slug='stucs', name='STUCS', site_type='sectoral')
        self.auvergne = _ensure_section_page(slug='auvergne', name='Auvergne')
        for section, listes in ((self.conf, 'news,news2,news3'),
                                (self.stucs, 'actu-stucs-cntso'),
                                (self.auvergne, 'auvergne')):
            section.ovh_mailing_list = listes
            section.save()
        self.redacteur = User.objects.create_user('spectacle', 'spectacle@cnt-so.org', 'x')
        self.redacteur.groups.add(Group.objects.get(name='redacteur_stucs'))
        self.toutes = ['news', 'news2', 'news3', 'actu-stucs-cntso', 'auvergne']
        for cible, valeur in (('list_mailing_lists', self.toutes),
                              ('get_subscribers', ['a@exemple.org'])):
            p = patch(f'cms.ovh_client.{cible}', return_value=valeur)
            p.start()
            self.addCleanup(p.stop)

    def _connecte(self, user=None):
        self.client.force_login(user or self.redacteur)

    def test_l_index_ne_propose_que_la_liste_du_syndicat(self):
        self._connecte()
        r = self.client.get('/cms/mailing-lists/')
        self.assertEqual(r.status_code, 200)
        corps = r.content.decode()
        self.assertIn('actu-stucs-cntso', corps)
        for autre in ('news', 'auvergne'):
            self.assertNotIn(f'<option value="{autre}"', corps)

    def test_sa_propre_liste_est_accessible(self):
        self._connecte()
        self.assertEqual(self.client.get('/cms/mailing-lists/actu-stucs-cntso/').status_code, 200)

    def test_la_liste_d_un_autre_syndicat_est_refusee(self):
        self._connecte()
        for autre in ('news', 'news2', 'auvergne'):
            self.assertEqual(self.client.get(f'/cms/mailing-lists/{autre}/').status_code, 403, autre)

    def test_aucune_adresse_n_est_envoyee_a_ovh_sur_une_liste_refusee(self):
        self._connecte()
        with patch('cms.ovh_client.add_subscriber') as ajout, \
             patch('cms.ovh_client.remove_subscriber') as retrait:
            for action in ('add', 'remove'):
                r = self.client.post('/cms/mailing-lists/news/',
                                     {'action': action, 'email': 'cible@exemple.org'})
                self.assertEqual(r.status_code, 403)
        ajout.assert_not_called()
        retrait.assert_not_called()

    def test_import_csv_refuse_sur_la_liste_d_un_autre(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        self._connecte()
        fichier = SimpleUploadedFile('abonnes.csv', b'cible@exemple.org\n', content_type='text/csv')
        with patch('cms.ovh_client.add_subscriber') as ajout:
            r = self.client.post('/cms/mailing-lists/news/', {'action': 'import', 'csv_file': fichier})
        self.assertEqual(r.status_code, 403)
        ajout.assert_not_called()

    def test_syndicat_sans_liste_renseignee_est_econduit(self):
        from django.contrib.auth.models import Group, User
        self.auvergne.ovh_mailing_list = ''
        self.auvergne.save()
        sans_liste = User.objects.create_user('auvergne', 'a@cnt-so.org', 'x')
        sans_liste.groups.add(Group.objects.get(name='redacteur_auvergne'))
        self._connecte(sans_liste)
        r = self.client.get('/cms/mailing-lists/')
        self.assertEqual(r.status_code, 403)
        self.assertIn('Aucune liste mail', r.content.decode())

    def test_un_compte_sans_syndicat_n_a_acces_a_rien(self):
        """Le cas le plus dangereux : aucun syndicat résolu.

        Si l'absence de syndicat était traitée comme « pas de restriction »,
        un compte mal rattaché verrait — et modifierait — les cinquante listes,
        `news` comprise. Aucun test ne le couvrait (trouvé par mutation le
        17/09/2026).
        """
        from django.contrib.auth.models import Group, User
        orphelin = User.objects.create_user('sans_syndicat', 'o@cnt-so.org', 'x')
        orphelin.groups.add(Group.objects.get(name='redacteur'))   # socle, sans section
        self._connecte(orphelin)
        self.assertEqual(self.client.get('/cms/mailing-lists/').status_code, 403)
        self.assertEqual(self.client.get('/cms/mailing-lists/news/').status_code, 403)

    def test_le_superutilisateur_voit_toutes_les_listes(self):
        self._connecte(make_superuser())
        corps = self.client.get('/cms/mailing-lists/').content.decode()
        for nom in self.toutes:
            self.assertIn(nom, corps)

    def test_sur_sa_liste_l_ajout_part_bien_chez_ovh(self):
        self._connecte()
        with patch('cms.ovh_client.add_subscriber', return_value=True) as ajout:
            r = self.client.post('/cms/mailing-lists/actu-stucs-cntso/',
                                 {'action': 'add', 'email': 'nouvelle@exemple.org'})
        self.assertEqual(r.status_code, 200)
        ajout.assert_called_once_with('actu-stucs-cntso', 'nouvelle@exemple.org')


class RelieFichiersChoisisTest(TestCase):
    """Les rapprochements décidés à la main (17/09/2026).

    `repare_liens_fichiers` laisse ce dont il n'est pas sûr ; huit cas ont été
    tranchés par Arnaud sur le rapport. Cette commande applique ce choix-là, et
    rien d'autre.
    """

    def setUp(self):
        import shutil, tempfile
        from datetime import datetime
        from django.test import override_settings
        self.media = tempfile.mkdtemp()
        self.legacy = tempfile.mkdtemp()
        reglages = override_settings(MEDIA_ROOT=self.media, LEGACY_UPLOADS_ROOT=self.legacy)
        reglages.enable()
        self.addCleanup(reglages.disable)
        for d in (self.media, self.legacy):
            self.addCleanup(shutil.rmtree, d, True)
        self.conf = _ensure_section_page(slug='principal', name='CNT-SO', site_type='main')
        self.treize = _ensure_section_page(slug='13', name='CNT-SO 13')
        self.date = timezone.make_aware(datetime(2017, 11, 1))

    def _fichier(self, rel, contenu=b'%PDF tract'):
        import os
        chemin = os.path.join(self.legacy, 'wp-content', 'uploads', rel)
        os.makedirs(os.path.dirname(chemin), exist_ok=True)
        with open(chemin, 'wb') as f:
            f.write(contenu)
        return chemin

    def _csv(self, lignes):
        import os
        chemin = os.path.join(self.media, 'choix.csv')
        with open(chemin, 'w', encoding='utf-8') as f:
            f.write('nom;fichier\n')
            for nom, fichier in lignes:
                f.write(f'{nom};{fichier}\n')
        return chemin

    def _article(self, slug, html, section=None):
        import json, uuid
        section = section or self.conf
        return section.add_child(instance=ArticlePage(
            title=slug, slug=slug, section_slug=section.slug, live=True,
            publication_date=self.date,
            body=json.dumps([{'type': 'rich_text', 'id': str(uuid.uuid4()), 'value': html}])))

    def _lancer(self, chemin_csv, *args):
        from io import StringIO
        from django.core.management import call_command
        sortie = StringIO()
        call_command('relie_fichiers_choisis', '--csv', chemin_csv, *args, stdout=sortie)
        return sortie.getvalue()

    def _types(self, page):
        page.refresh_from_db()
        return [b['type'] for b in page.body.raw_data]

    def test_relie_le_fichier_decide(self):
        from wagtail.documents import get_document_model
        self._fichier('2017/11/pe_tition_aade_a_10.pdf')
        art = self._article('cui', '<h2>Pétition</h2><p>pe_tition_aade</p>')
        self._lancer(self._csv([('pe_tition_aade', '2017/11/pe_tition_aade_a_10.pdf')]), '--appliquer')
        self.assertEqual(self._types(art), ['rich_text', 'file'])
        doc = get_document_model().objects.get()
        self.assertEqual(art.body.raw_data[1]['value']['document'], doc.pk)
        self.assertEqual(art.body.raw_data[1]['value']['title'], 'pe_tition_aade')

    def test_la_copie_d_un_autre_syndicat_est_reliee_aussi(self):
        self._fichier('2017/11/pe_tition_aade_a_10.pdf')
        conf = self._article('cui', '<p>pe_tition_aade</p>')
        treize = self._article('cui-13', '<p>pe_tition_aade</p>', section=self.treize)
        self._lancer(self._csv([('pe_tition_aade', '2017/11/pe_tition_aade_a_10.pdf')]), '--appliquer')
        self.assertEqual(self._types(conf), ['file'])
        self.assertEqual(self._types(treize), ['file'])

    def test_un_nom_absent_du_csv_n_est_pas_touche(self):
        self._fichier('2017/11/pe_tition_aade_a_10.pdf')
        art = self._article('cui', '<p>pe_tition_aade</p><p>tract_1er_mai</p>')
        self._lancer(self._csv([('pe_tition_aade', '2017/11/pe_tition_aade_a_10.pdf')]), '--appliquer')
        art.refresh_from_db()
        self.assertEqual(self._types(art), ['file', 'rich_text'])
        self.assertIn('tract_1er_mai', art.body.raw_data[1]['value'])

    def test_fichier_introuvable_arrete_tout(self):
        from django.core.management.base import CommandError
        art = self._article('cui', '<p>pe_tition_aade</p>')
        with self.assertRaises(CommandError):
            self._lancer(self._csv([('pe_tition_aade', '2017/11/jamais_vu.pdf')]), '--appliquer')
        self.assertEqual(self._types(art), ['rich_text'])

    def test_la_simulation_n_ecrit_rien(self):
        from wagtail.documents import get_document_model
        self._fichier('2017/11/pe_tition_aade_a_10.pdf')
        art = self._article('cui', '<p>pe_tition_aade</p>')
        sortie = self._lancer(self._csv([('pe_tition_aade', '2017/11/pe_tition_aade_a_10.pdf')]))
        self.assertIn('pages à modifier : 1', sortie)
        self.assertEqual(self._types(art), ['rich_text'])
        self.assertFalse(get_document_model().objects.exists())

    def test_brouillon_en_cours_respecte(self):
        self._fichier('2017/11/pe_tition_aade_a_10.pdf')
        art = self._article('cui', '<p>pe_tition_aade</p>')
        art.title = 'Brouillon en cours'
        art.save_revision()
        sortie = self._lancer(self._csv([('pe_tition_aade', '2017/11/pe_tition_aade_a_10.pdf')]), '--appliquer')
        self.assertEqual(self._types(art), ['rich_text'])
        self.assertIn('brouillon en cours', sortie)

    def test_un_nom_jamais_rencontre_est_signale(self):
        self._fichier('2014/02/tract_dgh_au_20_fevrier.pdf')
        sortie = self._lancer(self._csv([('Tract_DGH', '2014/02/tract_dgh_au_20_fevrier.pdf')]), '--appliquer')
        self.assertIn('jamais rencontré', sortie)
        self.assertIn('Tract_DGH', sortie)


class SyndicatExterneTest(TestCase):
    """STAA et TAS ont leur propre site, mais six pages restaient servies ici.

    Dont un formulaire de contact qui, faute d'adresse propre, écrivait à la
    confédération (constaté en production le 17/09/2026).
    """

    PAGES = ('contact/', 'contact/merci/', 'rejoindre/', 'ressources/',
             'agenda/', 'espace-presse/', 'plan-du-site/')

    def setUp(self):
        self.externe = _ensure_section_page(
            slug='staa', name='STAA', site_type='sectoral',
            external_url='https://staa-cnt-so.org/')
        self.interne = _ensure_section_page(slug='stucs', name='STUCS', site_type='sectoral')

    def test_toutes_les_pages_renvoient_au_site_du_syndicat(self):
        for page in self.PAGES:
            r = self.client.get(f'/staa/{page}')
            self.assertEqual(r.status_code, 302, page)
            self.assertEqual(r['Location'], 'https://staa-cnt-so.org/', page)

    def test_aucun_message_ne_peut_partir_de_ces_pages(self):
        from content.models import ContactMessage
        avant = ContactMessage.objects.count()
        r = self.client.post('/staa/contact/', {
            'nom': 'Quelqu’un', 'email': 'q@exemple.org',
            'objet': 'Bonjour', 'message': 'Un message'})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(r['Location'], 'https://staa-cnt-so.org/')
        self.assertEqual(ContactMessage.objects.count(), avant)

    def test_un_syndicat_heberge_ici_n_est_pas_touche(self):
        for page in ('contact/', 'rejoindre/', 'ressources/', 'agenda/'):
            r = self.client.get(f'/stucs/{page}')
            self.assertEqual(r.status_code, 200, page)

    def test_la_redirection_suit_l_adresse_du_syndicat(self):
        self.externe.external_url = 'https://autre-adresse.example.org/'
        self.externe.save()
        r = self.client.get('/staa/contact/')
        self.assertEqual(r['Location'], 'https://autre-adresse.example.org/')


class FichePratiqueRetireeDeLEditeurTest(TestCase):
    """La case « Fiche pratique » n'est plus proposée (Arnaud, 17/09/2026).

    Elle promettait un tract A4 pour n'importe quel article ; un seul avait été
    mis en page pour ça. Le champ reste, l'article du forfait jours garde son
    bouton — c'est le seul coché en production (vérifié le 17/09).
    """

    def setUp(self):
        self.conf = _ensure_section_page(slug='principal', name='CNT-SO', site_type='main')

    def test_la_case_a_disparu_de_l_editeur(self):
        from cms.models import ArticlePage
        champs = ArticlePage.get_edit_handler().get_form_class().base_fields
        self.assertNotIn('fiche_pratique', champs)
        # Les voisines du même panneau sont toujours là : on n'a pas vidé le panneau.
        self.assertIn('in_carousel', champs)

    def test_un_article_deja_coche_garde_son_tract(self):
        art = make_article_page(title='Forfait jours', slug='forfait-jours',
                                fiche_pratique=True)
        self.assertTrue(ArticlePage.objects.get(pk=art.pk).fiche_pratique)
        r = self.client.get('/article/forfait-jours/tract/')
        self.assertEqual(r.status_code, 200)

    def test_le_bouton_reste_affiche_sous_l_article(self):
        make_article_page(title='Forfait jours', slug='forfait-jours', fiche_pratique=True)
        r = self.client.get('/article/forfait-jours/')
        self.assertContains(r, '/tract/')

    def test_un_article_ordinaire_n_a_toujours_pas_de_tract(self):
        make_article_page(title='Brève', slug='breve')
        self.assertEqual(self.client.get('/article/breve/tract/').status_code, 404)


class CarrouselDesSyndicatsTest(TestCase):
    """Le carrousel des syndicats défile aussi (Arnaud, 17/09/2026).

    « Pour l'instant celui de la conf, mais pour les autres ? » — les sous-sites
    ont leur propre carrousel, écrit séparément. Il ne bougeait que sur clic.
    """

    def setUp(self):
        from cms.models import CarouselArticle
        self.syndicat = _ensure_section_page(slug='stucs', name='STUCS', site_type='sectoral')
        for titre, slug in (('Une A', 'une-a'), ('Une B', 'une-b')):
            CarouselArticle.objects.create(
                page=self.syndicat,
                article=make_article_page(section_slug='stucs', title=titre, slug=slug))

    def _accueil(self):
        r = self.client.get('/stucs/')
        self.assertEqual(r.status_code, 200)
        html = r.content.decode()
        self.assertIn('id="sc-wrap"', html, "le carrousel du syndicat devrait être rendu")
        return html

    def test_le_carrousel_du_syndicat_defile_et_peut_etre_arrete(self):
        html = self._accueil()
        self.assertIn('js/carrousel-auto.js', html,
                      "le syndicat doit charger le même défilement que la conf")
        self.assertIn('id="sc-pause"', html,
                      "il défile seul : il faut un bouton pour l'arrêter (WCAG 2.2.2)")
        self.assertIn('aria-label="Mettre le défilement en pause"', html)

    def test_les_fleches_relancent_la_minuterie(self):
        html = self._accueil()
        self.assertIn('auto.relance()', html,
                      "après un clic, le défilement doit repartir du plein délai")

    def test_un_seul_article_a_la_une_ne_fait_pas_defiler(self):
        from cms.models import CarouselArticle
        CarouselArticle.objects.filter(page=self.syndicat).exclude(
            pk=CarouselArticle.objects.filter(page=self.syndicat).first().pk).delete()
        html = self.client.get('/stucs/').content.decode()
        self.assertNotIn('id="sc-pause"', html,
                         "un seul visuel : rien ne bouge, donc pas de bouton pause")


class ListesGereesSansNewsletterTest(TestCase):
    """Deux champs, deux rôles (17/09/2026).

    Arnaud a demandé que les 38 listes OVH sans propriétaire reviennent à la
    conf. Les poser dans `ovh_mailing_list` les aurait rendues **destinataires
    de la newsletter confédérale** — `lists_for_site` lit ce champ pour bâtir
    la liste d'envoi. La lettre serait partie à `contactdeputes`, `juridique`,
    `litige-rp`… Seule la limite de 500 caractères l'a empêché.
    """

    def setUp(self):
        from django.contrib.auth.models import Group, User
        self.conf = _ensure_section_page(slug='principal', name='CNT-SO', site_type='main')
        self.conf.ovh_mailing_list = 'news,news2,news3'
        self.conf.ovh_listes_gerees = 'juridique,contactdeputes,litige-rp'
        self.conf.save()
        self.chef = User.objects.create_user('chef_listes', 'chef@cnt-so.org', 'x')
        self.chef.groups.add(Group.objects.get(name='redacteur_principal'))

    def test_la_newsletter_ne_part_qu_aux_listes_de_diffusion(self):
        from content.ovh_sync import lists_for_site
        self.assertEqual(lists_for_site(self.conf), ['news', 'news2', 'news3'])

    def test_le_chef_gere_les_deux_ensembles(self):
        self.client.force_login(self.chef)
        toutes = ['news', 'news2', 'news3', 'juridique', 'contactdeputes',
                  'litige-rp', 'cnt-so13']
        with patch('cms.ovh_client.list_mailing_lists', return_value=toutes), \
             patch('cms.ovh_client.get_subscribers', return_value=[]):
            corps = self.client.get('/cms/mailing-lists/').content.decode()
        self.assertNotIn('value="cnt-so13"', corps, "la liste du 13 n'est pas à la conf")
        for nom in ('news', 'news2', 'news3', 'juridique', 'contactdeputes', 'litige-rp'):
            self.assertIn(f'value="{nom}"', corps, nom)

    def test_une_liste_geree_est_bien_modifiable(self):
        self.client.force_login(self.chef)
        with patch('cms.ovh_client.get_subscribers', return_value=[]), \
             patch('cms.ovh_client.add_subscriber', return_value=True) as ajout:
            r = self.client.post('/cms/mailing-lists/juridique/',
                                 {'action': 'add', 'email': 'q@exemple.org'})
        self.assertEqual(r.status_code, 200)
        ajout.assert_called_once_with('juridique', 'q@exemple.org')

    def test_un_autre_syndicat_n_y_touche_pas(self):
        from django.contrib.auth.models import Group, User
        treize = _ensure_section_page(slug='13', name='CNT-SO 13')
        treize.ovh_mailing_list = 'cnt-so13'
        treize.save()
        u = User.objects.create_user('red13_listes', 'r@cnt-so.org', 'x')
        u.groups.add(Group.objects.get(name='redacteur_13'))
        self.client.force_login(u)
        with patch('cms.ovh_client.get_subscribers', return_value=[]):
            self.assertEqual(self.client.get('/cms/mailing-lists/juridique/').status_code, 403)

    def test_le_champ_de_diffusion_reste_seul_maitre_de_l_envoi(self):
        """Même vidé de ses listes gérées, l'envoi ne change pas."""
        from content.ovh_sync import lists_for_site
        avant = lists_for_site(self.conf)
        self.conf.ovh_listes_gerees = 'une-liste-de-plus,encore-une'
        self.conf.save()
        self.assertEqual(lists_for_site(self.conf), avant)


class EscaladeListesOVHTest(TestCase):
    """L'escalade trouvée à l'audit du 17/09/2026, et les deux verrous posés.

    Un rédacteur de syndicat édite légitimement la fiche « Mon syndicat ». Or
    `_allowed_mailing_lists()` lisait `ovh_listes_gerees` — un champ de cette
    même fiche — comme source d'autorité. Il suffisait donc d'y écrire « news »
    et d'enregistrer pour que `/cms/mailing-lists/news/` passe de 403 à 200,
    puis de repartir avec le CSV des 5 895 sympathisants historiques.

    Le test existant (`test_redacteur_gets_forbidden_on_index`) ne l'a pas vu
    parce qu'il employait le groupe socle `redacteur`, SANS syndicat :
    `get_current_site` renvoyait None, donc 403, donc vert. Un vrai rédacteur
    est dans `redacteur_<slug>` et a un syndicat — c'est ce compte-là qu'on
    prend ici.
    """

    def setUp(self):
        from django.core.management import call_command
        self.conf = _ensure_section_page(slug='principal', name='Confédération',
                                         site_type='main')
        self.conf.ovh_mailing_list = 'news'
        self.conf.ovh_liste_inscription = 'news3'
        self.conf.save(update_fields=['ovh_mailing_list', 'ovh_liste_inscription'])

        self.stucs = make_stucs_section()
        self.stucs.ovh_mailing_list = 'actu-stucs-cntso'
        self.stucs.ovh_listes_gerees = ''
        self.stucs.save(update_fields=['ovh_mailing_list', 'ovh_listes_gerees'])

        call_command('setup_cms_permissions', verbosity=0)

    def _redacteur_du_stucs(self):
        from django.contrib.auth.models import Group, User
        u = User.objects.create_user('redac-stucs-escalade', password='pass')
        u.groups.add(Group.objects.get(name=f'redacteur_{self.stucs.slug}'))
        return _client_with_site(User.objects.get(pk=u.pk), self.stucs)

    # ── Verrou 1 : le champ n'est plus modifiable par un rédacteur ───────────

    def test_le_redacteur_ne_voit_pas_les_champs_ovh_sur_sa_fiche(self):
        c = self._redacteur_du_stucs()
        r = c.get(f'/cms/snippets/cms/sectionpage/edit/{self.stucs.pk}/')
        self.assertEqual(r.status_code, 200, "le rédacteur doit bien accéder à sa fiche")
        html = r.content.decode()
        self.assertNotIn('ovh_listes_gerees', html,
                         "le champ qui sert de source d'autorité est exposé au rédacteur")
        self.assertNotIn('ovh_mailing_list', html)

    def test_les_champs_ovh_sont_retires_du_formulaire_du_redacteur(self):
        """Le cœur de la faille : écrire dans le champ qui autorise.

        On vérifie le mécanisme lui-même plutôt qu'un POST de formulaire
        complet — `permissionedforms` fait `del self.fields[nom]` quand la
        permission manque, donc un champ absent ici est un champ qu'aucun POST
        forgé ne peut écrire. Un test qui se contenterait de regarder le HTML
        ne prouverait qu'un masquage.
        """
        from django.contrib.auth.models import Group, User
        from cms.wagtail_hooks import SectionPageViewSet

        redac = User.objects.create_user('redac-form-escalade', password='pass')
        redac.groups.add(Group.objects.get(name=f'redacteur_{self.stucs.slug}'))
        su = make_superuser(username='su-form-escalade')

        # Le formulaire du viewset, celui que sert réellement « Mon syndicat » —
        # `get_edit_handler(SectionPage)` renvoie l'éditeur de PAGES, dont les
        # `field_permissions` sont vides : s'en servir ici rendrait le test
        # rouge à tort, et surtout il ne prouverait rien de l'écran visé.
        form_class = SectionPageViewSet().get_edit_handler().get_form_class()
        champs_redac = set(form_class(instance=self.stucs, for_user=redac).fields)
        champs_su = set(form_class(instance=self.stucs, for_user=su).fields)

        for champ in ('ovh_listes_gerees', 'ovh_mailing_list',
                      'ovh_liste_inscription', 'newsletter_active'):
            self.assertNotIn(champ, champs_redac,
                             f"« {champ} » reste écrivable par un rédacteur")
            self.assertIn(champ, champs_su,
                          f"« {champ} » a disparu aussi pour le superutilisateur")

    def test_lediteur_de_pages_ne_sert_pas_de_porte_derobee(self):
        """La seconde porte, trouvée en vérifiant l'écran réellement ouvert.

        `SectionPage` est une page Wagtail : `/cms/pages/<pk>/edit/` reste
        atteignable. Or le formulaire de l'éditeur de PAGES a
        `field_permissions` à None — il masque les champs à l'affichage sans
        les retirer, donc un POST forgé les écrivait encore. On vérifie que cet
        écran renvoie vers celui qui protège vraiment.
        """
        c = self._redacteur_du_stucs()
        r = c.get(f'/cms/pages/{self.stucs.pk}/edit/')
        self.assertEqual(r.status_code, 302,
                         "l'éditeur de pages sert encore la fiche syndicat")
        self.assertIn(f'/cms/snippets/cms/sectionpage/edit/{self.stucs.pk}/',
                      r['Location'])

    # ── Verrou 2 : même écrit, le nom confédéral n'autorise rien ─────────────

    def test_une_liste_confederale_inscrite_de_force_nautorise_pas(self):
        """Défense en profondeur : on court-circuite le formulaire et on écrit
        directement en base, comme le ferait une faute de réglage ou un futur
        chemin d'écriture."""
        self.stucs.ovh_listes_gerees = 'news'
        self.stucs.save(update_fields=['ovh_listes_gerees'])
        c = self._redacteur_du_stucs()
        r = c.get('/cms/mailing-lists/news/')
        self.assertEqual(r.status_code, 403,
                         "un syndicat accède à une liste de la confédération")

    def test_lexport_csv_de_la_liste_confederale_est_refuse(self):
        self.stucs.ovh_listes_gerees = 'news'
        self.stucs.save(update_fields=['ovh_listes_gerees'])
        c = self._redacteur_du_stucs()
        r = c.get('/cms/mailing-lists/news/?export=csv')
        self.assertEqual(r.status_code, 403)

    def test_la_suppression_dabonne_sur_la_liste_confederale_est_refusee(self):
        self.stucs.ovh_listes_gerees = 'news'
        self.stucs.save(update_fields=['ovh_listes_gerees'])
        c = self._redacteur_du_stucs()
        r = c.post('/cms/mailing-lists/news/',
                   {'action': 'remove', 'email': 'militant@example.org'})
        self.assertEqual(r.status_code, 403)

    # ── Pas de régression : chacun garde ce qui lui revient ──────────────────

    @patch('cms.ovh_client.get_subscribers', return_value=['alice@example.com'])
    def test_le_syndicat_garde_sa_propre_liste(self, mock_subs):
        c = self._redacteur_du_stucs()
        r = c.get('/cms/mailing-lists/actu-stucs-cntso/')
        self.assertEqual(r.status_code, 200)

    @patch('cms.ovh_client.get_subscribers', return_value=['alice@example.com'])
    def test_la_conf_garde_acces_a_sa_liste(self, mock_subs):
        """Le filtre ne doit pas se retourner contre la confédération
        elle-même, à qui ces listes appartiennent."""
        chef = _make_chef(username='chef-conf-escalade')
        c = _client_with_site(chef, self.conf)
        r = c.get('/cms/mailing-lists/news/')
        self.assertEqual(r.status_code, 200)

    def test_le_superutilisateur_garde_tout(self):
        from unittest.mock import patch as _patch
        c = Client()
        c.force_login(make_superuser(username='su-escalade'))
        with _patch('cms.ovh_client.get_subscribers', return_value=[]):
            r = c.get('/cms/mailing-lists/news/')
        self.assertEqual(r.status_code, 200)


@override_settings(ALLOWED_HOSTS=['stucs-redir.cnt-so.org', 'testserver'])
class RedirectionDeDomaineSansEvasionTest(TestCase):
    """Open redirect trouvé à l'audit du 17/09/2026.

    Sur un domaine de fédération, le middleware retire le préfixe de syndicat
    et renvoie le reste du chemin en 301. Il le renvoyait TEL QUEL :
    `/stucs//evil.com/x` donnait un `Location: //evil.com/x`, c'est-à-dire une
    URL protocole-relative — le navigateur part sur `https://evil.com`. Et la
    redirection étant permanente, elle se met en cache chez le visiteur :
    hameçonnage au départ d'un domaine légitime du syndicat.
    """

    def setUp(self):
        self.site = _ensure_section_page(slug='stucs-redir', name='STUCS redir')
        self.site.custom_domain = 'stucs-redir.cnt-so.org'
        self.site.save(update_fields=['custom_domain'])

    def _location(self, chemin):
        r = self.client.get(chemin, HTTP_HOST='stucs-redir.cnt-so.org')
        return r.status_code, r.get('Location', '')

    def test_la_double_barre_ne_fabrique_pas_un_hote(self):
        code, loc = self._location('/stucs-redir//evil.com/x')
        if code in (301, 302):
            self.assertFalse(loc.startswith('//'),
                             f"redirection protocole-relative : {loc!r}")
            self.assertNotIn('evil.com', loc.split('/')[0] if '//' in loc else '',
                             f"l'hôte a été détourné : {loc!r}")

    def test_la_barre_inverse_non_plus(self):
        r"""Plusieurs navigateurs normalisent `/\` en `//`."""
        code, loc = self._location('/stucs-redir/\\evil.com/x')
        if code in (301, 302):
            self.assertFalse(loc.startswith('//'), f"{loc!r}")
            self.assertFalse(loc.startswith('/\\'), f"{loc!r}")

    def test_le_chemin_normal_est_toujours_servi(self):
        """Contrôle positif : la redirection légitime doit continuer de marcher."""
        code, loc = self._location('/stucs-redir/contact/')
        self.assertEqual(code, 301)
        self.assertEqual(loc, '/contact/')

    def test_la_chaine_de_requete_est_conservee(self):
        code, loc = self._location('/stucs-redir/recherche/?q=greve')
        self.assertEqual(code, 301)
        self.assertEqual(loc, '/recherche/?q=greve')

    def test_le_helper_ecrase_toute_barre_initiale(self):
        """Le cœur du correctif, isolé de la vue."""
        from cntso.middleware import _chemin_sur_ce_site
        self.assertEqual(_chemin_sur_ce_site('//evil.com/x'), '/evil.com/x')
        self.assertEqual(_chemin_sur_ce_site('///evil.com'), '/evil.com')
        self.assertEqual(_chemin_sur_ce_site('/\\evil.com'), '/evil.com')
        self.assertEqual(_chemin_sur_ce_site('/contact/'), '/contact/')
        self.assertEqual(_chemin_sur_ce_site('/'), '/')


class ConnexionParIdentifiantOuCourrielTest(TestCase):
    """21/09/2026 : un collègue réinitialise le mot de passe de `media`, puis
    échoue trois fois à se connecter. Le parcours de réinitialisation demandait
    son ADRESSE ; la connexion n'acceptait que l'IDENTIFIANT. Les deux marchent
    désormais — l'identifiant restant prioritaire."""

    MDP = 'Un-mot-de-passe-solide-2026'

    def _compte(self, username, email, actif=True):
        from django.contrib.auth.models import Permission, User
        u = User.objects.create_user(username, email, self.MDP, is_active=actif)
        u.user_permissions.add(Permission.objects.get(codename='access_admin'))
        return u

    def _connexion(self, saisie, mdp=None):
        return self.client.post('/cms/login/', {
            'username': saisie, 'password': mdp or self.MDP})

    def _connecte(self):
        return '_auth_user_id' in self.client.session

    # ── Les deux marchent ────────────────────────────────────────────────────

    def test_par_identifiant(self):
        self._compte('media-essai', 'media-essai@cnt-so.org')
        r = self._connexion('media-essai')
        self.assertEqual(r.status_code, 302)
        self.assertTrue(self._connecte())

    def test_par_adresse(self):
        """Le cas du 21/09."""
        self._compte('media-essai', 'media-essai@cnt-so.org')
        r = self._connexion('media-essai@cnt-so.org')
        self.assertEqual(r.status_code, 302, "l'adresse courriel est refusée")
        self.assertTrue(self._connecte())

    def test_l_adresse_ignore_la_casse_et_les_espaces(self):
        self._compte('media-essai', 'media-essai@cnt-so.org')
        self._connexion('  Media-Essai@CNT-SO.org ')
        self.assertTrue(self._connecte())

    # ── Ce qui doit rester refusé ────────────────────────────────────────────

    def test_adresse_et_mauvais_mot_de_passe(self):
        self._compte('media-essai', 'media-essai@cnt-so.org')
        r = self._connexion('media-essai@cnt-so.org', 'mauvais')
        self.assertEqual(r.status_code, 200)
        self.assertFalse(self._connecte())

    def test_une_adresse_partagee_par_deux_comptes_ne_choisit_pas(self):
        """On refuse plutôt que de deviner à quel compte l'adresse renvoie."""
        self._compte('premier', 'commune@cnt-so.org')
        self._compte('second', 'commune@cnt-so.org')
        self._connexion('commune@cnt-so.org')
        self.assertFalse(self._connecte())

    def test_un_compte_desactive_ne_rentre_pas_par_son_adresse(self):
        self._compte('ancien', 'ancien@cnt-so.org', actif=False)
        self._connexion('ancien@cnt-so.org')
        self.assertFalse(self._connecte())

    def test_un_compte_desactive_ne_bloque_pas_le_compte_actif_de_meme_adresse(self):
        self._compte('ancien', 'fonction@cnt-so.org', actif=False)
        self._compte('actuel', 'fonction@cnt-so.org')
        self._connexion('fonction@cnt-so.org')
        self.assertTrue(self._connecte())

    def test_l_identifiant_est_prioritaire_et_seul_essaye(self):
        """Si la saisie est l'identifiant d'un compte, c'est lui et lui seul :
        le mot de passe n'est jamais essayé sur un second compte."""
        from django.contrib.auth.models import User
        self._compte('piege@cnt-so.org', 'autre@cnt-so.org')      # identifiant = une adresse
        cible = self._compte('cible', 'piege@cnt-so.org')          # adresse = cette même chaîne
        cible.set_password('mdp-de-la-cible-2026')
        cible.save()
        self._connexion('piege@cnt-so.org', 'mdp-de-la-cible-2026')
        self.assertFalse(self._connecte(),
                         "le mot de passe a été essayé sur un second compte")

    # ── Rien ne casse autour ─────────────────────────────────────────────────

    def test_la_page_annonce_les_deux(self):
        html = self.client.get('/cms/login/').content.decode()
        self.assertIn('Identifiant ou adresse courriel', html)

    def test_une_session_ouverte_avant_le_changement_reste_ouverte(self):
        """Une session porte le nom du module qui l'a authentifiée. Si
        `ModelBackend` sortait de la liste, le déploiement déconnecterait tout
        le monde."""
        u = self._compte('deja-la', 'deja-la@cnt-so.org')
        self.client.force_login(u, backend='django.contrib.auth.backends.ModelBackend')
        r = self.client.get('/cms/')
        self.assertEqual(r.status_code, 200, "la session d'avant a été perdue")


class PublierEnBoutonPrincipalTest(TestCase):
    """21/09/2026 : un article écrit par `media` n'apparaissait pas. Le gros
    bouton était « Enregistrer le brouillon » (ordre par défaut de Wagtail) et
    « Publier » dormait dans la flèche — alors que Wagtail 7.4 enregistre déjà
    le brouillon tout seul, une demi-seconde après chaque modification."""

    def setUp(self):
        self.article = make_article_page(title='Amazon', slug='amazon-bouton')

    def _menu(self, user, modele_instance=None):
        from django.test import RequestFactory
        from wagtail.snippets.action_menu import SnippetActionMenu
        requete = RequestFactory().get('/')
        requete.user = user
        return SnippetActionMenu(requete, view='edit',
                                 instance=modele_instance or self.article)

    def test_le_bouton_principal_d_un_article_publie(self):
        menu = self._menu(make_superuser(username='su-bouton'))
        self.assertEqual(menu.default_item.name, 'action-publish',
                         "« Publier » n'est pas le gros bouton")

    def test_le_brouillon_reste_accessible_dans_la_fleche(self):
        menu = self._menu(make_superuser(username='su-fleche'))
        self.assertIn('action-save', [i.name for i in menu.menu_items],
                      "« Enregistrer le brouillon » a disparu")

    def test_un_compte_sans_droit_de_publier_garde_son_bouton(self):
        """Sans le droit de publier, le menu ne propose pas « Publier » : le
        réglage ne doit pas lui laisser un menu sans bouton principal."""
        from django.contrib.auth.models import User
        sans_droit = User.objects.create_user('sans-droit-bouton', password='x')
        menu = self._menu(sans_droit)
        self.assertEqual(menu.default_item.name, 'action-save')

    def test_la_page_d_edition_affiche_publier_en_premier(self):
        """Le rendu réel : dans le HTML, « Publier » vient avant la flèche."""
        self.client.force_login(make_superuser(username='su-rendu-bouton'))
        html = self.client.get(
            f'/cms/snippets/cms/articlepage/edit/{self.article.pk}/').content.decode()
        publier = html.find('name="action-publish"')
        brouillon = html.find('action-save')
        self.assertNotEqual(publier, -1, "aucun bouton « Publier » dans la page")
        self.assertLess(publier, brouillon,
                        "« Publier » n'est pas rendu avant le brouillon")

    def test_mon_syndicat_garde_son_propre_reglage(self):
        """Contrôle : l'autre réglage, celui de la fiche syndicat, n'est pas
        perturbé — son bouton principal publie et s'appelle « Enregistrer »."""
        from cms.models import SectionPage
        section = SectionPage.objects.get(slug='principal') if SectionPage.objects.filter(
            slug='principal').exists() else _ensure_section_page(
            slug='principal', name='CNT-SO', site_type='main')
        menu = self._menu(make_superuser(username='su-syndicat-bouton'), section)
        self.assertEqual(menu.default_item.name, 'action-publish')
        self.assertEqual(str(menu.default_item.label), 'Enregistrer')


# ── Poids des pages et partage (Lighthouse, 24/09/2026) ──────────────────────

def _grande_image(titre='Grande', taille=(2560, 1440), mode='RGB'):
    import io
    from django.core.files.uploadedfile import SimpleUploadedFile
    from PIL import Image as PilImage
    from wagtail.images.models import Image as WagtailImage
    buf = io.BytesIO()
    PilImage.new(mode, taille, color='red').save(buf, format='PNG')
    img = WagtailImage(title=titre)
    img.file.save('grande.png', SimpleUploadedFile('grande.png', buf.getvalue()), save=True)
    return img


@override_settings(MEDIA_ROOT=__import__('tempfile').mkdtemp(prefix='cms-tests-media-'))
class ImagesAlleegeesTest(TestCase):
    """La page d'accueil pesait 3,6 Mo et son image principale s'affichait au
    bout de 19,7 s sur mobile : chaque vignette servait le fichier déposé tel
    quel (`/media/original_images/…`, jusqu'à 960 Ko), quelle que soit la
    taille à l'écran."""

    def setUp(self):
        # Wagtail met les renditions en cache par identifiant d'image, et les
        # identifiants reviennent d'un test à l'autre.
        from django.core.cache import caches
        for cache in caches.all():
            cache.clear()

    def test_l_affichage_passe_par_une_version_reduite(self):
        art = make_article_page(title='Lourde', slug='lourde', featured_image=_grande_image())
        url = art.any_image_url
        self.assertNotIn('original_images', url)
        self.assertTrue(url.endswith('.webp'), url)

    def test_le_partage_et_les_courriels_restent_en_jpeg(self):
        """Outlook ne lit pas le WebP, et tous les réseaux ne l'acceptent pas
        pour l'aperçu d'un lien."""
        art = make_article_page(title='Partage', slug='partage',
                                featured_image=_grande_image(mode='RGBA'))
        url = art.image_partage_url
        self.assertNotIn('original_images', url)
        self.assertTrue(url.endswith('.jpg'), url)

    def test_le_telechargement_garde_l_original(self):
        img = _grande_image()
        banque = make_cms_category(name="Banque d'images", slug='banque-dimage',
                                   section_slug='principal')
        art = make_article_page(title='Originale', slug='originale', featured_image=img,
                                categories=[banque])
        r = self.client.get(art.get_absolute_url())
        self.assertContains(r, f'href="{img.file.url}"')

    def test_une_image_absente_du_disque_ne_casse_pas_la_page(self):
        img = _grande_image()
        img.file.storage.delete(img.file.name)
        art = make_article_page(title='Disparue', slug='disparue', featured_image=img)
        self.assertEqual(art.any_image_url, img.file.url)


class ApercuEtIconeTest(TestCase):

    def test_apercu_par_defaut_et_icone(self):
        _ensure_section_page('principal', site_type='main')
        r = self.client.get('/')
        self.assertContains(r, 'property="og:image"')
        self.assertContains(r, 'rel="icon"')

    def test_polices_servies_par_le_site(self):
        """fonts.googleapis.com recevait l'adresse IP de chaque visiteur."""
        _ensure_section_page('principal', site_type='main')
        r = self.client.get('/')
        self.assertNotContains(r, 'fonts.googleapis.com')
        self.assertNotContains(r, 'fonts.gstatic.com')


class HcaptchaSeulementSurLesFormulairesTest(TestCase):
    """hCaptcha se chargeait sur toutes les pages, accueil compris : un cookie
    tiers et 100 Ko de script pour des visiteurs qui ne remplissent rien. Le
    widget apporte déjà son script là où le champ s'affiche."""

    def test_pas_de_hcaptcha_sur_l_accueil(self):
        _ensure_section_page('principal', site_type='main')
        r = self.client.get('/')
        self.assertNotContains(r, 'hcaptcha.com')

    def test_hcaptcha_toujours_charge_sur_le_contact(self):
        _ensure_section_page('principal', site_type='main')
        r = self.client.get(reverse('content:contact'))
        self.assertContains(r, 'js.hcaptcha.com/1/api.js')

    def test_le_script_du_widget_est_autorise_par_la_csp(self):
        """Sans cela, le captcha ne marchait que grâce au script global."""
        from cntso.middleware import ContentSecurityPolicyMiddleware as Csp
        _ensure_section_page('principal', site_type='main')
        r = self.client.get(reverse('content:contact'))
        self.assertContains(r, '<script src="https://js.hcaptcha.com/1/api.js"')
        self.assertIn('https://js.hcaptcha.com', Csp.POLICY)


class StatistiquesTest(TestCase):
    """Les statistiques, en français et lisibles, servies aux seuls chefs."""

    def setUp(self):
        import tempfile
        from pathlib import Path
        self.site = _ensure_section_page(slug='stats-site', name='Stats', site_type='sectoral')
        self.dossier = tempfile.TemporaryDirectory()
        self.addCleanup(self.dossier.cleanup)
        self.json = Path(self.dossier.name) / 'rapport.json'
        self.rapport = Path(self.dossier.name) / 'rapport.html'
        reglage = override_settings(STATS_RAPPORT=str(self.rapport), STATS_DONNEES=str(self.json))
        reglage.enable()
        self.addCleanup(reglage.disable)

    def _ecrire(self, **panneaux):
        import json
        v = lambda n: {'count': n, 'percent': '0'}
        donnees = {'general': {'unique_visitors': 42}}
        for nom, lignes in panneaux.items():
            donnees[nom] = {'data': [{'data': d, 'visitors': v(n), 'hits': v(n)} for d, n in lignes]}
        self.json.write_text(json.dumps(donnees), encoding='utf-8')

    def _chef(self, nom='chef'):
        return _client_with_site(_make_chef(nom), self.site)

    def test_sans_donnees_la_page_explique_au_lieu_de_planter(self):
        r = self._chef().get('/cms/statistiques/')
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "pas encore été calculées")

    def test_les_articles_sont_nommes_par_leur_titre(self):
        make_article_page(title='Grève féministe du 8 mars', slug='greve-8-mars')
        self._ecrire(requests=[('/article/greve-8-mars/', 30), ('/', 12),
                               ('/static/css/polices.0d482353a1b5.css', 99),
                               ('/cms/pages/', 50)])
        from cms.statistiques import _lire_donnees, resume
        contenus = [c['libelle'] for c in resume(_lire_donnees())['contenus']]
        # Ni fichiers techniques ni administration dans les « contenus lus ».
        self.assertEqual(contenus, ['Grève féministe du 8 mars', 'Accueil'])
        self.assertContains(self._chef().get('/cms/statistiques/'), 'Grève féministe du 8 mars')

    def test_les_provenances_sont_regroupees_en_familles(self):
        from cms.statistiques import _provenances
        familles = {p['libelle']: p['visiteurs'] for p in _provenances({
            'referring_sites': {'data': [
                {'data': 'www.google.com', 'visitors': {'count': 10}},
                {'data': 'm.facebook.com', 'visitors': {'count': 5}},
                {'data': 'cnt-so.org', 'visitors': {'count': 99}},
            ]},
            'referrers': {'data': [{'data': '-', 'visitors': {'count': 3}}]},
        })}
        self.assertEqual(familles['Moteurs de recherche (Google…)'], 10)
        self.assertEqual(familles['Réseaux sociaux'], 5)
        self.assertEqual(familles['Accès direct (favori, adresse tapée, appli)'], 3)
        # Un clic d'une page du site à une autre n'est pas une provenance.
        self.assertEqual(sum(familles.values()), 18)

    def test_sans_panneau_referrers_l_acces_direct_est_deduit(self):
        """GoAccess 1.7 (celui du serveur) ne publie pas `referrers`."""
        from cms.statistiques import _provenances
        familles = {p['libelle']: p['visiteurs'] for p in _provenances({
            'general': {'unique_visitors': 50},
            'referring_sites': {'data': [{'data': 'www.google.com', 'visitors': {'count': 20}}]},
        })}
        self.assertEqual(familles['Accès direct ou inconnu'], 30)

    def test_un_mot_cle_est_nomme(self):
        from taggit.models import Tag
        from cms.statistiques import _libelles_des_pages
        Tag.objects.create(name='Féminisme', slug='feminisme-2')
        self.assertEqual(_libelles_des_pages(['/tag/feminisme-2/'])['/tag/feminisme-2/'],
                         'Mot-clé « Féminisme »')

    def test_les_jours_sont_dans_l_ordre(self):
        self._ecrire(visitors=[('20260924', 5), ('20260922', 9)])
        from cms.statistiques import _lire_donnees, resume
        jours = [j['jour'].day for j in resume(_lire_donnees())['jours']]
        self.assertEqual(jours, [22, 24])

    def test_le_rapport_complet_reste_en_bac_a_sable(self):
        self.rapport.write_text('<html><body>GOACCESS-OK</body></html>', encoding='utf-8')
        c = self._chef()
        self.assertContains(c.get('/cms/statistiques/'), 'cms/statistiques/rapport/')
        r = c.get('/cms/statistiques/rapport/')
        self.assertContains(r, 'GOACCESS-OK')
        # Sans bac à sable, un rapport piégé tournerait avec la session du chef.
        self.assertEqual(r['Content-Security-Policy'], 'sandbox allow-scripts')

    def test_un_redacteur_ne_voit_pas_les_statistiques(self):
        self._ecrire(requests=[('/', 12)])
        self.rapport.write_text('<html><body>GOACCESS-OK</body></html>', encoding='utf-8')
        c = _client_with_site(_make_redacteur(self.site), self.site)
        for url in ('/cms/statistiques/', '/cms/statistiques/rapport/'):
            r = c.get(url)
            self.assertNotEqual(r.status_code, 200, url)
            self.assertNotContains(r, 'GOACCESS-OK', status_code=r.status_code)

    def test_un_anonyme_ne_voit_pas_le_rapport(self):
        self.rapport.write_text('<html><body>GOACCESS-OK</body></html>', encoding='utf-8')
        self.assertEqual(Client().get('/cms/statistiques/rapport/').status_code, 302)


class AdresseDeCategorieTest(TestCase):
    """« Plateforme de la CNT-SO » d'Éducation (24/09/2026) : une adresse web
    collée dans le slug devenait `httpseduccnt-soorgcategorie…`."""

    def setUp(self):
        self.site = _ensure_section_page(slug='education', name='CNT-SO Éducation',
                                         site_type='sectoral')

    def test_laisse_vide_le_slug_vient_du_nom(self):
        cat = CmsCategory(name='Plateforme de la CNT-SO', section_slug='education')
        cat.full_clean()
        self.assertEqual(cat.slug, 'plateforme-de-la-cnt-so')

    def test_une_adresse_web_collee_est_refusee(self):
        from django.core.exceptions import ValidationError
        cat = CmsCategory(name='Plateforme', section_slug='education',
                          slug='httpseduccnt-soorgcategorieplateforme-cntso')
        with self.assertRaises(ValidationError) as erreur:
            cat.full_clean()
        self.assertIn('slug', erreur.exception.message_dict)

    def test_le_doublon_reste_refuse_meme_slug_fabrique(self):
        from django.core.exceptions import ValidationError
        CmsCategory.objects.create(name='Revendications', section_slug='education')
        with self.assertRaises(ValidationError):
            CmsCategory(name='Revendications', section_slug='education').full_clean()

    def test_le_formulaire_de_cms_accepte_le_champ_vide(self):
        c = _client_with_site(_make_chef('chef-categorie'), self.site)
        r = c.post('/cms/snippets/cms/cmscategory/add/', {
            'name': 'Plateforme de la CNT-SO', 'slug': '',
            'section_slug': 'education', 'description': '', 'parent': '',
        })
        self.assertIn(r.status_code, (200, 302))
        self.assertTrue(CmsCategory.objects.filter(
            section_slug='education', slug='plateforme-de-la-cnt-so').exists(),
            r.content.decode()[:0])


class CreationDEntreeDeMenuTest(TestCase):
    """À la création, l'entrée va au syndicat de la barre du haut — y compris
    pour un chef, qui arrivait sur un champ « Syndicat » vide (25/09/2026)."""

    def setUp(self):
        self.site = _ensure_section_page(slug='education', name='CNT-SO Éducation',
                                         site_type='sectoral')
        self.autre = _ensure_section_page(slug='poitiers', name='CNT-SO Poitiers',
                                          site_type='regional')
        self.chef = _client_with_site(_make_chef('chef-menu-creation'), self.site)

    def test_le_formulaire_propose_le_syndicat_et_le_menu_demandes(self):
        r = self.chef.get('/cms/snippets/content/menuitem/add/?menu=footer')
        html = r.content.decode()
        self.assertRegex(html, rf'<input type="hidden" name="site" value="{self.site.pk}"')
        self.assertRegex(html, r'<option value="footer" selected>')

    def _creer(self, site_pk):
        return self.chef.post('/cms/snippets/content/menuitem/add/', {
            'site': site_pk, 'menu': 'main', 'title': 'Revendications',
            'link_type': 'url', 'url': '/revendications/', 'is_active': 'on',
        })

    def test_la_creation_va_au_syndicat_de_la_barre(self):
        from content.models import MenuItem
        self._creer(self.site.pk)
        self.assertEqual(MenuItem.objects.get(title='Revendications').site, self.site)

    def test_un_autre_syndicat_envoye_est_refuse(self):
        from content.models import MenuItem
        self._creer(self.autre.pk)
        self.assertFalse(MenuItem.objects.filter(site=self.autre).exists())


class SousMenuDepuisLeFormulaireTest(TestCase):
    """Créer un sous-menu sans glisser-déposer (25/09/2026) : type « Titre de
    sous-menu » et champ « Ranger sous »."""

    def setUp(self):
        from content.models import MenuItem
        self.site = _ensure_section_page(slug='education', name='CNT-SO Éducation',
                                         site_type='sectoral')
        self.autre = _ensure_section_page(slug='poitiers', name='CNT-SO Poitiers',
                                          site_type='regional')
        self.chef = _client_with_site(_make_chef('chef-sous-menu'), self.site)
        self.qsn = MenuItem.objects.create(site=self.site, menu='main', title='Qui sommes-nous',
                                           link_type='titre')

    def _poster(self, **champs):
        donnees = {'site': self.site.pk, 'menu': 'main', 'title': 'Entrée',
                   'link_type': 'url', 'url': '/x/', 'is_active': 'on', 'parent': ''}
        donnees.update(champs)
        return self.chef.post('/cms/snippets/content/menuitem/add/', donnees)

    def test_un_titre_sans_sous_entree_est_a_remplir(self):
        self.assertEqual(self.qsn.get_url(), '#')
        self.assertTrue(self.qsn.est_impasse)

    def test_un_titre_avec_sous_entree_ouvre_le_sous_menu(self):
        from content.models import MenuItem
        MenuItem.objects.create(site=self.site, menu='main', title='Présentation',
                                link_type='url', url='/presentation/', parent=self.qsn)
        self.assertFalse(MenuItem.objects.get(pk=self.qsn.pk).est_impasse)
        html = self.client.get('/education/').content.decode()
        self.assertRegex(html, r'<a href="#"[^>]*>\s*Qui sommes-nous')

    def test_ranger_sous_cree_la_sous_entree_en_derniere_position(self):
        """À 0 par défaut, une nouvelle entrée passait devant les autres."""
        from content.models import MenuItem
        MenuItem.objects.create(site=self.site, menu='main', title='Présentation',
                                link_type='url', url='/p/', parent=self.qsn, order=5)
        self._poster(title='Revendications', link_type='titre', url='', parent=self.qsn.pk)
        enfants = list(MenuItem.objects.get(pk=self.qsn.pk).children.order_by('order')
                       .values_list('title', flat=True))
        self.assertEqual(enfants, ['Présentation', 'Revendications'])

    def test_le_choix_ne_propose_que_le_syndicat_et_deux_niveaux(self):
        from content.models import MenuItem
        rev = MenuItem.objects.create(site=self.site, menu='main', title='Revendications',
                                      link_type='titre', parent=self.qsn)
        MenuItem.objects.create(site=self.site, menu='main', title='Plateforme',
                                link_type='url', url='/p/', parent=rev)
        MenuItem.objects.create(site=self.autre, menu='main', title='Chez Poitiers',
                                link_type='titre')
        html = self.chef.get('/cms/snippets/content/menuitem/add/').content.decode()
        self.assertIn('Qui sommes-nous › Revendications', html)
        self.assertNotIn('Chez Poitiers', html)
        self.assertNotIn('› Plateforme<', html)   # niveau 3 : ne peut plus recevoir

    def test_chaque_choix_porte_son_menu(self):
        """Le script de la page s'en sert pour ne montrer que le menu choisi."""
        import re
        from content.models import MenuItem
        MenuItem.objects.create(site=self.site, menu='footer', title='Nous contacter',
                                link_type='titre')
        html = self.chef.get('/cms/snippets/content/menuitem/add/').content.decode()
        self.assertRegex(html, rf'<option value="{self.qsn.pk}" data-menu="main"')
        self.assertRegex(html, r'<option value="\d+" data-menu="footer"[^>]*>Nous contacter<')

    def test_quatre_niveaux_sont_refuses(self):
        from django.core.exceptions import ValidationError
        from content.models import MenuItem
        rev = MenuItem.objects.create(site=self.site, menu='main', title='Revendications',
                                      link_type='titre', parent=self.qsn)
        plateforme = MenuItem.objects.create(site=self.site, menu='main', title='Plateforme',
                                             link_type='titre', parent=rev)
        trop = MenuItem(site=self.site, menu='main', title='Trop bas', link_type='url',
                        url='/t/', parent=plateforme)
        with self.assertRaises(ValidationError):
            trop.full_clean()

    def test_le_pied_de_page_n_a_que_deux_niveaux(self):
        """Son gabarit n'en affiche que deux : le troisième disparaissait."""
        from django.core.exceptions import ValidationError
        from content.models import MenuItem
        colonne = MenuItem.objects.create(site=self.site, menu='footer', title='Colonne',
                                          link_type='titre')
        lien = MenuItem.objects.create(site=self.site, menu='footer', title='Lien',
                                       link_type='titre', parent=colonne)
        trop = MenuItem(site=self.site, menu='footer', title='Trop bas', link_type='url',
                        url='/t/', parent=lien)
        with self.assertRaises(ValidationError):
            trop.full_clean()
        html = self.chef.get('/cms/snippets/content/menuitem/add/').content.decode()
        self.assertNotIn('Colonne › Lien', html)

    def test_changer_de_menu_et_de_parent_en_meme_temps(self):
        from content.models import MenuItem
        colonne = MenuItem.objects.create(site=self.site, menu='footer', title='Colonne',
                                          link_type='titre')
        self.qsn.menu, self.qsn.parent = 'footer', colonne
        self.qsn.full_clean()

    def test_pas_sous_une_entree_d_un_autre_menu(self):
        from django.core.exceptions import ValidationError
        from content.models import MenuItem
        pied = MenuItem(site=self.site, menu='footer', title='Pied', link_type='url',
                        url='/p/', parent=self.qsn)
        with self.assertRaises(ValidationError):
            pied.full_clean()

    def test_pas_sous_sa_propre_sous_entree(self):
        from django.core.exceptions import ValidationError
        from content.models import MenuItem
        enfant = MenuItem.objects.create(site=self.site, menu='main', title='Enfant',
                                         link_type='titre', parent=self.qsn)
        self.qsn.parent = enfant
        with self.assertRaises(ValidationError):
            self.qsn.full_clean()


class RangementDansLArbreDesMenusTest(TestCase):
    """Le glisser-déposer et l'indentation passent par la même règle que le
    formulaire (audit du 14/12/2026) : avant, une entrée déposée au 4e niveau
    s'enregistrait sans un mot et disparaissait du site."""

    def setUp(self):
        self.site = _ensure_section_page(slug='education', name='CNT-SO Éducation',
                                         site_type='sectoral')
        self.autre = _ensure_section_page(slug='poitiers', name='CNT-SO Poitiers',
                                          site_type='regional')
        self.chef = _client_with_site(_make_chef('chef-arbre'), self.site)
        self.un = self._entree('Un')
        self.deux = self._entree('Deux', self.un)
        self.trois = self._entree('Trois', self.deux)
        self.seule = self._entree('Seule', order=9)

    def _entree(self, titre, parent=None, site=None, menu='main', order=0):
        from content.models import MenuItem
        return MenuItem.objects.create(site=site or self.site, menu=menu, title=titre,
                                       link_type='url', url='/x/', parent=parent, order=order)

    def _deposer(self, *moves):
        import json
        return self.chef.post('/cms/menus/reorder/', json.dumps({'moves': [
            {'id': e.pk, 'parent': p.pk if p else None, 'order': o} for e, p, o in moves]}),
            content_type='application/json')

    def _parent(self, entree):
        entree.refresh_from_db()
        return entree.parent

    def test_le_quatrieme_niveau_est_refuse_et_rien_n_est_enregistre(self):
        r = self._deposer((self.un, None, 5), (self.seule, self.trois, 0))
        self.assertEqual(r.status_code, 400)
        self.assertIn('trois niveaux', r.json()['error'])
        self.assertIsNone(self._parent(self.seule))
        self.un.refresh_from_db()
        self.assertNotEqual(self.un.order, 5)   # tout ou rien

    def test_deplacer_une_branche_compte_ses_sous_entrees(self):
        r = self._deposer((self.un, self.seule, 0))
        self.assertEqual(r.status_code, 400)
        self.assertIsNone(self._parent(self.un))

    def test_une_boucle_est_refusee(self):
        r = self._deposer((self.un, self.trois, 0))
        self.assertEqual(r.status_code, 400)
        self.assertIn('sous elle-même', r.json()['error'])
        self.assertIsNone(self._parent(self.un))

    def test_un_parent_d_un_autre_syndicat_ou_menu_est_refuse(self):
        for parent in (self._entree('Ailleurs', site=self.autre),
                       self._entree('Pied', menu='footer')):
            r = self._deposer((self.seule, parent, 0))
            self.assertEqual(r.status_code, 400, parent.title)
            self.assertIsNone(self._parent(self.seule))

    def test_un_rangement_permis_s_enregistre(self):
        r = self._deposer((self.trois, None, 3), (self.seule, self.deux, 0))
        self.assertEqual(r.json(), {'ok': True})
        self.assertIsNone(self._parent(self.trois))
        self.assertEqual(self._parent(self.seule), self.deux)

    def test_une_entree_deja_trop_basse_ne_bloque_pas_les_autres(self):
        """Il peut en rester en production, rangées là avant la règle."""
        quatre = self._entree('Quatre', self.trois)
        r = self._deposer((self.un, None, 0), (self.deux, self.un, 0),
                          (self.trois, self.deux, 0), (quatre, self.trois, 0),
                          (self.seule, self.un, 1))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self._parent(self.seule), self.un)
        self.assertEqual(self._deposer((quatre, None, 0)).status_code, 200)

    def test_l_indentation_refuse_aussi_le_quatrieme_niveau(self):
        voisin = self._entree('Voisin', order=-1)
        r = self.chef.post('/cms/menus/move/', {'item': self.un.pk, 'action': 'indent'},
                           follow=True)
        self.assertIsNone(self._parent(self.un))
        self.assertContains(r, 'trois niveaux')
        self.chef.post('/cms/menus/move/', {'item': self.seule.pk, 'action': 'indent'})
        self.assertEqual(self._parent(self.seule), self.un)
        self.assertIsNone(self._parent(voisin))


class CmsDuSyndicatEnTestTest(TestCase):
    """Un syndicat en test (dépublié, maintenance) garde son /cms/.

    Le STUCS reprend son site fermé au public (01/10/2026) : son compte
    rédacteur doit pouvoir y écrire. Seul le sélecteur des rôles multi-sites
    (`sites_de_redaction`) écarte les syndicats dépubliés.
    """

    def setUp(self):
        from django.contrib.auth.models import Group, User
        from django.core.management import call_command
        self.stucs = make_stucs_section()
        self.article = make_article_page(title='Article du STUCS fermé',
                                         section_slug='stucs')
        call_command('setup_cms_permissions', verbosity=0)
        self.stucs.refresh_from_db()
        self.stucs.unpublish()
        u = User.objects.create_user('redac-stucs-en-test', password='pass')
        u.groups.add(Group.objects.get(name='redacteur_stucs'))
        self.client.force_login(u)

    def test_tableau_de_bord(self):
        self.assertEqual(self.client.get('/cms/').status_code, 200)

    def test_ses_articles_listes_et_modifiables(self):
        r = self.client.get(reverse('wagtailsnippets_cms_articlepage:list'))
        self.assertContains(r, 'Article du STUCS fermé')
        r = self.client.get(reverse('wagtailsnippets_cms_articlepage:edit',
                                    args=[self.article.pk]))
        self.assertEqual(r.status_code, 200)

    def test_sa_fiche_de_syndicat(self):
        r = self.client.get(f'/cms/snippets/cms/sectionpage/edit/{self.stucs.pk}/')
        self.assertEqual(r.status_code, 200)

    # ── Sélecteur des superutilisateurs ─────────────────────────────────

    def _cocher_maintenance(self):
        brouillon = self.stucs.get_latest_revision_as_object()
        brouillon.page_maintenance = True
        brouillon.save_revision()

    def _selecteur_du_superuser(self):
        self.client.force_login(make_superuser(username='su-selecteur'))
        return self.client.get('/cms/current-site-fragment/')

    def test_le_superuser_retrouve_le_syndicat_en_test(self):
        _ensure_section_page(slug='mw-autre', name='MW Autre', site_type='sectoral')
        self._cocher_maintenance()
        r = self._selecteur_du_superuser()
        self.assertContains(r, f'value="{self.stucs.pk}"')
        self.assertContains(r, '(fermé au public)')
        r = self.client.get(f'/cms/select-site/?site_id={self.stucs.pk}')
        self.assertEqual(self.client.session['cms_current_site_id'], self.stucs.pk)

    def test_un_syndicat_simplement_ferme_reste_hors_du_selecteur(self):
        _ensure_section_page(slug='mw-autre', name='MW Autre', site_type='sectoral')
        r = self._selecteur_du_superuser()
        self.assertNotContains(r, f'value="{self.stucs.pk}"')


class ArticlesDuSyndicatFermeTest(TestCase):
    """Un syndicat fermé ne publie plus par les listes de la conf.

    Ses articles restent publiés (ils reviennent à la réouverture), mais
    catégories, recherche et flux les montraient encore — pour un syndicat en
    test, c'était publier ses essais (01/10/2026).
    """

    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        _ensure_section_page(slug='principal', name='Confédération', site_type='main')
        self.stucs = make_stucs_section()
        self.cat = make_cms_category(name='Luttes en test', slug='luttes-en-test')
        self.cat_stucs = make_cms_category(name='Scène en test', slug='scene-en-test',
                                           section_slug='stucs')
        make_article_page(title='Article de la conf', categories=[self.cat])
        make_article_page(title='Essai du STUCS', section_slug='stucs',
                          categories=[self.cat, self.cat_stucs])

    def _fermer(self, en_test=False):
        from django.core.cache import cache
        self.stucs.refresh_from_db()
        self.stucs.unpublish()
        if en_test:
            brouillon = self.stucs.get_latest_revision_as_object()
            brouillon.page_maintenance = True
            brouillon.save_revision()
        cache.clear()

    def _pages_publiques(self):
        return ('/categorie/luttes-en-test/', '/categorie/luttes-en-test/feed/',
                '/recherche/?q=Essai')

    def test_ouvert_ses_articles_sont_listes(self):
        # Témoin : sans fermeture, l'article sort bien partout
        for chemin in self._pages_publiques():
            self.assertContains(self.client.get(chemin), 'Essai du STUCS',
                                msg_prefix=chemin)

    def test_ferme_ses_articles_ne_sont_plus_listes(self):
        self._fermer()
        for chemin in self._pages_publiques():
            r = self.client.get(chemin)
            self.assertNotContains(r, 'Essai du STUCS', msg_prefix=chemin)
        self.assertContains(self.client.get('/categorie/luttes-en-test/'),
                            'Article de la conf')

    def test_ses_membres_les_voient_sur_le_site_en_test(self):
        from django.contrib.auth.models import Group, User
        self._fermer(en_test=True)
        u = User.objects.create_user('membre-stucs', password='x')
        u.groups.add(Group.objects.get_or_create(name='redacteur_stucs')[0])
        self.client.force_login(u)
        # La liste elle-même : la barre latérale porte aussi le titre
        r = self.client.get('/stucs/categorie/scene-en-test/')
        self.assertEqual([a.title for a in r.context['articles']], ['Essai du STUCS'])
        # …mais pas dans les listes de la conf, même connectés
        self.assertNotContains(self.client.get('/categorie/luttes-en-test/'),
                               'Essai du STUCS')
