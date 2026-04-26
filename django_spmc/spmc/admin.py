import json
import uuid

from django import forms
from django.contrib.gis import admin
from django.contrib.gis.geos import GEOSGeometry, Polygon
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator
from django.http import HttpRequest

from .models import (
    LandClass,
    MiscTile,
    Project,
    Scene,
    SegmentationEntry,
    SuperPixel,
    SuperPixelAlgo,
)
from .utils import check_geojson, check_raster, handle_tiles_upload
import logging

logger = logging.getLogger(__name__)


# =====================================================================================================================
# Land Class
# =====================================================================================================================
class LandClassFormAdmin(forms.ModelForm):
    color = forms.CharField(
        label="Class color",
        max_length=7,
        widget=forms.TextInput(attrs={"type": "color"}),
    )

    class Meta:
        model = LandClass
        fields = "__all__"


@admin.register(LandClass)
class LandClassAdmin(admin.ModelAdmin):
    fields = ["name", "description", "color", "key"]
    form = LandClassFormAdmin


# =====================================================================================================================
# SuperPixel Algorithm
# =====================================================================================================================
@admin.register(SuperPixelAlgo)
class SuperPixelAlgoAdmin(admin.ModelAdmin):
    list_display = ["name", "description"]


# =====================================================================================================================
# Project
# =====================================================================================================================
@admin.register(Project)
class ProjectAdmin(admin.ModelAdmin):
    list_display = ["name", "srid"]
    filter_horizontal = ("allowed_algorithms", "allowed_land_classes")

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        return qs.prefetch_related("allowed_algorithms", "allowed_land_classes")


# =====================================================================================================================
# Scene & SuperPixels
# =====================================================================================================================
class SuperPixelInline(admin.TabularInline):
    model = SuperPixel
    extra = 0
    readonly_fields = ["sp", "algorithm"]
    can_delete = True


class MiscTileInline(admin.TabularInline):
    model = MiscTile
    extra = 0
    readonly_fields = ["uuid", "tiles_path", "bbox"]
    can_delete = True


class SceneFormAdmin(forms.ModelForm):
    image_file = forms.FileField(
        label="Spatial Raster Image",
        required=False,
    )
    json_file = forms.FileField(
        label="GeoJSON with superpixel polygons",
        required=False,
        validators=[FileExtensionValidator(["json", "geojson"])],
    )

    algorithm = forms.ModelChoiceField(
        queryset=SuperPixelAlgo.objects.none(),
        required=True,
        help_text="Select the algorithm used to generate these superpixels.",
    )

    class Meta:
        model = Scene
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        if self.instance.pk:
            existing_sp = SuperPixel.objects.filter(scene=self.instance).first()
            if existing_sp:
                self.initial["algorithm"] = existing_sp.algorithm_id
                project = self.instance.project
                if project:
                    self.fields["algorithm"].queryset = (
                        SuperPixelAlgo.objects.filter(id=existing_sp.algorithm_id)
                        | project.allowed_algorithms.all()
                    ).distinct()
                else:
                    self.fields["algorithm"].queryset = SuperPixelAlgo.objects.filter(
                        id=existing_sp.algorithm_id
                    )
            else:
                if self.instance.project:
                    self.fields["algorithm"].queryset = (
                        self.instance.project.allowed_algorithms.all()
                    )

    def clean(self):
        cleaned_data = super().clean()
        image_file = cleaned_data.get("image_file")
        json_file = cleaned_data.get("json_file")
        algorithm = cleaned_data.get("algorithm")
        project = cleaned_data.get("project")

        if algorithm and project:
            if not project.allowed_algorithms.filter(id=algorithm.id).exists():
                raise ValidationError(
                    {
                        "algorithm": "The selected algorithm is not allowed for this project."
                    }
                )

        if image_file and "image_file" in self.changed_data:
            try:
                check_raster(image_file)
            except ValidationError as e:
                self.add_error("image_file", e)

        if json_file:
            scene_bbox = None
            if self.instance.pk and self.instance.bbox:
                scene_bbox = self.instance.bbox

            im_file_for_check = image_file if image_file else None

            try:
                # Store the validated GeoDataFrame in cleaned_data for reuse
                cleaned_data["validated_gdf"] = check_geojson(
                    json_file, scene_bbox, im_file_for_check
                )
            except ValidationError as e:
                self.add_error("json_file", e)

        return cleaned_data


