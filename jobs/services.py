"""State transitions. An event and its state change always commit together."""
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.utils import timezone

from .models import Job, JobEvent

DISPATCHER = "dispatcher"
TECHNICIAN = "technician"


def roles_for(user):
    if not user.is_authenticated or not user.is_active:
        raise PermissionDenied
    roles = set(user.groups.values_list("name", flat=True)) & {DISPATCHER, TECHNICIAN}
    if not roles:
        raise PermissionDenied
    return roles


@transaction.atomic
def create_job(user, *, title, address, description="", priority=Job.Priority.NORMAL):
    if DISPATCHER not in roles_for(user):
        raise PermissionDenied
    job = Job.objects.create(
        created_by=user, title=title, address=address, description=description, priority=priority
    )
    job.events.create(actor=user, action=JobEvent.Action.CREATED)
    return job


@transaction.atomic
def claim_job(job_id, user):
    if TECHNICIAN not in roles_for(user):
        raise PermissionDenied
    # The predicate is part of the UPDATE. A stale browser cannot overwrite the winner.
    changed = Job.objects.filter(
        pk=job_id, status=Job.Status.NEW, assignee__isnull=True
    ).update(status=Job.Status.ACTIVE, assignee=user, claimed_at=timezone.now())
    if not changed:
        return False
    JobEvent.objects.create(job_id=job_id, actor=user, action=JobEvent.Action.CLAIMED)
    return True


@transaction.atomic
def complete_job(job_id, user):
    if TECHNICIAN not in roles_for(user):
        raise PermissionDenied
    active = Job.objects.filter(pk=job_id, status=Job.Status.ACTIVE)
    changed = active.filter(assignee=user).update(
        status=Job.Status.DONE, completed_at=timezone.now()
    )
    if not changed:
        if active.exists():
            raise PermissionDenied
        return False
    JobEvent.objects.create(job_id=job_id, actor=user, action=JobEvent.Action.COMPLETED)
    return True
