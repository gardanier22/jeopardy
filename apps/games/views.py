from django.contrib import messages
from django.db.models import Count, Exists, F, Max, OuterRef, Prefetch, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_GET, require_POST

from . import services
from .builder import save_builder
from .forms import GameCreateForm, GameDetailsForm
from .models import Category, GameTemplate, GameVersion, LockedContentError, Round, Tag
from .rules import WagerRule


# --- Library ----------------------------------------------------------------


LIBRARY_VIEWS = {"new": "Not played", "played": "Played", "all": "All"}


def library(request):
    q = request.GET.get("q", "").strip()
    tag = request.GET.get("tag", "")
    show_archived = request.GET.get("archived") == "1"
    view = request.GET.get("view", "new")
    if view not in LIBRARY_VIEWS:
        view = "new"

    templates = (
        GameTemplate.objects.filter(is_archived=show_archived)
        .prefetch_related("tags")
        .annotate(
            latest_number=Max("versions__number", filter=Q(versions__status="published")),
            version_count=Count("versions", distinct=True),
            times_played=Count(
                "versions__sessions", filter=Q(versions__sessions__status="completed"), distinct=True
            ),
            last_played=Max("versions__sessions__ended_at", filter=Q(versions__sessions__status="completed")),
            has_draft=Exists(GameVersion.objects.filter(template=OuterRef("pk"), status="draft")),
        )
    )
    if q:
        templates = templates.filter(
            Q(title__icontains=q) | Q(description__icontains=q) | Q(tags__name__icontains=q)
        ).distinct()
    if tag:
        templates = templates.filter(tags__slug=tag)

    # Not played / Played / All tabs. "Played" = at least one completed game, any version.
    counts = {
        "new": templates.filter(times_played=0).count(),
        "played": templates.filter(times_played__gt=0).count(),
        "all": templates.count(),
    }
    if view == "new":
        templates = templates.filter(times_played=0).order_by("-updated_at")
    elif view == "played":
        templates = templates.filter(times_played__gt=0).order_by("-last_played")
    else:
        templates = templates.order_by(F("last_played").desc(nulls_first=True), "-updated_at")

    return render(
        request,
        "games/library.html",
        {
            "templates": templates,
            "tags": Tag.objects.filter(templates__isnull=False).distinct(),
            "q": q,
            "active_tag": tag,
            "show_archived": show_archived,
            "view": view,
            "views": [(key, label, counts[key]) for key, label in LIBRARY_VIEWS.items()],
        },
    )


def create(request):
    form = GameCreateForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        shapes = {
            Round.Kind.JEOPARDY: services.BoardShape(d["j_categories"], d["j_values"], d["j_daily_doubles"]),
            Round.Kind.DOUBLE: services.BoardShape(d["dj_categories"], d["dj_values"], d["dj_daily_doubles"]),
        }
        template = services.create_template(d["title"], d["description"], shapes=shapes)
        template.tags.set(services.parse_tags(d["tags"]))
        version = template.versions.get()
        version.allow_negative_scores = d["allow_negative_scores"]
        version.allow_skip = d["allow_skip"]
        version.timer_seconds = d["timer_seconds"]
        version.daily_double_wager_rule = d["daily_double_wager_rule"]
        version.save()
        messages.success(request, "Game created. Fill in the board, then publish it when it's ready.")
        return redirect("games:builder", version_pk=version.pk)
    return render(request, "games/create.html", {"form": form})


def detail(request, pk):
    template = get_object_or_404(GameTemplate.objects.prefetch_related("tags"), pk=pk)
    versions = template.versions.annotate(
        times_played=Count("sessions", filter=Q(sessions__status="completed"))
    ).order_by("-number")

    form = GameDetailsForm(instance=template, initial={"tags": services.tags_as_text(template)})
    if request.method == "POST":
        form = GameDetailsForm(request.POST, instance=template)
        if form.is_valid():
            form.save()
            template.tags.set(services.parse_tags(form.cleaned_data["tags"]))
            messages.success(request, "Game details saved.")
            return redirect("games:detail", pk=pk)

    return render(
        request,
        "games/detail.html",
        {
            "template": template,
            "versions": versions,
            "draft": template.draft,
            "latest": template.latest_published,
            "form": form,
        },
    )


