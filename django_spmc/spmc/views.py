import json
from typing import Any

from django.contrib.auth.decorators import login_required
from django.core.serializers.json import DjangoJSONEncoder
from django.db.models import Count, Exists, OuterRef
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render

# ADD SuperPixel and SuperPixelAlgo to the imports
from .models import (
    LandClass,
    MiscTile,
    Project,
    Scene,
    SuperPixel,
    SuperPixelAlgo,
)


def home(request: HttpRequest) -> HttpResponse:
    if request.user.is_authenticated:
        # Subquery to find Scenes that have at least one SuperPixel
        scenes_with_sp = Scene.objects.filter(
            project=OuterRef("pk"), superpixels__isnull=False
        ).distinct()
        
        # Filter Projects that have at least one such Scene
        projects = (
            Project.objects.annotate(has_active_scenes=Exists(scenes_with_sp))
            .filter(has_active_scenes=True)
            .values("id", "name")
            .order_by("name")
        )

        context = {"projects": projects}
        return render(request, "pages/home_auth.html", context=context)
    else:
        return render(request, "pages/home_non_auth.html")


@login_required
def select_proj(request: HttpRequest) -> HttpResponse:
    """
    View to handle selecting a project.
    """
    if request.method == "POST":
        project_id = request.POST.get("proj_id")
        
        # Validate project exists
        project = get_object_or_404(Project, id=project_id)

        request.session["proj_id"] = project.id
        # Clear downstream selections
        request.session.pop("scene_id", None)
        request.session.pop("algo_id", None)

        return redirect("scene")
    else:
        return redirect("home")


@login_required
def scene(request: HttpRequest) -> HttpResponse:
    proj_id = request.session.get("proj_id")
    
    if not proj_id:
        return redirect("home")

    # Validate project
    proj = get_object_or_404(Project, id=proj_id)

    # OPTIMIZED QUERY:
    # 1. Start from SuperPixel (since we only want scenes WITH superpixels)
    # 2. Filter by Project (via Scene -> Project)
    # 3. Group by Scene and Algorithm
    # 4. Annotate the count
    sp_stats = (
        SuperPixel.objects.filter(scene__project=proj)
        .values("scene", "algorithm")  # Group by these two fields
        .annotate(count=Count("id"))   # Count how many SPs exist for this pair
        .order_by("scene__name", "algorithm__name")
    )

    # Now, fetch the actual objects for display using the IDs from the aggregation
    scene_algo_pairs = []

    # Get unique scene IDs and algorithm IDs to fetch objects efficiently
    scene_ids = [item["scene"] for item in sp_stats]
    algo_ids = [item["algorithm"] for item in sp_stats]

    # Fetch objects in bulk (2 queries instead of N)
    scenes_dict = {s.id: s for s in Scene.objects.filter(id__in=scene_ids)}
    algos_dict = {a.id: a for a in SuperPixelAlgo.objects.filter(id__in=algo_ids)}

    for item in sp_stats:
        scene_obj = scenes_dict.get(item["scene"])
        algo_obj = algos_dict.get(item["algorithm"])

        if scene_obj and algo_obj:
            scene_algo_pairs.append({
                "scene": scene_obj,
                "algorithm": algo_obj,
                "sp_count": item["count"]
            })

    context = {
        "proj": proj,
        "scene_algo_pairs": scene_algo_pairs,
    }
    return render(request, "pages/scene.html", context=context)


@login_required
def select_scene(request: HttpRequest) -> HttpResponse:
    """
    View to handle selecting a scene and algorithm.
    """
    if request.method == "POST":
        project_id = request.session.get("proj_id")
        scene_id = request.POST.get("scene_id")
        algo_id = request.POST.get("algo_id")
        
        if not project_id or not scene_id or not algo_id:
            return redirect("home")

        # Validate relationships
        scene = get_object_or_404(Scene, id=scene_id, project_id=project_id)

        request.session["scene_id"] = scene.id
        request.session["algo_id"] = algo_id

        return redirect("classification")
    else:
        return redirect("home")


@login_required
def classification(request: HttpRequest) -> HttpResponse:
    project_id = request.session.get("proj_id")
    scene_id = request.session.get("scene_id")
    algo_id = request.session.get("algo_id")
    
    if not project_id:
        return redirect("home")
    if not scene_id or not algo_id:
        return redirect("scene")

    # Validate objects exist and belong to the session context
    scene_obj = get_object_or_404(Scene, id=scene_id, project_id=project_id)
    proj_obj = scene_obj.project

    # Get ONLY Land Classes allowed for this project
    land_classes = LandClass.objects.filter(projects=proj_obj).order_by("key")

    # Prepare JSON for frontend (colors etc)
    class_col_list = list(land_classes.values("id", "name", "color", "key"))
    class_col_json = json.dumps(class_col_list, cls=DjangoJSONEncoder)

    # Get misc tiles for this scene
    misc_tiles = MiscTile.objects.filter(scene=scene_obj)

    # Get map center
    map_center = scene_obj.get_center(3857) if scene_obj.bbox else [0, 0]

    context: dict[str, Any] = {
        "proj_id": project_id,
        "scene_id": scene_id,
        "algo_id": algo_id,
        "scene": scene_obj,
        "map_center": map_center,
        "user_id": request.user.pk,
        "land_classes": land_classes,
        "class_col_json": class_col_json,
        "misc_tiles": misc_tiles,
    }
    return render(request, "pages/classification.html", context=context)