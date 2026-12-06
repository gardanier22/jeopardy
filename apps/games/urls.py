from django.urls import path

from . import views

app_name = "games"

urlpatterns = [
    path("", views.library, name="library"),
    path("new/", views.create, name="create"),
    path("categories/search/", views.category_search, name="category_search"),
    path("<int:pk>/", views.detail, name="detail"),
    path("<int:pk>/edit/", views.edit, name="edit"),
    path("<int:pk>/duplicate/", views.duplicate, name="duplicate"),
    path("<int:pk>/archive/", views.archive, name="archive"),
    path("versions/<int:version_pk>/", views.version_view, name="version"),
    path("versions/<int:version_pk>/build/", views.builder, name="builder"),
    path("versions/<int:version_pk>/discard/", views.discard_draft, name="discard"),
]