@require_POST
def edit(request, pk):
    """Open the draft, creating one from the latest published version if needed."""
    template = get_object_or_404(GameTemplate, pk=pk)
    draft = template.draft
    if draft is None:
        draft = services.start_new_version(
            template.latest_published, change_note=request.POST.get("change_note", "")[:200]
        )
        messages.info(
            request,
            f"Started version {draft.number}. Games already played keep the old version.",
        )
    return redirect("games:builder", version_pk=draft.pk)


@require_POST
def duplicate(request, pk):
    template = get_object_or_404(GameTemplate, pk=pk)
    copy = services.duplicate_template(template)
    messages.success(request, f"Created “{copy.title}”. Rename it and make your changes.")
    return redirect("games:builder", version_pk=copy.versions.get().pk)


@require_POST
def archive(request, pk):
    template = get_object_or_404(GameTemplate, pk=pk)
    template.is_archived = not template.is_archived
    template.save(update_fields=["is_archived"])
    messages.success(request, f"{'Hid' if template.is_archived else 'Restored'} “{template.title}”.")
    return redirect("games:library")


@require_POST
def discard_draft(request, version_pk):
    version = get_object_or_404(GameVersion, pk=version_pk, status=GameVersion.Status.DRAFT)
    template = services.discard_draft(version)
    messages.success(request, "Draft discarded.")
    if template is None:
        return redirect("games:library")
    return redirect("games:detail", pk=template.pk)


# --- Builder ----------------------------------------------------------------


def _load_rounds(version):
    return sorted(
        version.rounds.exclude(kind=Round.Kind.SUDDEN_DEATH).prefetch_related(
            Prefetch("categories", queryset=Category.objects.prefetch_related("clues"))
        ),
        key=lambda r: r.sort_index,
    )


def builder(request, version_pk):
    version = get_object_or_404(GameVersion.objects.select_related("template"), pk=version_pk)
    if version.is_locked:
        return redirect("games:version", version_pk=version.pk)

    tab = request.POST.get("tab") or request.GET.get("tab") or "J"
    if request.method == "POST":
        result = save_builder(version, request.POST)
        for err in result.errors:
            messages.error(request, err)

        op = request.POST.get("op", "save")
        try:
            if request.POST.get("reuse_source") and request.POST.get("reuse_target"):
                target = get_object_or_404(Category, pk=request.POST["reuse_target"], round__version=version)
                source = get_object_or_404(Category, pk=request.POST["reuse_source"])
                services.reuse_category(target, source)
                messages.success(request, f"Copied “{source.title}” into column {target.position + 1}.")
            elif op.startswith("add_category:"):
                rnd = get_object_or_404(Round, pk=op.split(":")[1], version=version)
                services.add_category(rnd)
                tab = rnd.kind
            elif op.startswith("remove_category:"):
                cat = get_object_or_404(Category, pk=op.split(":")[1], round__version=version)
                tab = cat.round.kind
                services.remove_category(cat)
            elif op == "publish" and result.ok:
                report = services.publish_version(version)
                if report.ok:
                    messages.success(request, f"Published version {version.number}. It's ready to play!")
                    return redirect("games:detail", pk=version.template_id)
                messages.error(request, "Not published yet – finish the items listed below first.")
            elif op == "save" and result.ok:
                messages.success(request, "Saved.")
        except (ValueError, LockedContentError) as exc:
            messages.error(request, str(exc))
        return redirect(f"{reverse('games:builder', args=[version.pk])}?tab={tab}")

    rounds = _load_rounds(version)
    for r in rounds:
        r.dd_marked = sum(c.is_daily_double for cat in r.categories.all() for c in cat.clues.all())
    report = services.validate_version(version)
    return render(
        request,
        "games/builder.html",
        {
            "version": version,
            "template": version.template,
            "rounds": rounds,
            "report": report,
            "tab": tab,
            "wager_choices": WagerRule.CHOICES,
        },
    )


def version_view(request, version_pk):
    version = get_object_or_404(GameVersion.objects.select_related("template"), pk=version_pk)
    return render(
        request,
        "games/version.html",
        {"version": version, "template": version.template, "rounds": _load_rounds(version)},
    )


@require_GET
def category_search(request):
    """HTMX partial: categories from published games that can be copied into a draft."""
    exclude = GameVersion.objects.filter(pk=request.GET.get("exclude")).first()
    results = services.reusable_categories(request.GET.get("q", ""), exclude_version=exclude)
    return render(request, "games/_category_results.html", {"results": results})
