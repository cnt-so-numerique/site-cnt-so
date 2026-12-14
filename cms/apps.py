from django.apps import AppConfig


class CmsConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'cms'
    verbose_name = 'CMS Wagtail'

    def ready(self):
        from django.db.models.signals import post_save, pre_delete, pre_save

        def _retenir_l_etat_d_avant(sender, instance, **kwargs):
            instance._etait_actif = bool(instance.pk) and sender.objects.filter(
                pk=instance.pk, is_active=True).exists()

        def _sync_subscriber_to_ovh(sender, instance, created, **kwargs):
            """Répercute le consentement d'un abonné sur les listes OVH.

            Confirmé (is_active=True) → ajout à la première liste non pleine ;
            désactivé sur une fiche existante → retrait de toutes les listes.
            La création d'une fiche inactive (double opt-in en attente) ne
            touche pas à OVH.
            """
            from content.abonnes import desabonner, lettre_de, lignes_de_la_lettre
            from content.ovh_sync import ovh_subscribe

            if instance.is_active:
                chosen = ovh_subscribe(lettre_de(instance.site), instance.email)
                if chosen and chosen != instance.ovh_list:
                    # .update() pour ne pas re-déclencher post_save
                    from content.models import Subscriber as Sub
                    Sub.objects.filter(pk=instance.pk).update(ovh_list=chosen)
            elif not created and (instance._etait_actif or not any(
                    a.is_active for a in lignes_de_la_lettre(
                        lettre_de(instance.site), instance.email))):
                # Corriger le nom d'une ligne DÉJÀ inactive ne dit rien du
                # consentement si la personne est abonnée par une autre porte.
                # Sinon, on retente le retrait.
                #
                # `ovh_list` reste renseigné tant que le retrait n'a pas
                # abouti : c'est la trace qui permet de le retenter (purge,
                # suppression). Le vider sur un échec effaçait la seule preuve
                # que la personne était encore sur une liste (audit du
                # 28/10/2026).
                # Toutes les lignes de la personne pour cette lettre, pas
                # celle-ci seule : l'autre l'y aurait remise.
                desabonner(instance.site, instance.email)

        def _retirer_de_ovh_avant_suppression(sender, instance, **kwargs):
            """Supprimer un abonné doit aussi le retirer des listes OVH.

            Asymétrie relevée le 27/08/2026 : *désactiver* quelqu'un le
            retirait bien (post_save s'en charge), mais le *supprimer* ne
            retirait rien — l'objet disparaissait, aucun signal de mise à jour
            ne partait, et l'adresse restait chez OVH. Elle continuait donc de
            recevoir la lettre, sans plus aucune trace de consentement en base
            pour l'expliquer. Un rédacteur a le droit de supprimer un abonné
            depuis /cms/ : le geste est à portée de clic.

            `pre_delete` et non `post_delete` : on lit `site` et `email` tant
            que la ligne existe encore.

            **On ne retire que ce que le site a posé**, c'est-à-dire quand
            `ovh_list` est renseigné. Une adresse peut se trouver sur une liste
            par un autre chemin — les 5 895 adresses héritées de l'ancien
            WordPress n'ont jamais eu de ligne ici. Supprimer une ligne locale
            créée par erreur ne doit pas évincer la personne d'une liste qu'elle
            a rejointe autrement. Le cas s'est présenté le 27/08/2026 :
            `julien.huard@cnt-so.org` avait une ligne d'essai datée de mars ET
            une inscription légitime sur `news2` depuis l'import.

            La désactivation, elle, balaie bien toutes les listes : là, la
            personne retire son consentement et veut cesser de recevoir, quelle
            que soit la liste qui la porte. Supprimer une ligne est un geste
            d'administration ; se désabonner est un geste de la personne.

            Enregistrer ce récepteur désactive au passage le « fast delete » de
            Django, si bien qu'une suppression en masse passe aussi par ici.
            """
            from content.abonnes import lettre_de
            from content.ovh_sync import ovh_unsubscribe
            if not instance.ovh_list:
                return
            site = lettre_de(instance.site)
            if site is not None:
                ovh_unsubscribe(site, instance.email)

        # Import différé pour éviter les problèmes d'imports circulaires au démarrage
        from content.models import Subscriber
        pre_save.connect(_retenir_l_etat_d_avant, sender=Subscriber, weak=False)
        post_save.connect(_sync_subscriber_to_ovh, sender=Subscriber, weak=False)
        pre_delete.connect(_retirer_de_ovh_avant_suppression, sender=Subscriber,
                           weak=False)

        def _provision_new_section(sender, instance, created, **kwargs):
            """Un syndicat créé dans l'admin est gérable immédiatement :
            groupe redacteur_<slug>, permissions et collection de médias,
            sans repasser par setup_cms_permissions."""
            if created:
                from cms.provisioning import provision_section
                provision_section(instance)

        from cms.models import (
            RegionalSectionPage, SectionPage, SectoralSectionPage,
        )
        # post_save filtre sur la classe exacte : brancher aussi les proxies
        for model in (SectionPage, RegionalSectionPage, SectoralSectionPage):
            post_save.connect(_provision_new_section, sender=model, weak=False)
