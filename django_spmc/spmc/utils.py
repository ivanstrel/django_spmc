import json
import shutil
import subprocess
import uuid
from pathlib import Path
from typing import Any

import geopandas as gpd
from shapely.geometry import box
from django.conf import settings
from django.contrib.gis.gdal import GDALRaster
from django.contrib.gis.geos import GEOSGeometry, Polygon, Point
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import InMemoryUploadedFile, TemporaryUploadedFile

import logging

logger = logging.getLogger(__name__)


def handle_tiles_upload(
    f_obj: InMemoryUploadedFile | TemporaryUploadedFile,
    uuid_str: str,
    bbox_scene: Polygon | None,
    main: bool = True,
) -> tuple[str, str, tuple[float, float, float, float], int, str | None]:
    """
    Process uploaded raster file, generate tiles, and return metadata.
    Returns: (output_dir, raw_image_path, bbox_tuple, srid, error_message)
    """
    # If main is false we will need a bbox
    if not main and not bbox_scene:
        raise ValidationError("Missing Bounding Box")

    tiles_folder = "tiles" if main else "misc_tiles"
    image_folder = "raw_scenes" if main else "raw_misc"

    output_dir = Path(settings.MEDIA_ROOT) / tiles_folder / uuid_str
    raw_image_path = None

    try:
        # 1. Save uploaded file to permanent raw location
        raw_image_path = Path(settings.MEDIA_ROOT) / image_folder / f"{uuid_str}.tif"
        raw_image_path.parent.mkdir(parents=True, exist_ok=True)

        with open(raw_image_path, "wb+") as destination:
            for chunk in f_obj.chunks():
                destination.write(chunk)

        # 2. Prepare output directory
        if output_dir.exists():
            shutil.rmtree(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)

        # 3. Extract Metadata (BBox and SRID) from the SAVED raw image
        rs = GDALRaster(str(raw_image_path))
        bbox_tuple = rs.extent
        srid = rs.srid if rs.srid else 4326
        del rs

        # 4. If we are working with miscellaneous tiles, check bbox
        if not main:
            bbox_coords = [
                [bbox_tuple[0], bbox_tuple[1]],
                [bbox_tuple[0], bbox_tuple[3]],
                [bbox_tuple[2], bbox_tuple[3]],
                [bbox_tuple[2], bbox_tuple[1]],
                [bbox_tuple[0], bbox_tuple[1]],
            ]
            logger.info(bbox_coords)
            logger.info(srid)
            # Get polygon centroid
            bbox_poly = GEOSGeometry(
                json.dumps(
                    {
                        "type": "Polygon",
                        "coordinates": [bbox_coords],
                        "crs": {"type": "name", "properties": {"name": f"EPSG:{srid}"}},
                    }
                )
            )
            bbox_poly.transform(4326)
            if not bbox_scene.contains(bbox_poly):
                raise ValidationError("Bounding Box does not match uploaded image")

        # 5. Generate Tiles using gdal2tiles.py
        cmd = [
            "gdal2tiles.py",
            "-z",
            "10-18",
            "-w",
            "none",
            "--xyz",
            "-r",
            "bilinear",
            "--tiledriver=WEBP",
            "--webp-lossless",
            str(raw_image_path),
            str(output_dir),
        ]

        try:
            subprocess.run(
                cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE
            )
        except subprocess.CalledProcessError as e:
            raise ValidationError(f"Tile generation failed: {e.stderr.decode()}")

        return str(output_dir), str(raw_image_path), bbox_tuple, srid, None

    except Exception as e:
        # Clean up on error
        if output_dir.exists():
            shutil.rmtree(output_dir, ignore_errors=True)
        if raw_image_path and raw_image_path.exists():
            raw_image_path.unlink(missing_ok=True)
        return "", "", (0.0, 0.0, 0.0, 0.0), 4326, str(e)


