"""Les documents publics sont envoyés par Caddy, pas par un worker."""
import shutil
import tempfile

from django.core.files.base import ContentFile
from django.test import TestCase, override_settings
from wagtail.documents import get_document_model
from wagtail.models import Collection, CollectionViewRestriction


class DocumentsServisParCaddy(TestCase):

    def setUp(self):
        dossier = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, dossier)
        reglage = override_settings(MEDIA_ROOT=dossier)
        reglage.enable()
        self.addCleanup(reglage.disable)
        self.racine = Collection.get_first_root_node()

    def document(self, nom, collection=None):
        return get_document_model().objects.create(
            title=nom, collection=collection or self.racine,
            file=ContentFile(b'contenu', name=nom))

    def test_pdf_public_redirige(self):
        doc = self.document('tract.pdf')
        r = self.client.get(doc.url)
        self.assertEqual((r.status_code, r['Location']), (302, doc.file.url))
        self.assertTrue(r['Location'].startswith('/media/documents/'))

    def test_extension_en_majuscules(self):
        self.assertEqual(self.client.get(self.document('T.PDF').url).status_code, 302)

    def test_type_refuse_par_caddy_reste_servi_par_django(self):
        for nom in ('a.zip', 'a.epub', 'a.csv', 'a.txt', 'a.rtf'):
            r = self.client.get(self.document(nom).url)
            self.assertEqual((nom, r.status_code), (nom, 200))
            self.assertEqual(b''.join(r.streaming_content), b'contenu')

    def test_mauvais_nom_reste_introuvable(self):
        doc = self.document('tract.pdf')
        self.assertEqual(self.client.get(f'/documents/{doc.pk}/autre.pdf').status_code, 404)

    def test_collection_restreinte_ne_donne_jamais_l_adresse_directe(self):
        for enfant in (False, True):
            coll = self.racine.add_child(name=f'privée {enfant}')
            CollectionViewRestriction.objects.create(
                collection=coll, restriction_type='password', password='x')
            if enfant:
                coll = coll.add_child(name='dessous')
            doc = self.document(f'secret{enfant}.pdf', coll)
            r = self.client.get(doc.url)
            self.assertNotEqual(r.status_code, 302)
            self.assertNotIn('/media/', r.content.decode())
            session = self.client.session
            session['passed_collection_view_restrictions'] = [
                CollectionViewRestriction.objects.latest('pk').pk]
            session.save()
            r = self.client.get(doc.url)
            self.assertEqual(r.status_code, 200)
            self.assertEqual(b''.join(r.streaming_content), b'contenu')
