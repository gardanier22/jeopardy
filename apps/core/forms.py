from django import forms

from .models import SoundClip


class SoundClipForm(forms.ModelForm):
    class Meta:
        model = SoundClip
        fields = ["name", "file", "in_menu"]
        labels = {
            "name": "Name (shown in the speaker menu)",
            "file": "Audio file (MP3, OGG, WAV or M4A, up to 25 MB)",
            "in_menu": "Show in the speaker menu",
        }
        widgets = {
            "name": forms.TextInput(attrs={"placeholder": "e.g. Intro song"}),
            "file": forms.ClearableFileInput(attrs={"accept": ".mp3,.ogg,.wav,.m4a,audio/*"}),
        }
