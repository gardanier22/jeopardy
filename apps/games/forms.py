from django import forms

from .models import GameTemplate
from .rules import (
    DEFAULT_CATEGORY_COUNT,
    DEFAULT_DOUBLE_DAILY_DOUBLES,
    DEFAULT_DOUBLE_VALUES,
    DEFAULT_JEOPARDY_DAILY_DOUBLES,
    DEFAULT_JEOPARDY_VALUES,
    MAX_CATEGORIES,
    MAX_CLUE_VALUE,
    MAX_CLUES,
    MIN_CATEGORIES,
    MIN_CLUES,
    WagerRule,
)


def _values_text(values: list[int]) -> str:
    return ", ".join(str(v) for v in values)


def parse_values(text: str) -> list[int]:
    try:
        values = [int(v.strip().replace("$", "")) for v in text.split(",") if v.strip()]
    except ValueError:
        raise forms.ValidationError("Use whole numbers separated by commas, e.g. 100, 200, 300.")
    if not MIN_CLUES <= len(values) <= MAX_CLUES:
        raise forms.ValidationError(f"Enter between {MIN_CLUES} and {MAX_CLUES} values (one per row).")
    if any(v <= 0 or v > MAX_CLUE_VALUE for v in values):
        raise forms.ValidationError("Values must be positive.")
    return values


class GameCreateForm(forms.Form):
    title = forms.CharField(max_length=120, widget=forms.TextInput(attrs={"placeholder": "e.g. Christmas 2026"}))
    description = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 2}))
    tags = forms.CharField(
        required=False,
        help_text="Comma-separated, e.g. Christmas, Family Trivia",
        widget=forms.TextInput(attrs={"placeholder": "Christmas, Family Trivia"}),
    )

    j_categories = forms.IntegerField(label="Categories", min_value=MIN_CATEGORIES, max_value=MAX_CATEGORIES, initial=DEFAULT_CATEGORY_COUNT)
    j_values = forms.CharField(label="Point values (top to bottom)", initial=_values_text(DEFAULT_JEOPARDY_VALUES))
    j_daily_doubles = forms.IntegerField(label="Daily Doubles", min_value=0, initial=DEFAULT_JEOPARDY_DAILY_DOUBLES)

    dj_categories = forms.IntegerField(label="Categories", min_value=MIN_CATEGORIES, max_value=MAX_CATEGORIES, initial=DEFAULT_CATEGORY_COUNT)
    dj_values = forms.CharField(label="Point values (top to bottom)", initial=_values_text(DEFAULT_DOUBLE_VALUES))
    dj_daily_doubles = forms.IntegerField(label="Daily Doubles", min_value=0, initial=DEFAULT_DOUBLE_DAILY_DOUBLES)

    sudden_death_clues = forms.IntegerField(
        label="Sudden Death questions", min_value=0, max_value=5, initial=2,
        help_text="Backup questions used only if everyone finishes Double Jeopardy at $0 or below.",
    )

    allow_negative_scores = forms.TypedChoiceField(
        label="Scores", choices=[("1", "Negative scores allowed"), ("0", "Minimum score of $0")],
        coerce=lambda v: v == "1", initial="1",
    )
    allow_skip = forms.BooleanField(label="Host can skip questions", required=False, initial=True)
    timer_seconds = forms.IntegerField(
        label="Display timer (seconds)", required=False, min_value=3, max_value=120,
        help_text="Visual countdown on the TV only. Leave blank for no timer.",
    )
    daily_double_wager_rule = forms.ChoiceField(label="Daily Double max wager", choices=WagerRule.CHOICES)

    def clean_j_values(self):
        return parse_values(self.cleaned_data["j_values"])

    def clean_dj_values(self):
        return parse_values(self.cleaned_data["dj_values"])

    def clean(self):
        data = super().clean()
        for prefix, label in (("j", "Jeopardy"), ("dj", "Double Jeopardy")):
            cats, values, dds = data.get(f"{prefix}_categories"), data.get(f"{prefix}_values"), data.get(f"{prefix}_daily_doubles")
            if cats and values and dds is not None and dds > cats * len(values):
                self.add_error(f"{prefix}_daily_doubles", f"{label} only has {cats * len(values)} clues.")
        return data


class GameDetailsForm(forms.ModelForm):
    tags = forms.CharField(required=False, help_text="Comma-separated")

    class Meta:
        model = GameTemplate
        fields = ["title", "description"]
        widgets = {"description": forms.Textarea(attrs={"rows": 2})}
