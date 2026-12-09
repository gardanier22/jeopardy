from django import forms

from .models import Player


class PlayerForm(forms.ModelForm):
    class Meta:
        model = Player
        fields = ["display_name", "color", "avatar", "bio"]
        labels = {"display_name": "Name", "avatar": "Photo (optional)", "bio": "Contestant bio (host only)"}
        help_texts = {
            "bio": "Read aloud during introductions, e.g. “Our returning champion is a software "
            "engineer from Chicago, Illinois, with a PhD in information systems…”. Only you see this, on the host screen.",
        }
        widgets = {
            "display_name": forms.TextInput(attrs={"placeholder": "e.g. Grandma", "autocomplete": "off"}),
            "color": forms.TextInput(attrs={"type": "color"}),
            "avatar": forms.ClearableFileInput(attrs={"accept": "image/*"}),
            "bio": forms.Textarea(attrs={"rows": 3, "maxlength": 500}),
        }

    def clean_bio(self):
        return self.cleaned_data.get("bio", "").strip()

    def clean_display_name(self):
        name = " ".join(self.cleaned_data["display_name"].split())
        if not name:
            raise forms.ValidationError("Enter a name.")
        clash = Player.objects.filter(display_name__iexact=name)
        if self.instance.pk:
            clash = clash.exclude(pk=self.instance.pk)
        existing = clash.first()
        if existing:
            raise forms.ValidationError(f"There's already a player named “{existing.display_name}”.")
        return name


class QuickPlayerForm(PlayerForm):
    """Name and color only – used for one-line adds."""

    class Meta(PlayerForm.Meta):
        fields = ["display_name", "color"]
