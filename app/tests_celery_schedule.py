"""Toda rotina agendada precisa existir no Celery com o mesmo nome.

O worker descarta em silêncio tarefas com nome desconhecido: a rotina parece
agendada, mas nunca executa.
"""
from django.conf import settings
from django.test import SimpleTestCase

from app.celery import app as celery_app


class CeleryScheduleTests(SimpleTestCase):
    def test_every_scheduled_task_is_registered(self):
        celery_app.loader.import_default_modules()

        for name, entry in settings.CELERY_BEAT_SCHEDULE.items():
            with self.subTest(schedule=name):
                self.assertIn(entry['task'], celery_app.tasks)
