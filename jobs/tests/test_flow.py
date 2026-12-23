from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, TestCase
from django.urls import reverse

from jobs.models import Job


class DispatchFlowTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", stdout=StringIO())
        cls.dispatcher = get_user_model().objects.get(username="dispatcher")
        cls.technician = get_user_model().objects.get(username="tech2")

    def test_seed_never_resets_existing_accounts(self):
        with self.assertRaises(CommandError):
            call_command("seed_demo", stdout=StringIO())
        self.assertEqual(Job.objects.count(), 7)
        self.assertEqual(get_user_model().objects.count(), 3)

    def test_create_claim_complete_report(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.dispatcher)
        url = reverse("job_create")
        self.assertContains(client.get(url), "Создать заявку")
        fields = {"title": "Проверить отопление", "address": "ул. Новая, 2", "priority": "urgent"}
        self.assertEqual(client.post(url, fields).status_code, 403)
        response = client.post(url, fields, HTTP_X_CSRFTOKEN=client.cookies["csrftoken"].value)
        job = Job.objects.get(title=fields["title"])
        detail = reverse("job_detail", args=[job.pk])
        self.assertRedirects(response, detail)
        self.assertContains(client.get(reverse("queue")), job.title)

        client.force_login(self.technician)
        self.assertContains(client.get(detail), "Взять в работу")
        token = client.cookies["csrftoken"].value
        take = reverse("claim", args=[job.pk])
        self.assertRedirects(client.post(take, HTTP_X_CSRFTOKEN=token), detail)
        self.assertContains(client.post(take, HTTP_X_CSRFTOKEN=token), "Статус уже изменился", status_code=409)
        self.assertContains(client.get(reverse("queue"), {"state": "mine"}), job.title)
        finish = reverse("complete", args=[job.pk])
        self.assertRedirects(client.post(finish, HTTP_X_CSRFTOKEN=token), detail)
        self.assertEqual(list(job.events.values_list("action", flat=True)), ["created", "claimed", "completed"])

        client.force_login(self.dispatcher)
        report = client.get(reverse("report"))
        self.assertEqual(report.context["waiting"], 4)
        counts = {person.username: (person.active, person.done) for person in report.context["staff"]}
        self.assertEqual(counts, {"tech1": (1, 1), "tech2": (1, 1)})
