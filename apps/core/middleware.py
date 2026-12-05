from django.http import HttpResponseForbidden

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


class DemoReadOnlyMiddleware:
    """
    Active only when DEMO_MODE=true. Rejects every request that could change data
    (POST, PUT, PATCH, DELETE), so public visitors can browse but never modify.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.method not in SAFE_METHODS:
            return HttpResponseForbidden("This is a read-only demo. Changes are disabled.")
        return self.get_response(request)
