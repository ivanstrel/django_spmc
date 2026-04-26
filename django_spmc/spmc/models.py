import uuid
import os
import shutil
from typing import Any

from django.conf import settings
from django.contrib.gis.db import models
from django.contrib.gis.geos import Point
from django.utils.translation import gettext_lazy as _
from django.db.models.signals import post_delete


# --- Helper for safe file deletion ---
def delete_path_files(
    sender: type[models.Model], instance: models.Model, **kwargs: Any
) -> None:
    """
    Signal handler to delete associated directories/files when a model instance is deleted.
    """
    if hasattr(instance, "tiles_path") and instance.tiles_path:
        path = str(instance.tiles_path)
        if os.path.exists(path):
            try:
                if os.path.isdir(path):
                    shutil.rmtree(path)
                else:
                    os.remove(path)
            except OSError:
                # TODO In production, consider logging this error instead of passing
                pass
    if hasattr(instance, "raw_image_path") and instance.raw_image_path:
        path = str(instance.raw_image_path)
        if os.path.exists(path):
            try:
                if os.path.isdir(path):
                    shutil.rmtree(path)
                else:
                    os.remove(path)
            except OSError:
                # TODO In production, consider logging this error instead of passing
                pass


class Project(models.Model):
    """
    Project model for Django_SPMC
    """

    name = models.CharField(_("Project name"), max_length=255, unique=True)
    description = models.TextField(_("Project description"), blank=True, default="")
    srid = models.IntegerField(_("Spatial Reference ID"), default=3857)

    # ManyToMany Field for Algorithms
    allowed_algorithms = models.ManyToManyField(
        "SuperPixelAlgo",
        related_name="projects",
        verbose_name=_("Allowed Algorithms"),
        blank=True,
        help_text=_(
            "Select which superpixel algorithms are available for this project."
        ),
    )

    allowed_land_classes = models.ManyToManyField(
        "LandClass",
        related_name="projects",
        verbose_name=_("Allowed Land Classes"),
        blank=True,
        help_text=_(
            "Select which land cover classes can be used for classification in this project."
        ),
    )

    class Meta:
        verbose_name = _("Project")
        verbose_name_plural = _("Projects")

    def __str__(self) -> str:
        return self.name


class SuperPixelAlgo(models.Model):
    """
    Algorithm definition for superpixel generation
    """

    name = models.CharField(_("Algorithm Name"), max_length=255, unique=True)
    description = models.TextField(_("Algorithm Description"), blank=True, default="")

    class Meta:
        verbose_name = _("SuperPixel Algorithm")
        verbose_name_plural = _("SuperPixel Algorithms")

    def __str__(self) -> str:
        return self.name


