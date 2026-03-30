from django.contrib.auth.decorators import user_passes_test


def _is_staff(user):
    return user.is_authenticated and user.is_staff


staff_required = user_passes_test(_is_staff)
