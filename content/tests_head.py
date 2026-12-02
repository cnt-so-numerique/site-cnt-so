"""Les réponses à HEAD n'ont pas de corps (sonde UptimeRobot)."""
import io

from django.conf import settings
from django.http import FileResponse, HttpResponse, StreamingHttpResponse
from django.test import RequestFactory, SimpleTestCase

from cntso.middleware import HeadSansCorps


class HeadSansCorpsTests(SimpleTestCase):

    def passe(self, methode, reponse):
        requete = getattr(RequestFactory(), methode)('/')
        return HeadSansCorps(lambda r: reponse)(requete)

    def test_head_perd_son_corps_et_garde_ses_entetes(self):
        r = self.passe('head', HttpResponse(b'abc', headers={'Content-Length': '3'}))
        self.assertEqual(r.content, b'')
        self.assertEqual(r['Content-Length'], '3')

    def test_get_intact(self):
        self.assertEqual(self.passe('get', HttpResponse(b'abc')).content, b'abc')

    def test_head_en_flux(self):
        r = self.passe('head', StreamingHttpResponse([b'abc']))
        self.assertEqual(b''.join(r.streaming_content), b'')

    def test_head_d_un_fichier_le_ferme_et_ne_l_envoie_pas(self):
        fichier = io.BytesIO(b'abc')
        r = self.passe('head', FileResponse(fichier))
        self.assertIsNone(r.file_to_stream)
        r.close()
        self.assertTrue(fichier.closed)

    def test_en_tete_de_la_liste(self):
        self.assertEqual(settings.MIDDLEWARE[0], 'cntso.middleware.HeadSansCorps')
