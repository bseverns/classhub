"""Clean up unreferenced uploads only after a successful database commit."""

from django.db import transaction
from django.db.models.signals import post_delete, post_save, pre_save

from .models import LessonAsset, LessonVideo, Submission


_FILE_FIELDS = {Submission: "file", LessonAsset: "file", LessonVideo: "video_file"}


def _schedule_cleanup(sender, name, using):
    if not name:
        return
    storage = sender._meta.get_field(_FILE_FIELDS[sender]).storage

    def delete_if_unreferenced():
        # All three fields share the default storage namespace, including cloned rows.
        for model, field in _FILE_FIELDS.items():
            if model.objects.using(using).filter(**{field: name}).exists():
                return
        storage.delete(name)

    transaction.on_commit(delete_if_unreferenced, using=using, robust=True)


def _remember_previous_file(sender, instance, using, raw, update_fields, **kwargs):
    field = _FILE_FIELDS[sender]
    instance._previous_storage_key = None
    if instance.pk and not raw and (update_fields is None or field in update_fields):
        instance._previous_storage_key = (
            sender.objects.using(using).filter(pk=instance.pk).values_list(field, flat=True).first()
        )


def _file_saved(sender, instance, using, **kwargs):
    old_name = instance._previous_storage_key
    if old_name and old_name != getattr(instance, _FILE_FIELDS[sender]).name:
        _schedule_cleanup(sender, old_name, using)


def _file_deleted(sender, instance, using, **kwargs):
    _schedule_cleanup(sender, getattr(instance, _FILE_FIELDS[sender]).name, using)


for model in _FILE_FIELDS:
    pre_save.connect(_remember_previous_file, sender=model)
    post_save.connect(_file_saved, sender=model)
    post_delete.connect(_file_deleted, sender=model)
