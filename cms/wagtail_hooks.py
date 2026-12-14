from django import forms
from django.http import HttpResponseRedirect
from django.shortcuts import get_list_or_404
from django.template.loader import render_to_string
from django.urls import path, reverse
from django.utils.html import format_html
from django.views import View
from urllib.parse import urlparse

import django_filters

from wagtail import hooks
from wagtail.admin.filters import WagtailFilterSet
from wagtail.admin.ui.components import Component
from wagtail.snippets.bulk_actions.delete import DeleteBulkAction
from wagtail.snippets.views.chooser import SnippetChooserViewSet
from wagtail.snippets.models import register_snippet
from wagtail.snippets.views.snippets import (
    SnippetViewSet, SnippetViewSetGroup,
    CreateView as SnippetCreateView, EditView as SnippetEditView,
    IndexView as SnippetIndexView,
)
from wagtail.admin.panels import FieldPanel, FieldRowPanel, MultiFieldPanel, ObjectList, TabbedInterface, InlinePanel

from content.admin_utils import (
    WagtailChefRequiredMixin, WagtailSyndicatRequiredMixin, is_chef as _is_chef,
)

from .models import (
    ArticlePage, ContentPage, CmsCategory, Event, SectionPage, panneaux_article,
)
from .cloisonnement import ViewSetCloisonne
from .site_context import SESSION_KEY, get_current_site, get_available_sites, set_current_site


def _safe_redirect(url, fallback='/cms/'):
    """Rejette les URLs externes pour prévenir les open redirects."""
    if not url:
        return fallback
    parsed = urlparse(url)
    if parsed.scheme or parsed.netloc:
        return fallback
    return url or fallback



class PageTreeCreateMixin:
    """Insère une page Wagtail dans l'arbre à la création.

    ArticlePage et ContentPage sont des pages Wagtail, mais elles sont éditées
    via des SnippetViewSet. À la création, `form.save()` fait un INSERT direct
    sans renseigner les champs d'arbre (`depth`, `path`) : la base refuse
    l'enregistrement (« NOT NULL constraint failed: wagtailcore_page.depth »)
    et le rédacteur reçoit une erreur 500. La page doit être ajoutée comme
    enfant de la SectionPage de son syndicat, là où vivent tous les articles.
    """

    def _page_parente(self, instance):
        from .models import SectionPage
        slug = getattr(instance, 'section_slug', '') or ''
        parent = SectionPage.objects.filter(slug=slug).first()
        if parent is None and slug:
            parent = SectionPage.objects.filter(legacy_site_slug=slug).first()
        if parent is None:
            parent = get_current_site(self.request)
        if parent is None:
            parent = SectionPage.objects.filter(slug='principal').first()
        return parent

    def save_instance(self):
        from wagtail.log_actions import log

        if self.form.instance.pk:
            return super().save_instance()

        parent = self._page_parente(self.form.instance)
        if parent is None:
            return super().save_instance()

        # save(commit=False) prépare aussi save_m2m (catégories, tags)
        instance = self.form.save(commit=False)
        # `Page.live` vaut True par défaut : sans cette ligne, « Enregistrer le
        # brouillon » mettait l'article EN LIGNE dès sa création, et les trois
        # essais du STUCS se sont retrouvés en tête du flux RSS public
        # (constaté le 15/08/2026). Wagtail fait la même chose dans le
        # `save_instance` qu'on surcharge ici — voir le commentaire « make sure
        # the live field is set to False » dans
        # wagtail/admin/views/generic/mixins.py. C'est `publish_action()` qui
        # remettra `live` à True, et lui seul renseigne `first_published_at`.
        if self.view_name == 'create':
            instance.live = False
        # Passer par une instance générique Page : sur la classe spécifique,
        # le gestionnaire ne voit que les pages du même type et treebeard
        # calcule un chemin déjà pris.
        from wagtail.models import Page
        Page.objects.get(pk=parent.pk).add_child(instance=instance)
        if hasattr(self.form, 'save_m2m'):
            self.form.save_m2m()

        # Reproduit le contrat de Wagtail : la suite de la vue (publication,
        # messages, réponse JSON) lit has_content_changes et new_revision.
        self.has_content_changes = True
        self.new_revision = None
        if getattr(self, 'revision_enabled', False):
            self.new_revision = instance.save_revision(
                user=self.request.user,
                clean=not getattr(self, 'saving_as_draft', False),
            )
        log(instance=instance, action='wagtail.create',
            revision=self.new_revision, content_changed=True)
        return instance


class IterateurCategoriesGroupees:
    """Regroupe les cases à cocher par catégorie parente.

    Django rend nativement des groupes dans `CheckboxSelectMultiple` dès que
    l'itérateur de choix produit des couples `(nom du groupe, [choix])`. Le 13
    a 62 catégories sur deux niveaux : une liste plate, même triée et préfixée,
    reste illisible (retour d'Arnaud sur le compte essai-13, 05/08/2026).

    L'étiquette redevient courte dans un groupe : l'en-tête porte déjà le nom
    du parent, « BTP › Vos droits » sous « BTP » bégaierait.

    ⚠️ Affecter `field.iterator` ne suffit pas : c'est l'affectation de
    `field.queryset` qui recharge `widget.choices`. Poser l'itérateur APRÈS le
    queryset laisse le widget avec ses choix plats, sans rien signaler.
    """

    def __init__(self, field):
        self.field = field
        self.queryset = field.queryset

    def __iter__(self):
        if self.field.empty_label is not None:
            yield ('', self.field.empty_label)
        groupes = {}
        for obj in self.queryset:
            cle = obj.parent.name if obj.parent_id else obj.name
            groupes.setdefault(cle, []).append(obj)

        def choix(objets):
            # Le parent d'abord s'il est lui-même sélectionnable, puis ses
            # enfants par ordre alphabétique.
            objets.sort(key=lambda o: (o.parent_id is not None, o.name))
            return [(self.field.prepare_value(o), o.name) for o in objets]

        # Un groupe ne se justifie que s'il distingue quelque chose. Une
        # catégorie SANS enfant formait un groupe qui ne contenait qu'elle-même :
        # le titre répétait la case, mot pour mot. Douze des quinze en-têtes de
        # la confédération étaient dans ce cas (Arnaud, 31/08/2026).
        #
        # Le regroupement reste indispensable là où il porte du sens : le 13 a
        # SEPT catégories « Actualités - luttes », une par secteur, cinq portant
        # exactement le même nom. Sans leur parent elles sont indiscernables.
        #
        # Un groupe sans nom (`''`) est rendu à plat par Django : c'est le
        # `{% if group %}` du gabarit `multiple_input.html` qui décide.
        seules, vrais_groupes = [], []
        for nom, objets in groupes.items():
            if len(objets) == 1 and objets[0].parent_id is None:
                seules.extend(objets)
            else:
                vrais_groupes.append((nom, objets))

        # Les catégories simples d'abord — elles sont la majorité et le geste
        # courant —, les arbres ensuite, par ordre alphabétique.
        if seules:
            yield ('', choix(seules))
        for nom, objets in sorted(vrais_groupes, key=lambda g: g[0]):
            yield (nom, choix(objets))

    def __len__(self):
        return sum(1 for _ in self)