def check_geojson(
    file_upload: InMemoryUploadedFile | TemporaryUploadedFile,
    bbox_poly: Polygon | None,
    im_file: InMemoryUploadedFile | TemporaryUploadedFile | None = None,
) -> gpd.GeoDataFrame:
    """
    Validate GeoJSON file using Geopandas via temporary file.
    Checks if the CENTROID of each feature is within the scene's bounding box.

    Returns:
        gpd.GeoDataFrame: The validated and transformed GeoDataFrame (EPSG:4326).

    Raises:
        ValidationError: If validation fails.
    """
    target_bbox = bbox_poly
    tmp_geojson_path = None

    # 1. Determine Target BBox
    if target_bbox is None and im_file:
        tmp_raster_path = None
        try:
            tmp_raster_path = (
                Path(settings.MEDIA_ROOT) / "tmp" / f"{uuid.uuid4()}_check.tif"
            )
            tmp_raster_path.parent.mkdir(parents=True, exist_ok=True)

            with open(tmp_raster_path, "wb+") as destination:
                for chunk in im_file.chunks():
                    destination.write(chunk)

            rs = GDALRaster(str(tmp_raster_path))
            extent = rs.extent
            srid = rs.srid if rs.srid else 4326

            # Create polygon from extent
            target_bbox = Polygon.from_bbox(extent)
            target_bbox.srid = srid

            # Transform to 4326 if it isn't already
            if target_bbox.srid != 4326:
                target_bbox.transform(4326)

            del rs
        except Exception as e:
            raise ValidationError(f"Could not extract bounding box from raster: {e}")
        finally:
            if tmp_raster_path and tmp_raster_path.exists():
                tmp_raster_path.unlink(missing_ok=True)

    if target_bbox is None:
        raise ValidationError(
            "Bounding box is required for validation but could not be determined."
        )

    # Ensure target_bbox is valid and in 4326 for consistent comparison
    if not target_bbox.valid:
        raise ValidationError("Scene bounding box is invalid.")

    if target_bbox.srid != 4326:
        target_bbox.transform(4326)

    try:
        # 2. Save GeoJSON to temporary file
        tmp_geojson_path = (
            Path(settings.MEDIA_ROOT) / "tmp" / f"{uuid.uuid4()}_check.geojson"
        )
        tmp_geojson_path.parent.mkdir(parents=True, exist_ok=True)

        with open(tmp_geojson_path, "wb+") as destination:
            for chunk in file_upload.chunks():
                destination.write(chunk)

        # 3. Read GeoJSON into GeoDataFrame from disk
        gdf = gpd.read_file(str(tmp_geojson_path))

        if gdf.empty:
            raise ValidationError("GeoJSON file contains no features.")

        # 4. Handle CRS
        if gdf.crs is None:
            gdf.set_crs(epsg=4326, inplace=True)

        # Transform to EPSG:4326 to match our target_bbox
        if gdf.crs.to_epsg() != 4326:
            try:
                gdf = gdf.to_crs(epsg=4326)
            except Exception as e:
                raise ValidationError(
                    f"Failed to transform GeoJSON CRS to EPSG:4326: {e}"
                )

        # 5. Validate Geometry Types
        invalid_types = gdf[~gdf.geometry.type.isin(["Polygon", "MultiPolygon"])]
        if not invalid_types.empty:
            raise ValidationError(
                f"GeoJSON contains invalid geometry types: {invalid_types.geometry.type.unique()}. "
                "Only Polygon and MultiPolygon are allowed."
            )

        # 6. Check Centroids against Scene BBox
        minx, miny, maxx, maxy = target_bbox.extent
        scene_box = box(minx, miny, maxx, maxy)

        centroids = gdf.geometry.centroid

        outside_mask = ~centroids.within(scene_box)

        if outside_mask.any():
            failing_indices = outside_mask[outside_mask].index.tolist()
            example_centroid = centroids.iloc[failing_indices[0]]
            raise ValidationError(
                f"Features at indices {failing_indices[:5]}... are outside the scene bounding box. "
                f"Example centroid: ({example_centroid.x:.6f}, {example_centroid.y:.6f})"
            )

        # Return the validated GDF
        return gdf

    except Exception as e:
        if isinstance(e, ValidationError):
            raise
        raise ValidationError(f"Error processing GeoJSON with Geopandas: {str(e)}")

    finally:
        if tmp_geojson_path and tmp_geojson_path.exists():
            tmp_geojson_path.unlink(missing_ok=True)


def check_raster(file_upload: InMemoryUploadedFile | TemporaryUploadedFile) -> bool:
    """
    Validate raster file.
    """
    tmp_file_path = None
    output_dir = None

    try:
        tmp_file_path = (
            Path(settings.MEDIA_ROOT) / "tmp" / f"{uuid.uuid4()}_validate.tif"
        )
        tmp_file_path.parent.mkdir(parents=True, exist_ok=True)

        with open(tmp_file_path, "wb+") as destination:
            for chunk in file_upload.chunks():
                destination.write(chunk)

        try:
            rs = GDALRaster(str(tmp_file_path))
            if rs.width == 0 or rs.height == 0:
                raise ValidationError("Raster has zero dimensions.")
            del rs
        except Exception as e:
            raise ValidationError(f"Invalid raster file: {e}")

        output_dir = (
            Path(settings.MEDIA_ROOT) / "tmp" / f"validate_tiles_{uuid.uuid4()}"
        )
        output_dir.mkdir(parents=True, exist_ok=True)

        cmd = [
            "gdal2tiles.py",
            "-z",
            "1",
            "-w",
            "none",
            str(tmp_file_path),
            str(output_dir),
        ]

        result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

        if result.returncode != 0:
            raise ValidationError(
                f"Raster processing failed. Ensure the file is a valid GeoTIFF. "
                f"Error: {result.stderr.decode()}"
            )

        return True

    except ValidationError:
        raise
    except Exception as e:
        raise ValidationError(f"Unexpected error during raster validation: {e}")

    finally:
        if tmp_file_path and tmp_file_path.exists():
            tmp_file_path.unlink(missing_ok=True)
        if output_dir and output_dir.exists():
            shutil.rmtree(output_dir, ignore_errors=True)
