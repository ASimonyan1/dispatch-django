from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from django.contrib.auth.models import Group, User
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, connections, transaction
from django.db.models.signals import pre_save
from django.test import TestCase, TransactionTestCase
from django.urls import reverse

from jobs.models import Job, JobEvent
from jobs.services import claim_job, complete_job, create_job


def member(username, role):
    user = User.objects.create_user(username=username)
    user.groups.add(Group.objects.get_or_create(name=role)[0])
    return user


def new_job(dispatcher):
    return create_job(dispatcher, title="Проверить домофон", address="Лесная, 12")


class JobBoundaries(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.dispatcher = member("desk", "dispatcher")
        cls.first = member("alex", "technician")
        cls.second = member("sasha", "technician")
        cls.job = new_job(cls.dispatcher)

    def test_account_without_role_cannot_view_queue_or_claim(self):
        guest = User.objects.create_user(username="pending")
        self.client.force_login(guest)
        self.assertEqual(self.client.get(reverse("queue")).status_code, 403)
        with self.assertRaises(PermissionDenied):
            claim_job(self.job.pk, guest)
        self.job.refresh_from_db()
        self.assertIsNone(self.job.assignee)

    def test_database_rejects_active_job_without_assignee(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Job.objects.filter(pk=self.job.pk).update(
                status="active", claimed_at=self.job.created_at
            )
        self.job.refresh_from_db()
        self.assertEqual(self.job.status, "new")

    def test_dispatcher_cannot_take_a_job(self):
        self.client.force_login(self.dispatcher)
        response = self.client.post(reverse("claim", args=[self.job.pk]))
        self.assertEqual(response.status_code, 403)
        self.job.refresh_from_db()
        self.assertEqual(self.job.status, "new")
        self.assertFalse(self.job.events.filter(action="claimed").exists())

    def test_get_cannot_change_job_state(self):
        self.client.force_login(self.first)
        for action in ("claim", "complete"):
            with self.subTest(action=action):
                response = self.client.get(reverse(action, args=[self.job.pk]))
                self.assertEqual(response.status_code, 405)
        self.job.refresh_from_db()
        self.assertEqual(self.job.status, "new")

    def test_search_ignores_cyrillic_case_in_title_and_address(self):
        self.client.force_login(self.first)
        other = create_job(self.dispatcher, title="Замена лампы", address="Полевая, 9")
        for query in ("ДОМОФОН", "лесная"):
            with self.subTest(query=query):
                response = self.client.get(reverse("queue"), {"q": query})
                self.assertContains(response, self.job.title)
                self.assertNotContains(response, other.title)
                self.assertEqual(response.context["counts"]["new"], 1)

    def test_search_treats_punctuation_as_literal_text(self):
        self.client.force_login(self.first)
        job = create_job(self.dispatcher, title="Проверить метку .*", address="Садовая")
        response = self.client.get(reverse("queue"), {"q": ".*"})
        self.assertContains(response, job.title)
        self.assertNotContains(response, self.job.title)

    def test_invalid_form_does_not_create_job_or_history(self):
        self.client.force_login(self.dispatcher)
        url = reverse("job_create")
        data = {
            "title": "Установить замок",
            "address": "Полевая, 9",
            "priority": "normal",
        }
        events_before = JobEvent.objects.count()
        invalid = {"title": "   ", "address": "", "priority": "unknown"}
        for field, value in invalid.items():
            with self.subTest(field=field):
                response = self.client.post(url, {**data, field: value})
                self.assertEqual(response.status_code, 200)
                self.assertIn(field, response.context["form"].errors)
                self.assertEqual(Job.objects.count(), 1)
                self.assertEqual(JobEvent.objects.count(), events_before)

    def test_creation_ignores_client_supplied_state_and_ownership(self):
        self.client.force_login(self.dispatcher)
        data = {
            "title": "Заменить лампу",
            "address": "Полевая, 9",
            "priority": "urgent",
            "status": "done",
            "created_by": self.second.pk,
            "assignee": self.first.pk,
        }
        response = self.client.post(reverse("job_create"), data)
        self.assertEqual(response.status_code, 302)
        created = Job.objects.get(title=data["title"])
        self.assertEqual(created.created_by, self.dispatcher)
        self.assertEqual(created.status, "new")
        self.assertIsNone(created.assignee)
        self.assertIsNone(created.completed_at)
        self.assertEqual(created.events.get().actor, self.dispatcher)

    def test_only_assignee_can_finish_an_active_job(self):
        self.assertTrue(claim_job(self.job.pk, self.first))
        self.client.force_login(self.second)
        response = self.client.post(reverse("complete", args=[self.job.pk]))
        self.assertEqual(response.status_code, 403)
        self.job.refresh_from_db()
        self.assertEqual(self.job.assignee, self.first)
        self.assertEqual(self.job.status, "active")
        self.assertIsNone(self.job.completed_at)
        self.assertFalse(self.job.events.filter(action="completed").exists())

    def test_done_job_cannot_be_completed_twice_or_reclaimed(self):
        self.assertTrue(claim_job(self.job.pk, self.first))
        self.assertTrue(complete_job(self.job.pk, self.first))
        self.job.refresh_from_db()
        finished_at = self.job.completed_at
        self.assertFalse(complete_job(self.job.pk, self.first))
        self.assertFalse(claim_job(self.job.pk, self.second))
        self.job.refresh_from_db()
        self.assertEqual(self.job.status, "done")
        self.assertEqual(self.job.assignee, self.first)
        self.assertEqual(self.job.completed_at, finished_at)
        self.assertEqual(self.job.events.filter(action="completed").count(), 1)

    def test_failed_history_write_rolls_back_assignment(self):
        def fail_write(**kwargs):
            raise RuntimeError("history unavailable")

        pre_save.connect(fail_write, sender=JobEvent)
        try:
            with self.assertRaisesMessage(RuntimeError, "history unavailable"):
                claim_job(self.job.pk, self.first)
        finally:
            pre_save.disconnect(fail_write, sender=JobEvent)
        self.job.refresh_from_db()
        self.assertEqual(self.job.status, "new")
        self.assertIsNone(self.job.assignee)
        self.assertIsNone(self.job.claimed_at)
        self.assertFalse(self.job.events.filter(action="claimed").exists())


class ConcurrentClaims(TransactionTestCase):
    def test_two_technicians_get_one_assignment_and_one_event(self):
        job = new_job(member("desk", "dispatcher"))
        team = [member(name, "technician") for name in ("alex", "sasha")]
        start = Barrier(2, timeout=10)

        def attempt(user):
            try:
                start.wait()
                return claim_job(job.pk, user)
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(attempt, team))

        self.assertCountEqual(results, [True, False])
        winner = team[results.index(True)]
        job.refresh_from_db()
        self.assertEqual(job.status, "active")
        self.assertEqual(job.assignee, winner)
        self.assertIsNotNone(job.claimed_at)
        self.assertEqual(job.events.get(action="claimed").actor, winner)