def _make_scoped_article_page_view(base_class):
    """
    - Filtre cms_categories par section courante.
    - Pré-remplit/verrouille section_slug.
    - Masque featured_on_conf pour les non-chefs.
    - Pré-coche in_carousel selon l'état réel du carrousel.
    - Enforce section_slug au save pour les rédacteurs.
    """
    class ScopedView(PageTreeCreateMixin, base_class):
        @staticmethod
        def _borner_categories(form, current):
            """Ne propose que les catégories du syndicat concerné.

            Le filtre ne s'appliquait qu'avec un syndicat sélectionné : un
            superuser sans sélection voyait les 219 catégories des douze
            sections, dont « Non classé » six fois (Arnaud, 05/08/2026). Un
            rédacteur, lui, n'a jamais vu que les siennes.

            Sans sélection, on se rabat sur la section de l'article. Si elle
            est inconnue (création par un superuser qui n'a rien choisi), on
            n'ampute pas son choix : on préfixe par la section pour distinguer
            les homonymes.
            """
            from django.db.models.functions import Coalesce
            champ = form.fields['cms_categories']
            # Chaque parent immédiatement suivi de ses enfants : trier sur
            # `parent__name` seul reléguait les 22 parents du 13 tout en bas,
            # après leurs propres enfants.
            # `select_related('parent')` : l'étiquette lit le parent, sinon
            # c'est une requête par catégorie.
            # `nulls_first=True` sur `parent__name` : un parent a cette valeur
            # NULLE, ses enfants portent son nom. Sans consigne explicite,
            # PostgreSQL place les NULL EN DERNIER — le parent arrivait donc
            # APRÈS ses enfants en production, à l'inverse de ce que ce tri
            # promet. Invisible en développement : SQLite les place en tête.
            #
            # Même piège que les articles sans date en tête du flux RSS
            # (15/08/2026). Débusqué le 03/09/2026 en montant l'intégration
            # continue sur PostgreSQL.
            from django.db.models import F
            qs = (CmsCategory.objects.select_related('parent')
                  .annotate(_groupe=Coalesce('parent__name', 'name'))
                  .order_by('_groupe', F('parent__name').asc(nulls_first=True), 'name'))
            slugs = None
            if current:
                slugs = current.slugs_contenu
            else:
                propre = getattr(form.instance, 'section_slug', '')
                if propre:
                    slugs = {propre}
            if slugs:
                champ.iterator = IterateurCategoriesGroupees
                champ.queryset = qs.filter(section_slug__in=slugs)
            else:
                # Toutes sections confondues : grouper mélangerait des
                # syndicats. Liste plate, préfixée par la section.
                champ.queryset = qs
                champ.label_from_instance = lambda c: f'[{c.section_slug}] {c}'

        def get_form(self, form_class=None):
            form = super().get_form(form_class)
            current = get_current_site(self.request)
            chef = _is_chef(self.request.user)

            if not chef and 'featured_on_conf' in form.fields:
                form.fields['featured_on_conf'].widget = forms.HiddenInput()
                form.fields['featured_on_conf'].required = False

            if 'cms_categories' in form.fields:
                self._borner_categories(form, current)

            if current:
                # Lire sur les deux slugs (cf. SectionPage.slugs_contenu),
                # écrire sur le slug Wagtail.
                slug = current.slug
                slugs = current.slugs_contenu
                if 'section_slug' in form.fields:
                    if chef:
                        form.fields['section_slug'].initial = slug
                        form.fields['section_slug'].help_text = (
                            f"Syndicat courant : <strong>{current.title}</strong>. "
                            "Changez via le sélecteur de syndicat en haut de page."
                        )
                    else:
                        form.fields['section_slug'].initial = slug
                        form.fields['section_slug'].widget = forms.HiddenInput()
                        form.fields['section_slug'].required = False

                # Pré-coche in_carousel selon l'état réel en base
                if current.section_type in ('sectoral', 'regional') and 'in_carousel' in form.fields:
                    instance = getattr(self, 'object', None)
                    if instance and instance.pk:
                        from .models import CarouselArticle
                        already = CarouselArticle.objects.filter(
                            page=current, article=instance
                        ).exists()
                        form.fields['in_carousel'].initial = already
                        form.instance.in_carousel = already
            else:
                if chef and 'section_slug' in form.fields:
                    form.fields['section_slug'].help_text = (
                        "⚠️ Aucun syndicat sélectionné. "
                        "Utilisez le sélecteur de syndicat en haut de page avant de créer un article."
                    )
            return form

        def form_valid(self, form):
            """Enforce section_slug côté serveur, et prévient si l'image manque."""
            if not _is_chef(self.request.user):
                current = get_current_site(self.request)
                if current:
                    form.instance.section_slug = current.slug
            reponse = super().form_valid(form)
            self._avertir_si_sans_image()
            return reponse

        def _avertir_si_sans_image(self):
            """Un article sans vignette n'entre pas à la une tout seul.

            Les listes, elles, ne tiennent plus compte de l'image depuis le
            12/09/2026. Ce message annonçait encore « en bas de sa rubrique »
            alors que l'article y sortait premier (audit du 14/12/2026).

            Arnaud a tranché pour un avertissement et non un blocage : un
            communiqué urgent doit pouvoir partir sans qu'on cherche une photo.
            Le message ne s'affiche qu'après une mise en ligne — sur un
            brouillon il serait du bruit, l'image viendra peut-être après.
            """
            from django.contrib import messages
            objet = getattr(self, 'object', None)
            if objet is None or not objet.pk:
                return
            # Relire en base : `publish()` met la ligne à jour, pas forcément
            # l'instance que la vue tient en mémoire. Se fier à `objet.live`
            # faisait taire l'avertissement sur la création+publication —
            # exactement le cas qu'il doit couvrir.
            etat = (ArticlePage.objects.filter(pk=objet.pk)
                    .values('live', 'featured_image_id').first())
            if not etat or not etat['live'] or etat['featured_image_id']:
                return
            messages.warning(self.request, format_html(
                '<b>Cet article n\'a pas d\'image.</b> Il est à sa place dans '
                'les listes, par date, mais sans vignette, et '
                '<b>il n\'entrera pas tout seul à la une</b> de l\'accueil. '
                '<a href="{}">Ajouter une image</a>',
                reverse('wagtailsnippets_cms_articlepage:edit',
                        args=[objet.pk]) + '#tab-contenu'))

    return ScopedView


# ── Articles ──────────────────────────────────────────────────────────────────

