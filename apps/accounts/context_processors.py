from django.conf import settings


def portal_context(request):
    return {
        "portal_name": settings.PORTAL_NAME,
        "portal_long_name": settings.PORTAL_LONG_NAME,
    }
