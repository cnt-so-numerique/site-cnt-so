from django.contrib.auth.models import Group
from django.urls import path
from django.utils.html import format_html
from wagtail import hooks
from wagtail.snippets.models import register_snippet
from wagtail.snippets.views.snippets import (
    SnippetViewSet, SnippetViewSetGroup,
    CreateView as SnippetCreateView, EditView as SnippetEditView,
    IndexView as SnippetIndexView,
)
from django import forms as django_forms
from wagtail.admin.panels import FieldPanel, MultiFieldPanel, FieldRowPanel, InlinePanel

from .models import (
    Author,
    MenuItem,
    Comment,
    ContactMessage,
    FicheSyndicat,
    FormulaireContact,
    Permanence,
    Subscriber,
    Newsletter,
)


from cms.cloisonnement import ViewSetCloisonne
from cms.models import COULEUR_CHARTE


def _scope_by_site(qs, request):
    from cms.site_context import scope_qs
    return scope_qs(qs, request, site_field='site')


class CommentViewSet(ViewSetCloisonne, SnippetViewSet):
    cloisonnement = ('fk', 'article__site')
    model = Comment
    icon = 'comment'
    menu_label = 'Commentaires'
    menu_order = 200
    list_display = ['author_name', 'article', 'status', 'created_at']
    list_filter = ['status']
    search_fields = ['author_name', 'content']
    ordering = ['-created_at']

    panels = [
        FieldPanel('article'),
        FieldPanel('author_name'),
        FieldPanel('author_email'),
        FieldPanel('content'),
        FieldPanel('status'),
        FieldPanel('parent'),
    ]



# ── Messages de contact ───────────────────────────────────────────────────────

class SubscriberViewSet(ViewSetCloisonne, SnippetViewSet):
    cloisonnement = ('fk', 'site')
    model = Subscriber
    icon = 'user'
    menu_label = 'Abonnés'
    menu_order = 300
    list_display = ['email', 'name', 'site', 'is_active', 'subscribed_at']
    list_filter = ['site', 'is_active']
    search_fields = ['email', 'name']
    ordering = ['-subscribed_at']

    panels = [
        FieldPanel('site'),
        FieldPanel('email'),
        FieldPanel('name'),
        FieldPanel('is_active'),
        FieldPanel('confirmed_at'),
    ]

    # Les adhésions inscrivent à la lettre confédérale avec `site=None` : le
    # périmètre par clé étrangère ne les montrait à personne.

    def get_queryset(self, request):
        from cms.site_context import get_current_site
        from content.abonnes import abonnes_de
        current = get_current_site(request)
        return abonnes_de(current) if current else super().get_queryset(request)

    def syndicat_de(self, objet):
        from cms.models import SectionPage
        return (super().syndicat_de(objet) if objet.site_id
                else SectionPage.objects.filter(slug='principal').first())

    def imposer_syndicat(self, instance, request):
        # Une ligne d'adhésion reste `site=None` : le webhook la cherche ainsi,
        # et la rattacher buterait sur celle du formulaire (même adresse).
        if instance.pk and not Subscriber.objects.filter(
                pk=instance.pk, site__isnull=False).exists():
            instance.site = None
            return
        super().imposer_syndicat(instance, request)



# ── Newsletter ────────────────────────────────────────────────────────────────

class NewsletterViewSet(ViewSetCloisonne, SnippetViewSet):
    cloisonnement = ('fk', 'site')
    model = Newsletter
    icon = 'mail'
    menu_label = 'Newsletters'
    menu_order = 310
    list_display = ['title', 'site', 'status', 'created_at', 'sent_at']
    list_filter = ['site', 'status']
    search_fields = ['title']
    ordering = ['-created_at']

    panels = [
        MultiFieldPanel([
            FieldPanel('site'),
            FieldPanel('title'),
            FieldPanel('status'),
        ], heading='Informations'),
        FieldPanel('intro'),
        InlinePanel(
            'rubriques',
            label="Rubrique",
            heading="Le sommaire de la lettre",
            help_text="Une rubrique, puis les articles qu'elle contient. "
                      "Ajoutez autant d'articles que voulu sous une même "
                      "rubrique ; une rubrique laissée vide ne s'affiche pas. "
                      "Les blocs se déplacent par glisser-déposer : leur ordre "
                      "est celui de l'e-mail.",
            panels=[
                FieldPanel('rubrique', classname='nl-rubrique'),
                InlinePanel(
                    'articles',
                    label="Article",
                    heading="Les articles de cette rubrique",
                    panels=[FieldPanel('article', classname='nl-article')],
                ),
            ],
        ),
    ]



