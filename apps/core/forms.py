from django import forms

from .models import SoundClip


class SoundClipForm(forms.ModelForm):
    make_active = forms.BooleanField(
        required=False, initial=True, label="Use this for the speaker button"
    )

    class Meta:
        model = SoundClip
        fields = ["name", "file"]
        labels = {"file": "Audio file (MP3, OGG, WAV or M4A, up to 25 MB)"}
        widgets = {
            "name": forms.TextInput(attrs={"placeholder": "e.g. Thinking music"}),
            "file": forms.ClearableFileInput(attrs={"accept": ".mp3,.ogg,.wav,.m4a,audio/*"}),
        }
