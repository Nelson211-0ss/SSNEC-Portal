"""Presentation-only helpers for rendering form fields.

These change how a field is drawn, never what it validates or stores.
"""

from django import template

register = template.Library()

# Widgets that can carry a floating label. Anything else (select, file,
# checkbox, textarea) keeps a normal label above the control.
_FLOATABLE = {"text", "password", "email", "number", "tel", "url", "search"}


@register.filter
def floatlabel(field):
    """Render a bound field with ``placeholder=" "``.

    The floating-label CSS keys off ``:placeholder-shown``, which only matches
    when a placeholder attribute is present. A single space is used so the
    field still looks empty to the user.
    """
    return field.as_widget(attrs={"placeholder": " "})


@register.filter
def is_floatable(field):
    """True when this field's widget suits a floating label."""
    return getattr(field.field.widget, "input_type", None) in _FLOATABLE


@register.filter
def widget_type(field):
    """The widget's input_type, or empty string — for template branching."""
    return getattr(field.field.widget, "input_type", "") or ""