# ── Menus ─────────────────────────────────────────────────────────────────────

class _MenuIndexRedirect(SnippetIndexView):
    """Redirige la liste snippet vers la vue arborescente personnalisée."""
    def get(self, request, *args, **kwargs):
        from django.http import HttpResponseRedirect
        return HttpResponseRedirect('/cms/menus/')


def _scoped_menuitem_form(form):
    """Filtre category/article/page par syndicat courant (modèles Wagtail). Rend site obligatoire.
    Pour un rédacteur de syndicat, verrouille le champ site sur SON syndicat."""
    from cms.site_context import get_current_site
    from cms.models import CmsCategory, ArticlePage, ContentPage
    from content.admin_utils import is_chef
    request = getattr(form, 'request', None)
    current = get_current_site(request) if request else None

    creation = form.instance.pk is None
    if 'site' in form.fields:
        form.fields['site'].required = True
        form.fields['site'].empty_label = '— Choisir un syndicat (obligatoire) —'
        # Verrouillé sur le syndicat courant pour un rédacteur, et pour TOUT
        # le monde à la création : les listes de catégories, pages et articles
        # ci-dessous sont filtrées sur ce syndicat-là. Un chef arrivait sur un
        # champ vide et pouvait choisir un autre syndicat que celui de la barre
        # — avec les catégories du premier (Arnaud, 25/09/2026). Pour créer
        # ailleurs, on change de syndicat dans la barre, comme partout.
        if request and current and (creation or not is_chef(request.user)):
            from cms.models import SectionPage
            form.fields['site'].queryset = SectionPage.objects.filter(pk=current.pk)
            form.fields['site'].initial = current.pk
            form.fields['site'].widget = django_forms.HiddenInput()

    # Le bouton « + Menu principal / Pied de page / Secondaire » dit lequel.
    menu_demande = request.GET.get('menu') if request else None
    if creation and 'menu' in form.fields and menu_demande in dict(form.fields['menu'].choices):
        form.fields['menu'].initial = menu_demande

    if 'parent' in form.fields:
        # « Ranger sous » : les entrées du syndicat qui peuvent encore recevoir
        # une sous-entrée (niveaux 1 et 2 ; 1 seul au pied de page, qui n'en
        # affiche que deux), nommées par leur chemin complet.
        from content.models import MenuItem
        site_du_menu = form.instance.site if form.instance.pk else current
        candidats = MenuItem.objects.none()
        if site_du_menu:
            from django.db.models import Case, F, IntegerField, Value, When
            from django.db.models.functions import Coalesce
            # Dans l'ordre où on lit le menu : le principal d'abord, puis
            # chaque entrée suivie de ses sous-entrées.
            candidats = (MenuItem.objects.filter(site=site_du_menu, parent__parent__isnull=True)
                         .exclude(menu='footer', parent__isnull=False)
                         .select_related('parent')
                         .order_by(Case(When(menu='main', then=Value(0)), default=Value(1),
                                        output_field=IntegerField()),
                                   Coalesce('parent__order', 'order'),
                                   Coalesce('parent_id', 'id'),
                                   F('parent_id').asc(nulls_first=True),
                                   'order'))
            if form.instance.pk:
                candidats = candidats.exclude(pk=form.instance.pk)
        form.fields['parent'].queryset = candidats
        form.fields['parent'].empty_label = '— Premier niveau du menu —'

        def chemin(entree):
            # Sans le nom du menu : la liste ne montre que le menu choisi.
            return entree.title if not entree.parent else f'{entree.parent.title} › {entree.title}'
        form.fields['parent'].label_from_instance = chemin

    if not current:
        return form
    section = current.slug
    if 'category' in form.fields:
        form.fields['category'].queryset = CmsCategory.objects.filter(
            section_slug=section).order_by('name')
    if 'article' in form.fields:
        form.fields['article'].queryset = ArticlePage.objects.live().filter(
            section_slug=section).order_by('title')
    if 'page' in form.fields:
        form.fields['page'].queryset = ContentPage.objects.live().filter(
            section_slug=section).order_by('title')
    return form


