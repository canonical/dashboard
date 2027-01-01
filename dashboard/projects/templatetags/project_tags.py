from django import template

register = template.Library()


@register.filter
def display_name(user):
    """Return a friendly name for displaying in the UI; needed because OIDC usernames are hashes."""
    if not user:
        return ""
    return user.email or user.username
