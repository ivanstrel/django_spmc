from django.contrib.gis.db.models.functions import AsGeoJSON, Transform
from django.db.models import OuterRef, Subquery
from rest_framework import authentication, viewsets, status
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from rest_framework.decorators import api_view, permission_classes
from django.http import HttpRequest

import logging

from django_spmc.spmc.models import (
    LandClass,
    Scene,
    SegmentationEntry,
    SuperPixel,
    Project,
)

logger = logging.getLogger(__name__)


class GetUserSuperpixels(viewsets.ViewSet):
    authentication_classes = [authentication.SessionAuthentication]
    permission_classes = [IsAuthenticated]

    @action(detail=False, methods=["post"])
    def get_sp(self, request: HttpRequest) -> Response:
        """
        Returns GeoJSON features for SuperPixels in a specific Scene/Algorithm,
        annotated with the current user's classification color.
        """
        try:
            srid = request.data.get("srid", 3857)
            user = request.user
            scene_id = request.data.get("scene_id")
            algo_id = request.data.get("algo_id")

            if not scene_id or not algo_id:
                return Response(
                    {"error": "scene_id and algo_id are required"},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            # Validate Scene existence and get Project ID
            try:
                scene = Scene.objects.select_related("project").get(id=scene_id)
                proj_id = scene.project.id
            except Scene.DoesNotExist:
                return Response(
                    {"error": "Scene not found"}, status=status.HTTP_404_NOT_FOUND
                )

            # 1. Get all SegmentationEntries for this user and scene
            # This filters entries by super_pixel ID dynamically via OuterRef
            entries = SegmentationEntry.objects.filter(
                super_pixel=OuterRef("pk"),
                scene=scene,
                user=user,
            )

            # 2. Get Colors for LandClasses allowed in this project
            # We filter LandClasses that are allowed for the project AND match the land_class_id from entries
            colors = LandClass.objects.filter(
                projects=proj_id,  # Filter by project M2M relationship
                id=OuterRef("user_land_class_id"),  # Match the class ID from the entry
            )

            # 3. Main Query: Annotate SuperPixels with user's classification and color
            sp_qs = (
                SuperPixel.objects.filter(
                    scene=scene,
                    algorithm_id=algo_id,
                )
                .annotate(
                    # Get the LandClass ID the user assigned to this SP
                    user_land_class_id=Subquery(entries.values("land_class_id")),
                    # Get the Color of that LandClass (only if it belongs to the project)
                    color=Subquery(colors.values("color")),
                    # Generate GeoJSON on the DB side
                    features=AsGeoJSON(Transform("sp", srid)),
                )
                .values("id", "user_land_class_id", "color", "features")
            )

            return Response(list(sp_qs))

        except Exception as e:
            print(f"API Error in get_sp: {e}")
            import traceback

            traceback.print_exc()
            return Response(
                {"error": str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

    @action(detail=False, methods=["post"], name="save-sp")
    def save_sp(self, request: HttpRequest) -> Response:
        """
        Bulk save/update classifications for SuperPixels.
        Expects a list of updates in request.data['upd']
        """
        upd_list = request.data.get("upd", [])
        user = request.user

        if not upd_list:
            return Response({"status": "no data"}, status=status.HTTP_200_OK)

        # Validate the first item to get context (Scene/Project)
        # Assuming all updates in one batch belong to the same scene/project
        first_entry = upd_list[0]
        scene_id = first_entry.get("scene_id")

        try:
            scene = Scene.objects.select_related("project").get(id=scene_id)
            project = scene.project
        except Scene.DoesNotExist:
            return Response(
                {"error": "Invalid Scene"}, status=status.HTTP_400_BAD_REQUEST
            )

        # Pre-fetch allowed land classes for this project to validate inputs
        allowed_class_ids = set(
            project.allowed_land_classes.values_list("id", flat=True)
        )

        created_count = 0
        updated_count = 0

        for entry in upd_list:
            sp_id = entry.get("superpixel_id")
            land_class_id = entry.get("class_id")

            # Basic Validation
            if not sp_id or not land_class_id:
                continue

            if land_class_id not in allowed_class_ids:
                # Skip if user tries to assign unauthorized class
                continue

            try:
                # Use update_or_create for atomic upsert
                obj, created = SegmentationEntry.objects.update_or_create(
                    user=user,
                    super_pixel_id=sp_id,
                    scene=scene,
                    defaults={
                        "land_class_id": land_class_id,
                    },
                )
                if created:
                    created_count += 1
                else:
                    updated_count += 1

            except Exception as e:
                # Log error in production
                print(f"Error saving segmentation entry: {e}")
                continue

        return Response(
            {
                "status": "done",
                "created": created_count,
                "updated": updated_count,
            },
            status=status.HTTP_200_OK,
        )


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def get_project_algorithms(request: HttpRequest, project_id):
    """
    Return allowed algorithms for a given project.
    URL: /api/projects/<project_id>/algorithms/
    """
    try:
        project = Project.objects.prefetch_related("allowed_algorithms").get(
            pk=project_id
        )
        algorithms = project.allowed_algorithms.all().values("id", "name")
        return Response(list(algorithms))
    except Project.DoesNotExist:
        return Response([], status=404)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def get_project_scenes(request: HttpRequest, project_id):
    """
    Return scenes for a given project.
    URL: /api/projects/<project_id>/scenes/
    """
    try:
        project = Project.objects.prefetch_related("scenes").get(pk=project_id)
        scenes = project.scenes.all().values("id", "name")
        return Response(list(scenes))
    except Project.DoesNotExist:
        return Response([], status=404)
