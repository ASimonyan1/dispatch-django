import re

from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from .models import Job
from .services import DISPATCHER, TECHNICIAN, claim_job, complete_job, create_job, roles_for


class JobForm(forms.ModelForm):
    class Meta:
        model = Job
        fields = ["title", "address", "priority", "description"]
        widgets = {
            "title": forms.TextInput(attrs={"placeholder": "Например, заменить доводчик"}),
            "address": forms.TextInput(attrs={"placeholder": "Улица, дом, подъезд"}),
            "description": forms.Textarea(attrs={"rows": 4}),
        }


def screen(request, template, *, status=200, **context):
    roles = roles_for(request.user)
    return render(request, f"jobs/{template}.html", {
        "dispatcher": DISPATCHER in roles,
        "technician": TECHNICIAN in roles,
        **context,
    }, status=status)


@login_required
def queue(request):
    roles_for(request.user)
    selected = request.GET.get("state", "new")
    filters = {**{key: Q(status=key) for key in Job.Status.values},
               "mine": Q(status=Job.Status.ACTIVE, assignee=request.user)}
    if selected not in filters:
        selected = "new"
    query = request.GET.get("q", "").strip()[:100]
    jobs = Job.objects.all()
    if query:
        # SQLite LIKE ignores case only for ASCII. Its Django REGEXP supports Unicode.
        literal = re.escape(query)
        jobs = jobs.filter(Q(title__iregex=literal) | Q(address__iregex=literal))
    counts = jobs.aggregate(**{key: Count("id", filter=f) for key, f in filters.items()})
    order = ["-priority", "created_at", "pk"] if selected == "new" else ["-claimed_at", "-pk"]
    jobs = jobs.filter(filters[selected]).select_related("assignee").order_by(*order)
    return screen(request, "queue", selected=selected, counts=counts, query=query,
                  page=Paginator(jobs, 12).get_page(request.GET.get("page")))


@login_required
def job_create(request):
    if DISPATCHER not in roles_for(request.user):
        raise PermissionDenied
    form = JobForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        job = create_job(request.user, **form.cleaned_data)
        return redirect("job_detail", pk=job.pk)
    return screen(request, "create", form=form)


def detail(request, pk, conflict=False):
    roles_for(request.user)
    job = get_object_or_404(Job.objects.select_related("assignee", "created_by"), pk=pk)
    return screen(request, "detail", job=job, events=job.events.select_related("actor"),
                  conflict=conflict, status=409 if conflict else 200)


@login_required
def job_detail(request, pk):
    return detail(request, pk)


def transition(request, pk, action):
    if not action(pk, request.user):
        return detail(request, pk, conflict=True)
    return redirect("job_detail", pk=pk)


@login_required
@require_POST
def claim(request, pk):
    return transition(request, pk, claim_job)


@login_required
@require_POST
def complete(request, pk):
    return transition(request, pk, complete_job)


@login_required
def report(request):
    if DISPATCHER not in roles_for(request.user):
        raise PermissionDenied
    staff = get_user_model().objects.filter(groups__name=TECHNICIAN).annotate(
        active=Count("assignments", filter=Q(assignments__status=Job.Status.ACTIVE)),
        done=Count("assignments", filter=Q(assignments__status=Job.Status.DONE)),
    ).order_by("-done", "username")
    return screen(request, "report", staff=staff, waiting=Job.objects.filter(status=Job.Status.NEW).count())
