import re

import logging
from django import forms
from django.db import models
from cms.widgets import OVHMailingListWidget
from django.utils.text import slugify

from modelcluster.contrib.taggit import ClusterTaggableManager
from modelcluster.fields import ParentalKey, ParentalManyToManyField
from taggit.models import TaggedItemBase

from wagtail import blocks
from wagtail.contrib.typed_table_block.blocks import TypedTableBlock
from wagtail.admin.panels import (
    FieldPanel, FieldRowPanel, InlinePanel, MultiFieldPanel, ObjectList,
    PageChooserPanel, TabbedInterface,
)
from wagtail.documents.blocks import DocumentChooserBlock
from wagtail.embeds.blocks import EmbedBlock
from wagtail.fields import StreamField
from wagtail.images.blocks import ImageChooserBlock
from wagtail.models import Orderable, Page, PageManager
from wagtail.query import PageQuerySet
from wagtail.search import index
from wagtail.snippets.models import register_snippet
from wagtail.admin.forms import WagtailAdminPageForm

logger = logging.getLogger(__name__)


def url_site_principal(url):
    """Rend absolue une URL du site confédéral.

    Une URL relative n'est juste que si elle est rendue sur le site principal.
    Or son contenu s'affiche aussi sur les domaines de fédération : un article
    confédéral mis au carrousel de STUCS, ou l'étiquette d'une catégorie
    confédérale portée par un article de sous-site (31 articles en production).
    Le navigateur résolvait alors `/article/x/` contre `stucs.cnt-so.org` — un
    404. Sept liens morts relevés au crawl du 05/08/2026.

    Les sections à domaine émettent déjà des URLs absolues (`section_base_url`) :
    on applique au principal la règle qui vaut pour toutes les autres — l'adresse
    d'un contenu porte l'hôte de sa section, quel que soit l'endroit du rendu.
    """
    from django.conf import settings
    base = getattr(settings, 'MAIN_SITE_BASE_URL', '')
    return f'{base}{url}' if base and url.startswith('/') else url


def section_base_url(section_slug):
    """Préfixe absolu (https://domaine) de la section si elle a un domaine
    autonome, '' sinon (les URLs restent relatives). Mis en cache 60 s —
    appelé pour chaque lien d'article dans les listes."""
    if not section_slug or section_slug == 'principal':
        return ''
    from django.core.cache import cache
    key = f'section-base-url:{section_slug}'
    val = cache.get(key)
    if val is None:
        # Un syndicat dépublié n'a plus de domaine en service : voir `base_url`.
        section = SectionPage.objects.filter(
            models.Q(legacy_site_slug=section_slug) | models.Q(slug=section_slug),
            live=True,
        ).only('custom_domain').first()
        val = f'https://{section.custom_domain}' if section and section.custom_domain else ''
        cache.set(key, val, 60)
    return val


# ── Taxonomie ─────────────────────────────────────────────────────────────────

#: Une catégorie « Non classé » n'informe personne : elle dit seulement que le
#: classement n'a pas été fait. WordPress en collait une par site — la prod en
#: comptait six, portant 45 articles publiés, jusque dans les cartes de la
#: newsletter. On refuse donc qu'elle revienne, par quelque chemin que ce soit :
#: l'import WordPress la saute déjà, mais un réimport des catégories est prévu
#: au lancement et rien n'empêchait un autre script de la recréer.
NOMS_DE_CATEGORIE_INTERDITS = {
    'nonclasse', 'nonclassee', 'uncategorized', 'sanscategorie',
}


def _cle_de_nom(valeur):
    """Nom comparable : sans casse, accents, espaces ni ponctuation."""
    import unicodedata
    valeur = unicodedata.normalize('NFD', (valeur or '').lower())
    return ''.join(c for c in valeur
                   if unicodedata.category(c) != 'Mn' and c.isalnum())


#: Catégories de la conf dont l'adresse a changé : ancien slug → nouveau. Lu
#: par la page de catégorie et son flux, qui redirigent en 301. Dans le code
#: plutôt qu'en redirection Wagtail : celle-ci n'agit que sur un 404, et la
#: vue renvoie un slug inconnu vers le syndicat homonyme avant d'en arriver là.
CATEGORIES_CONF_RENOMMEES = {
    'actions': 'actions-et-actualites',  # 05/10/2026
    # Nom d'avant le 16/08/2026 : sans cette ligne, l'adresse partait chez le
    # syndicat du 13, qui a une rubrique de ce nom (audit du 28/10/2026).
    'actualites-luttes': 'actions-et-actualites',
}


class CmsCategory(models.Model):
    """Catégorie d'article — snippet Wagtail, pas une Page."""
    name = models.CharField(max_length=200)
    slug = models.SlugField(
        max_length=200, blank=True,
        verbose_name="Adresse",
        help_text="La fin de l'adresse de la page de la catégorie. Laissez vide : "
                  "elle est fabriquée à partir du nom. Pas d'adresse web ici — pour "
                  "mettre la catégorie dans un menu, choisissez « Catégorie du "
                  "site » dans le menu.",
    )
    section_slug = models.SlugField(
        max_length=100, blank=True, default='principal',
        help_text="Slug de la SectionPage à laquelle cette catégorie appartient"
    )
    description = models.TextField(blank=True)
    parent = models.ForeignKey(
        'self', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='children'
    )
    legacy_id = models.IntegerField(null=True, blank=True, db_index=True,
                                    help_text="ID content.Category d'origine")

    panels = [
        FieldPanel('name'),
        FieldPanel('slug'),
        FieldPanel('section_slug'),
        FieldPanel('description'),
        FieldPanel('parent'),
    ]

    class Meta:
        verbose_name = "Catégorie"
        verbose_name_plural = "Catégories"
        unique_together = [['section_slug', 'slug']]
        ordering = ['name']

    def __str__(self):
        """Nom précédé de son parent quand il y en a un.

        L'import WordPress a conservé la hiérarchie dans `parent`, mais pas
        dans le nom : le 13 a sept catégories « Revendiquons ! », six « Vos
        droits » et cinq « Actualités - luttes », chacune sous un secteur
        différent et portant ses propres articles. La liste à cocher du
        formulaire d'article n'affichait que le nom — vingt lignes
        indiscernables pour quatre libellés, où un rédacteur ne pouvait que
        se tromper de rubrique (signalé par Arnaud le 05/08/2026).

        Les gabarits publics utilisent `.name`, jamais `str()` : le préfixe
        reste confiné au back-office.
        """
        if self.parent_id and self.parent.name != self.name:
            return f'{self.parent.name} › {self.name}'
        return self.name

    @staticmethod
    def dun_syndicat_publie(slug):
        """La catégorie d'un AUTRE syndicat portant ce slug, la mieux fournie.

        Sert le repli des adresses confédérales `/categorie/<slug>/` : la
        confédération servait n'importe quelle catégorie homonyme, d'où qu'elle
        vienne — **1562 des 2618 requêtes de catégorie** relevées dans les
        journaux de production, soit 60 %, rendaient le contenu d'un autre
        syndicat sous l'identité de la conf (Arnaud, 31/08/2026 : « ça n'a pas
        de sens »).

        Trois garde-fous :
          - `live=True` sur le syndicat : rediriger vers un site dépublié
            mènerait à un 404 ;
          - le mieux fourni d'abord — sept slugs sont portés par deux syndicats
            (« actualites-luttes » l'est par le 13 et par l'Éducation), et le
            `.first()` sans tri rendait un résultat au hasard de la base ;
          - `section_slug` en second critère, pour que le choix reste le même
            d'une requête à l'autre.
        """
        from django.db.models import Count
        from django.db.models import Q as _Q
        publies = set()
        for section in SectionPage.objects.filter(live=True):
            publies.update(section.slugs_contenu)
        conf = SectionPage.objects.filter(slug='principal').first()
        slugs_conf = set(conf.slugs_contenu) if conf else {'principal'}
        return (CmsCategory.objects
                .filter(slug=slug, section_slug__in=publies - slugs_conf)
                .annotate(nb=Count('articles', filter=_Q(articles__live=True)))
                .order_by('-nb', 'section_slug')
                .first())

    def get_absolute_url(self):
        from django.urls import reverse, NoReverseMatch
        try:
            if self.section_slug and self.section_slug != 'principal':
                base = section_base_url(self.section_slug)
                if base:
                    return f'{base}/categorie/{self.slug}/'
                return reverse('content:site_category_detail',
                               kwargs={'site_slug': self.section_slug, 'slug': self.slug})
            return url_site_principal(
                reverse('content:category_detail', kwargs={'slug': self.slug}))
        except NoReverseMatch:
            return '/'

    def _refuser_le_fourre_tout(self):
        """Interdit « Non classé » et ses variantes, sur le nom comme sur le slug."""
        from django.core.exceptions import ValidationError
        for champ, valeur in (('name', self.name), ('slug', self.slug)):
            if _cle_de_nom(valeur) in NOMS_DE_CATEGORIE_INTERDITS:
                raise ValidationError({champ: (
                    "« Non classé » n'est pas une catégorie : elle dit seulement "
                    "que le classement reste à faire, et l'article s'affiche "
                    "ainsi étiqueté sur le site comme dans la newsletter. "
                    "Choisissez la rubrique qui convient, ou laissez l'article "
                    "sans catégorie."
                )})

    def _refuser_une_adresse_web(self):
        """Une adresse web collée dans le champ.

        Le formulaire de Wagtail nettoie la saisie avant l'envoi : collée,
        « https://educ.cnt-so.org/categorie/plateforme-cntso » devenait le
        slug `httpseduccnt-soorgcategorieplateforme-cntso`, que Django accepte
        (Éducation, 24/09/2026 — deux catégories créées ainsi).
        """
        if (self.slug or '').startswith('http'):
            from django.core.exceptions import ValidationError
            raise ValidationError({'slug': (
                "On dirait une adresse web collée. Écrivez quelques mots "
                "(« plateforme-cntso »), ou laissez le champ vide : il sera "
                "fabriqué à partir du nom.")})

    def clean(self):
        # Rempli AVANT les contrôles, pour que l'unicité par syndicat porte
        # sur l'adresse réellement enregistrée.
        if not self.slug:
            self.slug = slugify(self.name)
        super().clean()
        self._refuser_une_adresse_web()
        self._refuser_le_fourre_tout()

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.name)
        # Validé jusque dans `save()`, et pas seulement dans les formulaires :
        # les catégories arrivent surtout par des scripts d'import, qui
        # n'appellent jamais `full_clean()`.
        self._refuser_le_fourre_tout()
        super().save(*args, **kwargs)


class CmsArticleTag(TaggedItemBase):
    """Table de liaison taggit pour ArticlePage."""
    content_object = ParentalKey(
        'cms.ArticlePage',
        related_name='tagged_items',
        on_delete=models.CASCADE,
    )


# ── Blocs StreamField ─────────────────────────────────────────────────────────

RICHTEXT_FEATURES = [
    # 'underline' retiré le 15/08/2026 : Draftail ne connaît pas cette
    # fonctionnalité sous ce nom, le bouton n'existait donc pas dans la barre
    # d'outils et chaque rendu du formulaire émettait un RuntimeWarning. Le
    # souligné se confond de toute façon avec un lien à l'écran.
    'bold', 'italic', 'strikethrough',
    'h2', 'h3', 'h4', 'h5',
    'ol', 'ul',
    'link',
    'blockquote',
    'hr',
]


COULEUR_CHARTE = '#E81C24'

# Libellé de repli du bouton d'adhésion : vidé par mégarde, le bouton doit
# rester cliquable — c'est le seul chemin vers le formulaire d'adhésion.
REJOINDRE_BOUTON_DEFAUT = 'Adhérer maintenant'
REJOINDRE_QUESTION_TITRE_DEFAUT = "Une question avant d'adhérer ?"

# Largeurs proposées, en pourcentage de la colonne de texte. Des paliers
# plutôt qu'un curseur libre : une image à 37 % ne veut rien dire de plus
# qu'une image à 33 %, et les paliers restent alignés d'un article à l'autre.
CHOIX_LARGEUR = [
    ('25', 'Un quart'),
    ('33', 'Un tiers'),
    ('50', 'Une moitié'),
    ('66', 'Deux tiers'),
    ('75', 'Trois quarts'),
    ('100', 'Toute la largeur'),
]

#: Les mêmes, en boutons : une rangée de six tient sur une ligne.
LARGEUR_COURTE = {'25': '¼', '33': '⅓', '50': '½', '66': '⅔', '75': '¾',
                  '100': 'Tout'}