@hooks.register('insert_editor_js')
def menuitem_search_js():
    from django.utils.safestring import mark_safe
    return mark_safe("""
    <script>
    document.addEventListener('DOMContentLoaded', function() {

        /* ── Recherche dans les selects category/article/page ── */
        ['id_category', 'id_article', 'id_page'].forEach(function(selId) {
            var sel = document.getElementById(selId);
            if (!sel) return;
            var labels = {'id_category': 'catégorie', 'id_article': 'article', 'id_page': 'page'};
            var inp = document.createElement('input');
            inp.type = 'text';
            inp.placeholder = '🔍 Rechercher une ' + (labels[selId] || '') + '…';
            inp.autocomplete = 'off';
            inp.style.cssText = 'width:100%;padding:.45rem .6rem;margin-bottom:.4rem;'
                + 'border:1px solid #ccc;border-radius:4px;font-size:.9rem;box-sizing:border-box;display:block;';
            inp.addEventListener('input', function() {
                var q = this.value.toLowerCase();
                Array.from(sel.options).forEach(function(o) {
                    o.hidden = !!o.value && !o.text.toLowerCase().includes(q);
                });
            });
            sel.parentNode.insertBefore(inp, sel);
        });

        /* ── Affichage conditionnel selon link_type ── */
        var lt = document.getElementById('id_link_type');
        if (!lt) return;

        var map = {
            'url':      '.js-lt-url',
            'article':  '.js-lt-article',
            'page':     '.js-lt-page',
            'category': '.js-lt-category',
            'site':     '.js-lt-site',
        };

        function refreshLinkType() {
            document.querySelectorAll('.js-lt-group').forEach(function(el) {
                el.style.display = 'none';
            });
            var sel = map[lt.value];
            if (sel) {
                document.querySelectorAll(sel).forEach(function(el) {
                    el.style.display = '';
                });
            }
        }

        lt.addEventListener('change', refreshLinkType);
        refreshLinkType();

        /* ── « Ranger sous » ne propose que les entrées du menu choisi ── */
        var menu = document.getElementById('id_menu');
        var rangement = document.getElementById('id_parent');
        function filtrerRangement() {
            if (!menu || !rangement) return;
            Array.from(rangement.options).forEach(function(o) {
                if (!o.value) return;                       // « Premier niveau »
                var dansCeMenu = o.dataset.menu === menu.value;
                o.hidden = !dansCeMenu;
                o.disabled = !dansCeMenu;
                if (!dansCeMenu && o.selected) rangement.value = '';
            });
        }
        if (menu && rangement) {
            menu.addEventListener('change', filtrerRangement);
            filtrerRangement();
        }
    });
    </script>
    """);


class _MenuItemEditView(SnippetEditView):
    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        form.request = self.request
        return _scoped_menuitem_form(form)

    def form_valid(self, form):
        _enforce_menuitem_site(self.request, form)
        return super().form_valid(form)


def _enforce_menuitem_site(request, form):
    """Estampille le syndicat du rédacteur à la création.

    Uniquement à la création : appliqué aussi à l'édition, il réaffectait au
    rédacteur l'entrée de menu d'un autre syndicat qu'il aurait ouverte par son
    URL — un vol pur et simple. Le cloisonnement des écrans rend désormais cette
    ouverture impossible, mais la règle reste fausse et doit l'être moins.
    """
    from cms.site_context import get_current_site
    if form.instance.pk:
        return
    # À la création, pour tout le monde (chefs compris) : le syndicat de la
    # barre, celui dont le formulaire a proposé les catégories et les pages.
    current = get_current_site(request)
    if current:
        form.instance.site = current


class _ChoixRangement(django_forms.Select):
    """« Ranger sous » : chaque choix porte le menu de son entrée
    (`data-menu`), pour que la liste suive le menu choisi au-dessus."""

    def create_option(self, name, value, label, selected, index, subindex=None, attrs=None):
        option = super().create_option(name, value, label, selected, index, subindex, attrs)
        entree = getattr(value, 'instance', None)
        if entree is not None:
            option['attrs']['data-menu'] = entree.menu
        return option


class _MenuItemCreateView(SnippetCreateView):
    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        form.request = self.request
        return _scoped_menuitem_form(form)

    def form_valid(self, form):
        _enforce_menuitem_site(self.request, form)
        return super().form_valid(form)