@admin.register(Scene)
class SceneAdmin(admin.ModelAdmin):
    form = SceneFormAdmin
    list_display = ["name", "project", "uuid", "bbox"]
    readonly_fields = ["uuid", "tiles_path", "bbox"]
    inlines = [MiscTileInline]

    fields = [
        "project",
        "name",
        "description",
        "algorithm",
        "image_file",
        "json_file",
        "uuid",
        "tiles_path",
        "bbox",
    ]

    class Media:
        js = ()  # Load via template override

    def get_form(self, request, obj=None, change=False, **kwargs):
        form = super().get_form(request, obj, change, **kwargs)

        project = None
        if obj and obj.project_id:
            project = obj.project
        elif request and "project" in request.POST:
            try:
                project = Project.objects.get(pk=request.POST["project"])
            except (Project.DoesNotExist, ValueError):
                pass

        if project:
            form.base_fields["algorithm"].queryset = project.allowed_algorithms.all()
        else:
            form.base_fields["algorithm"].queryset = SuperPixelAlgo.objects.none()

        return form

    def save_model(
        self, request: HttpRequest, obj: Scene, form: SceneFormAdmin, change: bool
    ) -> None:
        image_file = form.cleaned_data.get("image_file")
        if image_file and "image_file" in form.changed_data:
            if not obj.uuid:
                obj.uuid = uuid.uuid4()

            output_dir, raw_image_path, bbox_tuple, srid, err = handle_tiles_upload(
                image_file, str(obj.uuid)
            )

            if err:
                raise ValidationError(f"Error processing tiles: {err}")

            obj.tiles_path = output_dir
            # Note: Ensure your Scene model has a raw_image_path field if you want to save it
            # If not, remove this line or add the field to the model
            # obj.raw_image_path = raw_image_path

            poly = Polygon.from_bbox(bbox_tuple)
            poly.srid = srid
            poly.transform(4326)
            obj.bbox = poly

        super().save_model(request, obj, form, change)

        # =============================================
        # Save SuperPixels
        # =============================================
        # Retrieve the validated GeoDataFrame from cleaned_data
        validated_gdf = form.cleaned_data.get("validated_gdf")
        algorithm = form.cleaned_data.get("algorithm")

        if validated_gdf is not None and algorithm:
            # Delete existing superpixels for this scene/algorithm combo if updating
            SuperPixel.objects.filter(scene=obj, algorithm=algorithm).delete()

            # Get superpixels CRS
            srid = validated_gdf.crs.to_epsg()
            # Transform to 4326
            validated_gdf = validated_gdf.to_crs(4326)

            sp_objects = []
            # Iterate through the GeoDataFrame rows
            for _, row in validated_gdf.iterrows():
                geom = row.geometry

                if geom is None or geom.is_empty:
                    continue

                try:
                    # Convert Shapely geometry to GEOSGeometry
                    geos_geom = GEOSGeometry(geom.wkt, srid)

                    sp_obj = SuperPixel(scene=obj, algorithm=algorithm, sp=geos_geom)
                    sp_objects.append(sp_obj)
                except Exception as e:
                    raise ValidationError(f"Error processing feature: {e}")

            if sp_objects:
                SuperPixel.objects.bulk_create(sp_objects)

            self.message_user(
                request,
                f"Successfully imported {len(sp_objects)} superpixels using {algorithm.name}.",
            )