def extrait_depuis_corps(body, longueur=220):
    """Premier texte lisible d'un corps StreamField, coupé au mot.

    1677 articles sur 1785 n'avaient pas d'extrait (audit du 15/08/2026). Il
    sert les cartes des listes, les métadonnées de référencement et le corps
    des newsletters : sans lui, une carte s'affiche sans un mot de
    présentation.

    On lit aussi les blocs `html` : 1060 articles sur 1709 n'ont que ça, hérité
    de l'import WordPress. Ne regarder que le texte riche laisserait sans
    extrait la majorité de ceux qui en ont besoin.
    """
    from django.utils.html import strip_tags
    import html as _html
    import re

    for bloc in body or []:
        if bloc.block_type not in ('rich_text', 'html'):
            continue
        texte = _html.unescape(strip_tags(str(bloc.value))).strip()
        texte = re.sub(r'\s+', ' ', texte)
        if len(texte) < 20:
            continue          # titre isolé, légende, ligne vide : on continue
        if len(texte) <= longueur:
            return texte
        coupe = texte[:longueur].rsplit(' ', 1)[0]
        return f'{coupe}…'
    return ''


def _luminance(couleur):
    """Luminance relative WCAG d'un « #RRGGBB », entre 0 et 1."""
    couleur = (couleur or COULEUR_CHARTE).lstrip('#')
    if len(couleur) != 6:
        return 0.0
    try:
        canaux = [int(couleur[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    except ValueError:
        return 0.0
    lin = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
           for c in canaux]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def texte_lisible_sur(couleur):
    """« #ffffff » ou « #000000 », celui qui se lit sur `couleur`.

    Les rédacteurs choisissent librement leurs couleurs (décision d'Arnaud du
    15/08/2026, contre mon avis de les verrouiller). Laisser aussi le choix de
    la couleur du texte produirait tôt ou tard du blanc sur jaune. On la déduit
    donc du contraste réel — aucun choix n'est retiré au rédacteur.

    **Blanc dès qu'il atteint le seuil AA (4,5), noir sinon.** La règle du
    contraste maximal — celle qu'on trouve partout — donnerait du NOIR sur le
    rouge de la charte : `#E81C24` est à 4,62 en noir contre 4,54 en blanc.
    Les deux passent AA, l'écart est de 1,8 %, mais tous les boutons du site
    sont blancs sur rouge depuis toujours. Entre deux valeurs conformes, on
    suit l'identité du site.

    La règle tient sur les cas qui piègent : gris moyen `#7F7F7F` → noir (le
    blanc n'y est qu'à 3,95), jaune `#FFD400` → noir, marine `#1A2E5A` → blanc.
    """
    return '#ffffff' if (1.05 / (_luminance(couleur) + 0.05)) >= 4.5 else '#000000'


class CouleurBlock(blocks.FieldBlock):
    """Sélecteur de couleur natif du navigateur."""

    def __init__(self, default=COULEUR_CHARTE, required=True, help_text=None, **kwargs):
        from django.core.validators import RegexValidator
        self.field = forms.CharField(
            required=required,
            help_text=help_text,
            max_length=7,
            validators=[RegexValidator(
                r'^#[0-9A-Fa-f]{6}$',
                "Indiquez une couleur au format #RRGGBB.")],
            widget=forms.TextInput(attrs={'type': 'color'}),
        )
        super().__init__(default=default, **kwargs)


class ImageBlock(blocks.StructBlock):
    """Une image dans l'article : où elle se place, et quelle place elle prend.

    Ergonomie revue le 03/10/2026 (Arnaud : « t'as moyen de revoir
    l'ergonomie de cette partie ? »). Deux listes déroulantes empilées
    cachaient leurs choix derrière un clic, et se contredisaient : la position
    « Pleine largeur » et la largeur « Toute la largeur » faisaient la même
    chose, d'où une aide « Sans effet en pleine largeur ». La position se
    choisit maintenant sur trois vignettes dessinées, la largeur sur une
    rangée de boutons (`insert_ecran_redaction_css`), et la position
    « Pleine largeur » n'existe plus : c'est « Tout ».
    """

    image = ImageChooserBlock(label="Image")
    alignment = blocks.ChoiceBlock(
        choices=[
            ('left', 'Texte à droite'),
            ('center', 'Centrée'),
            ('right', 'Texte à gauche'),
        ],
        default='center',
        label="Position",
        widget=forms.RadioSelect,
        form_classname='cnt-image-position',
    )
    # Ajouté le 15/08/2026 : l'alignement gauche/droite ne servait à rien sans
    # pouvoir régler la taille — une photo de 2000 px poussée à droite occupait
    # la moitié de l'écran quoi qu'il arrive. Les articles déjà écrits n'ont
    # pas la clé : StructBlock retombe alors sur ce défaut.
    largeur = blocks.ChoiceBlock(
        choices=[(cle, LARGEUR_COURTE[cle]) for cle, _ in CHOIX_LARGEUR],
        default='50',
        label="Largeur",
        widget=forms.RadioSelect,
        form_classname='cnt-image-largeur',
    )
    caption = blocks.CharBlock(required=False, label="Légende (facultatif)")

    class Meta:
        icon = 'image'
        label = "Image"
        template = 'cms/blocks/image_block.html'
        form_classname = 'cnt-bloc-image'

    @staticmethod
    def _moderniser(valeur):
        """L'ancienne position « Pleine largeur » devient « Centrée, Tout ».

        À la lecture plutôt que par une migration de données : les brouillons
        et les révisions gardent l'ancienne valeur, et le bouton radio, qui
        n'a plus ce choix, refuserait alors d'enregistrer.
        """
        if isinstance(valeur, dict) and valeur.get('alignment') == 'full':
            valeur = {**valeur, 'alignment': 'center', 'largeur': '100'}
        return valeur

    def to_python(self, value):
        return super().to_python(self._moderniser(value))

    def bulk_to_python(self, values):
        return super().bulk_to_python([self._moderniser(v) for v in values])


class DuoBlock(blocks.StructBlock):
    """Média et texte côte à côte, solidaires.

    Différent de l'image flottante, qu'on garde : ici les deux colonnes
    restent alignées en haut et le texte ne repasse jamais sous le média.
    """

    media_position = blocks.ChoiceBlock(
        choices=[('left', 'À gauche'), ('right', 'À droite')],
        default='right',
        label="Média",
    )
    repartition = blocks.ChoiceBlock(
        choices=[
            ('50', 'Moitié / moitié'),
            ('33', 'Média étroit (un tiers)'),
            ('66', 'Média large (deux tiers)'),
        ],
        default='50',
        label="Répartition",
    )
    image = ImageChooserBlock(required=False, label="Image")
    video = EmbedBlock(required=False, label="Vidéo (à la place de l'image)")
    caption = blocks.CharBlock(required=False, label="Légende du média")
    texte = blocks.RichTextBlock(features=RICHTEXT_FEATURES, label="Texte")

    def clean(self, value):
        from django.core.exceptions import ValidationError
        from wagtail.blocks.struct_block import StructBlockValidationError
        value = super().clean(value)
        if not value.get('image') and not value.get('video'):
            raise StructBlockValidationError(block_errors={
                'image': ValidationError(
                    "Choisissez une image, ou collez l'adresse d'une vidéo.")})
        return value

    class Meta:
        icon = 'form'
        label = "Texte et média côte à côte"
        template = 'cms/blocks/duo_block.html'


class EncadreBlock(blocks.StructBlock):
    """Sortir une information du fil du texte : appel, date, consigne."""

    titre = blocks.CharBlock(required=False, label="Titre")
    texte = blocks.RichTextBlock(features=RICHTEXT_FEATURES, label="Texte")
    couleur = CouleurBlock(
        label="Couleur du filet",
        help_text="Le rouge de la confédération est proposé par défaut.")
    fond = blocks.ChoiceBlock(
        choices=[
            ('gris', 'Fond gris'),
            ('teinte', 'Fond teinté dans la couleur'),
            ('aucun', 'Sans fond'),
        ],
        default='gris',
        label="Fond",
    )

    class Meta:
        icon = 'warning'
        label = "Encadré"
        template = 'cms/blocks/encadre_block.html'


class TableauBlock(TypedTableBlock):
    """Un tableau dont chaque case se modifie comme un texte.

    Les grilles de salaires importées de WordPress restaient en HTML brut,
    hors de portée des rédacteurs (12/10/2026). Cases en texte riche, et non
    en texte nu : le gras et les liens portent du sens (« Oui » en gras dans
    la grille Syntec).
    """

    def __init__(self, **kwargs):
        super().__init__([
            ('texte', blocks.RichTextBlock(
                features=RICHTEXT_FEATURES, required=False, label="Texte")),
        ], **kwargs)

    def get_context(self, value, parent_context=None):
        context = super().get_context(value, parent_context)
        context['a_entete'] = any(col['heading'] for col in value.columns)
        return context

    class Meta:
        icon = 'table'
        label = "Tableau"
        template = 'cms/blocks/tableau_block.html'


class BoutonItem(blocks.StructBlock):
    libelle = blocks.CharBlock(label="Libellé", max_length=60)
    url = blocks.URLBlock(label="Adresse")
    style = blocks.ChoiceBlock(
        choices=[('plein', 'Plein'), ('contour', 'Contour')],
        default='plein', label="Style")
    couleur = CouleurBlock(label="Couleur")
    nouvel_onglet = blocks.BooleanBlock(
        required=False, default=False, label="Ouvrir dans un nouvel onglet")

    class Meta:
        icon = 'link'
        label = "Bouton"


class BoutonsBlock(blocks.StructBlock):
    """Un appel à agir qui se voit, et se clique au pouce sur un téléphone."""

    boutons = blocks.ListBlock(BoutonItem(), label="Boutons", min_num=1, max_num=4)

    class Meta:
        icon = 'link'
        label = "Boutons"
        template = 'cms/blocks/boutons_block.html'


class ChiffreItem(blocks.StructBlock):
    nombre = blocks.CharBlock(
        label="Nombre", max_length=12,
        help_text="Le symbole est libre : 92 %, 4 218 €, 17…")
    legende = blocks.CharBlock(label="Légende", max_length=60)

    class Meta:
        icon = 'form'
        label = "Chiffre"


class ChiffresBlock(blocks.StructBlock):
    """Bilan de mobilisation, résultat d'élections, caisse de grève."""

    chiffres = blocks.ListBlock(ChiffreItem(), label="Chiffres",
                                min_num=2, max_num=4)
    couleur = CouleurBlock(label="Couleur des nombres")

    class Meta:
        icon = 'table'
        label = "Chiffres clés"
        template = 'cms/blocks/chiffres_block.html'


class SeparateurBlock(blocks.StructBlock):
    """Marquer une rupture sans avoir à inventer un sous-titre."""

    type = blocks.ChoiceBlock(
        choices=[
            ('filet', 'Filet'),
            ('points', 'Points'),
            ('blanc', 'Blanc'),
        ],
        default='filet',
        label="Type",
    )
    couleur = CouleurBlock(label="Couleur", required=False)

    class Meta:
        icon = 'horizontalrule'
        label = "Séparateur"
        template = 'cms/blocks/separateur_block.html'


class GalleryImageItem(blocks.StructBlock):
    image = ImageChooserBlock(label="Image")
    caption = blocks.CharBlock(required=False, label="Légende")

    class Meta:
        icon = 'image'


class GalleryBlock(blocks.StructBlock):
    images = blocks.ListBlock(GalleryImageItem(), label="Images")
    columns = blocks.IntegerBlock(default=3, min_value=1, max_value=6, label="Colonnes")

    class Meta:
        icon = 'image'
        label = "Galerie"
        template = 'cms/blocks/gallery_block.html'


class FileBlock(blocks.StructBlock):
    document = DocumentChooserBlock(label="Document", required=False)
    title = blocks.CharBlock(required=False, label="Titre affiché")

    class Meta:
        icon = 'doc-full'
        label = "Fichier à télécharger"
        template = 'cms/blocks/file_block.html'


#: Les pictogrammes des cartes. Dessinés pour « Qui sommes-nous » ; une liste
#: fermée plutôt qu'un champ d'image : ils restent nets, assortis, et légers.
PICTOGRAMMES_CARTE = [
    ('groupe', 'Groupe'),
    ('horloge', 'Horloge'),
    ('croix', 'Croix'),
    ('bouclier', 'Bouclier'),
    ('cadenas', 'Cadenas'),
    ('etoile', 'Étoile'),
]


class CarteItem(blocks.StructBlock):
    pictogramme = blocks.ChoiceBlock(
        choices=PICTOGRAMMES_CARTE, default='etoile', label="Pictogramme",
        help_text="Ignoré si une image personnelle est choisie.")
    # Pour sortir des six pictogrammes sans repasser par le code (05/10/2026).
    image = ImageChooserBlock(
        required=False, label="Image personnelle",
        help_text="Remplace le pictogramme. Préférez une image carrée et "
                  "simple, sur fond transparent : elle s'affiche en petit.")
    titre = blocks.CharBlock(label="Titre", max_length=80)
    texte = blocks.TextBlock(label="Texte")

    class Meta:
        icon = 'form'
        label = "Carte"


class CartesBlock(blocks.StructBlock):
    """Une grille de cartes : principes, services, revendications.

    Créé le 05/10/2026 pour rendre « Qui sommes-nous » modifiable : ses six
    principes étaient écrits en dur dans le gabarit.
    """

    cartes = blocks.ListBlock(CarteItem(), label="Cartes", min_num=1, max_num=12)

    class Meta:
        icon = 'grip'
        label = "Cartes"
        template = 'cms/blocks/cartes_block.html'


class QuoteBlock(blocks.StructBlock):
    text = blocks.RichTextBlock(
        features=['bold', 'italic'],
        label="Citation",
    )
    citation = blocks.CharBlock(required=False, label="Source / Auteur")

    class Meta:
        icon = 'openquote'
        label = "Citation"
        template = 'cms/blocks/quote_block.html'


class CorpsBlock(blocks.StreamBlock):
    """Corps d'article : masque du menu d'insertion les blocs réservés à l'import.

    `RawHTMLBlock` laisse écrire du HTML — donc du JavaScript — sur une page
    publique, depuis n'importe quel compte de syndicat. Son propre libellé dit
    « import legacy » : ce n'est pas un outil de rédaction (audit du
    15/08/2026).

    Il est **impossible de le retirer du modèle** : 1060 articles sur 1709 et
    49 pages sur 73 en contiennent, hérités de WordPress, et leur rendu s'en
    sert. On agit donc sur `grouped_child_blocks()`, qui construit le seul menu
    « + » de l'éditeur, et non sur `child_blocks`, qui sert au rendu et à la
    validation. Les blocs existants restent lisibles et modifiables ; on ne
    peut simplement plus en ajouter.

    Le jour où ces 1060 articles auront été convertis en texte riche, le bloc
    pourra sortir du modèle et cette classe disparaître.
    """

    BLOCS_MASQUES = {'html'}

    def grouped_child_blocks(self):
        return [
            (groupe, [b for b in blocs if b.name not in self.BLOCS_MASQUES])
            for groupe, blocs in super().grouped_child_blocks()
        ]


ARTICLE_BODY_BLOCKS = [
    ('rich_text', blocks.RichTextBlock(
        features=RICHTEXT_FEATURES,
        label="Texte",
        template='cms/blocks/rich_text_block.html',
    )),
    ('image', ImageBlock()),
    ('duo', DuoBlock()),
    ('encadre', EncadreBlock()),
    ('boutons', BoutonsBlock()),
    ('chiffres', ChiffresBlock()),
    ('cartes', CartesBlock()),
    ('tableau', TableauBlock()),
    ('separateur', SeparateurBlock()),
    ('gallery', GalleryBlock()),
    ('file', FileBlock()),
    ('quote', QuoteBlock()),
    ('embed', EmbedBlock(label="Vidéo / iFrame")),
    ('html', blocks.RawHTMLBlock(
        label="HTML brut (import legacy)",
        help_text="Utilisé pour le contenu importé qui ne peut pas être converti."
    )),
]


# ── Types de pages ────────────────────────────────────────────────────────────

class ContenuDeSyndicatMixin:
    """Referme un contenu quand le syndicat qui le porte est dépublié.

    Wagtail sert une page publiée sans regarder si son parent l'est : dépublier
    un syndicat laissait donc ses articles et ses pages accessibles à qui avait
    l'adresse, alors que sa page d'accueil, elle, renvoyait un 404 (constaté sur
    Rhône-Alpes le 16/08/2026). Le site paraissait fermé et ne l'était pas.

    Le rattachement se fait par `section_slug`, qui peut porter le slug Wagtail
    ou le slug WordPress hérité — les deux sont acceptés, comme partout ailleurs.
    """

    def _syndicat_est_publie(self):
        slug = getattr(self, 'section_slug', '')
        # Le site confédéral n'est pas un sous-site : rien à refermer.
        if not slug or slug == 'principal':
            return True
        return SectionPage.objects.filter(
            models.Q(slug=slug) | models.Q(legacy_site_slug=slug), live=True
        ).exists()

    def serve(self, request, *args, **kwargs):
        if not self._syndicat_est_publie():
            from django.http import Http404
            raise Http404(
                f"Contenu rattaché à un syndicat dépublié : {self.section_slug}"
            )
        return super().serve(request, *args, **kwargs)


class HomePage(Page):
    """Page racine du site CNT-SO. Une seule instance."""

    intro_text = models.TextField(blank=True)

    content_panels = Page.content_panels + [
        FieldPanel('intro_text'),
    ]

    subpage_types = [
        'cms.SectionPage',
        'cms.RegionalSectionPage',
        'cms.SectoralSectionPage',
        'cms.ArticlePage',
        'cms.ContentPage',
    ]

    class Meta:
        verbose_name = "Page d'accueil"

    def get_context(self, request, *args, **kwargs):
        context = super().get_context(request, *args, **kwargs)
        base_qs = (
            ArticlePage.objects
            .live()
            .filter(section_slug='principal')
            .order_by('-publication_date', '-first_published_at')
            .select_related('featured_image')
            .prefetch_related('cms_categories')
        )
        # Il y avait ici une « une » — `featured_article` et `hero_mini_cards` —
        # alimentée par `is_featured` et `featured_on_conf`. Trois raisons de la
        # retirer le 31/08/2026 :
        #
        #  - AUCUN gabarit ne lit ces deux variables (vérifié sur tout
        #    `templates/`), depuis la refonte de l'accueil du 16/08 ;
        #  - `/` est servi par `content.views.HomeView`, pas par cette page :
        #    `content.urls` est inclus avant `wagtail_urls` ;
        #  - donc cocher « à la une de la confédération » ne produisait rien,
        #    nulle part, et 0 article sur 1710 la portait.
        #
        # `featured_on_conf` est désormais appliqué là où l'accueil se fabrique
        # vraiment : le carrousel de `HomeView`.
        excl = []

        context['sidebar_article'] = base_qs.exclude(pk__in=excl).first()
        flux = list(base_qs.exclude(pk__in=excl)[:3])
        context['flux_grid'] = flux
        excl += [a.pk for a in flux]

        context['luttes_articles'] = list(base_qs.filter(cms_categories__slug='actualites-luttes')[:4])
        context['droits_articles'] = list(base_qs.filter(cms_categories__slug='droit')[:5])
        context['sanspapiers_articles'] = list(
            base_qs.filter(cms_categories__slug='travailleurs-euses-sans-papiers')[:5]
        )
        context['campagnes_articles'] = list(
            base_qs.filter(
                cms_categories__slug__in=['international', 'solidarites', 'campagne']
            ).distinct()[:5]
        )
        context['manques_articles'] = list(base_qs.exclude(pk__in=excl)[6:11])
        return context

    def get_template(self, request, *args, **kwargs):
        return 'content/home.html'


class SectionPage(Page):
    """Représente un syndicat régional ou sectoriel."""

    SECTION_TYPE_CHOICES = [
        ('main', 'Site principal'),
        ('regional', 'Union régionale'),
        ('sectoral', 'Syndicat sectoriel'),
    ]

    section_type = models.CharField(max_length=20, choices=SECTION_TYPE_CHOICES, default='regional')
    description = models.TextField(blank=True, verbose_name="Description / accroche",
        help_text="Texte court affiché sous le titre en page d'accueil du sous-site")
    external_url = models.URLField(blank=True)
    feed_url = models.URLField(
        blank=True, verbose_name="URL du flux RSS / Atom",
        help_text="Uniquement pour un syndicat hébergé ailleurs : ses articles "
                  "remontent alors dans « Les nouvelles du réseau » sur "
                  "l'accueil confédéral. Sur un WordPress, laissez vide — le "
                  "flux est déduit de l'adresse du site (…/feed/).",
    )
    # État de la synchronisation du flux. Hors panneaux : diagnostic, pas
    # édition. `feed_etag` évite de retélécharger un flux inchangé,
    # `feed_last_sync` répond à « pourquoi ce syndicat ne remonte plus ? ».
    feed_etag = models.CharField(max_length=255, blank=True)
    feed_last_sync = models.DateTimeField(null=True, blank=True)
    agenda_url = models.URLField(blank=True)
    linkstack_url = models.URLField(blank=True, verbose_name="URL Linkstack")
    framaform_url = models.URLField(blank=True, verbose_name="URL Framaform adhésion")
    adhesion_en_ligne = models.BooleanField(
        default=False,
        verbose_name="Adhésion en ligne ouverte",
        help_text="Coché : le bouton « Adhérer » mène au formulaire de "
                  "l'application d'adhésion (adhesion.cnt-so.org), avant tout "
                  "Framaform. Ne cocher qu'une fois le syndicat ouvert dans "
                  "l'application : sinon le bouton mène à une erreur.",
    )
    banque_images_propre = models.BooleanField(
        default=False,
        verbose_name="Banque d'images propre à ce syndicat",
        help_text="Coché : le bloc « Notre banque d'images » de la barre "
                  "latérale mène à la banque de ce syndicat. Décoché : il "
                  "renvoie à celle de la confédération.",
    )
    banque_images_masquee = models.BooleanField(
        default=False,
        verbose_name="Masquer le bloc « Notre banque d'images »",
        help_text="Coché : le bloc disparaît de la barre latérale de ce syndicat, "
                  "quel que soit le réglage ci-dessus.",
    )
    accueil_presentation = models.BooleanField(
        default=False,
        verbose_name="Accueil avec présentation",
        help_text="Coché : l'accueil s'ouvre sur la présentation ci-dessous, un "
                  "bouton d'adhésion et les réseaux sociaux, et n'affiche plus "
                  "la sélection d'articles « À la une ».",
    )
    accueil_bouton = models.CharField(
        max_length=80, blank=True,
        verbose_name="Texte du bouton de l'accueil",
        help_text="Ex. : Adhérer au STUCS. Vide : le même texte que sur la page "
                  "Nous rejoindre.",
    )
    caisse_url = models.URLField(
        blank=True,
        verbose_name="Lien de la caisse d'actions",
        help_text="Rempli : le bloc de la caisse remplace « Soutenir la CNT-SO » "
                  "dans la barre latérale de ce syndicat.",
    )
    caisse_titre = models.CharField(
        max_length=200, blank=True,
        verbose_name="Titre du bloc de la caisse",
    )
    caisse_texte = models.TextField(
        blank=True,
        verbose_name="Texte du bloc de la caisse",
    )
    intro_text = StreamField(
        [('contenu', blocks.RichTextBlock(features=RICHTEXT_FEATURES, label="Contenu")),
         ('liste', blocks.ListBlock(blocks.CharBlock(label="Item"), label="Liste à puces"))],
        blank=True, verbose_name="Présentation + revendications (page accueil)",
        help_text="Affiché seulement si « Accueil avec présentation » est coché.",
        use_json_field=True,
    )
    rejoindre_text = StreamField(
        [('contenu', blocks.RichTextBlock(features=RICHTEXT_FEATURES, label="Contenu")),
         ('liste', blocks.ListBlock(blocks.CharBlock(label="Item"), label="Liste à puces"))],
        blank=True, verbose_name="Page Nous rejoindre",
        help_text="Texte de la page d'adhésion, sous la bannière et au-dessus "
                  "des deux cadres (adhésion, contact) : pourquoi adhérer, "
                  "à qui s'adresse le syndicat…",
        use_json_field=True,
    )
    # Mise en page du 13/11/2026 (demande du STUCS) : bannière, texte, puis
    # deux cadres côte à côte, l'adhésion et la question avant d'adhérer.
    rejoindre_banniere = models.ForeignKey(
        'wagtailimages.Image',
        null=True, blank=True,
        on_delete=models.SET_NULL,
        related_name='+',
        verbose_name="Bannière",
        help_text="Affichée entière en haut de la page, sans recadrage. Le texte "
                  "alternatif est la description de l'image (à défaut, son "
                  "titre) : y recopier ce que dit la bannière.",
    )
    # Les trois champs du bandeau arrivent avec le texte qui était écrit en dur
    # dans le gabarit : les fiches existantes ne bougent pas d'un mot, mais le
    # texte devient visible et modifiable dans /cms/ au lieu d'être invisible.
    rejoindre_adherer_titre = models.CharField(
        max_length=120, blank=True,
        verbose_name="Cadre adhésion : titre",
        help_text="Ex. : Comment ça marche ? Vide : « Adhérer à » suivi du nom "
                  "du syndicat.",
    )
    rejoindre_accroche = models.TextField(
        blank=True,
        default="Remplis le formulaire d'adhésion en ligne, paiement de la cotisation inclus.",
        verbose_name="Cadre adhésion : texte",
        help_text="Sous le titre du cadre. Une ligne vide sépare deux "
                  "paragraphes. Vide : aucun texte.",
    )
    rejoindre_atouts = models.TextField(
        blank=True,
        default="Formulaire en ligne, 5 minutes\n"
                "Cotisation solidaire\n"
                "Un·e militant·e te recontacte pour finaliser",
        verbose_name="Cadre adhésion : arguments",
        help_text="Une ligne par argument, chacun précédé d'une coche. "
                  "Vide : aucun argument affiché.",
    )
    rejoindre_bouton = models.CharField(
        max_length=60, blank=True, default=REJOINDRE_BOUTON_DEFAUT,
        verbose_name="Cadre adhésion : libellé du bouton",
        help_text="Vidé, le bouton reprend « Adhérer maintenant » : il ne peut "
                  "pas disparaître, c'est le seul chemin vers l'adhésion.",
    )
    rejoindre_question_titre = models.CharField(
        max_length=120, blank=True, default=REJOINDRE_QUESTION_TITRE_DEFAUT,
        verbose_name="Cadre contact : titre",
        help_text="Vide : « Une question avant d'adhérer ? ».",
    )
    rejoindre_question_texte = models.TextField(
        blank=True, default="Écris-nous : on te répond avant que tu t'engages.",
        verbose_name="Cadre contact : texte",
        help_text="Une ligne vide sépare deux paragraphes. Le bouton mène "
                  "au formulaire de contact du syndicat.",
    )

    @property
    def rejoindre_adherer_titre_affiche(self):
        titre = self.rejoindre_adherer_titre.strip()
        return titre or (f"Adhérer à {self.name}" if self.name else "Adhérer")

    @property
    def rejoindre_question_titre_affiche(self):
        return self.rejoindre_question_titre.strip() or REJOINDRE_QUESTION_TITRE_DEFAUT

    @property
    def rejoindre_atouts_lignes(self):
        """Les arguments du bandeau, une ligne à la fois, sans les vides."""
        return [ligne.strip() for ligne in self.rejoindre_atouts.splitlines() if ligne.strip()]

    @property
    def rejoindre_bouton_libelle(self):
        return self.rejoindre_bouton.strip() or REJOINDRE_BOUTON_DEFAUT

    @property
    def accueil_bouton_libelle(self):
        return self.accueil_bouton.strip() or self.rejoindre_bouton_libelle

    @property
    def peut_adherer(self):
        """Une union régionale ne prend pas d'adhésions : on adhère à un
        syndicat, pas à une structure régionale (Arnaud, 05/10/2026). Tout ce
        qui mène à l'adhésion — page « Nous rejoindre », `/adherer/<slug>/`,
        cartouche de la colonne — la remplace par le formulaire de contact."""
        return self.section_type != 'regional'
    agenda_text = StreamField(
        [('contenu', blocks.RichTextBlock(features=RICHTEXT_FEATURES, label="Contenu"))],
        blank=True, verbose_name="Agenda",
        help_text="Événements, dates, calendrier",
        use_json_field=True,
    )
    logo = models.ForeignKey(
        'wagtailimages.Image',
        null=True, blank=True,
        on_delete=models.SET_NULL,
        related_name='+',
    )
    contact_email = models.EmailField(
        blank=True,
        verbose_name="Email de contact",
        help_text="Adresse email qui reçoit les messages du formulaire de contact",
    )
    ovh_mailing_list = models.CharField(
        max_length=500, blank=True,
        verbose_name="Liste(s) mail OVH (newsletter)",
        help_text="Cochez les listes qui REÇOIVENT la newsletter de ce site : "
                  "elle part à toutes les listes cochées. Ne cochez pas ici "
                  "une liste de travail, utilisez le champ suivant.",
    )
    ovh_listes_gerees = models.TextField(
        blank=True,
        verbose_name="Listes OVH gérées ici (hors newsletter)",
        help_text="Cochez les listes de travail que ce syndicat peut "
                  "consulter et modifier depuis « Listes mails », SANS "
                  "qu'elles reçoivent la newsletter.",
    )
    newsletter_active = models.BooleanField(
        default=False,
        verbose_name="Proposer la newsletter sur ce site",
        help_text="Décoché : aucun encart d'inscription n'apparaît sur le site "
                  "et le syndicat ne peut pas envoyer de lettre. Seule la "
                  "confédération diffuse une newsletter publique — les autres "
                  "listes OVH sont des listes de travail internes, réservées "
                  "aux adhérent·es. Cochez pour rendre la newsletter à ce "
                  "syndicat : il faudra aussi lui rattacher une liste "
                  "ci-dessous.",
    )
    ovh_liste_inscription = models.CharField(
        max_length=100, blank=True,
        verbose_name="Liste d'arrivée des inscrits du site",
        help_text="Les personnes qui s'inscrivent depuis le site atterrissent "
                  "sur cette liste, pour rester distinctes des adresses "
                  "héritées. Elle doit aussi figurer ci-dessus pour recevoir "
                  "la newsletter. Vide : première liste non pleine.",
    )
    page_maintenance = models.BooleanField(
        default=False,
        verbose_name="Page de maintenance quand le site est dépublié",
        help_text="Cochée, un site dépublié affiche « site en maintenance, on "
                  "revient bientôt » au lieu de renvoyer à la confédération. "
                  "Sans effet tant que le site est publié : cochez, publiez, "
                  "puis dépubliez le site.",
    )
    custom_domain = models.CharField(
        max_length=253, blank=True, default='',
        verbose_name="Domaine autonome",
        help_text="Nom d'hôte nu, ex. stucs.cnt-so.org — vide = le sous-site "
                  "reste servi sous cnt-so.org/<slug>/ (comportement actuel)",
    )

    social_mastodon = models.URLField(blank=True, verbose_name="Mastodon")
    social_bluesky = models.URLField(blank=True, verbose_name="BlueSky")
    social_twitter = models.URLField(blank=True, verbose_name="Twitter / X")
    social_facebook = models.URLField(blank=True, verbose_name="Facebook")
    social_instagram = models.URLField(blank=True, verbose_name="Instagram")
    social_youtube = models.URLField(blank=True, verbose_name="YouTube")
    social_telegram = models.URLField(blank=True, verbose_name="Telegram")
    social_discord = models.URLField(blank=True, verbose_name="Discord")
    social_linkedin = models.URLField(blank=True, verbose_name="LinkedIn")

    legacy_site_slug = models.SlugField(max_length=100, blank=True, db_index=True)
    wp_blog_id = models.IntegerField(
        null=True, blank=True, unique=True,
        verbose_name="WP blog_id",
        help_text="Identifiant blog WordPress (import legacy)",
    )
    wp_path = models.CharField(
        max_length=100, blank=True,
        verbose_name="Path WordPress",
        help_text="Path WordPress legacy (ex: /normandie/)",
    )

    content_panels = Page.content_panels + [
        FieldPanel('section_type'),
        FieldPanel('description'),
        FieldPanel('contact_email'),
        FieldPanel('external_url'),
        FieldPanel('feed_url'),
        FieldPanel('agenda_url'),
        FieldPanel('linkstack_url'),
        FieldPanel('framaform_url'),
        FieldPanel('banque_images_propre'),
        FieldPanel('banque_images_masquee'),
        MultiFieldPanel([
            FieldPanel('accueil_presentation'),
            FieldPanel('accueil_bouton'),
            FieldPanel('intro_text'),
        ], heading="Page d'accueil"),
        MultiFieldPanel([
            FieldPanel('caisse_url'),
            FieldPanel('caisse_titre'),
            FieldPanel('caisse_texte'),
        ], heading="Caisse d'actions"),
        MultiFieldPanel([
            FieldPanel('adhesion_en_ligne'),
            FieldPanel('rejoindre_banniere'),
            FieldPanel('rejoindre_text'),
            FieldPanel('rejoindre_adherer_titre'),
            FieldPanel('rejoindre_accroche'),
            FieldPanel('rejoindre_atouts'),
            FieldPanel('rejoindre_bouton'),
            FieldPanel('rejoindre_question_titre'),
            FieldPanel('rejoindre_question_texte'),
        ], heading="Page Nous rejoindre"),
        FieldPanel('agenda_text'),
        FieldPanel('logo'),
        # Réservé aux superutilisateurs (audit du 17/09/2026). Ces trois champs
        # ne décrivent pas seulement un réglage : `_allowed_mailing_lists()`
        # (cms/wagtail_hooks.py) s'en sert comme SOURCE D'AUTORITÉ pour dire
        # quelles listes un compte peut consulter, exporter et vider. Laissés
        # ouverts, un rédacteur écrivait « news » dans « listes gérées »,
        # enregistrait, et l'écran « Listes mails » passait de 403 à 200 sur
        # les 5 895 sympathisants historiques. Le portier était bon ; c'est la
        # liste des invités qui était modifiable par les invités.
        # Même traitement que `custom_domain` plus bas, et pour la même raison.
        MultiFieldPanel([
            FieldPanel('newsletter_active', permission='superuser'),
            FieldPanel('ovh_mailing_list', widget=OVHMailingListWidget,
                       permission='superuser'),
            FieldPanel('ovh_liste_inscription', permission='superuser'),
            # Deux champs, deux rôles : celui du dessus dit À QUI part la
            # newsletter, celui-ci dit seulement QUI a le droit de gérer la
            # liste. Les confondre enverrait la lettre confédérale à toutes
            # les listes de travail — ce qui a failli arriver le 17/09/2026.
            FieldPanel('ovh_listes_gerees', widget=OVHMailingListWidget,
                       permission='superuser'),
        ], heading="Newsletter OVH", permission='superuser'),
        MultiFieldPanel([
            FieldPanel('social_mastodon'),
            FieldPanel('social_bluesky'),
            FieldPanel('social_twitter'),
            FieldPanel('social_facebook'),
            FieldPanel('social_instagram'),
            FieldPanel('social_youtube'),
            FieldPanel('social_telegram'),
            FieldPanel('social_discord'),
            FieldPanel('social_linkedin'),
        ], heading="Réseaux sociaux"),
        MultiFieldPanel([
            FieldPanel('custom_domain', permission='superuser'),
        ], heading="Domaine autonome", permission='superuser'),
        MultiFieldPanel([
            FieldPanel('page_maintenance', permission='superuser'),
        ], heading="Fermeture", permission='superuser'),
    ]
    promote_panels = Page.promote_panels + [
        FieldPanel('legacy_site_slug'),
        FieldPanel('wp_blog_id'),
        FieldPanel('wp_path'),
    ]

    parent_page_types = ['cms.HomePage']
    subpage_types = ['cms.ArticlePage', 'cms.ContentPage']

    class Meta:
        verbose_name = "Section (syndicat)"
        verbose_name_plural = "Sections (syndicats)"

    def get_feed_url(self):
        """URL du flux à moissonner, ou '' si ce syndicat n'en a pas.

        Un syndicat hébergé chez nous n'a pas de flux à moissonner : ses
        articles sont déjà en base. Seuls les syndicats à `external_url` en
        ont un — déduit de l'adresse du site, la quasi-totalité tournant sous
        WordPress, et surchargeable par `feed_url` pour les autres.
        """
        if self.feed_url:
            return self.feed_url
        if self.external_url:
            return self.external_url.rstrip('/') + '/feed/'
        return ''

    def get_context(self, request, *args, **kwargs):
        context = super().get_context(request, *args, **kwargs)
        if self.external_url:
            context['redirect_url'] = self.external_url
        context['articles'] = (
            ArticlePage.objects
            .live()
            .child_of(self)
            .order_by('-publication_date', '-first_published_at')
        )
        context['site'] = self
        return context

    def get_template(self, request, *args, **kwargs):
        return 'content/site_home.html'

    # ── Propriétés de compatibilité avec content.Site ────────────────────────

    @property
    def name(self):
        return self.title

    @property
    def is_active(self):
        return self.live

    @property
    def site_type(self):
        return self.section_type

    @property
    def base_url(self):
        """Préfixe absolu du sous-site : https://<domaine> si domaine autonome,
        chaîne vide sinon (les URLs restent relatives = comportement actuel).

        Dépublié, un syndicat n'a plus de domaine en service : celui-ci affiche
        la page de maintenance (`SectionDomainMiddleware._domaine_ferme`). Ses
        liens restent donc sur `cnt-so.org/<slug>/`, seule adresse où ses
        membres connectés voient le site en test — renvoyer vers le domaine
        les ramenait sur la maintenance à chaque clic.
        """
        if self.custom_domain and self.live:
            return f'https://{self.custom_domain}'
        return ''

    def clean(self):
        super().clean()
        if self.custom_domain:
            domain = self.custom_domain.strip().lower()
            if '://' in domain or '/' in domain or ' ' in domain or '@' in domain:
                from django.core.exceptions import ValidationError
                raise ValidationError({'custom_domain':
                    "Nom d'hôte nu attendu (ex. stucs.cnt-so.org), sans https:// ni /"})
            clash = SectionPage.objects.filter(custom_domain=domain).exclude(pk=self.pk)
            if clash.exists():
                from django.core.exceptions import ValidationError
                raise ValidationError({'custom_domain':
                    f"Ce domaine est déjà utilisé par « {clash.first().title} »"})
            self.custom_domain = domain

        if self.legacy_site_slug and self.legacy_site_slug != self.slug:
            # `slugs_contenu` sert de périmètre à tous les filtres publics :
            # un slug hérité qui serait le slug Wagtail d'un AUTRE syndicat
            # ferait servir le contenu du voisin sous cette adresse. Le cas
            # n'existe pas aujourd'hui (seul « numerique » a un slug hérité,
            # « stnum »), et il ne doit pas pouvoir être créé.
            voisin = SectionPage.objects.filter(
                slug=self.legacy_site_slug).exclude(pk=self.pk).first()
            if voisin:
                from django.core.exceptions import ValidationError
                raise ValidationError({'legacy_site_slug':
                    f"« {self.legacy_site_slug} » est déjà le slug de "
                    f"« {voisin.title} » : ce syndicat servirait son contenu."})

    @property
    def slugs_contenu(self):
        """Les deux slugs sous lesquels un contenu peut être rattaché à ce
        syndicat.

        Les contenus portent le slug Wagtail, mais quelques syndicats ont un
        slug WordPress hérité différent (Numérique « stnum », Éducation
        « fter ») et leurs contenus anciens portent celui-là. Filtrer sur un
        seul des deux vide leur espace : c'est le bug qu'on a corrigé neuf fois
        depuis juillet, une fois par endroit où l'expression était recopiée.
        Tout filtre `section_slug` passe désormais par ici.
        """
        return {self.slug, self.legacy_site_slug or self.slug}  # source-unique

    @classmethod
    def en_test(cls):
        """Syndicats « en test » : dépubliés, case « Page de maintenance »
        cochée. Le public voit la maintenance, leurs rédacteurs le site
        (`SectionDomainMiddleware._site_ferme`).

        La case est lue dans la DERNIÈRE RÉVISION : sur une page dépubliée,
        « Enregistrer le brouillon » n'écrit que la révision, pas la ligne en
        base (`Page.save_revision`) — lire le champ seul obligerait à
        republier le site pour cocher la case.

        La case est lue dans le JSON de la révision, sans reconstruire la page :
        le middleware appelle cette méthode à chaque requête, et une révision
        dont un autre champ est illisible faisait tomber tout le site en 500
        (11/11/2026, une chaîne brute dans le StreamField `intro_text`).
        """
        return [s for s in cls.objects.filter(live=False)
                .select_related('latest_revision')
                if (s.latest_revision.content if s.latest_revision else {})
                .get('page_maintenance', s.page_maintenance)]

    def get_absolute_url(self):
        from django.urls import reverse, NoReverseMatch
        if self.external_url:
            return self.external_url
        if self.base_url:
            return f'{self.base_url}/'
        # Le slug Wagtail, et lui seul : `SectionSlugConverter` (content/urls.py)
        # ne reconnaît que `slug=`, jamais `legacy_site_slug`. Émettre le slug
        # hérité produisait une adresse en 404 — /fter/ pour Éducation, publiée
        # jusque dans le sitemap (constaté le 05/08/2026).
        try:
            if self.slug == 'principal':
                return reverse('content:home')
            return reverse('content:site_home', kwargs={'site_slug': self.slug})
        except NoReverseMatch:
            return self.url or '/'

    def get_rejoindre_url(self):
        from django.urls import reverse
        # Rejoindre une union régionale, c'est lui écrire (voir `peut_adherer`).
        page = 'rejoindre' if self.peut_adherer else 'contact'
        if self.base_url:
            return f'{self.base_url}/{page}/'
        # Slug Wagtail, comme get_absolute_url : cette route accepte les deux,
        # mais rien ne gagne à servir deux adresses pour la même page.
        return reverse(f'content:site_{page}', kwargs={'site_slug': self.slug})

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        # S'assurer que legacy_site_slug est renseigné
        slug = self.legacy_site_slug or self.slug
        if slug and not self.legacy_site_slug:
            SectionPage.objects.filter(pk=self.pk).update(legacy_site_slug=slug)
        # Invalide les caches domaine (middleware + section_base_url + menus)
        from django.core.cache import cache
        cache.delete_many([
            f'section-base-url:{self.slug}',
            f'section-base-url:{self.legacy_site_slug or self.slug}',
            'section-domain-map',
            'section-maintenance-map',
            'slugs-syndicats-fermes',
            'menu-internal-hosts',
        ] + ([f'section-domain:{self.custom_domain}'] if self.custom_domain else []))


def panneaux_article():
    """Les panneaux d'édition d'un article — **source unique**.

    `ArticlePage` est une Page Wagtail ET un snippet : deux écrans savent
    l'éditer, `/cms/snippets/cms/articlepage/edit/<pk>/` et
    `/cms/pages/<pk>/edit/`. Leurs panneaux avaient été écrits séparément et
    avaient divergé — l'éditeur de pages proposait les métadonnées d'abord,
    n'offrait ni `in_carousel` ni `featured_on_conf`, et imbriquait un onglet
    « Contenu » dans un onglet « Contenu » (audit du 15/08/2026).

    C'est le même remède que pour la famille `legacy_site_slug` en passe 7 :
    une définition unique plutôt qu'une recopie. Une **fonction** et non une
    constante, parce qu'un panneau se lie à un modèle et garde cet état :
    partager l'instance entre deux écrans les ferait interférer.

    ── Une seule page, trois zones (31/08/2026) ──────────────────────────────

    Il y avait deux onglets, « Contenu » et « Métadonnées ». Le second cachait
    les **catégories**, que `ArticlePageForm.clean()` rend obligatoires : on
    écrivait son article, on enregistrait, et le refus portait sur un champ
    situé dans un onglet qu'aucun rédacteur n'a de raison d'ouvrir.

    Arnaud, 31/08/2026 : « garder titre, extrait et l'article ensemble et
    basculer le reste, métadonnées comprises, dans une colonne à droite ».

    L'ordre ci-dessous EST la mise en page — la grille CSS
    (`insert_ecran_redaction_css`) s'appuie sur les classes posées ici :

        colonne gauche   body, excerpt        ce qu'on rédige
        colonne droite   .cnt-reglages        ce qu'on décide
        pleine largeur   .cnt-categories      il en faut jusqu'à 62, en 3 colonnes

    Les catégories restent en pleine largeur et non dans la colonne étroite :
    « il faut toutes les catégories visibles sinon c'est le bordel » — pas de
    cadre à défilement qui en cacherait la moitié.
    """
    return [
        FieldPanel('body'),
        FieldPanel('excerpt'),
        MultiFieldPanel([
            # L'image commande le rang de l'article dans les listes du site,
            # d'où sa place en tête des réglages plutôt qu'au milieu.
            FieldPanel('featured_image'),
            FieldPanel('publication_date'),
            # Pas d'auteur à saisir : l'article est signé par son syndicat
            # (`signature`).
            FieldPanel('cms_tags'),
            FieldPanel('in_carousel'),
            FieldPanel('in_manchette'),
            # Réservés aux chefs : imposés par `form_valid` pour les autres,
            # et leur panneau disparaît au lieu de laisser une étiquette vide.
            PanneauChefSeulement('featured_on_conf'),
            PanneauChefSeulement('in_manchette_conf'),
            # `fiche_pratique` n'est plus proposé (Arnaud, 17/09/2026) : la
            # case promettait un tract A4 pour n'importe quel article, alors
            # qu'un seul avait été mis en page pour ça. Le champ, la route
            # `/article/<slug>/tract/` et le gabarit restent : l'article du
            # forfait jours (le seul coché en production) garde son bouton.
            PanneauChefSeulement('section_slug'),
        ], heading="Réglages", classname='cnt-reglages'),
        FieldPanel('cms_categories', widget=forms.CheckboxSelectMultiple,
                   classname='cnt-categories'),
    ]


class PanneauChefSeulement(FieldPanel):
    """Champ visible des seuls chefs — panneau compris.

    Masquer le widget en `HiddenInput` ne masquait que l'`<input>` : le
    rédacteur voyait rester le libellé « Mettre en avant sur la confédération »
    et son texte d'aide, sans rien dessous. Même chose pour « Section slug »,
    accompagné de « Slug dénormalisé de la SectionPage parente » — du jargon
    interne affiché à un syndicaliste (audit du 15/08/2026).

    `is_shown()` est le point d'accroche de Wagtail pour retirer un panneau de
    l'affichage. Le verrou de fond reste `form_valid`, côté serveur : ce panneau
    règle la lisibilité, pas la sécurité.
    """

    class BoundPanel(FieldPanel.BoundPanel):
        def is_shown(self):
            # Import différé : content.admin_utils remonte jusqu'à cms.models.
            from content.admin_utils import is_chef
            return super().is_shown() and is_chef(self.request.user)


#: Les cases qui engagent l'accueil de cnt-so.org : affichées aux seuls chefs
#: (`PanneauChefSeulement`), refusées aux autres (`ArticlePageForm`).
CHAMPS_CHEF_SEULEMENT = ('featured_on_conf', 'in_manchette_conf')


class ArticlePageForm(WagtailAdminPageForm):
    """Le formulaire de rédaction d'un article, dans /cms/.

    Il exige au moins une catégorie. Sans elle, l'article n'apparaît sur
    aucune page de rubrique, dans aucune colonne de l'accueil, dans aucun
    sommaire de newsletter : il ne reste joignable que par son adresse directe
    ou la recherche — autant dire perdu, y compris pour celui qui l'a écrit
    (demandé par Arnaud, 17/08/2026).

    La règle est ICI et non dans `ArticlePage.clean()` : `Page.save()` de
    Wagtail appelle `full_clean()`, si bien qu'un contrôle sur le modèle
    bloquerait aussi les scripts d'import, qui créent légitimement la page
    d'abord et lui attachent ses catégories ensuite.
    """

    def __init__(self, *args, **kwargs):
        """Ouvre un cadre de saisie sur un article neuf.

        Sur l'écran de création, la zone d'écriture était un bouton « + » vert
        de trente pixels : rien ne disait où taper le texte, et c'était
        l'élément le moins visible de l'écran (Arnaud, 31/08/2026). On pose
        donc un bloc de texte riche vide, prêt à recevoir la frappe.

        Ici et non en `default=` sur le modèle : `ArticlePage.objects.create()`
        sert aux imports WordPress et aux commandes de maintenance, qui
        renseignent `body` eux-mêmes et hériteraient sinon d'un bloc fantôme.
        Le formulaire, lui, n'est emprunté que par un humain devant l'écran.

        Rien n'est écrasé : un formulaire lié (`self.data` après une erreur de
        validation) ignore `initial`, et un article existant a déjà un corps.
        """
        super().__init__(*args, **kwargs)
        # Le verrou des cases confédérales. `PanneauChefSeulement` ne fait que
        # cacher le panneau et le `HiddenInput` de la vue snippet acceptait
        # toujours la valeur postée : un rédacteur pouvait s'inviter sur
        # l'accueil de cnt-so.org en forgeant sa requête. Un champ `disabled`
        # ignore ce qui arrive et garde la valeur en base.
        utilisateur = getattr(self, 'for_user', None)
        if utilisateur is not None:
            from content.admin_utils import is_chef
            if not is_chef(utilisateur):
                for nom in CHAMPS_CHEF_SEULEMENT:
                    if nom in self.fields:
                        self.fields[nom].disabled = True
        champ = self.fields.get('body')
        if champ is None or self.instance.pk or self.initial.get('body'):
            return
        from wagtail.blocks.stream_block import StreamValue
        bloc = champ.block
        self.initial['body'] = StreamValue(
            bloc, [('rich_text', bloc.child_blocks['rich_text'].to_python(''))]
        )

    @staticmethod
    def _bloc_de_texte_vide(bloc):
        """Un bloc de texte riche qui ne contient aucun mot.

        `<p></p>` et `<p><br/></p>` comptent pour vides : l'éditeur les produit
        dès qu'on clique dans le cadre et qu'on en ressort.
        """
        if bloc.block_type != 'rich_text':
            return False
        source = getattr(bloc.value, 'source', None)
        if source is None:
            source = str(bloc.value)
        texte = re.sub(r'<[^>]+>', '', source)
        return not texte.replace('&nbsp;', ' ').replace('\xa0', ' ').strip()

    def clean_cms_tags(self):
        """« Greve », « #grève » ou « grêve » rejoignent le tag « grève » existant.

        Un mot vraiment nouveau reste permis : chaque syndicat crée ses tags.
        Voir `cms/tags.py` (Arnaud, 18/11/2026).
        """
        from cms.tags import rapproche
        # Un article neuf n'a pas encore de `section_slug` : son parent est le
        # syndicat. Ce n'est qu'une préférence entre variantes existantes.
        parent = getattr(self, 'parent_page', None)
        section = self.instance.section_slug or getattr(parent, 'slug', None)
        return rapproche(self.cleaned_data.get('cms_tags') or [], section)

    def clean(self):
        donnees = super().clean()

        # Le cadre de saisie ouvert d'office par `__init__` ne doit pas laisser
        # un bloc vide dans le corps de qui n'écrit rien dedans : il produirait
        # un `<div class="rich-text"></div>` sur la page publique et fausserait
        # l'extrait, que `save()` reprend du début du corps.
        corps = donnees.get('body')
        if corps is not None:
            gardes = [(b.block_type, b.value, b.id)
                      for b in corps if not self._bloc_de_texte_vide(b)]
            if len(gardes) != len(corps):
                from wagtail.blocks.stream_block import StreamValue
                donnees['body'] = StreamValue(corps.stream_block, gardes)

        if not donnees.get('cms_categories'):
            self.add_error('cms_categories', (
                "Choisissez au moins une catégorie : sans elle, l'article "
                "n'apparaît sur aucune page de rubrique, dans aucune colonne "
                "de l'accueil ni dans la newsletter. Personne ne le retrouvera."
            ))
        return donnees


def slugs_des_syndicats_fermes():
    """Slugs de contenu (`slugs_contenu`) des syndicats dépubliés. Mis en
    cache 60 s, vidé par `SectionPage.save` — dépublier passe par lui."""
    from django.core.cache import cache
    slugs = cache.get('slugs-syndicats-fermes')
    if slugs is None:
        slugs = set()
        for s in SectionPage.objects.filter(live=False).exclude(slug='principal'):
            slugs |= s.slugs_contenu
        cache.set('slugs-syndicats-fermes', slugs, 60)
    return slugs


class ArticlePageQuerySet(PageQuerySet):
    def publics(self, sauf=None):
        """Les articles publiés que le public peut voir listés.

        `live()` ne suffit pas : l'article d'un syndicat fermé reste publié
        — on ne le dépublie pas, il reviendra à la réouverture. Ses pages
        sont fermées, mais les listes de la conf (accueil, réseau,
        catégories, tags, recherche, flux) le montraient encore. Pour un
        syndicat en test, c'était publier ses essais (01/10/2026).

        `sauf` : le syndicat dont on sert soi-même le site — son site en test,
        que `get_section_or_404` n'ouvre qu'à ses rédacteurs.
        """
        fermes = slugs_des_syndicats_fermes()
        if sauf is not None:
            fermes = fermes - sauf.slugs_contenu
        return self.live().exclude(section_slug__in=fermes)


class ArticlePage(ContenuDeSyndicatMixin, Page):
    """Article de blog — remplace content.Article."""

    objects = PageManager.from_queryset(ArticlePageQuerySet)()

    # Le cartouche « réseau » de l'accueil mélange nos articles et ceux
    # moissonnés chez les syndicats hébergés ailleurs (content.ExternalArticle) :
    # le gabarit a besoin de les distinguer pour ouvrir les seconds dans un
    # nouvel onglet. Dire ici « je suis chez nous » vaut mieux que compter sur
    # l'absence d'attribut.
    is_external = False

    body = StreamField(
        CorpsBlock(ARTICLE_BODY_BLOCKS),
        blank=True,
        use_json_field=True,
        # « Body » — le champ où l'on écrit l'article s'annonçait en anglais,
        # avec un simple bouton « + » vert pour toute invite (31/08/2026).
        verbose_name="L'article",
        help_text="Le texte de l'article. Le bouton + insère une image, un "
                  "encadré, une citation, un document à télécharger…",
    )
    excerpt = models.TextField(
        blank=True, verbose_name="Extrait",
        help_text="Le texte de présentation sur les listes et dans la newsletter. "
                  "Laissé vide, il est repris du début de l'article.",
    )
    featured_image = models.ForeignKey(
        'wagtailimages.Image',
        null=True, blank=True,
        on_delete=models.SET_NULL,
        related_name='+',
        verbose_name="Image mise en avant",
        help_text="⚠️ Sans image, votre article passe DERRIÈRE tous les articles "
                  "illustrés de sa rubrique, quelle que soit sa date — les listes "
                  "du site classent les articles illustrés d'abord. Un article "
                  "publié aujourd'hui sans image arrive en bas de page.",
    )
    # Deux cases, deux accueils distincts — et plus trois.
    #
    # « Mis en avant sur l'accueil de la confédération » (`is_featured`) et
    # « Mettre en avant sur la confédération » (`featured_on_conf`) alimentaient
    # la même une, par un OU. Personne ne pouvait les distinguer, et pour cause :
    # sur un article de la conf elles étaient interchangeables. Supprimé le
    # 31/08/2026 (Arnaud : « c'est quoi la différence entre le 1 et le 3 ? »).
    #
    # Les libellés disent maintenant DE QUEL accueil il s'agit — c'était toute
    # la confusion.
    # L'accueil d'un syndicat a DEUX zones — le diaporama en haut, la manchette
    # juste dessous — et une seule case les désignait. Son libellé disait « à la
    # une » alors qu'elle pilotait le diaporama, et la manchette, elle, n'avait
    # aucune commande : elle prenait les six derniers articles illustrés.
    # Arnaud, 12/09/2026 : « il faut choisir les articles de la manchette et du
    # carrousel ». Chaque case nomme donc sa zone.
    in_carousel = models.BooleanField(
        default=False,
        verbose_name="Diaporama de mon syndicat",
        help_text="Place l'article EN TÊTE du diaporama de VOTRE accueil — le "
                  "grand bandeau qui défile. Seuls les articles cochés y "
                  "figurent : sans aucun coché, pas de diaporama. 5 au maximum, "
                  "le plus ancien laissant sa place. Décoché, l'article n'est "
                  "pas perdu — il redescend dans la page.",
    )
    in_manchette = models.BooleanField(
        default=False,
        verbose_name="À la une de mon syndicat",
        help_text="Place l'article EN TÊTE de la manchette de VOTRE accueil — "
                  "les cartes situées sous le diaporama. Contrairement au "
                  "diaporama, les récents illustrés la remplissent tout seuls "
                  "autour des cochés : cocher sert à y "
                  "maintenir un article. 6 au maximum, le plus ancien coché "
                  "laissant sa place. Coché, il y figure même s'il est aussi "
                  "au diaporama.",
    )
    # Les deux zones de cnt-so.org, même découpage que pour un syndicat.
    # `featured_on_conf` s'appelait « À la une de la confédération » alors
    # qu'il remplit le DIAPORAMA, et la manchette de la conf ne prenait que
    # des articles de la conf : impossible d'y mettre celui d'un syndicat.
    # Arnaud, 03/10/2026 : « il faut pouvoir rajouter les articles des autres
    # syndicats à la une mais aussi au carrousel de la conf ».
    featured_on_conf = models.BooleanField(
        default=False,
        verbose_name="Diaporama de la confédération",
        help_text="Place l'article dans le diaporama d'accueil de cnt-so.org — "
                  "le grand bandeau qui défile —, quel que soit le syndicat "
                  "qui l'a écrit. Réservé aux chefs.",
    )
    in_manchette_conf = models.BooleanField(
        default=False,
        verbose_name="À la une de la confédération",
        help_text="Place l'article en tête de la manchette de cnt-so.org — les "
                  "cartes situées sous le diaporama —, quel que soit le "
                  "syndicat qui l'a écrit. 6 au maximum, le plus ancien coché "
                  "laissant sa place. Réservé aux chefs.",
    )
    fiche_pratique = models.BooleanField(
        default=False,
        verbose_name="Fiche pratique — téléchargeable en tract",
        help_text="Ajoute sous l'article un bouton « Télécharger le tract » : "
                  "une version A4 en couleur, prête à imprimer et à afficher "
                  "au travail. Pour les articles qui servent d'outil — droits, "
                  "procédures, mémentos — pas pour une actualité.",
    )
    author_name = models.CharField(max_length=200, blank=True, verbose_name="Auteur")
    publication_date = models.DateTimeField(
        null=True, blank=True,
        verbose_name="Date de publication",
        help_text="Date originale (WordPress / import)",
    )
    cms_categories = ParentalManyToManyField(
        'cms.CmsCategory',
        blank=True,
        related_name='articles',
        verbose_name="Catégories",
    )
    cms_tags = ClusterTaggableManager(
        through='cms.CmsArticleTag',
        blank=True,
        verbose_name="Tags",
    )
    section_slug = models.SlugField(
        max_length=100, blank=True, db_index=True,
        help_text="Slug dénormalisé de la SectionPage parente",
    )
    legacy_article_id = models.IntegerField(null=True, blank=True, db_index=True)
    legacy_wp_id = models.IntegerField(null=True, blank=True)

    @staticmethod
    def dun_syndicat_publie(slug):
        """L'article d'un syndicat PUBLIÉ portant ce slug, le plus récent.

        Sert le repli de l'adresse confédérale `/article/<slug>/`. Elle
        appelait `get_object_or_404(..., slug=slug)`, qui lève
        `MultipleObjectsReturned` — donc un **500** — dès que deux syndicats
        emploient le même slug. Mesuré en production le 03/09/2026 :
        **241 slugs en double, dont 43 rendaient une erreur serveur**, et cela
        depuis le 26 août au moins.

        Même défaut que les flux de catégorie corrigés le 01/09 : un
        `get_object_or_404` sur un champ non unique.

        Le plus récent d'abord, `section_slug` en second critère : le choix
        doit être le même d'une requête à l'autre.
        """
        publies = set()
        for section in SectionPage.objects.filter(live=True):
            publies.update(section.slugs_contenu)
        conf = SectionPage.objects.filter(slug='principal').first()
        slugs_conf = set(conf.slugs_contenu) if conf else {'principal'}
        return (ArticlePage.objects.live()
                .filter(slug=slug, section_slug__in=publies - slugs_conf)
                .select_related('featured_image')
                .order_by('-publication_date', '-first_published_at', 'section_slug')
                .first())

    search_fields = Page.search_fields + [
        index.SearchField('body'),
        index.SearchField('excerpt'),
        index.FilterField('section_slug'),
        index.FilterField('publication_date'),
    ]

    promote_panels = Page.promote_panels + [
        FieldPanel('legacy_article_id'),
        FieldPanel('legacy_wp_id'),
    ]

    # `edit_handler` et non `content_panels` : le `TabbedInterface` doit être la
    # racine de l'écran. Imbriqué dans `content_panels`, il produisait un onglet
    # « Contenu » à l'intérieur de l'onglet « Contenu » (audit du 15/08/2026).
    # Les panneaux viennent de `panneaux_article()`, partagé avec le viewset —
    # c'est ce qui empêche les deux écrans d'édition de diverger à nouveau.
    #
    # Plus d'onglet « Métadonnées » : tout ce qui conditionne la publication est
    # sur la même page que l'article (voir `panneaux_article`). Restent
    # « Promotion » et « Paramètres », qui sont de vrais rayons à part.
    edit_handler = TabbedInterface([
        ObjectList([FieldPanel('title')] + panneaux_article(), heading='Contenu'),
        ObjectList(promote_panels, heading='Promotion'),
        ObjectList(Page.settings_panels, heading='Paramètres'),
    ])

    parent_page_types = ['cms.HomePage', 'cms.SectionPage']
    subpage_types = []

    base_form_class = ArticlePageForm

    class Meta:
        verbose_name = "Article"
        verbose_name_plural = "Articles"

    def save(self, *args, **kwargs):
        """Auto-rempli section_slug, date de publication, sync in_carousel ↔ CarouselArticle."""
        # Un article mis en ligne porte toujours une date. Tout le site trie
        # sur `('-publication_date', '-first_published_at')` : en PostgreSQL —
        # la production — un tri décroissant place les NULL EN TÊTE, donc un
        # article sans date passe devant tout le reste. SQLite les place en
        # queue, ce qui a rendu le défaut invisible en développement jusqu'au
        # 15/08/2026, où trois essais occupaient les 3 premières places du flux
        # RSS du STUCS.
        # `first_published_at` d'abord : republier un vieil article ne doit pas
        # le redater d'aujourd'hui.
        if self.live and self.publication_date is None:
            from django.utils import timezone
            self.publication_date = self.first_published_at or timezone.now()
        # Extrait repris du début de l'article quand le rédacteur n'en a pas
        # écrit — jamais par-dessus une saisie. Sans lui, la carte de l'article
        # s'affiche sans un mot de présentation (1677 articles sur 1785 dans ce
        # cas au 15/08/2026).
        if not (self.excerpt or '').strip():
            self.excerpt = extrait_depuis_corps(self.body)
        if self.pk and not self.section_slug:
            parent = self.get_parent()
            if parent:
                specific = parent.specific
                if isinstance(specific, SectionPage):
                    # Slug Wagtail : c'est celui que portent tous les contenus.
                    # Utiliser le slug WordPress hérité (Numérique « stnum »,
                    # Éducation « fter ») rendrait la page invisible côté public.
                    self.section_slug = specific.slug
                else:
                    self.section_slug = 'principal'
        vient_d_etre_mis_a_la_une = self.in_manchette and not (
            self.pk and ArticlePage.objects.filter(pk=self.pk, in_manchette=True).exists())
        vient_d_etre_mis_a_la_une_conf = self.in_manchette_conf and not (
            self.pk and ArticlePage.objects.filter(pk=self.pk, in_manchette_conf=True).exists())
        super().save(*args, **kwargs)
        if vient_d_etre_mis_a_la_une_conf or (
                vient_d_etre_mis_a_la_une and self.section_slug == 'principal'):
            self._laisser_place_a_la_une_conf()
        elif vient_d_etre_mis_a_la_une:
            self._laisser_place_a_la_une()
        # Sync in_carousel ↔ CarouselArticle, sur TOUS les sites.
        #
        # Le filtre valait `section_type__in=['sectoral', 'regional']` : la
        # confédération est `main`, si bien que cocher la case sur un article
        # confédéral ne produisait rien — alors que l'accueil de cnt-so.org a
        # bien un carrousel, qu'on ne pouvait remplir que depuis la fiche du
        # syndicat, écran où personne ne pense à aller. Arnaud, 31/08/2026 :
        # « il faut bien pouvoir remplir le carrousel et la une depuis la
        # création d'article ».
        if self.pk and self.section_slug:
            from django.db.models import Q
            section = SectionPage.objects.filter(
                Q(slug=self.section_slug) | Q(legacy_site_slug=self.section_slug),
            ).first()
            if section:
                already_in = CarouselArticle.objects.filter(page=section, article=self).exists()
                if self.in_carousel and not already_in:
                    # EN TÊTE, comme l'annonce l'aide de la case. L'article
                    # s'ajoutait en queue, et plus du tout une fois les cinq
                    # places prises, case cochée comprise : le 29 septembre
                    # d'Éducation n'apparaissait qu'en cinquième diapositive,
                    # derrière des textes d'avril (Arnaud, 24/09/2026). Les
                    # autres reculent d'un cran ; au-delà de cinq, le dernier
                    # sort du diaporama et redescend dans la page.
                    en_place = list(CarouselArticle.objects.filter(page=section)
                                    .order_by('sort_order', 'pk'))
                    for sortant in en_place[CAROUSEL_MAX - 1:]:
                        sortant.delete()
                        ArticlePage.objects.filter(pk=sortant.article_id).update(in_carousel=False)
                    for rang, item in enumerate(en_place[:CAROUSEL_MAX - 1], start=1):
                        if item.sort_order != rang:
                            CarouselArticle.objects.filter(pk=item.pk).update(sort_order=rang)
                    CarouselArticle.objects.create(page=section, article=self, sort_order=0)
                elif not self.in_carousel and already_in:
                    CarouselArticle.objects.filter(page=section, article=self).delete()

    def _laisser_place_a_la_une(self):
        """Au-delà de `MANCHETTE_MAX` articles à la une, le plus ancien coché
        redescend dans la page, case décochée.

        Même règle que le diaporama (24/09/2026) : sans elle, sa case restait
        cochée alors qu'il n'était plus affiché nulle part en tête.
        """
        slugs = {self.section_slug}
        section = SectionPage.objects.filter(
            models.Q(slug=self.section_slug) | models.Q(legacy_site_slug=self.section_slug),
        ).first()
        if section:
            slugs = section.slugs_contenu
        autres = list(ArticlePage.objects.filter(section_slug__in=slugs, in_manchette=True)
                      .exclude(pk=self.pk).order_by('-last_published_at', '-pk')
                      .values_list('pk', flat=True))
        sortants = autres[MANCHETTE_MAX - 1:]
        if sortants:
            ArticlePage.objects.filter(pk__in=sortants).update(in_manchette=False)

    def _laisser_place_a_la_une_conf(self):
        """Même règle pour la une de cnt-so.org, dont les six places sont
        partagées entre les articles de la conf (« À la une de mon syndicat »)
        et ceux des syndicats (« À la une de la confédération »).

        Un article de syndicat qui sort ne perd que sa case confédérale : sa
        place à la une de SON syndicat ne regarde pas la conf.
        """
        # Ne compte que ce que la une affiche (`HomeView`) : un article de
        # syndicat fermé, ou de la conf sans image, y prenait une place et en
        # chassait un visible (audit du 28/10/2026).
        autres = list(ArticlePage.objects.publics().filter(
            models.Q(section_slug='principal', in_manchette=True,
                     featured_image__isnull=False)
            | models.Q(in_manchette_conf=True),
        ).exclude(pk=self.pk).order_by('-last_published_at', '-pk')
            .values_list('pk', flat=True))
        sortants = autres[MANCHETTE_MAX - 1:]
        if sortants:
            ArticlePage.objects.filter(pk__in=sortants).update(in_manchette_conf=False)
            ArticlePage.objects.filter(pk__in=sortants, section_slug='principal').update(
                in_manchette=False)

    def get_context(self, request, *args, **kwargs):
        context = super().get_context(request, *args, **kwargs)
        context['article'] = self
        context['site'] = SectionPage.objects.filter(
            models.Q(legacy_site_slug=self.section_slug) | models.Q(slug=self.section_slug)
        ).first()

        related = (
            ArticlePage.objects
            .live()
            .filter(section_slug=self.section_slug, cms_categories__in=self.cms_categories.all())
            .exclude(pk=self.pk)
            .distinct()[:5]
        )
        context['related_articles'] = related

        first_cat = self.cms_categories.first()
        context['first_category'] = first_cat
        if first_cat:
            context['category_latest'] = (
                ArticlePage.objects.live()
                .filter(section_slug=self.section_slug, cms_categories=first_cat)
                .exclude(pk=self.pk)
                .order_by('-publication_date', '-first_published_at')[:5]
            )
        return context

    def get_template(self, request, *args, **kwargs):
        # Même gabarit que les vues publiques (content.views) : la préview
        # dans l'éditeur est ainsi fidèle au rendu réel de l'article.
        return 'content/article_detail.html'

    @property
    def signature(self):
        """Qui signe l'article : son syndicat, jamais une personne.

        Décision d'Arnaud (24/09/2026) : une signature collective n'expose aucun
        militant, et reste juste avec les comptes partagés. Déduite du syndicat
        plutôt que saisie : `author_name` portait surtout des identifiants
        WordPress (« cursive », « nicolas13 »…), recopiés dans le JSON-LD de
        chaque page, et restait vide sur tout article récent.
        """
        if self.section_slug in ('', 'principal'):
            return 'CNT-SO'
        from django.db.models import Q
        section = SectionPage.objects.filter(
            Q(slug=self.section_slug) | Q(legacy_site_slug=self.section_slug),
        ).only('title').first()
        return section.title if section else 'CNT-SO'

    def get_absolute_url(self):
        from django.urls import reverse, NoReverseMatch
        try:
            if self.section_slug and self.section_slug != 'principal':
                base = section_base_url(self.section_slug)
                if base:
                    return f'{base}/article/{self.slug}/'
                return reverse('content:site_article_detail',
                               kwargs={'site_slug': self.section_slug, 'slug': self.slug})
            return url_site_principal(
                reverse('content:article_detail', kwargs={'slug': self.slug}))
        except NoReverseMatch:
            return self.url or '/'

    def get_tract_url(self):
        """L'adresse du tract, sur le domaine du syndicat.

        Calculée comme `get_absolute_url`, et pour la même raison : bâtie par
        un simple `reverse`, elle portait le slug en préfixe (« /numerique/… »)
        et un syndicat à domaine autonome renvoyait alors son lecteur sur le
        domaine de la confédération, par redirection (constaté en production le
        18/08/2026, juste après la mise en ligne).
        """
        from django.urls import reverse, NoReverseMatch
        try:
            if self.section_slug and self.section_slug != 'principal':
                base = section_base_url(self.section_slug)
                if base:
                    return f'{base}/article/{self.slug}/tract/'
                return reverse('content:site_article_tract',
                               kwargs={'site_slug': self.section_slug, 'slug': self.slug})
            return url_site_principal(
                reverse('content:article_tract', kwargs={'slug': self.slug}))
        except NoReverseMatch:
            return ''

    def get_cms_edit_url(self):
        """URL d'édition dans l'interface CMS (Wagtail snippets)."""
        from django.urls import reverse
        return reverse('wagtailsnippets_cms_articlepage:edit', args=[self.pk])

    @property
    def published_at(self):
        return self.publication_date or self.first_published_at

    @property
    def categories(self):
        return self.cms_categories

    @property
    def tags(self):
        return self.cms_tags

    @property
    def meta_description(self):
        """Extrait/résumé pour les balises meta description et og:description.
        Priorité : excerpt saisi, sinon premier bloc de texte du corps —
        jamais le titre dupliqué (mauvais pour le référencement)."""
        if self.excerpt:
            return self.excerpt.strip()
        from django.utils.html import strip_tags
        for block in self.body:
            if block.block_type == 'rich_text':
                text = strip_tags(str(block.value)).strip()
                if text:
                    return text
        return ''

    # Versions servies à la place du fichier déposé. L'accueil pesait 3,6 Mo et
    # son image principale s'affichait en 19,7 s sur mobile (Lighthouse,
    # 24/09/2026) : chaque vignette envoyait l'original, jusqu'à 960 Ko.
    # 1200 px couvre le carrousel en pleine largeur et l'aperçu de partage.
    RENDITION_AFFICHAGE = 'max-1200x1200|format-webp'
    # Outlook ne lit pas le WebP, et tous les réseaux ne l'acceptent pas pour
    # l'aperçu d'un lien. Fond blanc : un PNG transparent virerait au noir.
    RENDITION_PARTAGE = 'max-1200x1200|bgcolor-ffffff|format-jpeg'

    def _url_rendition(self, filtre):
        """URL d'une version réduite, ou l'original si elle ne peut être faite
        (fichier absent du disque) : une vignette manquante ne doit pas faire
        tomber la page."""
        try:
            return self.featured_image.get_rendition(filtre).url
        except Exception:
            logger.warning("Rendition %s impossible pour l'image %s",
                           filtre, self.featured_image_id, exc_info=True)
            return self.featured_image.file.url

    @property
    def categorie_affichee(self):
        """L'étiquette de l'article dans les listes.

        Les articles repris d'un syndicat gardent souvent la catégorie
        confédérale qui les rangeait sous son nom. Sur le STUCS, le libellé
        « Syndicat des travailleur·euses uni·es de la culture et du spectacle
        (STUCS) » passait ainsi pour le titre de l'article (retours du STUCS,
        01/11/2026). Elle n'apprend rien au lecteur d'un syndicat : on l'écarte.
        """
        for categorie in self.cms_categories.all():
            if self.section_slug == 'principal' or categorie.section_slug != 'principal':
                return categorie
        return None

    @property
    def any_image_url(self):
        """Wagtail featured_image d'abord (version réduite), puis URL de
        l'image legacy (content.Media) en fallback."""
        if self.featured_image_id:
            return self._url_rendition(self.RENDITION_AFFICHAGE)
        return self._url_image_legacy()

    @property
    def image_partage_url(self):
        """Pour og:image, les données structurées et les courriels."""
        if self.featured_image_id:
            return self._url_rendition(self.RENDITION_PARTAGE)
        return self._url_image_legacy()

    @property
    def image_originale_url(self):
        """Le fichier tel que déposé — pour le téléchargement."""
        if self.featured_image_id:
            return self.featured_image.file.url
        return self._url_image_legacy()

    def _url_image_legacy(self):
        if self.legacy_article_id:
            from content.models import Article as LegacyArticle
            leg = LegacyArticle.objects.select_related('featured_image').filter(
                pk=self.legacy_article_id
            ).first()
            if leg and leg.featured_image:
                return leg.featured_image.url
        return None


class ContentPage(ContenuDeSyndicatMixin, Page):
    """Page statique — remplace content.Page."""

    body = StreamField(
        CorpsBlock(ARTICLE_BODY_BLOCKS),
        blank=True,
        use_json_field=True,
        verbose_name="La page",
        help_text="Le texte de la page. Le bouton + insère une image, un "
                  "encadré, une citation, un document à télécharger…",
    )
    excerpt = models.TextField(blank=True)
    featured_image = models.ForeignKey(
        'wagtailimages.Image',
        null=True, blank=True,
        on_delete=models.SET_NULL,
        related_name='+',
    )
    author_name = models.CharField(max_length=200, blank=True)
    section_slug = models.SlugField(max_length=100, blank=True, db_index=True)
    legacy_page_id = models.IntegerField(null=True, blank=True, db_index=True)

    # Le corps d'abord : il arrivait en quatrième position, après l'extrait,
    # l'image et l'auteur — c'est pourtant le seul champ pour lequel on ouvre
    # une page. Même correction que sur l'article (31/08/2026).
    content_panels = Page.content_panels + [
        FieldPanel('body'),
        FieldPanel('featured_image'),
        FieldPanel('excerpt'),
        FieldPanel('author_name'),
    ]
    promote_panels = Page.promote_panels + [
        FieldPanel('section_slug'),
        FieldPanel('legacy_page_id'),
    ]

    parent_page_types = ['cms.HomePage', 'cms.SectionPage']
    subpage_types = []

    class Meta:
        verbose_name = "Page de contenu"
        verbose_name_plural = "Pages de contenu"

    def save(self, *args, **kwargs):
        """Auto-rempli section_slug depuis la page parente."""
        if self.pk:
            parent = self.get_parent()
            if parent:
                specific = parent.specific
                if isinstance(specific, SectionPage):
                    # Slug Wagtail : c'est celui que portent tous les contenus.
                    # Utiliser le slug WordPress hérité (Numérique « stnum »,
                    # Éducation « fter ») rendrait la page invisible côté public.
                    self.section_slug = specific.slug
                else:
                    self.section_slug = 'principal'
        super().save(*args, **kwargs)

    def get_context(self, request, *args, **kwargs):
        context = super().get_context(request, *args, **kwargs)
        context['page'] = self
        context['site'] = SectionPage.objects.filter(
            models.Q(legacy_site_slug=self.section_slug) | models.Q(slug=self.section_slug)
        ).first()
        return context

    def get_template(self, request, *args, **kwargs):
        return 'cms/content_page.html'

    @property
    def meta_description(self):
        """Voir ArticlePage.meta_description : évite de dupliquer le titre."""
        if self.excerpt:
            return self.excerpt.strip()
        from django.utils.html import strip_tags
        for block in self.body:
            if block.block_type == 'rich_text':
                text = strip_tags(str(block.value)).strip()
                if text:
                    return text
        return ''


    def get_absolute_url(self):
        url = self.url or '/'
        if self.section_slug and self.section_slug != 'principal':
            base = section_base_url(self.section_slug)
            if base:
                # Sur le domaine autonome, l'URL canonique n'a pas le
                # préfixe de section (/numerique/x/ → https://domaine/x/)
                prefix = f'/{self.section_slug}/'
                if url.startswith(prefix):
                    return f'{base}/{url[len(prefix):]}'
                return f'{base}{url}'
        return url


# ── Sous-sites spécialisés (proxy) ───────────────────────────────────────────

#: Places du diaporama et de la une d'un syndicat (l'aide des cases les annonce).
CAROUSEL_MAX = 5
MANCHETTE_MAX = 6


class CarouselArticle(Orderable):
    """Article sélectionné pour le carrousel d'un sous-site (sectoriel ou régional)."""

    page = ParentalKey(
        'cms.SectionPage',
        on_delete=models.CASCADE,
        related_name='carousel_items',
    )
    article = models.ForeignKey(
        'cms.ArticlePage',
        on_delete=models.CASCADE,
        related_name='+',
        verbose_name="Article",
    )

    panels = [PageChooserPanel('article', page_type='cms.ArticlePage')]

    class Meta(Orderable.Meta):
        verbose_name = "Article du carrousel"


class RegionalSectionPage(SectionPage):
    """Union régionale — proxy de SectionPage, section_type forcé à 'regional'."""

    class Meta:
        proxy = True
        verbose_name = "Union régionale"
        verbose_name_plural = "Unions régionales"

    content_panels = SectionPage.content_panels + [
        MultiFieldPanel(
            [InlinePanel('carousel_items', label="Article", max_num=5)],
            heading="Carrousel d'articles mis en avant (max 5)",
        ),
    ]

    def save(self, *args, **kwargs):
        self.section_type = 'regional'
        super().save(*args, **kwargs)

    def get_template(self, request, *args, **kwargs):
        return 'content/sectoral_site_home.html'

    def get_context(self, request, *args, **kwargs):
        context = super().get_context(request, *args, **kwargs)
        context['carousel_articles'] = [
            ci.article for ci in self.carousel_items.select_related('article').all()
        ]
        context['rejoindre_url'] = self.get_rejoindre_url()
        return context


class SectoralSectionPage(SectionPage):
    """Syndicat sectoriel — proxy de SectionPage, section_type forcé à 'sectoral'."""

    class Meta:
        proxy = True
        verbose_name = "Syndicat sectoriel"
        verbose_name_plural = "Syndicats sectoriels"

    content_panels = SectionPage.content_panels + [
        MultiFieldPanel(
            [InlinePanel('carousel_items', label="Article", max_num=5)],
            heading="Carrousel d'articles mis en avant (max 5)",
        ),
    ]

    def save(self, *args, **kwargs):
        self.section_type = 'sectoral'
        super().save(*args, **kwargs)

    def get_template(self, request, *args, **kwargs):
        return 'content/sectoral_site_home.html'

    def get_context(self, request, *args, **kwargs):
        context = super().get_context(request, *args, **kwargs)
        context['carousel_articles'] = [
            ci.article for ci in self.carousel_items.select_related('article').all()
        ]
        context['rejoindre_url'] = self.get_rejoindre_url()
        return context


# ── Événements ────────────────────────────────────────────────────────────────

from django.utils import timezone as _tz


class Event(models.Model):
    """Événement affiché sur la page agenda d'un sous-site."""

    section = models.ForeignKey(
        SectionPage,
        on_delete=models.CASCADE,
        related_name='events',
        verbose_name="Section / syndicat",
    )
    title = models.CharField(max_length=255, verbose_name="Titre")
    date = models.DateField(verbose_name="Date de début")
    end_date = models.DateField(null=True, blank=True, verbose_name="Date de fin (optionnel)")
    time = models.TimeField(null=True, blank=True, verbose_name="Heure (optionnel)")
    location = models.CharField(max_length=255, blank=True, verbose_name="Lieu")
    latitude = models.FloatField(null=True, blank=True, verbose_name="Latitude")
    longitude = models.FloatField(null=True, blank=True, verbose_name="Longitude")
    description = models.TextField(blank=True, verbose_name="Description")
    url = models.URLField(blank=True, verbose_name="Lien (optionnel)", help_text="Lien vers plus d'infos")

    panels = [
        FieldPanel('section'),
        FieldPanel('title'),
        MultiFieldPanel([
            FieldRowPanel([FieldPanel('date'), FieldPanel('end_date')]),
            FieldPanel('time'),
        ], heading="Date et heure"),
        FieldPanel('location'),
        FieldRowPanel([FieldPanel('latitude'), FieldPanel('longitude')]),
        FieldPanel('description'),
        FieldPanel('url'),
    ]

    class Meta:
        verbose_name = "Événement"
        verbose_name_plural = "Événements"
        ordering = ['date', 'time']

    def __str__(self):
        return f"{self.date:%d/%m/%Y} — {self.title}"

    @property
    def is_past(self):
        from django.utils.timezone import now
        return self.date < now().date()


class EchecsDoubleAuth(models.Model):
    """Codes faux saisis pour un compte : la limitation des essais de cms/double_auth.py.

    Par COMPTE et non par appareil, contrairement à django-otp : un compte
    partagé porte un téléphone par personne, et chaque connexion réussie avec
    l'un compterait sinon comme un échec sur tous les autres.
    """

    user = models.OneToOneField(
        'auth.User', on_delete=models.CASCADE, related_name='echecs_double_auth')
    nombre = models.PositiveIntegerField(default=0)
    dernier = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "Échecs de double authentification"
        verbose_name_plural = "Échecs de double authentification"

    def __str__(self):
        return f"{self.user} : {self.nombre}"


class Implantation(models.Model):
    """Un lieu où un syndicat est implanté — carte interne, /cms/implantations/.

    Données sensibles (lieux, noms, téléphones de camarades) : jamais servies
    hors de /cms/, et seulement aux comptes qui ont `acceder_carte_implantations`
    (groupe « Carte des implantations », double authentification obligatoire).

    `type_implantation` et `entreprise` sont libres, avec suggestions : la carte
    regroupe sans tenir compte de la casse ni des espaces (« Amazon » = « amazon »).
    """

    syndicat = models.ForeignKey(
        SectionPage, on_delete=models.PROTECT, related_name='implantations',
        verbose_name="Syndicat")
    nom = models.CharField("Nom", max_length=200)
    type_implantation = models.CharField(
        "Type d'implantation", max_length=100, blank=True,
        help_text="Ex. : local syndical, section syndicale, adhérent·es sans section…")
    entreprise = models.CharField(
        "Entreprise / employeur", max_length=200, blank=True,
        help_text="Pour retrouver d'un coup toutes les implantations chez un même employeur.")
    adresse = models.CharField(
        "Adresse ou ville", max_length=300, blank=True,
        help_text="Une ville suffit si l'adresse précise n'est pas connue.")
    latitude = models.FloatField("Latitude")
    longitude = models.FloatField("Longitude")
    contact_nom = models.CharField("Personne à contacter", max_length=200, blank=True)
    telephone = models.CharField("Téléphone", max_length=40, blank=True)
    email = models.EmailField("E-mail", blank=True)
    texte_libre = models.TextField("Texte libre", blank=True)
    modifie_le = models.DateTimeField("Modifié le", auto_now=True)
    modifie_par = models.ForeignKey(
        'auth.User', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='+', verbose_name="Modifié par")

    class Meta:
        verbose_name = "Implantation"
        verbose_name_plural = "Implantations"
        ordering = ['syndicat__title', 'nom']
        permissions = [
            ('acceder_carte_implantations',
             "Peut voir et modifier la carte des implantations"),
        ]

    def __str__(self):
        return self.nom