class MenuItemViewSet(ViewSetCloisonne, SnippetViewSet):
    cloisonnement = ('fk', 'site')
    model = MenuItem
    icon = 'list-ul'
    menu_label = 'Menus'
    menu_order = 400
    index_view_class = _MenuIndexRedirect
    edit_view_class = _MenuItemEditView
    add_view_class = _MenuItemCreateView
    list_display = ['title', 'menu', 'site', 'link_type', 'order', 'is_active']
    list_filter = ['site', 'menu']
    search_fields = ['title']
    ordering = ['menu', 'order']

    panels = [
        FieldRowPanel([
            FieldPanel('site'),
            FieldPanel('menu'),
        ]),
        FieldPanel('title'),
        FieldPanel('parent', widget=_ChoixRangement),
        FieldPanel('link_type'),
        # Champs conditionnels — affichés/cachés par JS selon link_type
        FieldPanel('url',         classname='js-lt-group js-lt-url'),
        FieldPanel('article',     widget=django_forms.Select, classname='js-lt-group js-lt-article'),
        FieldPanel('page',        widget=django_forms.Select, classname='js-lt-group js-lt-page'),
        FieldPanel('category',    widget=django_forms.Select, classname='js-lt-group js-lt-category'),
        FieldPanel('target_site', classname='js-lt-group js-lt-site'),
        FieldRowPanel([
            FieldPanel('is_active'),
            FieldPanel('opens_new_tab'),
        ]),
    ]



# ── Auteurs ───────────────────────────────────────────────────────────────────

class AuthorViewSet(ViewSetCloisonne, SnippetViewSet):
    cloisonnement = ('fk', 'site')
    model = Author
    icon = 'user'
    menu_label = 'Auteurs'
    menu_order = 500
    list_display = ['display_name', 'username', 'site', 'email']
    list_filter = ['site']
    search_fields = ['username', 'display_name', 'email']

    panels = [
        FieldPanel('user'),
        FieldPanel('site'),
        FieldPanel('username'),
        FieldPanel('display_name'),
        FieldPanel('first_name'),
        FieldPanel('last_name'),
        FieldPanel('email'),
    ]



# ── Groupes de menus ─────────────────────────────────────────────────────────

class _ContactListRedirect(SnippetIndexView):
    def get(self, request, *args, **kwargs):
        from django.http import HttpResponseRedirect
        return HttpResponseRedirect('/cms/contact/')


class _ContactConfigRedirect(SnippetIndexView):
    def get(self, request, *args, **kwargs):
        from django.http import HttpResponseRedirect
        return HttpResponseRedirect('/cms/contact-config/')


class ContactMessagesViewSet(ViewSetCloisonne, SnippetViewSet):
    cloisonnement = ('fk', 'site')
    model = ContactMessage
    icon = 'mail'
    menu_label = 'Messages reçus'
    menu_order = 100
    index_view_class = _ContactListRedirect



class ContactConfigViewSet(ViewSetCloisonne, SnippetViewSet):
    cloisonnement = ('fk', 'site')
    model = FormulaireContact
    icon = 'cog'
    menu_label = 'Config formulaire'
    menu_order = 110
    index_view_class = _ContactConfigRedirect



class PermanenceViewSet(ViewSetCloisonne, SnippetViewSet):
    """Les permanences juridiques, en fiches à remplir.

    Elles étaient écrites en HTML brut dans le corps de la page : ajouter une
    ville demandait de recopier des balises. Chaque syndicat gère désormais la
    sienne depuis /cms/, sans toucher au code.
    """
    cloisonnement = ('fk', 'site')
    model = Permanence
    icon = 'home'
    menu_label = 'Permanences juridiques'
    menu_order = 120
    list_display = ['ville', 'site', 'horaires', 'order', 'is_active']
    list_filter = ['site', 'is_active']
    search_fields = ['ville', 'adresse', 'email']
    ordering = ['order', 'ville']

    panels = [
        FieldRowPanel([
            FieldPanel('site'),
            FieldPanel('ville'),
        ]),
        FieldPanel('adresse'),
        FieldPanel('horaires'),
        FieldRowPanel([
            FieldPanel('telephone'),
            FieldPanel('telephone_secondaire'),
        ]),
        FieldPanel('email'),
        MultiFieldPanel([
            FieldPanel('lien'),
            FieldPanel('libelle_lien'),
        ], heading='Bouton (facultatif)'),
        FieldRowPanel([
            FieldPanel('order'),
            FieldPanel('is_active'),
        ]),
    ]


