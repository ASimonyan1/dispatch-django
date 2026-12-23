from django.conf import settings
from django.db import models
from django.db.models import Q


class Job(models.Model):
    class Status(models.TextChoices):
        NEW = "new", "В очереди"
        ACTIVE = "active", "В работе"
        DONE = "done", "Выполнена"

    class Priority(models.TextChoices):
        NORMAL = "normal", "Обычная"
        URGENT = "urgent", "Срочная"

    title = models.CharField("Тема", max_length=120)
    address = models.CharField("Адрес выезда", max_length=180)
    description = models.TextField("Комментарий", blank=True, max_length=1500)
    priority = models.CharField("Срочность", max_length=8, choices=Priority, default=Priority.NORMAL)
    status = models.CharField(max_length=8, choices=Status, default=Status.NEW)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="submitted_jobs"
    )
    assignee = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="assignments",
        null=True, blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    claimed_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=["status", "-priority", "created_at"])]
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(status="new", assignee__isnull=True, claimed_at__isnull=True, completed_at__isnull=True)
                    | Q(status="active", assignee__isnull=False, claimed_at__isnull=False, completed_at__isnull=True)
                    | Q(status="done", assignee__isnull=False, claimed_at__isnull=False, completed_at__isnull=False)
                ),
                name="job_state_consistent",
            ),
        ]

    def __str__(self):
        return f"№{self.pk} {self.title}"


class JobEvent(models.Model):
    class Action(models.TextChoices):
        CREATED = "created", "Заявка создана"
        CLAIMED = "claimed", "Мастер взял заявку"
        COMPLETED = "completed", "Работа завершена"

    job = models.ForeignKey(Job, on_delete=models.CASCADE, related_name="events")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    action = models.CharField(max_length=12, choices=Action)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "pk"]
        constraints = [
            models.UniqueConstraint(fields=["job", "action"], name="one_event_per_transition"),
        ]
