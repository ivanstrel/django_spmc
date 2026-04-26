from django.conf import settings
from django.urls import path, include
from rest_framework.routers import DefaultRouter
from rest_framework.routers import SimpleRouter

from django_spmc.users.api.views import UserViewSet
from django_spmc.spmc.api.views import GetUserSuperpixels
from django_spmc.spmc.api.views import get_project_algorithms
from django_spmc.spmc.api.views import get_project_scenes

router = DefaultRouter() if settings.DEBUG else SimpleRouter()

router.register("users", UserViewSet)

# SPMC routers
router.register(r"superpixels", GetUserSuperpixels, basename="superpixels")

app_name = "api"

urlpatterns = [
    path("", include(router.urls)),
    # Add the new endpoint
    path(
        "projects/<int:project_id>/algorithms/",
        get_project_algorithms,
        name="project-algorithms",
    ),
    path(
        "projects/<int:project_id>/scenes/", get_project_scenes, name="project-scenes"
    ),
]
