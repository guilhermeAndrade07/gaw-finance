"""Os arquivos estáticos precisam montar com o armazenamento de produção.

Em desenvolvimento e nos testes o storage é o simples, que aceita tudo. O de produção
(manifesto com hash) para o deploy se um CSS ou JS citar um arquivo que não existe.
"""
import re
import tempfile
from pathlib import Path

from django.conf import settings
from django.contrib.staticfiles.storage import staticfiles_storage
from django.core.management import call_command
from django.test import SimpleTestCase, override_settings


STATIC_TAG = re.compile(r"""{%\s*static\s+['"]([^'"]+)['"]""")


def template_static_paths():
    """Caminhos citados em {% static %} nos templates do projeto."""
    paths = set()
    for template in Path(settings.BASE_DIR).glob('*/templates/**/*.html'):
        paths.update(STATIC_TAG.findall(template.read_text(encoding='utf-8')))
    return sorted(paths)


class ProductionStaticFilesTests(SimpleTestCase):
    def test_collectstatic_with_manifest_storage(self):
        with tempfile.TemporaryDirectory() as root, override_settings(
            STATIC_ROOT=root,
            STORAGES={
                'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
                'staticfiles': {
                    'BACKEND': 'django.contrib.staticfiles.storage.ManifestStaticFilesStorage',
                },
            },
        ):
            call_command('collectstatic', interactive=False, verbosity=0)
            paths = template_static_paths()
            self.assertIn('app/css/apple-skin.css', paths)
            for path in paths:
                with self.subTest(path=path):
                    # Sem entrada no manifesto (pasta ou arquivo inexistente), url() levanta ValueError.
                    staticfiles_storage.url(path)
