from django.contrib.auth.models import User
from django.db.models.signals import post_save
from django.dispatch import receiver

from accounts.models import Account
from categories.defaults import create_default_categories


@receiver(post_save, sender=User)
def prepare_new_user(sender, instance, created, raw=False, **kwargs):
    """Todo usuário novo ganha conta e categorias padrão, venha de convite, admin ou comando."""
    # raw: carga de backup/fixture, que já traz os próprios registros.
    if created and not raw:
        Account.objects.get_or_create(user=instance, defaults={'name': instance.username})
        create_default_categories(instance)