class ContactGroup(SnippetViewSetGroup):
    menu_label = 'Contact'
    menu_icon = 'form'
    menu_order = 250
    items = (ContactMessagesViewSet, ContactConfigViewSet, PermanenceViewSet)


class ModerationsGroup(SnippetViewSetGroup):
    menu_label = 'Modération'
    menu_icon = 'warning'
    menu_order = 200
    items = (CommentViewSet,)


class NewsletterGroup(SnippetViewSetGroup):
    menu_label = 'Newsletter'
    menu_icon = 'mail'
    menu_order = 300
    items = (NewsletterViewSet, SubscriberViewSet)


class FicheSyndicatViewSet(ViewSetCloisonne, SnippetViewSet):
    """Les cartes de la page « Nos syndicats et structures ».

    Elles étaient écrites en HTML brut dans le corps de la page, feuille de
    style comprise. Ajouter un champ de syndicalisation se fait désormais
    depuis /cms/, en remplissant une fiche.
    """
    cloisonnement = ('fk', 'site')
    model = FicheSyndicat
    icon = 'group'
    menu_label = 'Fiches syndicats'
    menu_order = 410
    list_display = ['titre', 'site', 'categorie', 'site_cible', 'order', 'is_active']
    list_filter = ['site', 'is_active']
    search_fields = ['titre', 'description']
    ordering = ['order', 'titre']

    panels = [
        FieldRowPanel([
            FieldPanel('site'),
            FieldPanel('titre'),
        ]),
        FieldPanel('description'),
        FieldPanel('image'),
        MultiFieldPanel([
            FieldPanel('categorie'),
            FieldPanel('site_cible'),
            FieldPanel('url'),
        ], heading="Où mène la carte (remplissez-en une seule)"),
        FieldRowPanel([
            FieldPanel('order'),
            FieldPanel('is_active'),
        ]),
    ]


class NavigationGroup(SnippetViewSetGroup):
    menu_label = 'Navigation'
    menu_icon = 'list-ul'
    menu_order = 400
    items = (MenuItemViewSet, FicheSyndicatViewSet)


class AdministrationGroup(SnippetViewSetGroup):
    menu_label = 'Administration'
    menu_icon = 'cog'
    menu_order = 600
    items = (AuthorViewSet,)


register_snippet(ModerationsGroup)
register_snippet(ContactGroup)
register_snippet(NewsletterGroup)
register_snippet(NavigationGroup)  # URLs add/edit nécessaires pour /cms/menus/
register_snippet(AdministrationGroup)


# ── Masque les menus Wagtail non utilisés ─────────────────────────────────────

@hooks.register('construct_main_menu')
def hide_unused_wagtail_menus(request, menu_items):
    # 'explorer' (arbre de pages) masqué : les articles/pages se gèrent via
    # les snippets. Images et Documents sont visibles depuis les médias
    # cloisonnés par syndicat (lot 7) : Wagtail ne les montre de toute façon
    # qu'aux utilisateurs ayant des permissions de collection.
    hidden = {'explorer'}
    from content.admin_utils import is_chef
    if not is_chef(request.user):
        # Rédacteurs débutants : on épure — les rapports Wagtail ne leur servent pas
        hidden |= {'reports'}
    menu_items[:] = [item for item in menu_items if item.name not in hidden]


# ── URLs admin supplémentaires (newsletter, contact) ─────────────────────────

@hooks.register('register_admin_urls')
def register_content_admin_urls():
    from content.newsletter_views import (
        NewsletterDebloquerView, NewsletterSendView, SubscriberExportView,
    )
    from content.contact_cms_views import (
        ContactSubmissionListView, ContactSubmissionDetailView,
        FormulaireContactConfigView, ChampContactCreateView, ChampContactDeleteView,
    )
    return [
        path('newsletter/<int:pk>/envoyer/', NewsletterSendView.as_view(), name='newsletter_send'),
        path('newsletter/<int:pk>/debloquer/', NewsletterDebloquerView.as_view(), name='newsletter_debloquer'),
        path('abonnes/export/', SubscriberExportView.as_view(), name='subscriber_export'),
        path('contact/', ContactSubmissionListView.as_view(), name='contact_list'),
        path('contact/<int:pk>/', ContactSubmissionDetailView.as_view(), name='contact_detail'),
        path('contact-config/', FormulaireContactConfigView.as_view(), name='contact_config'),
        path('contact-config/champ/ajouter/', ChampContactCreateView.as_view(), name='contact_champ_create'),
        path('contact-config/champ/<int:pk>/supprimer/', ChampContactDeleteView.as_view(), name='contact_champ_delete'),
    ]


