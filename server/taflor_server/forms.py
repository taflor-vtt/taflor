from django import forms

from taflor_server.models import Table


class TableForm(forms.ModelForm):
    class Meta:
        model = Table
        fields = ("name",)
