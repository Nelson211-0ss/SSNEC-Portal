"""Makes the current request available to the audit helpers.

Model-layer code (signals, service functions) needs to know who performed an
action and from where, but it has no access to the request. A context variable
carries that for the lifetime of the request only.
"""

import contextvars

_current_request = contextvars.ContextVar("current_request", default=None)


def get_current_request():
    return _current_request.get()


class AuditContextMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        token = _current_request.set(request)
        try:
            return self.get_response(request)
        finally:
            _current_request.reset(token)