class FiltreArticles(WagtailFilterSet):
    """Filtres de la liste des articles, dont un par catégorie.

    Le filtre est borné au syndicat courant : sans cela, il proposerait les
    219 catégories des douze sections, dont « Non classé » six fois — le même
    défaut que le formulaire d'article (Arnaud, 05/08/2026). django-filter
    accepte un `queryset` appelable qui reçoit la requête, ce qui permet de
    réutiliser le périmètre déjà défini par le cloisonnement.
    """

    @staticmethod
    def _categories_du_syndicat(request):
        from django.db.models.functions import Coalesce
        qs = (CmsCategory.objects.select_related('parent')
              .annotate(_groupe=Coalesce('parent__name', 'name'))
              .order_by('_groupe', 'parent__name', 'name'))
        current = get_current_site(request) if request else None
        if current:
            return qs.filter(section_slug__in=current.slugs_contenu)
        return qs

    cms_categories = django_filters.ModelChoiceFilter(
        label='Catégorie',
        field_name='cms_categories',
        queryset=lambda request: FiltreArticles._categories_du_syndicat(request),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # « Section slug » en champ texte libre, à un rédacteur qui n'a qu'un
        # syndicat : inutile, et c'est du jargon interne. Retiré du formulaire
        # d'article le 15/08/2026, il avait survécu ici. Les chefs le gardent :
        # eux passent d'un syndicat à l'autre.
        requete = getattr(self, 'request', None)
        if requete is not None and not _is_chef(requete.user):
            self.filters.pop('section_slug', None)

    class Meta:
        model = ArticlePage
        fields = ['live', 'section_slug', 'featured_on_conf', 'cms_categories']


class IndexArticles(SnippetIndexView):
    """Liste des articles, avec un bouton d'ajout qui se voit et se comprend.

    Wagtail fabrique le libellé par gabarit — « Ajouter un(e) Article » en
    français, avec la parenthèse d'accord. C'est le geste le plus fréquent d'un
    rédacteur : il mérite une phrase écrite pour lui (demande d'Arnaud,
    15/08/2026).
    """

    @property
    def add_item_label(self):
        return "Écrire un article"


class ArticlePageViewSet(ViewSetCloisonne, SnippetViewSet):
    cloisonnement = ('slug', 'section_slug')
    model = ArticlePage
    icon = 'doc-full'
    menu_label = 'Articles'
    menu_order = 100
    list_display = ['title', 'section_slug', 'publication_date', 'live', 'featured_on_conf']
    filterset_class = FiltreArticles
    search_fields = ['title', 'excerpt']
    ordering = ['-publication_date', '-first_published_at']
    # `panneaux_article()` rend une LISTE de panneaux, dépliée ici : c'est ce
    # qui garantit que l'écran snippet et l'écran page montrent la même chose.
    panels = [FieldPanel('title'), *panneaux_article()]

    index_view_class = IndexArticles
    add_view_class = _make_scoped_article_page_view(SnippetCreateView)
    edit_view_class = _make_scoped_article_page_view(SnippetEditView)



# ── Pages de contenu ──────────────────────────────────────────────────────────

_CONTENT_PAGE_PANELS = [
    FieldPanel('title'),
    TabbedInterface([
        ObjectList([
            FieldPanel('body'),
        ], heading='Contenu'),
        ObjectList([
            FieldPanel('section_slug'),
            FieldPanel('author_name'),
            FieldPanel('featured_image'),
        ], heading='Métadonnées'),
    ]),
]


class _ContentPageCreateView(PageTreeCreateMixin, SnippetCreateView):
    """Même correctif d'arbre que pour les articles."""


class ContentPageViewSet(ViewSetCloisonne, SnippetViewSet):
    cloisonnement = ('slug', 'section_slug')
    model = ContentPage
    add_view_class = _ContentPageCreateView
    icon = 'doc-empty'
    menu_label = 'Pages statiques'
    menu_order = 110
    panels = _CONTENT_PAGE_PANELS
    list_display = ['title', 'section_slug', 'live']
    list_filter = ['live', 'section_slug']
    search_fields = ['title']



# ── Catégories CMS ────────────────────────────────────────────────────────────

class CmsCategoryViewSet(ViewSetCloisonne, SnippetViewSet):
    cloisonnement = ('slug', 'section_slug')
    model = CmsCategory
    icon = 'folder-open-inverse'
    menu_label = 'Catégories'
    menu_order = 120
    list_display = ['name', 'section_slug', 'parent']
    list_filter = ['section_slug']
    search_fields = ['name', 'slug']



# ── Sections ──────────────────────────────────────────────────────────────────

class SectionPageViewSet(ViewSetCloisonne, SnippetViewSet):
    # La fiche est gérée en autonomie par chaque syndicat : l'objet EST le
    # périmètre. Un chef sans syndicat sélectionné les voit toutes.
    cloisonnement = ('pk', None)
    # Seul sélecteur non cloisonné, et il doit le rester : MenuItem.target_site
    # s'en sert pour pointer vers les AUTRES syndicats — c'est sa raison d'être.
    chooser_viewset_class = SnippetChooserViewSet
    model = SectionPage
    icon = 'site'
    menu_label = 'Mon syndicat'
    menu_order = 200
    list_display = ['title', 'slug', 'section_type', 'live']
    search_fields = ['title', 'slug']
    panels = SectionPage.content_panels



def _bouton(item, libelle, gabarit):
    """Copie d'un bouton du menu d'actions, avec un libellé qui s'affiche.

    Deux pièges de Wagtail 7.4 : ses gabarits écrivent « Publier » et
    « Enregistrer le brouillon » en dur, sans lire `label` — le « Enregistrer »
    posé ici depuis l'origine ne s'est donc jamais affiché ; et les boutons
    sont des instances PARTAGÉES (`get_base_snippet_action_menu_items` est en
    `lru_cache`), qu'on ne modifie pas sans que l'écran suivant en hérite.
    """
    import copy
    item = copy.copy(item)
    item.label = libelle
    item.template_name = gabarit
    return item


@hooks.register('construct_snippet_action_menu')
def syndicat_enregistrer_publie_directement(menu_items, request, context):
    """« Mon syndicat » est une fiche de réglages : le bouton principal publie
    directement — sinon les modifs dorment en brouillon en attente de « Publier »."""
    if context.get('model') is not SectionPage:
        return
    publish = next((i for i in menu_items if i.name == 'action-publish'), None)
    if publish is None:
        return
    reste = [i for i in menu_items if i.name not in ('action-publish', 'action-save')]
    instance = context.get('instance')
    # L'écran passe la DERNIÈRE RÉVISION, dont `live` est celui du jour où
    # elle a été écrite — vrai, pour un site fermé après coup. Seule la base
    # dit si le site est fermé maintenant.
    ferme = bool(instance is not None and instance.pk
                 and SectionPage.objects.filter(pk=instance.pk, live=False).exists())
    if not ferme:
        menu_items[:] = [_bouton(publish, 'Enregistrer', 'cms/action_menu/publier.html')] + reste
        return
    # Syndicat FERMÉ : publier, c'est le rouvrir. Le gros bouton publiait
    # quand même — corriger l'adresse de contact du STUCS pendant son test
    # l'aurait rendu public sans que personne l'ait voulu (03/10/2026). On
    # enregistre donc en brouillon, et la réouverture devient un geste
    # explicite, dans la flèche. Le brouillon suffit au site en test :
    # `SectionPage.en_test` lit la dernière révision.
    rouvrir = _bouton(publish, 'Rouvrir le site au public', 'cms/action_menu/publier.html')
    save = next((i for i in menu_items if i.name == 'action-save'), None)
    if save is None:
        menu_items[:] = [rouvrir] + reste
        return
    menu_items[:] = [_bouton(save, 'Enregistrer (le site reste fermé)',
                             'cms/action_menu/enregistrer.html'), rouvrir] + reste


@hooks.register('construct_snippet_action_menu')
def article_publier_en_bouton_principal(menu_items, request, context):
    """Sur un article, le gros bouton publie ; le brouillon passe dans la flèche.

    21/09/2026 : le compte `media` écrit un article, clique sur le gros bouton,
    et l'article n'apparaît nulle part. Ce bouton était « Enregistrer le
    brouillon » — l'ordre par défaut de Wagtail — et « Publier » dormait dans
    la flèche. Les journaux ne montrent qu'un seul clic, et c'était celui-là.

    Or Wagtail 7.4 enregistre déjà le brouillon tout seul, une demi-seconde
    après chaque modification (`WAGTAIL_AUTOSAVE_INTERVAL`, 500 ms par défaut).
    Le gros bouton offrait donc la seule action que la machine fait déjà, et
    cachait la seule qu'elle ne fait pas.

    « Enregistrer le brouillon » reste dans la flèche : un article préparé à
    l'avance doit pouvoir attendre. Et on ne touche à rien pour un compte qui
    n'a pas le droit de publier — il garderait sinon un menu sans bouton.
    """
    if context.get('model') is not ArticlePage:
        return
    publish = next((i for i in menu_items if i.name == 'action-publish'), None)
    if publish is None:
        return
    menu_items.remove(publish)
    menu_items.insert(0, publish)


# ── Événements ────────────────────────────────────────────────────────────────

class EventViewSet(ViewSetCloisonne, SnippetViewSet):
    cloisonnement = ('fk', 'section')
    model = Event
    icon = 'date'
    menu_label = 'Agenda'
    menu_order = 130
    list_display = ['title', 'section', 'date', 'location']
    list_filter = ['section']
    search_fields = ['title', 'location']
    ordering = ['date', 'time']
    panels = [
        FieldPanel('section'),
        FieldPanel('title'),
        MultiFieldPanel([
            FieldRowPanel([FieldPanel('date'), FieldPanel('end_date')]),
            FieldPanel('time'),
        ], heading="Date et heure"),
        FieldPanel('location'),
        # latitude/longitude remplis automatiquement par le géocodeur JS
        FieldRowPanel([FieldPanel('latitude'), FieldPanel('longitude')]),
        FieldPanel('description'),
        FieldPanel('url'),
    ]



# ── Groupe principal CMS ──────────────────────────────────────────────────────

class CmsContenuGroup(SnippetViewSetGroup):
    menu_label = 'Rédaction'
    menu_icon = 'doc-full-inverse'
    menu_order = 100
    items = (ArticlePageViewSet, ContentPageViewSet, CmsCategoryViewSet, EventViewSet)

    def get_menu_item(self, order=None):
        """Marque l'entrée pour que la feuille de style puisse la grossir.

        La barre latérale de Wagtail est rendue par React : ses classes sont
        calculées côté navigateur et aucune ne porte le nom de l'entrée. En
        revanche le composant recopie les `attrs` de l'élément sur son bouton
        — c'est le seul crochet stable pour viser « Rédaction » et pas les
        autres rubriques. `classname`, lui, n'est pas repris par ce composant.
        """
        item = super().get_menu_item(order=order)
        item.attrs = {**(item.attrs or {}), 'data-cnt-menu': 'redaction'}
        return item


class CmsAdminGroup(SnippetViewSetGroup):
    menu_label = 'Structure du site'
    menu_icon = 'site'
    menu_order = 150
    items = (SectionPageViewSet,)


register_snippet(CmsContenuGroup)
register_snippet(CmsAdminGroup)


# ── Suppression en masse ──────────────────────────────────────────────────────

@hooks.register('register_bulk_action')
class SuppressionEnMasseCloisonnee(DeleteBulkAction):
    """Les actions en masse court-circuitent complètement les viewsets.

    `BulkAction` lit les objets par clé primaire sans aucun filtre et résout
    « tout sélectionner » en `model.objects.all()`, tandis que `check_perm` ne
    teste que la permission de modèle — Wagtail l'assume dans son propre code :
    « snippets permissions are not enforced per object ». Le rôle syndicat ayant
    `delete_subscriber`, un seul POST sur
    `/cms/bulk/content/subscriber/delete/?id=all` effaçait les abonnés de tous
    les syndicats.

    Enregistrée après celle de Wagtail (cms est plus bas dans INSTALLED_APPS) :
    le registre garde la dernière classe vue pour un `action_type` donné.
    """

    def _perimetre(self, model):
        viewset = getattr(model, 'snippet_viewset', None)
        if isinstance(viewset, ViewSetCloisonne):
            return viewset.get_queryset(self.request)
        return model._default_manager.all()

    def get_queryset(self, model, object_ids):
        # Redéfini en méthode d'instance (classmethod chez Wagtail) : il faut
        # la requête pour connaître le syndicat courant. Le site d'appel,
        # `self.get_queryset(self.model, object_ids)`, fonctionne pour les deux.
        return get_list_or_404(self._perimetre(model).filter(pk__in=object_ids))

    def get_all_objects_in_listing_query(self, parent_id):
        return self._perimetre(self.model).values_list('pk', flat=True)


# ── Boutons "Voir / Prévisualiser" sur les articles ───────────────────────────

@hooks.register('register_snippet_action_menu_item')
def add_article_view_button(model, **kwargs):
    if model is not ArticlePage:
        return

    from wagtail.snippets.action_menu import ActionMenuItem

    class ViewOnSiteMenuItem(ActionMenuItem):
        name = 'view-on-site'
        icon_name = 'link-external'

        def is_shown(self, context):
            instance = context.get('instance')
            return bool(instance and instance.pk and instance.live)

        def render_html(self, context):
            instance = context.get('instance')
            if not (instance and instance.pk and instance.live):
                return ''
            url = instance.get_absolute_url()
            return format_html(
                '<a href="{}" target="_blank" rel="noopener" class="button button-secondary">'
                '<svg class="icon icon-link-external" aria-hidden="true"><use href="#icon-link-external"></use></svg>'
                ' Voir sur le site</a>',
                url,
            )

    class PreviewDraftMenuItem(ActionMenuItem):
        name = 'preview-draft'
        icon_name = 'view'

        def is_shown(self, context):
            instance = context.get('instance')
            return bool(instance and instance.pk and not instance.live)

        def render_html(self, context):
            instance = context.get('instance')
            if not (instance and instance.pk and not instance.live):
                return ''
            url = reverse('wagtailadmin_pages:view_draft', args=[instance.pk])
            return format_html(
                '<a href="{}" target="_blank" rel="noopener" class="button button-secondary">'
                '<svg class="icon icon-view" aria-hidden="true"><use href="#icon-view"></use></svg>'
                ' Prévisualiser</a>',
                url,
            )

    # Retourne les deux — Wagtail appelle ce hook une fois et attend un seul item,
    # donc on enregistre deux hooks séparés
    return ViewOnSiteMenuItem(order=90)


@hooks.register('register_snippet_action_menu_item')
def add_article_preview_button(model, **kwargs):
    if model is not ArticlePage:
        return

    from wagtail.snippets.action_menu import ActionMenuItem

    class PreviewDraftMenuItem(ActionMenuItem):
        name = 'preview-draft'
        icon_name = 'view'

        def is_shown(self, context):
            instance = context.get('instance')
            return bool(instance and instance.pk and not instance.live)

        def render_html(self, context):
            instance = context.get('instance')
            if not (instance and instance.pk and not instance.live):
                return ''
            url = reverse('wagtailadmin_pages:view_draft', args=[instance.pk])
            return format_html(
                '<a href="{}" target="_blank" rel="noopener" class="button button-secondary">'
                '<svg class="icon icon-view" aria-hidden="true"><use href="#icon-view"></use></svg>'
                ' Prévisualiser</a>',
                url,
            )

    return PreviewDraftMenuItem(order=91)


# ── Scoping articles par syndicat courant ─────────────────────────────────────

def _scope_by_current_site(qs, request, site_field='section_slug'):
    """Filtre un queryset selon le syndicat courant en session."""
    current = get_current_site(request)
    if current:
        return qs.filter(**{site_field: current.slug})
    return qs


# ── Panneau dashboard "Mon syndicat" ──────────────────────────────────────────

class SiteDashboardPanel(Component):
    """Panneau Wagtail dashboard montrant le syndicat courant avec accès rapides."""
    order = 50

    def __init__(self, request):
        self.request = request

    def render_html(self, parent_context=None):
        request = self.request
        current = get_current_site(request)
        available = get_available_sites(request)

        stats = {}
        section_page_id = None
        if current:
            from content.models import Subscriber, ContactMessage
            slugs = current.slugs_contenu
            stats['articles'] = ArticlePage.objects.filter(section_slug__in=slugs).count()
            stats['pages'] = ContentPage.objects.filter(section_slug__in=slugs).count()
            stats['subscribers'] = Subscriber.objects.filter(site=current, is_active=True).count()
            stats['contacts_unread'] = ContactMessage.objects.filter(site=current, is_read=False).count()
            section_page_id = current.pk

        return render_to_string('cms/dashboard/site_panel.html', {
            'current_site': current,
            'available_sites': available,
            'stats': stats,
            'section_page_id': section_page_id,
            'is_chef': _is_chef(request.user),
            'request': request,
        }, request=request)


@hooks.register('construct_homepage_panels')
def add_site_dashboard_panel(request, panels):
    panels.insert(0, SiteDashboardPanel(request))


# ── Menu "Syndicats" dans la barre latérale ──────────────────────────────────

from wagtail.admin.menu import MenuItem as WagtailMenuItem


class ChefOnlyMenuItem(WagtailMenuItem):
    """Entrée de menu réservée aux superusers et rédacteurs-en-chef."""
    def is_shown(self, request):
        return _is_chef(request.user)


class SyndicatMenuItem(WagtailMenuItem):
    """Entrée visible pour les chefs ET les rédacteurs rattachés à un syndicat."""
    def is_shown(self, request):
        return _is_chef(request.user) or get_current_site(request) is not None


@hooks.register('register_admin_menu_item')
def add_syndicats_menu_item():
    return ChefOnlyMenuItem(
        'Syndicats',
        '/cms/syndicats/',
        name='syndicats',
        icon_name='site',
        order=160,
    )


@hooks.register('register_admin_menu_item')
def add_pages_syndicat_menu_item():
    # Juste après « Rédaction » (100) : c'est là qu'on cherche une page.
    return SyndicatMenuItem(
        'Pages du syndicat',
        '/cms/pages-du-syndicat/',
        name='pages-du-syndicat',
        icon_name='doc-empty',
        order=105,
    )


@hooks.register('register_admin_menu_item')
def add_mailing_lists_menu_item():
    # Autonomie des syndicats : chaque rédacteur gère la liste OVH de son
    # syndicat (_allowed_mailing_lists le borne à celle-ci).
    return SyndicatMenuItem(
        'Listes mails',
        '/cms/mailing-lists/',
        name='mailing-lists',
        icon_name='mail',
        order=315,
    )

@hooks.register('register_admin_menu_item')
def add_statistiques_menu_item():
    return ChefOnlyMenuItem(
        'Statistiques',
        '/cms/statistiques/',
        name='statistiques',
        icon_name='table',
        order=170,
    )


class CarteImplantationsMenuItem(WagtailMenuItem):
    """Visible des seuls comptes qui ont la permission de la carte (pas des chefs d'office)."""
    def is_shown(self, request):
        return request.user.has_perm('cms.acceder_carte_implantations')


@hooks.register('register_admin_menu_item')
def add_implantations_menu_item():
    return CarteImplantationsMenuItem(
        'Implantations',
        '/cms/implantations/',
        name='implantations',
        icon_name='site',
        order=175,
    )


# "Menus" supprimé — "Navigation" redirige vers /cms/menus/ (voir MenuItemViewSet)


@hooks.register('construct_main_menu')
def hide_structure_du_site_menu(request, menu_items):
    """Masque "Structure du site" — l'édition syndicat se fait via /cms/syndicats/."""
    menu_items[:] = [
        item for item in menu_items
        if getattr(item, 'name', '') != 'structure-du-site'
        and getattr(item, 'label', '') != 'Structure du site'
    ]


# ── Sélecteur de syndicat dans la sidebar ────────────────────────────────────

@hooks.register('insert_global_admin_css')
def insert_categories_css():
    """Mise en page de la liste des catégories d'un article.

    62 cases sur une colonne (le cas du 13) obligent à faire défiler l'écran
    pour choisir une rubrique. Colonnes, en-tête de groupe détaché, cases
    décalées dessous.

    Le balisage est celui de Wagtail, relevé sur le HTML servi — et NON le
    `<ul>/<li>` de Django, que j'avais supposé à tort :

        #id_cms_categories > div            un groupe
          > label (SANS `for`)              son en-tête
          > div > label[for]                une case

    D'où le `:not([for])` : sans lui, en liste non groupée (superuser sans
    syndicat choisi), les étiquettes des cases prendraient le style d'en-tête.
    """
    return """<style>
#id_cms_categories {
    columns: 3 200px;
    column-gap: 1.5rem;
}
#id_cms_categories > div {
    break-inside: avoid;
    page-break-inside: avoid;
    margin-bottom: .75rem;
}
/* Une catégorie sans groupe est rendue seule, à la racine — depuis que les
   en-têtes en doublon ont sauté (31/08/2026), il y en a douze sur la conf.
   Sans cette règle, chacune traînait l'écart réservé à un GROUPE et la liste
   paraissait trouée. On les distingue par ce qu'elles sont : un bloc dont
   l'étiquette porte un `for`, donc une case et non un titre. */
#id_cms_categories > div:has(> label[for]) {
    margin-bottom: .1rem;
}
#id_cms_categories > div > label:not([for]) {
    display: block;
    font-weight: 700;
    font-size: .72rem;
    letter-spacing: .06em;
    text-transform: uppercase;
    color: var(--w-color-text-label, #5b5b5b);
    margin-bottom: .25rem;
}
#id_cms_categories > div > label:not([for]) + div {
    padding-left: .6rem;
    border-left: 2px solid var(--w-color-border-field-default, #d9d9d9);
}
#id_cms_categories label[for] {
    display: block;
    font-weight: 400;
    font-size: .87rem;
    line-height: 1.5;
}
@media (max-width: 900px) {
    #id_cms_categories { columns: 1; }
}
</style>"""


@hooks.register('insert_global_admin_css')
def insert_ecran_redaction_css():
    """Dégage l'écran de rédaction du décor que personne n'utilise.

    Relevé au navigateur sur `/cms/snippets/cms/articlepage/add/` en 1440×900,
    le 31/08/2026 : le champ où l'on écrit l'article commençait à 513 px du
    haut, derrière 79 px de barre syndicat, un titre H1, un champ « Titre » et
    ses onglets. Arnaud : « l'article en lui-même est noyé sous les autres
    infos ».

    Trois retraits, mesurés :

    1. **La minimap** — la colonne de tirets rouges à droite. Vérifié dans le
       DOM : le bouton « Tout replier » est rendu PAR ce composant, les deux
       tombent donc ensemble. À eux deux ils occupaient 400 px des 1240 px de
       colonne pendant que la saisie restait plafonnée à 840.

       CSS et non surcharge de `wagtailadmin/shared/side_panels.html` : la
       surcharge recopierait trente lignes d'internes Wagtail qui dériveront à
       la prochaine montée de version, pour le même résultat.

       `display: none` et non `visibility: hidden` : il faut aussi sortir le
       bouton de l'ordre de tabulation, sans quoi le clavier s'arrête sur une
       commande invisible.

    2. **Les ancres de panneau** (🔗) — 32 sur un écran d'article, une par
       champ et par bloc. Elles copient un lien vers un champ ; sur un CMS où
       personne ne s'échange d'adresse de champ, c'est 32 icônes de bruit.

    3. **La largeur** — `.w-form-width` plafonne la saisie à 840 px là où le
       formulaire en fait 1080. Le bloc « Texte et média côte à côte » y
       affichait ses deux colonnes à l'étroit. On rend les 240 px que la
       minimap occupait.

    Les chevrons de repli par panneau restent : sur un corps d'article long,
    replier une section rend un vrai service — contrairement au « Tout
    replier », qui repliait aussi le champ qu'on était venu remplir.
    """
    return """<style>
[data-minimap-container] { display: none; }

/* ── Deux colonnes : à gauche ce qu'on rédige, à droite ce qu'on décide ──────
   Demandé par Arnaud le 31/08/2026. Les classes viennent de
   `panneaux_article()` : `.cnt-reglages` va à droite, `.cnt-categories`
   reprend toute la largeur (jusqu'à 62 cases sur le 13, en trois colonnes —
   « il faut toutes les catégories visibles »), le reste tient à gauche.

   Au-dessous de 1200 px la grille ne s'applique pas : tout retombe en une
   colonne dans l'ordre du formulaire, sans deuxième mise en page à maintenir.
   Le seuil vaut pour un portable de 1366 px, pas pour l'écran d'un seul. */
@media (min-width: 1200px) {
    .w-form-width:has(> .cnt-reglages) {
        max-width: 1500px;
        display: grid;
        grid-template-columns: minmax(0, 1fr) 22rem;
        column-gap: 2.5rem;
        align-items: start;
    }
    .w-form-width > .cnt-reglages {
        grid-column: 2;
        grid-row: 1 / span 99;
        position: sticky;
        top: 1rem;
    }
    /* Tout ce qui n'est pas les réglages tient dans la colonne de gauche,
       catégories comprises.

       Elles avaient d'abord `grid-column: 1 / -1` pour prendre toute la
       largeur : elles passaient alors SOUS le panneau de réglages, qui occupe
       la colonne 2 sur toute la hauteur, et les deux se chevauchaient (relevé
       à l'écran, 31/08/2026). La colonne de gauche fait 750 à 1100 px selon
       l'écran : les trois colonnes de cases y tiennent, et aucune n'est
       masquée — ce qui était la demande. */
    .w-form-width > section:not(.cnt-reglages) { grid-column: 1; }
}
/* Visé par l'attribut que Wagtail pose lui-même sur ces liens, et non par la
   classe : la variante `--prefix` — le 🔗 en tête de chaque bloc du corps
   d'article — garde un `display: grid` qui l'emportait encore sur un
   sélecteur à deux classes. Mesuré, pas supposé. */
[data-panel-anchor] { display: none !important; }
.w-form-width { max-width: 1080px; }

/* ── Bloc Image (03/10/2026) ─────────────────────────────────────────────
   Deux listes déroulantes empilées → trois vignettes dessinées et une rangée
   de boutons, côte à côte. Les astérisques tombent : les deux réglages ont
   toujours une valeur, rien ne manque jamais. Les pictos passent par
   `mask` et `currentColor` pour suivre le thème sombre de l'admin. */
.cnt-bloc-image .w-required-mark { display: none; }
.cnt-bloc-image .cnt-image-position,
.cnt-bloc-image .cnt-image-largeur { display: inline-block; vertical-align: top;
    margin-right: 2rem; }
.cnt-image-position [role="radiogroup"], .cnt-image-position div[id],
.cnt-image-largeur div[id] { display: flex; flex-wrap: wrap; gap: .5rem; }
.cnt-image-position label, .cnt-image-largeur label {
    position: relative; display: flex; align-items: center; justify-content: center;
    border: 2px solid var(--w-color-border-field-default, #ccc); border-radius: 6px;
    cursor: pointer; font-size: .85rem; line-height: 1.2; text-align: center;
    background: var(--w-color-surface-field, #fff); margin: 0;
}
.cnt-image-position input, .cnt-image-largeur input {
    position: absolute; opacity: 0; width: 1px; height: 1px; }
.cnt-image-position label:has(input:checked),
.cnt-image-largeur label:has(input:checked) {
    border-color: var(--w-color-primary, #2e1f5e);
    box-shadow: 0 0 0 1px var(--w-color-primary, #2e1f5e); font-weight: 700; }
.cnt-image-position label:has(input:focus-visible),
.cnt-image-largeur label:has(input:focus-visible) {
    outline: 3px solid var(--w-color-focus, #2e1f5e); outline-offset: 2px; }
.cnt-image-largeur label { min-width: 2.75rem; height: 2.75rem; padding: 0 .6rem;
    font-size: 1.05rem; }
.cnt-image-position label { flex-direction: column; min-width: 6.5rem; padding: .5rem .6rem .4rem;
    white-space: nowrap; }
.cnt-image-position label::before {
    content: ""; display: block; width: 56px; height: 40px; margin-bottom: .35rem;
    background: currentColor; opacity: .75;
    -webkit-mask: var(--picto) center / contain no-repeat;
    mask: var(--picto) center / contain no-repeat;
}
.cnt-image-position label:has(input[value="left"]) { --picto: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 56 40'%3E%3Crect x='2' y='4' width='22' height='18' rx='2'/%3E%3Cg fill='none' stroke='black' stroke-width='3'%3E%3Cpath d='M29 6h25M29 13h25M29 20h25M2 29h52M2 36h40'/%3E%3C/g%3E%3C/svg%3E"); }
.cnt-image-position label:has(input[value="center"]) { --picto: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 56 40'%3E%3Crect x='15' y='2' width='26' height='20' rx='2'/%3E%3Cg fill='none' stroke='black' stroke-width='3'%3E%3Cpath d='M2 29h52M2 36h40'/%3E%3C/g%3E%3C/svg%3E"); }
.cnt-image-position label:has(input[value="right"]) { --picto: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 56 40'%3E%3Crect x='32' y='4' width='22' height='18' rx='2'/%3E%3Cg fill='none' stroke='black' stroke-width='3'%3E%3Cpath d='M2 6h25M2 13h25M2 20h25M2 29h52M2 36h40'/%3E%3C/g%3E%3C/svg%3E"); }
</style>"""


@hooks.register('insert_global_admin_css')
def insert_site_selector_css():
    return """<style>
.cms-site-selector-bar {
    background: #13151a;
    border-top: 1px solid #2d3139;
    padding: .5rem 1rem;
    font-size: .8rem;
}
.cms-site-selector-bar select {
    background: #252932;
    border: 1px solid #2d3139;
    border-radius: 4px;
    color: #e2e8f0;
    font-size: .8rem;
    padding: .2rem .5rem;
    cursor: pointer;
    width: 100%;
    margin-top: .25rem;
}
.cms-site-selector-bar .label {
    color: #94a3b8;
    display: block;
    margin-bottom: .2rem;
}
.cms-site-selector-bar strong {
    color: #e63946;
}
</style>"""


@hooks.register('insert_global_admin_js')
def insert_site_selector_js():
    return """<script>
(function() {
  function injectSiteBar() {
    if (document.getElementById('cnt-site-bar')) return;
    fetch('/cms/current-site-fragment/')
      .then(function(r) { return r.text(); })
      .then(function(html) {
        if (!html.trim()) return;
        var tmp = document.createElement('div');
        tmp.innerHTML = html;
        var bar = tmp.firstElementChild;
        if (!bar) return;

        // Revenir sur l'écran courant après le changement de syndicat.
        // Le fragment est servi par /cms/current-site-fragment/ : côté
        // gabarit, request.path désignerait le fragment et non l'écran.
        var champNext = bar.querySelector('input[name="next"]');
        if (champNext) champNext.value = window.location.pathname;

        var main = document.getElementById('main') || document.querySelector('main');
        if (!main) return;

        // Injecter AVANT la zone sticky Wagtail (header listing) ou en tête de main
        var sticky = main.querySelector('.w-sticky');
        if (sticky) {
          // sticky est enfant de .content (pas de main) — insertBefore sur son parent direct
          sticky.parentNode.insertBefore(bar, sticky);
        } else {
          // Fallback : en tête de main (dashboard, pages sans sticky header)
          main.insertBefore(bar, main.firstChild);
        }
      })
      .catch(function() {});
  }
  document.addEventListener('DOMContentLoaded', injectSiteBar);
})();
</script>"""


# ── Géocodeur adresse sur les pages d'édition d'événement ────────────────────

@hooks.register('insert_editor_js')
def insert_event_geocoder_js():
    from django.templatetags.static import static
    return format_html('<script src="{}"></script>', static('cms/js/event_geocoder.js'))


# ── Vue sélection du syndicat ─────────────────────────────────────────────────

class SelectSiteView(View):
    def _handle(self, request, site_id_raw, next_url=None):
        # Changer de site n'est permis qu'entre ceux du compte : tous pour un
        # superuser ou un redacteur_en_chef, les siens pour un rédacteur
        # rattaché à plusieurs syndicats.
        try:
            site_id = int(site_id_raw)
        except (ValueError, TypeError):
            site_id = None
        if site_id and get_available_sites(request).filter(pk=site_id).exists():
            set_current_site(request, site_id)
        return HttpResponseRedirect(_safe_redirect(next_url, fallback='/cms/'))

    def get(self, request):
        return self._handle(
            request,
            request.GET.get('site_id'),
            _safe_redirect(request.GET.get('next'), fallback='/cms/'),
        )

    def post(self, request):
        return self._handle(
            request,
            request.POST.get('site_id'),
            _safe_redirect(request.POST.get('next'), fallback='/cms/'),
        )


# ── Listes mails OVH ──────────────────────────────────────────────────────────

def _allowed_mailing_lists(request):
    """
    Retourne la liste des noms de listes OVH accessibles à l'utilisateur courant.
    - Superadmin : toutes les listes
    - Chef confédéral comme rédacteur de syndicat : uniquement la ou les
      listes assignées à son syndicat courant (autonomie des syndicats,
      décision 2026-07-16)
    - Aucun syndicat résolu : liste vide (accès refusé côté appelant)
    """
    if request.user.is_superuser:
        return None  # None = pas de restriction
    current = get_current_site(request)
    if current is None:
        return []
    # Deux champs : les listes qui reçoivent la newsletter, et celles que le
    # syndicat gère sans les recevoir. Les fondre en un seul enverrait la
    # lettre confédérale à toutes les listes de travail (17/09/2026).
    noms = []
    for champ in (current.ovh_mailing_list, current.ovh_listes_gerees):
        noms += [n.strip() for n in (champ or '').split(',') if n.strip()]
    # `dict.fromkeys` : sans doublon, et l'ordre de saisie est conservé.
    noms = list(dict.fromkeys(noms))

    # Défense en profondeur (audit du 17/09/2026). Les champs qui alimentent
    # cette fonction sont désormais réservés aux superutilisateurs, mais ils
    # restent une donnée de configuration : une faute de frappe ou un futur
    # chemin d'écriture ne doit pas suffire à ouvrir `news` / `news2` — les
    # 5 895 sympathisants historiques — à un syndicat qui n'est pas la conf.
    # Le webhook d'adhésion pose exactement la même garde
    # (`content.api_views._listes_confederales`) ; on la réemploie telle quelle
    # plutôt que d'en écrire une seconde qui dériverait.
    if current.slug != 'principal':
        from content.api_views import _listes_confederales
        confederales = _listes_confederales()
        noms = [n for n in noms if n not in confederales]

    return noms


def _can_access_list(request, list_name):
    allowed = _allowed_mailing_lists(request)
    if allowed is None:
        return True
    return list_name in allowed


class PagesDuSyndicatView(View):
    """Les pages d'un syndicat, et où l'on modifie chacune.

    Arnaud, 18/08/2026 : « je vais dans rédaction pages et c'est vide », puis
    « là je ne le trouve pas ». Le contact et l'adhésion ne sont pas des pages
    du CMS — le site les fabrique pour les quatorze syndicats à partir d'un
    seul gabarit, ce qui garantit qu'un syndicat nouvellement créé les a
    aussitôt. Mais leurs réglages sont dispersés entre la fiche du syndicat et
    la configuration du formulaire, deux endroits où personne ne pense à
    chercher « une page ». Cet écran part de ce que le rédacteur cherche — une
    page — et le mène au bon réglage.
    """

    def get(self, request):
        from django.http import HttpResponse, HttpResponseForbidden

        site = get_current_site(request)
        if site is None:
            site = SectionPage.objects.filter(slug='principal').first()
        if site is None:
            return HttpResponseForbidden(
                "Aucun syndicat n'est rattaché à votre compte.")

        fiche_url = reverse('wagtailsnippets_cms_sectionpage:edit', args=[site.pk])
        base = site.base_url
        slug = site.slug

        def publique(nom_de_route, **kwargs):
            """URL publique de la page, ou None si la route n'existe pas ici."""
            from django.urls import NoReverseMatch
            try:
                if slug == 'principal':
                    return reverse(f'content:{nom_de_route}')
                return reverse(f'content:site_{nom_de_route}',
                               kwargs={'site_slug': slug, **kwargs})
            except NoReverseMatch:
                return None

        def absolue(chemin):
            """Préfixe le domaine autonome, sauf si l'URL l'a déjà.

            `get_absolute_url` et `get_rejoindre_url` s'en chargent seuls, les
            `reverse` non : sans cette garde, un syndicat à domaine autonome
            recevait « https://stucs.cnt-so.orghttps://stucs.cnt-so.org/ ».
            """
            if not chemin or chemin.startswith('http'):
                return chemin
            if not base:
                return chemin
            # Sur un domaine autonome, le slug est porté par le domaine : le
            # laisser dans le chemin donnerait /stucs/contact/ sur
            # stucs.cnt-so.org, servi au prix d'une redirection.
            if chemin.startswith(f'/{slug}/'):
                chemin = chemin[len(slug) + 1:]
            return f'{base}{chemin}'

        from content.models import FormulaireContact
        formulaire = FormulaireContact.objects.filter(site=site).first()
        contact_edition = (
            reverse('wagtailsnippets_content_formulairecontact:edit', args=[formulaire.pk])
            if formulaire else
            reverse('wagtailsnippets_content_formulairecontact:add')
        )

        pages = [
            {
                'titre': "Accueil du syndicat",
                'quoi': "L'accroche, la présentation et les revendications.",
                'ou': "Fiche du syndicat, champ « Présentation + revendications »",
                'edition': fiche_url,
                'vue': absolue(site.get_absolute_url()),
            },
            # Pas pour une union régionale : on n'y adhère pas, sa page
            # « Nous rejoindre » renvoie au contact (`peut_adherer`).
            *([{
                'titre': "Nous rejoindre",
                'quoi': "Le bandeau d'adhésion et le corps de la page.",
                'ou': "Fiche du syndicat, panneau « Page Nous rejoindre »",
                'edition': fiche_url,
                'vue': absolue(site.get_rejoindre_url()),
            }] if site.peut_adherer else []),
            {
                'titre': "Contact",
                'quoi': "Le destinataire, le texte d'introduction et les champs du formulaire.",
                'ou': "Contact › Config formulaire",
                'edition': contact_edition,
                'vue': absolue(publique('contact')),
                'alerte': None if formulaire else (
                    "Aucun formulaire n'est configuré : les messages n'ont pas "
                    "de destinataire."),
            },
            {
                'titre': "Agenda",
                'quoi': "Le texte d'introduction, et les événements un par un.",
                'ou': "Fiche du syndicat, champ « Agenda » — et menu « Agenda »",
                'edition': fiche_url,
                'edition_bis': (reverse('wagtailsnippets_cms_event:list'), "Les événements"),
                'vue': absolue(publique('agenda')),
            },
            {
                'titre': "Ressources",
                'quoi': "Rien à régler : la page liste les articles du syndicat, "
                        "rangés par catégorie.",
                'ou': None,
                'edition': None,
                'vue': absolue(publique('ressources')),
            },
        ]

        # La confédération n'a ni « Ressources » ni « Agenda » sous ces routes :
        # une entrée qui ne mène ni à un réglage ni à une page n'a rien à faire
        # dans une liste censée servir de point de départ.
        pages = [p for p in pages if p['edition'] or p['vue']]

        html = render_to_string('cms/pages_syndicat.html', {
            'site': site,
            'pages': pages,
            'request': request,
        }, request=request)
        return HttpResponse(html)


class MailingListIndexView(View):
    def get(self, request):
        from django.http import HttpResponse, HttpResponseForbidden
        from cms import ovh_client

        allowed = _allowed_mailing_lists(request)
        if allowed is not None and len(allowed) == 0:
            return HttpResponseForbidden(
                "Aucune liste mail n'est rattachée à votre syndicat "
                "(ou aucun syndicat n'est rattaché à votre compte).")

        error = None
        lists = []
        try:
            names = ovh_client.list_mailing_lists()
            if allowed is not None:
                names = [n for n in names if n in allowed]
            for name in names:
                try:
                    count = len(ovh_client.get_subscribers(name))
                except Exception:
                    count = '?'
                lists.append({'name': name, 'count': count})
        except Exception as e:
            error = str(e)
        html = render_to_string('cms/mailing/list_index.html', {
            'lists': lists,
            'error': error,
            'is_superadmin': request.user.is_superuser,
            'request': request,
        }, request=request)
        return HttpResponse(html)


class MailingListDetailView(View):
    def _render(self, request, list_name, msg_ok=None, msg_err=None):
        from django.http import HttpResponse
        from cms import ovh_client
        try:
            subscribers = ovh_client.get_subscribers(list_name)
        except Exception as e:
            subscribers = []
            msg_err = msg_err or str(e)
        html = render_to_string('cms/mailing/list_detail.html', {
            'list_name': list_name,
            'subscribers': subscribers,
            'msg_ok': msg_ok,
            'msg_err': msg_err,
            'request': request,
        }, request=request)
        return HttpResponse(html)

    def get(self, request, list_name):
        import csv as csv_module
        from django.http import HttpResponse, HttpResponseForbidden
        from cms import ovh_client
        if not _can_access_list(request, list_name):
            return HttpResponseForbidden("Vous n'avez pas accès à cette liste.")
        if request.GET.get('export') == 'csv':
            try:
                subscribers = ovh_client.get_subscribers(list_name)
            except Exception as e:
                return HttpResponse(f"Erreur : {e}", status=500)
            response = HttpResponse(content_type='text/csv; charset=utf-8')
            response['Content-Disposition'] = f'attachment; filename="{list_name}.csv"'
            response.write('﻿')
            writer = csv_module.writer(response)
            writer.writerow(['email'])
            for email in sorted(subscribers):
                writer.writerow([email])
            return response
        return self._render(request, list_name)

    def post(self, request, list_name):
        from django.http import HttpResponseForbidden
        from django.core.validators import validate_email
        from django.core.exceptions import ValidationError as DjangoValidationError
        from cms import ovh_client
        if not _can_access_list(request, list_name):
            return HttpResponseForbidden("Vous n'avez pas accès à cette liste.")
        action = request.POST.get('action')
        msg_ok = msg_err = None

        if action == 'import':
            csv_file = request.FILES.get('csv_file')
            if not csv_file:
                return self._render(request, list_name, msg_err="Aucun fichier fourni.")
            try:
                content = csv_file.read().decode('utf-8-sig').splitlines()
            except Exception:
                return self._render(request, list_name, msg_err="Impossible de lire le fichier (encodage ?).")
            emails_to_add = []
            for line in content:
                # Accepte CSV (1re colonne) ou simple liste d'emails
                candidate = line.split(',')[0].strip().strip('"').lower()
                if not candidate or candidate == 'email':
                    continue
                try:
                    validate_email(candidate)
                    emails_to_add.append(candidate)
                except DjangoValidationError:
                    pass
            if not emails_to_add:
                return self._render(request, list_name, msg_err="Aucune adresse e-mail valide trouvée dans le fichier.")
            # Dédoublonnage avant envoi à OVH
            emails_to_add = list(dict.fromkeys(emails_to_add))
            added = skipped = errors = 0
            for email in emails_to_add:
                try:
                    result = ovh_client.add_subscriber(list_name, email)
                    if result:
                        added += 1
                    else:
                        skipped += 1
                except Exception:
                    errors += 1
            parts = [f"{added} ajouté(s)"]
            if skipped:
                parts.append(f"{skipped} déjà présent(s)")
            if errors:
                parts.append(f"{errors} erreur(s)")
            msg_ok = " · ".join(parts) + f" (sur {len(emails_to_add)} adresses dans le fichier)."
            return self._render(request, list_name, msg_ok=msg_ok)

        email = request.POST.get('email', '').strip()
        if not email:
            return self._render(request, list_name, msg_err="Adresse e-mail manquante.")
        try:
            if action == 'add':
                added = ovh_client.add_subscriber(list_name, email)
                msg_ok = f"{email} ajouté." if added else f"{email} était déjà abonné."
            elif action == 'remove':
                ovh_client.remove_subscriber(list_name, email)
                msg_ok = f"{email} retiré."
            else:
                msg_err = "Action inconnue."
        except Exception as e:
            msg_err = str(e)
        return self._render(request, list_name, msg_ok=msg_ok, msg_err=msg_err)


from cms.statistiques import RapportStatistiquesView, StatistiquesView  # noqa: E402
from cms import double_auth  # noqa: E402
from cms import implantations  # noqa: E402


@hooks.register('register_admin_urls')
def register_site_admin_urls():
    return [
        path('select-site/', SelectSiteView.as_view(), name='cms_select_site'),
        path('current-site-fragment/', CurrentSiteFragmentView.as_view(), name='cms_current_site_fragment'),
        path('syndicats/', SyndicatManageView.as_view(), name='cms_syndicats'),
        path('pages-du-syndicat/', PagesDuSyndicatView.as_view(), name='cms_pages_syndicat'),
        path('menus/', MenuTreeView.as_view(), name='cms_menus'),
        path('menus/move/', MoveMenuItemView.as_view(), name='cms_menu_move'),
        path('menus/reorder/', ReorderMenuItemsView.as_view(), name='cms_menu_reorder'),
        path('mailing-lists/', MailingListIndexView.as_view(), name='cms_mailing_list_index'),
        path('mailing-lists/<str:list_name>/', MailingListDetailView.as_view(), name='cms_mailing_list_detail'),
        path('statistiques/', StatistiquesView.as_view(), name='cms_statistiques'),
        path('statistiques/rapport/', RapportStatistiquesView.as_view(), name='cms_statistiques_rapport'),
        path('implantations/', implantations.CarteView.as_view(), name='cms_implantations'),
        path('implantations/ajouter/', implantations.ImplantationEditView.as_view(),
             name='cms_implantation_ajouter'),
        path('implantations/<int:pk>/', implantations.ImplantationEditView.as_view(),
             name='cms_implantation_modifier'),
        path('implantations/<int:pk>/supprimer/', implantations.ImplantationSupprimerView.as_view(),
             name='cms_implantation_supprimer'),
        path('double-auth/', double_auth.AppareilsView.as_view(), name='cms_double_auth'),
        path('double-auth/code/', double_auth.CodeView.as_view(), name='cms_double_auth_code'),
        path('double-auth/ajouter/', double_auth.AjouterTelephoneView.as_view(), name='cms_double_auth_ajouter'),
        path('double-auth/codes-de-secours/', double_auth.CodesSecoursView.as_view(), name='cms_double_auth_codes'),
        path('double-auth/telephone/<int:pk>/retirer/', double_auth.RetirerTelephoneView.as_view(),
             name='cms_double_auth_retirer'),
        path('double-auth/compte/<int:user_id>/', double_auth.AppareilsView.as_view(),
             name='cms_double_auth_compte'),
    ]


@hooks.register('register_account_menu_item')
def entree_double_auth(request):
    return {
        'url': reverse('cms_double_auth'),
        'label': "Double authentification",
        'help_text': "Ajouter ou retirer les téléphones qui donnent le code de connexion.",
    }


class MoveMenuItemView(WagtailSyndicatRequiredMixin, View):
    """Déplace un élément de menu : haut/bas ou indent/outdent."""
    def _handle(self, request, data):
        from django.http import HttpResponse
        from content.models import MenuItem

        pk = data.get('item')
        action = data.get('action')  # up | down | indent | outdent
        next_url = _safe_redirect(data.get('next'), fallback='/cms/menus/')

        try:
            item = MenuItem.objects.get(pk=pk)
        except (MenuItem.DoesNotExist, TypeError, ValueError):
            return HttpResponseRedirect(next_url)

        # Un rédacteur de syndicat ne manipule que les menus de SON syndicat
        # (le pk vient du POST : sans ce garde, n'importe quel item de
        # n'importe quel site serait déplaçable).
        if not _is_chef(request.user):
            current = get_current_site(request)
            if current is None or item.site_id != current.pk:
                return HttpResponseRedirect(next_url)

        if action == 'up':
            siblings = MenuItem.objects.filter(
                site=item.site, menu=item.menu, parent=item.parent
            ).order_by('order', 'pk')
            sibling_list = list(siblings)
            idx = next((i for i, s in enumerate(sibling_list) if s.pk == item.pk), None)
            if idx and idx > 0:
                prev = sibling_list[idx - 1]
                item.order, prev.order = prev.order, item.order
                # ensure distinct if equal
                if item.order == prev.order:
                    item.order = prev.order - 1
                item.save(update_fields=['order'])
                prev.save(update_fields=['order'])

        elif action == 'down':
            siblings = MenuItem.objects.filter(
                site=item.site, menu=item.menu, parent=item.parent
            ).order_by('order', 'pk')
            sibling_list = list(siblings)
            idx = next((i for i, s in enumerate(sibling_list) if s.pk == item.pk), None)
            if idx is not None and idx < len(sibling_list) - 1:
                nxt = sibling_list[idx + 1]
                item.order, nxt.order = nxt.order, item.order
                if item.order == nxt.order:
                    item.order = nxt.order + 1
                item.save(update_fields=['order'])
                nxt.save(update_fields=['order'])

        elif action == 'indent':
            # Mettre en sous-item de l'élément juste au-dessus (même niveau)
            siblings = MenuItem.objects.filter(
                site=item.site, menu=item.menu, parent=item.parent
            ).order_by('order', 'pk')
            sibling_list = list(siblings)
            idx = next((i for i, s in enumerate(sibling_list) if s.pk == item.pk), None)
            if idx and idx > 0:
                new_parent = sibling_list[idx - 1]
                refus = MenuItem.refus_de_rangement({item.pk: new_parent.pk})
                if refus:
                    from django.contrib import messages
                    messages.error(request, refus)
                    return HttpResponseRedirect(next_url)
                item.parent = new_parent
                item.order = MenuItem.objects.filter(
                    site=item.site, menu=item.menu, parent=new_parent
                ).count()
                item.save(update_fields=['parent', 'order'])

        elif action == 'outdent':
            # Remonter d'un niveau (enlever le parent)
            if item.parent:
                from django.db.models import Max
                grandparent = item.parent.parent  # peut être None
                item.parent = grandparent
                agg = MenuItem.objects.filter(
                    site=item.site, menu=item.menu, parent=grandparent
                ).aggregate(m=Max('order'))
                item.order = (agg['m'] or 0) + 1
                item.save(update_fields=['parent', 'order'])

        return HttpResponseRedirect(next_url)

    def post(self, request):
        return self._handle(request, request.POST)


class ReorderMenuItemsView(WagtailSyndicatRequiredMixin, View):
    """Réordonne et/ou re-parent les éléments de menu (AJAX POST JSON).

    Formats acceptés :
      { moves: [{id, parent, order}, ...] }   — drag-and-drop SortableJS (nesting inclus)
      { items: [pk, ...] }                    — compat ancienne version (ordre seul)
    """
    raise_exception = True  # vue JSON : 403 explicite plutôt qu'une redirection
    def post(self, request):
        import json
        from django.http import JsonResponse
        from content.models import MenuItem
        try:
            data = json.loads(request.body)
        except (json.JSONDecodeError, ValueError, TypeError):
            return JsonResponse({'ok': False, 'error': 'invalid payload'}, status=400)

        # Les pk (items ET parents) viennent du JSON : un rédacteur de
        # syndicat est borné aux MenuItem de son syndicat, sinon il pourrait
        # réordonner/re-parenter les menus des autres sites.
        if _is_chef(request.user):
            scoped = MenuItem.objects.all()
        else:
            current = get_current_site(request)
            if current is None:
                return JsonResponse({'ok': False, 'error': 'aucun syndicat'}, status=403)
            scoped = MenuItem.objects.filter(site=current)

        if 'moves' in data:
            permis = set(scoped.values_list('pk', flat=True))
            deplacements = {}   # pk → (parent, ordre)
            for move in data.get('moves', []):
                try:
                    pk, ordre, parent_id = int(move['id']), int(move['order']), move.get('parent')
                    parent_id = None if parent_id is None else int(parent_id)
                except (AttributeError, KeyError, ValueError, TypeError):
                    continue
                if pk in permis and (parent_id is None or parent_id in permis):
                    deplacements[pk] = (parent_id, ordre)
            # Tout ou rien : le glisser-déposer envoie l'arbre entier, en
            # appliquer la moitié laisserait un menu que personne n'a voulu.
            refus = MenuItem.refus_de_rangement(
                {pk: parent_id for pk, (parent_id, _) in deplacements.items()})
            if refus:
                return JsonResponse({'ok': False, 'error': refus}, status=400)
            from django.db import transaction
            with transaction.atomic():
                for pk, (parent_id, ordre) in deplacements.items():
                    scoped.filter(pk=pk).update(order=ordre, parent_id=parent_id)
        elif 'items' in data:
            for i, pk in enumerate(data.get('items', [])):
                try:
                    scoped.filter(pk=int(pk)).update(order=i)
                except (ValueError, TypeError):
                    continue

        return JsonResponse({'ok': True})


class CurrentSiteFragmentView(View):
    """Fragment HTML du sélecteur de syndicat pour la sidebar."""
    def get(self, request):
        from django.http import HttpResponse
        current = get_current_site(request)
        available = get_available_sites(request)
        if not available.exists():
            return HttpResponse('')
        html = render_to_string('cms/dashboard/site_selector_sidebar.html', {
            'current_site': current,
            'available_sites': available,
            'is_chef': _is_chef(request.user),
        }, request=request)
        return HttpResponse(html)


class MenuTreeView(WagtailSyndicatRequiredMixin, View):
    """Vue arborescente des menus du syndicat courant."""

    def get(self, request):
        from django.http import HttpResponse
        from content.models import MenuItem

        current = get_current_site(request)

        def build_tree(menu_type, site):
            roots = list(
                MenuItem.objects.filter(site=site, menu=menu_type, parent__isnull=True)
                .order_by('order')
                .select_related('category', 'page', 'article', 'target_site')
            )
            children_map = {}
            for child in MenuItem.objects.filter(site=site, menu=menu_type, parent__isnull=False).order_by('order').select_related('category', 'page', 'article', 'target_site'):
                children_map.setdefault(child.parent_id, []).append(child)

            def attach(items):
                for item in items:
                    item.children_list = children_map.get(item.pk, [])
                    attach(item.children_list)
                return items

            return attach(roots)

        site_data = None
        if current:
            site_data = {
                'site': current,
                'main': build_tree('main', current),
                'footer': build_tree('footer', current),
            }

        ctx = {
            'current_site': current,
            'site_data': site_data,
            'request': request,
        }
        html = render_to_string('cms/menus/menu_tree.html', ctx, request=request)
        return HttpResponse(html)


class SyndicatManageView(WagtailChefRequiredMixin, View):
    """Vue de gestion des syndicats (créer, voir, désactiver)."""
    def get(self, request):
        from django.http import HttpResponse
        from cms.models import SectionPage, HomePage
        from content.models import Subscriber

        sections = SectionPage.objects.all().order_by('title')
        home = HomePage.objects.first()

        section_data = []
        for section in sections:
            article_count = ArticlePage.objects.filter(
                section_slug__in=section.slugs_contenu).count()
            subscriber_count = Subscriber.objects.filter(site=section, is_active=True).count()
            section_data.append({
                'section': section,
                'article_count': article_count,
                'subscriber_count': subscriber_count,
                'site_id': section.pk,
            })

        html = render_to_string('cms/dashboard/syndicats.html', {
            'section_data': section_data,
            'home_pk': home.pk if home else '',
            'request': request,
        }, request=request)
        return HttpResponse(html)


@hooks.register('insert_global_admin_css')
def insert_gestes_frequents_css():
    """Grossit les deux gestes les plus fréquents d'un rédacteur.

    Demande d'Arnaud du 15/08/2026 : « Écrire un article » et la rubrique
    « Rédaction » se perdaient dans une interface où tout a le même poids.

    ⚠️ La barre latérale est rendue par React : ses classes sont calculées
    côté navigateur et aucune ne porte le nom de l'entrée. On vise donc
    l'attribut `data-cnt-menu` posé par `CmsContenuGroup.get_menu_item` — le
    composant recopie les `attrs` sur son bouton, contrairement à `classname`.

    Le bouton d'ajout est visé par son `href` : `.w-header-button` seul
    grossirait celui de toutes les listes, y compris les catégories et les
    abonnés, ce qui reviendrait à ne rien mettre en avant du tout.
    """
    return format_html('''<style>
        /* « Écrire un article » — le geste le plus fréquent */
        a.w-header-button[href$="/cms/snippets/cms/articlepage/add/"] {{
            font-size: 1.0625rem;
            font-weight: 700;
            padding: .7rem 1.4rem;
            background: {rouge};
            color: #fff;
            border-color: {rouge};
        }}
        a.w-header-button[href$="/cms/snippets/cms/articlepage/add/"]:hover {{
            background: {rouge_fonce};
            border-color: {rouge_fonce};
            color: #fff;
        }}
        a.w-header-button[href$="/cms/snippets/cms/articlepage/add/"] .icon {{
            width: 1.15em;
            height: 1.15em;
        }}

        /* Rubrique « Rédaction » de la barre latérale */
        .sidebar-menu-item__link[data-cnt-menu="redaction"] {{
            font-size: 1.0625rem;
            font-weight: 700;
        }}
        .sidebar-menu-item__link[data-cnt-menu="redaction"] .icon {{
            width: 1.35em;
            height: 1.35em;
        }}
        /* Le repère visuel tient sans la taille, pour une barre repliée ou un
           réglage de zoom qui écraserait l'écart. */
        .sidebar-menu-item__link[data-cnt-menu="redaction"]::before {{
            content: '';
            position: absolute;
            left: 0; top: .35rem; bottom: .35rem;
            width: 4px;
            background: {rouge};
        }}
        .sidebar-menu-item__link[data-cnt-menu="redaction"] {{
            position: relative;
        }}
    </style>''', rouge='#E81C24', rouge_fonce='#c01018')


# ── Un seul écran d'édition pour les articles et les pages de contenu ─────────
#
# ArticlePage et ContentPage s'éditent par leurs écrans snippet, cloisonnés par
# syndicat, rubriques comprises. L'éditeur de pages de Wagtail restait pourtant
# ouvert — par l'arbre des pages, la barre Wagtail du site public, ou un lien
# direct — et proposait les 216 rubriques de huit syndicats mélangées (Arnaud,
# 11/09/2026 : « c'est toujours autant le bordel les catégories »). Rien ne s'y
# cloisonnait. On le referme en renvoyant vers le bon écran, en édition comme
# en création ; les autres types de pages gardent l'éditeur de Wagtail.

_ECRANS_SNIPPET = {
    'articlepage': 'wagtailsnippets_cms_articlepage',
    'contentpage': 'wagtailsnippets_cms_contentpage',
}

# Édition seulement : ces modèles doivent passer par leur écran snippet, mais
# leur CRÉATION reste dans l'arbre des pages (un SectionPage a besoin d'un
# parent, que l'écran « add » des snippets ne sait pas lui donner).
#
# Motif (audit du 17/09/2026) : `SectionPage` porte des champs réservés aux
# superutilisateurs (`custom_domain`, et les trois champs de listes OVH qui
# servent de source d'autorité). Le formulaire du VIEWSET les retire bien —
# `permissionedforms` fait `del self.fields[nom]`. Mais le formulaire de
# l'éditeur de PAGES, lui, a `field_permissions` à None : il se contente de les
# masquer à l'affichage, et un POST forgé sur `/cms/pages/<pk>/edit/` les
# écrivait encore. On renvoie donc vers l'écran qui protège réellement.
_ECRANS_SNIPPET_EDITION_SEULE = {
    'sectionpage': 'wagtailsnippets_cms_sectionpage',
}


@hooks.register('before_edit_page')
def editer_par_l_ecran_snippet(request, page):
    from django.shortcuts import redirect
    from django.urls import reverse
    nom = page.specific_class._meta.model_name
    espace = _ECRANS_SNIPPET.get(nom) or _ECRANS_SNIPPET_EDITION_SEULE.get(nom)
    if espace:
        return redirect(reverse(f'{espace}:edit', args=[page.pk]))


@hooks.register('before_create_page')
def creer_par_l_ecran_snippet(request, parent_page, page_class):
    from django.shortcuts import redirect
    from django.urls import reverse
    espace = _ECRANS_SNIPPET.get(page_class._meta.model_name)
    if espace:
        return redirect(reverse(f'{espace}:add'))


@hooks.register('construct_page_chooser_queryset')
def cloisonner_le_selecteur_de_pages(pages, request):
    """Le sélecteur de pages (liens, épingles) montrait à un rédacteur le
    titre des brouillons des autres syndicats — « Projet de grève chez Onet »
    se lisait dans `/cms/choose-page/search/` (audit du 28/10/2026).

    Un rédacteur y voit ses propres pages, brouillons compris, et ailleurs ce
    que le public voit déjà : pages publiées, hors syndicats fermés. Il peut
    donc toujours faire un lien vers un article de la conf.
    """
    from django.db.models import Q
    from .models import ArticlePage, ContentPage, slugs_des_syndicats_fermes
    from .site_context import _is_global_chef

    if _is_global_chef(request.user):
        return pages
    site = get_current_site(request)
    miens = site.slugs_contenu if site else set()
    fermes = slugs_des_syndicats_fermes() - set(miens)
    contenus = [ArticlePage, ContentPage]

    def pks(slugs):
        return Q(pk__in=[pk for modele in contenus for pk in
                         modele.objects.filter(section_slug__in=slugs)
                         .values_list('pk', flat=True)])

    return pages.filter((Q(live=True) & ~pks(fermes)) | pks(miens))


@hooks.register('after_create_snippet')
@hooks.register('after_edit_snippet')
def prevenir_si_absent_du_diaporama_de_la_conf(request, instance):
    """« Diaporama de la confédération » coché, mais l'article n'y figurera
    pas : les épingles de la fiche de la conf passent devant (décision du
    03/10/2026) et prennent parfois les cinq places. La case était alors
    ignorée sans un mot (audit du 28/10/2026) : on le dit à l'enregistrement.
    """
    from django.contrib import messages
    from content.views import diaporama_de_la_conf

    if not isinstance(instance, ArticlePage) or not instance.featured_on_conf \
            or not instance.live:
        return
    conf = SectionPage.objects.filter(slug='principal').first()
    if conf and instance.pk not in {a.pk for a in diaporama_de_la_conf(conf)}:
        messages.warning(request, (
            f"« {instance.title} » est coché « Diaporama de la confédération », "
            f"mais il n'y apparaîtra pas : les articles épinglés dans la fiche "
            f"de la confédération occupent déjà les {len(diaporama_de_la_conf(conf))} places. "
            f"Retirez une épingle de la fiche pour lui faire de la place."))


# Types que Caddy sert sous /media/ (Caddyfile, @mediaInattendu). Les autres
# formats admis à l'envoi (zip, epub, csv, txt, rtf) y répondent 404 : ils
# restent servis par Django.
DOCUMENTS_SERVIS_PAR_CADDY = frozenset((
    'pdf', 'odt', 'ods', 'odp', 'doc', 'docx', 'xls', 'xlsx', 'ppt', 'pptx',
))


# order=100 : après check_view_restrictions de Wagtail.
@hooks.register('before_serve_document', order=100)
def documents_publics_servis_par_caddy(document, request):
    """Renvoie vers /media/ plutôt que d'occuper un worker pendant l'envoi.

    Huit workers tués en deux jours (30/11 au 02/12/2026), tous en envoyant un
    PDF à un lecteur lent : téléchargement coupé, et un worker sur six pris.
    Jamais pour une collection restreinte : l'adresse directe n'est pas à donner.
    """
    nom = document.file.name
    if (not nom.startswith('documents/')
            or document.file_extension.lower() not in DOCUMENTS_SERVIS_PAR_CADDY
            or document.collection.get_view_restrictions().exists()):
        return None
    return HttpResponseRedirect(document.file.url)