# =====================================================================================================================
# Misc Tile
# =====================================================================================================================
class MiscTileFormAdmin(forms.ModelForm):
    # Virtual field for Project selection
    project = forms.ModelChoiceField(
        queryset=Project.objects.all(),
        required=True,
        label="Project",
        help_text="Select the project first to filter scenes.",
    )

    image_file = forms.FileField(
        label="Raster Image for Tiles",
        required=False,
    )

    class Meta:
        model = MiscTile
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        # If editing existing instance, pre-select project and scene
        if self.instance.pk and self.instance.scene_id:
            self.initial["project"] = self.instance.scene.project_id
            # Filter scene queryset to only show scenes from this project
            self.fields["scene"].queryset = Scene.objects.filter(
                project=self.instance.scene.project
            )
        else:
            # For new instances, start with empty scene queryset
            # This prevents the dropdown from showing ALL scenes, but requires
            # manual validation in clean() because the ID won't be in the queryset.
            self.fields["scene"].queryset = Scene.objects.none()

    def clean_scene(self):
        """
        Override clean_scene to prevent Django from validating against
        the empty queryset defined in __init__. We will validate it
        manually in clean().
        """
        # Return the raw ID from the data. This prevents the "valid choice" error.
        return self.data.get("scene")

    def clean(self):
        cleaned_data = super().clean()
        image_file = cleaned_data.get("image_file")
        project = cleaned_data.get("project")

        # Get the raw scene ID from the POST data
        scene_id_raw = self.data.get("scene")

        # Validate that Scene belongs to Project
        if scene_id_raw and project:
            try:
                # Convert to integer to ensure type safety
                scene_id_int = int(scene_id_raw)

                # Manually fetch the scene to validate it exists and belongs to the project
                scene = Scene.objects.get(pk=scene_id_int, project=project)

                # Assign the validated object to cleaned_data so Django accepts it
                cleaned_data["scene"] = scene

                # CRITICAL FIX: Remove the error added by default field validation
                # because we have now manually validated it.
                if "scene" in self.errors:
                    del self.errors["scene"]

            except (ValueError, Scene.DoesNotExist):
                raise ValidationError(
                    {
                        "scene": "The selected scene does not belong to the selected project or does not exist."
                    }
                )
        elif scene_id_raw and not project:
            raise ValidationError({"project": "Please select a project first."})

        if image_file and "image_file" in self.changed_data:
            try:
                check_raster(image_file)
            except ValidationError as e:
                self.add_error("image_file", e)
        # Log
        logger.info(f"Cleaned data: {cleaned_data}")
        logger.info(f"Errors: {self.errors}")
        return cleaned_data


@admin.register(MiscTile)
class MiscTileAdmin(admin.ModelAdmin):
    form = MiscTileFormAdmin
    list_display = ["name", "scene", "uuid"]
    readonly_fields = ["uuid", "tiles_path", "bbox"]

    # Note: 'scene' is no longer readonly because we need to select it via JS
    fields = [
        "project",  # Virtual field
        "scene",  # Real FK field
        "name",
        "description",
        "image_file",
        "uuid",
        "tiles_path",
        "bbox",
    ]

    def get_form(self, request, obj=None, change=False, **kwargs):
        """
        Fallback: Filter scene choices based on selected project if JS is disabled.
        """
        form = super().get_form(request, obj, change, **kwargs)

        project = None
        if obj and obj.scene_id:
            project = obj.scene.project
        elif request and "project" in request.POST:
            try:
                project = Project.objects.get(pk=request.POST["project"])
            except (Project.DoesNotExist, ValueError):
                pass

        if project:
            form.base_fields["scene"].queryset = Scene.objects.filter(project=project)
        else:
            form.base_fields["scene"].queryset = Scene.objects.none()

        return form

    def save_model(
        self, request: HttpRequest, obj: MiscTile, form: MiscTileFormAdmin, change: bool
    ) -> None:
        image_file = form.cleaned_data.get("image_file")

        # FIX: Use form.changed_data instead of form.changed
        if image_file and "image_file" in form.changed_data:
            if not obj.uuid:
                obj.uuid = uuid.uuid4()

            # Get the scene from the form
            scene = form.cleaned_data.get("scene")
            if scene:
                bbox_scene = scene.bbox

            output_dir, _, bbox_tuple, srid, err = handle_tiles_upload(
                image_file, str(obj.uuid), bbox_scene, False
            )

            if err:
                raise ValidationError(f"Error processing tiles: {err}")

            obj.tiles_path = output_dir
            poly = Polygon.from_bbox(bbox_tuple)
            poly.srid = srid
            poly.transform(4326)
            obj.bbox = poly

        super().save_model(request, obj, form, change)


# =====================================================================================================================
# Segmentation Entry
# =====================================================================================================================
@admin.register(SegmentationEntry)
class SegmentationEntryAdmin(admin.ModelAdmin):
    list_display = ["super_pixel", "land_class", "user", "scene"]
    list_filter = ["land_class", "user", "scene"]
    raw_id_fields = ["super_pixel", "scene"]
