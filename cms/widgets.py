from django import forms
from django.utils.html import format_html, format_html_join, mark_safe

# Couleurs prises dans le thème de l'admin Wagtail (variables CSS), pas en
# dur : un fond blanc fixe sous le texte clair du thème sombre rendait les
# noms de listes illisibles (10/12/2026).
_BOITE = (
    'border:1px solid var(--w-color-border-field-default);border-radius:6px;'
    'padding:.75rem 1rem;background:var(--w-color-surface-field);'
    'color:var(--w-color-text-context);max-width:520px;'
)
_DISCRET = 'color:var(--w-color-text-placeholder);font-size:.8rem;'


class OVHMailingListWidget(forms.Widget):
    """
    Widget multi-sélection pour les listes mails OVH.
    Stocke les noms sélectionnés sous forme de chaîne séparée par des virgules.
    Les choix sont chargés dynamiquement depuis l'API OVH à chaque rendu.
    """

    def _load_choices(self):
        try:
            from cms.ovh_client import list_mailing_lists
            return sorted(list_mailing_lists())
        except Exception:
            return None  # None = erreur API

    def format_value(self, value):
        if not value:
            return []
        # Ordre de saisie conservé, sans doublon.
        return list(dict.fromkeys(v.strip() for v in value.split(',') if v.strip()))

    def value_from_datadict(self, data, files, name):
        selected = data.getlist(name)
        return ','.join(selected)

    def render(self, name, value, attrs=None, renderer=None):
        selected = self.format_value(value)
        choices = self._load_choices()

        if choices is None:
            hidden = format_html('<input type="hidden" name="{}" value="{}">', name, value or '')
            return format_html(
                '<div style="border:1px solid #fca5a5;border-radius:6px;padding:.75rem 1rem;background:#fef2f2;color:#b91c1c;font-size:.875rem;">'
                '⚠️ Impossible de charger les listes OVH (vérifiez la connexion API). '
                'Réglage actuel conservé : {}'
                '{}</div>',
                ', '.join(selected) or 'aucune liste', hidden
            )

        # Une liste enregistrée mais absente chez OVH (supprimée, renommée,
        # faute de frappe d'avant ce widget) reste affichée et cochée : sans
        # case, le simple fait d'enregistrer la fiche l'effaçait sans le dire.
        absentes = [n for n in selected if n not in choices]
        noms = choices + absentes

        if not noms:
            return format_html('<div style="{}{}">Aucune liste OVH disponible.</div>',
                               mark_safe(_BOITE), mark_safe(_DISCRET))

        items = []
        for list_name in noms:
            coche = list_name in selected
            items.append(format_html(
                '<label style="display:flex;align-items:center;gap:.6rem;cursor:pointer;'
                'padding:.3rem .5rem;border-radius:4px;{bg}">'
                '<input type="checkbox" name="{name}" value="{val}" {checked} '
                'style="width:15px;height:15px;flex:none;accent-color:#e63946;">'
                '<span style="font-family:monospace;font-size:.9rem;{gras}">{val}</span>'
                '<span style="{discret}">@cnt-so.info{absente}</span>'
                '</label>',
                bg=mark_safe('background:rgba(230,57,70,.18);' if coche else ''),
                gras=mark_safe('font-weight:700;' if coche else ''),
                name=name, val=list_name,
                checked=mark_safe('checked' if coche else ''),
                discret=mark_safe(_DISCRET),
                absente=' — introuvable chez OVH' if list_name in absentes else '',
            ))

        # Le récapitulatif en tête : la boîte défile, les cases cochées
        # peuvent être hors de vue.
        if selected:
            recap = format_html(
                '<p style="margin:0 0 .5rem;font-size:.85rem;">Cochées : {}</p>',
                format_html_join(', ', '<strong style="font-family:monospace;">{}</strong>',
                                 ((n,) for n in selected)),
            )
        else:
            recap = format_html('<p style="margin:0 0 .5rem;{}">Aucune liste cochée.</p>',
                                mark_safe(_DISCRET))

        return format_html(
            '<div style="{}">{}<div style="max-height:22rem;overflow-y:auto;'
            'display:flex;flex-direction:column;gap:.1rem;">{}</div></div>',
            mark_safe(_BOITE), recap, mark_safe(''.join(str(i) for i in items)),
        )
