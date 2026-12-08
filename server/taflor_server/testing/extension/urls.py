from django.http import JsonResponse
from django.urls import path

app_name = "test_extension"


def hello(request):
    """Answers with the extension's id, so a test sees the mount point."""
    return JsonResponse({"extension": "test-extension"})


urlpatterns = [path("hello/", hello, name="hello")]