# ── Bouton "Envoyer" sur la page d'édition d'une Newsletter ──────────────────

@hooks.register('register_snippet_action_menu_item')
def add_newsletter_send_button(model, **kwargs):
    from content.models import Newsletter as NewsletterModel
    if model is not NewsletterModel:
        return

    from wagtail.snippets.action_menu import ActionMenuItem

    class SendNewsletterMenuItem(ActionMenuItem):
        label = 'Envoyer la newsletter'
        name = 'send-newsletter'
        icon_name = 'mail'

        def get_url(self, context):
            instance = context.get('instance')
            if instance and instance.pk and instance.status == 'draft':
                return f'/cms/newsletter/{instance.pk}/envoyer/'
            return None

        def is_shown(self, context):
            # Un bouton ne doit pas ouvrir une porte que la vue refermera :
            # l'envoi est réservé aux rédacteurs en chef depuis le 12/09/2026.
            # Sans ce filtre, un rédacteur verrait « Envoyer la newsletter »
            # puis serait renvoyé au tableau de bord sans explication.
            from content.admin_utils import is_chef
            request = context.get('request')
            if request is None or not is_chef(request.user):
                return False
            instance = context.get('instance')
            return instance and instance.pk and instance.status == 'draft'

    return SendNewsletterMenuItem(order=100)


@hooks.register('register_snippet_action_menu_item')
def add_newsletter_debloquer_button(model, **kwargs):
    """Seule porte de sortie d'une lettre coincée « en cours d'envoi »."""
    from content.models import Newsletter as NewsletterModel
    if model is not NewsletterModel:
        return

    from wagtail.snippets.action_menu import ActionMenuItem

    class DebloquerNewsletterMenuItem(ActionMenuItem):
        label = "Débloquer l'envoi"
        name = 'debloquer-newsletter'
        icon_name = 'warning'

        def get_url(self, context):
            instance = context.get('instance')
            return f'/cms/newsletter/{instance.pk}/debloquer/'

        def is_shown(self, context):
            from content.admin_utils import is_chef
            request = context.get('request')
            instance = context.get('instance')
            return bool(request is not None and is_chef(request.user)
                        and instance and instance.pk and instance.status == 'sending')

    return DebloquerNewsletterMenuItem(order=101)


@hooks.register('insert_global_admin_css')
def insert_sommaire_newsletter_css():
    """Rendre lisible le sommaire d'une newsletter.

    Arnaud, 18/08/2026 : « c'est bien le choix des rubriques, mais comment je
    fais pour choisir les articles que je mets dedans ? » — il a fini par
    trouver, ce qui est le symptôme : les trois champs d'un bloc avaient le
    même poids, et le geste central, choisir l'article, se lisait comme un
    lien secondaire coincé entre deux réglages.

    La rubrique passe en tête et sert d'intitulé au bloc ; le choix de
    l'article prend la taille de ce qu'il est.
    """
    return format_html('''<style>
        /* La rubrique : un bandeau qui coiffe le bloc. */
        .nl-rubrique select {{
            font-size: 1.05rem;
            font-weight: 700;
            padding: .55rem .8rem;
        }}
        /* Le choix de l'article : le geste principal. */
        .nl-article {{
            border-left: 4px solid {rouge};
            padding-left: 1rem;
            margin-top: .4rem;
        }}
        .nl-article label,
        .nl-article .w-field__label {{
            font-size: 1.05rem;
            font-weight: 700;
        }}
        .nl-article .chooser__title,
        .nl-article .chooser__choice {{
            font-size: 1.15rem;
            font-weight: 700;
        }}
        .nl-article button.chooser__choose-button,
        .nl-article .chooser__chosen button,
        .nl-article a.action-choose {{
            font-size: 1rem;
            font-weight: 700;
            padding: .6rem 1.1rem;
        }}
    </style>''', rouge=COULEUR_CHARTE)