class Scene(models.Model):
    """
    Scene model representing a satellite image or spatial extent
    """

    project = models.ForeignKey(
        Project,
        on_delete=models.CASCADE,
        related_name="scenes",
        verbose_name=_("Project"),
    )
    name = models.CharField(_("Scene name"), max_length=255, unique=True)
    description = models.TextField(_("Scene description"), blank=True, null=True)

    # Auto-generate UUID
    uuid = models.UUIDField(default=uuid.uuid4, editable=False, unique=True)

    # Use CharField for paths
    tiles_path = models.CharField(
        _("Tiles Path"), max_length=500, blank=True, null=True
    )
    raw_image_path = models.CharField(_("Raw image path"), max_length=500, blank=True)
    # GeoDjango Field
    # spatial_index=True is DEFAULT, so a GiST index is created automatically
    bbox = models.PolygonField(
        _("Bounding Box"),
        blank=True,
        null=True,
        srid=4326,
        geography=True,  # Use geography for global data accuracy
    )

    class Meta:
        verbose_name = _("Scene")
        verbose_name_plural = _("Scenes")
        indexes = [
            models.Index(fields=["project"], name="scene_proj_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.project.name})"

    def get_center(self, srid: int = 3857) -> tuple[float, float] | None:
        if not self.bbox:
            return None
        center: Point = self.bbox.centroid
        center.transform(srid)
        return center.coords


# Connect signal to delete files when Scene is deleted
post_delete.connect(delete_path_files, sender=Scene)


class MiscTile(models.Model):
    """
    Additional layers/tiles associated with a Scene
    """

    scene = models.ForeignKey(
        Scene,
        on_delete=models.CASCADE,
        related_name="misc_tiles",
        verbose_name=_("Scene"),
    )
    name = models.CharField(_("Name"), max_length=255, unique=True)
    description = models.TextField(_("Description"), blank=True, default="")
    uuid = models.UUIDField(default=uuid.uuid4, editable=False, unique=True)
    raw_image_path = models.CharField(_("Raw image path"), max_length=500, blank=True)
    tiles_path = models.CharField(_("Tiles Path"), max_length=500, blank=True)

    # spatial_index=True is DEFAULT here too
    bbox = models.PolygonField(_("Bounding Box"), blank=True, null=True, srid=4326)

    class Meta:
        verbose_name = _("Miscellaneous Tile")
        verbose_name_plural = _("Miscellaneous Tiles")

    def __str__(self) -> str:
        return f"{self.name} ({self.scene.name})"


# Connect signal to delete files when MiscTile is deleted
post_delete.connect(delete_path_files, sender=MiscTile)


class LandClass(models.Model):
    """
    Land Cover Classes (e.g., Forest, Water, Urban)
    """

    name = models.CharField(_("Class Name"), max_length=255, unique=True)
    description = models.TextField(_("Description"), blank=True, default="")
    color = models.CharField(
        _("Hex Color"), max_length=7, blank=True, default="#FFFFFF"
    )
    key = models.CharField(_("Assigned key"), max_length=1, blank=False, default="1")

    class Meta:
        verbose_name = _("Land Class")
        verbose_name_plural = _("Land Classes")

    def __str__(self) -> str:
        return self.name


class SuperPixel(models.Model):
    """
    Individual SuperPixel geometry
    """

    scene = models.ForeignKey(
        Scene,
        on_delete=models.CASCADE,
        related_name="superpixels",
        verbose_name=_("Scene"),
    )
    algorithm = models.ForeignKey(
        SuperPixelAlgo,
        on_delete=models.CASCADE,
        related_name="superpixels",
        verbose_name=_("Algorithm"),
    )

    # spatial_index=True is DEFAULT, so a GiST index is created automatically
    sp = models.PolygonField(_("Geometry"), blank=True, null=True, srid=4326)

    class Meta:
        verbose_name = _("SuperPixel")
        verbose_name_plural = _("SuperPixels")
        # No manual indexes needed for 'sp' because spatial_index=True is default

    def __str__(self) -> str:
        return f"SP #{self.id} ({self.scene.name})"


class SegmentationEntry(models.Model):
    """
    The actual classification result: linking a SuperPixel to a LandClass by a User
    """

    scene = models.ForeignKey(
        Scene,
        on_delete=models.CASCADE,
        related_name="segmentations",
        verbose_name=_("Scene"),
    )
    super_pixel = models.ForeignKey(
        SuperPixel,
        on_delete=models.CASCADE,
        related_name="classifications",
        verbose_name=_("SuperPixel"),
    )
    land_class = models.ForeignKey(
        LandClass,
        on_delete=models.CASCADE,
        related_name="classifications",
        verbose_name=_("Land Class"),
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="segmentations",
        verbose_name=_("User"),
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = _("Segmentation Entry")
        verbose_name_plural = _("Segmentation Entries")
        constraints = [
            models.UniqueConstraint(
                fields=["super_pixel", "user"], name="unique_sp_user_classification"
            )
        ]
        indexes = [
            models.Index(fields=["user", "scene", "super_pixel"]),
            models.Index(fields=["land_class"]),
        ]

    def __str__(self) -> str:
        return f"{self.super_pixel} -> {self.land_class} (by {self.user})"
