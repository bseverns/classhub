"""Coursepack replacement footprint and student-work protection."""

from django.db.models import Q

from hub.models import Class, Material, StudentMaterialResponse, StudentOutcomeEvent, Submission


def replacement_impact(classroom: Class) -> dict[str, int]:
    materials = Material.objects.filter(module__classroom=classroom)
    return {
        "modules": classroom.modules.count(),
        "materials": materials.count(),
        "submissions": Submission.objects.filter(material__in=materials).count(),
        "responses": StudentMaterialResponse.objects.filter(material__in=materials).count(),
        "linked_outcomes": StudentOutcomeEvent.objects.filter(
            Q(module__classroom=classroom) | Q(material__in=materials)
        ).count(),
    }


def locked_replacement_impact(classroom: Class) -> dict[str, int]:
    # Lock FK parents top-down before counting. A concurrent child cannot commit
    # after the check and then be picked up by Django's cascade collector.
    Class.objects.select_for_update().get(pk=classroom.pk)
    for parents in (classroom.modules.all(), Material.objects.filter(module__classroom=classroom)):
        list(parents.order_by("pk").select_for_update().values_list("pk", flat=True))
    return replacement_impact(classroom)
