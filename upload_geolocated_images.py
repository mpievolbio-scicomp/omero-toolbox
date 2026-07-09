#!/usr/bin/env python3
"""
Import geotagged images into OMERO and attach GPS metadata as MapAnnotations.

This script performs two tasks:

1. Import local images into a configured OMERO Dataset using the OMERO CLI.
2. Read GPS EXIF metadata from the original local image file and attach the
   extracted geolocation values to the newly imported OMERO Image as a
   MapAnnotation.

The resulting annotation includes latitude, longitude, altitude, an
OpenStreetMap URL, the original source filename, and optionally a local
project-specific geolocation page URL.

The script expects a config.yaml file in the current working directory.
"""

import re
import subprocess
from pathlib import Path

import yaml
from omero.gateway import BlitzGateway, MapAnnotationWrapper


# Load settings from config.yaml.
#
# The configuration is kept outside the script so that the same code can be
# reused against different OMERO servers, groups, datasets, and local image folders

CONFIG = yaml.safe_load(open("config.yaml", encoding="utf-8"))

OMERO = CONFIG["omero"]
IMAGES = CONFIG["images"]
ANNOTATIONS = CONFIG["annotations"]

# File types that this script will consider for import.
#
# Unsupported files in the image folder are ignored.
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".tif", ".tiff"}


def run(cmd):
    """
    Run a shell command and raise a detailed error if it fails.

    The OMERO image import is performed through the OMERO CLI. Capturing both
    stdout and stderr

    :param cmd: Command and arguments to execute.
    :type cmd: list[str]
    :return: Completed subprocess result.
    :rtype: subprocess.CompletedProcess
    """
    result = subprocess.run(cmd, text=True, capture_output=True)

    if result.returncode != 0:
        print("Command failed:")
        print(" ".join(cmd))
        print("\nSTDOUT:")
        print(result.stdout)
        print("\nSTDERR:")
        print(result.stderr)
        raise subprocess.CalledProcessError(
            result.returncode,
            cmd,
            output=result.stdout,
            stderr=result.stderr,
        )

    return result


def exif(image, tag, numeric=False):
    """
    Read a single EXIF tag from an image using exiftool.

    GPS values are requested in numeric form when possible so they can be reused
    directly in map URLs and OMERO annotations.

    :param image: Path to the local image file.
    :type image: pathlib.Path
    :param tag: EXIF tag name to read, for example GPSLatitude.
    :type tag: str
    :param numeric: Whether to ask exiftool for numeric output.
    :type numeric: bool
    :return: First output line from exiftool, or an empty string if unavailable.
    :rtype: str
    """
    cmd = ["exiftool", "-s3"]

    if numeric:
        cmd.append("-n")

    cmd += [f"-{tag}", str(image)]

    result = subprocess.run(cmd, text=True, capture_output=True)

    if result.returncode != 0:
        return ""

    output = result.stdout.strip()
    return output.splitlines()[0] if output else ""


def get_gps(image):
    """
    Extract the GPS fields required for geolocation annotations.

    Images without latitude or longitude are skipped. Altitude is optional and is
    stored as "NA" when it is not present in the EXIF metadata.

    :param image: Path to the local image file.
    :type image: pathlib.Path
    :return: Dictionary with latitude, longitude, and altitude, or None.
    :rtype: dict[str, str] | None
    """
    lat = exif(image, "GPSLatitude", numeric=True)
    lon = exif(image, "GPSLongitude", numeric=True)

    if not lat or not lon:
        return None

    return {
        "latitude": lat,
        "longitude": lon,
        "altitude": exif(image, "GPSAltitude", numeric=True) or "NA",
    }


def connect_omero():
    """
    Open a BlitzGateway connection for creating and linking annotations.

    The OMERO CLI is used for image import, but BlitzGateway is used here
    because it provides access to OMERO objects and annotation
    wrappers.

    If group_id is configured, the session is switched to that OMERO group.

    :return: Connected BlitzGateway session.
    :rtype: omero.gateway.BlitzGateway
    """
    conn = BlitzGateway(
        str(OMERO["username"]),
        str(OMERO["password"]),
        host=str(OMERO["host"]),
        port=int(OMERO["port"]),
        secure=bool(OMERO.get("secure", True)),
    )

    if not conn.connect():
        raise RuntimeError("Could not connect to OMERO using BlitzGateway")

    if OMERO.get("group_id") is not None:
        conn.setGroupForSession(int(OMERO["group_id"]))

    return conn


def import_image(image):
    """
    Import one image into the configured OMERO Dataset.

    The OMERO CLI prints the created image identifier after a successful import.
    This function parses that output and returns the new Image ID so the script
    can immediately attach metadata to the correct OMERO Image.

    :param image: Path to the local image file to import.
    :type image: pathlib.Path
    :return: Newly created OMERO Image ID.
    :rtype: int
    """
    cmd = [
        "omero",
        "-s", str(OMERO["host"]),
        "-p", str(OMERO["port"]),
        "-u", str(OMERO["username"]),
        "-w", str(OMERO["password"]),
    ]

    if OMERO.get("group_name"):
        cmd += ["-g", str(OMERO["group_name"])]

    cmd += [
        "import",
        str(image),
        "-d", str(OMERO["dataset_id"]),
    ]

    result = run(cmd)

    match = re.search(r"^Image:(\d+)$", result.stdout, re.MULTILINE)

    if not match:
        print("OMERO import output:")
        print(result.stdout)
        raise RuntimeError(f"Could not find imported image ID for {image}")

    return int(match.group(1))


def add_annotation(conn, image_id, image_path, gps):
    """
    Create and link a geolocation MapAnnotation to an OMERO Image.

    The annotation stores GPS values as key-value pairs. It also stores a
    generated OpenStreetMap URL so users can quickly inspect the image location
    outside OMERO.

    If annotations.geo_map_base_url is configured, the script also stores a
    project-specific URL under the key "geo_omero". If that config value is
    missing or empty, the annotation is still created, but without "geo_omero".

    :param conn: Active OMERO connection.
    :type conn: omero.gateway.BlitzGateway
    :param image_id: OMERO Image ID returned by the importer.
    :type image_id: int
    :param image_path: Original local image path.
    :type image_path: pathlib.Path
    :param gps: GPS metadata extracted from the original file.
    :type gps: dict[str, str]
    :return: OpenStreetMap URL and optional custom geo page URL.
    :rtype: tuple[str, str]
    """
    image = conn.getObject("Image", image_id)

    if image is None:
        raise RuntimeError(f"Could not retrieve Image:{image_id}")

    lat = gps["latitude"]
    lon = gps["longitude"]

    osm_url = (
        "https://www.openstreetmap.org/"
        f"?mlat={lat}&mlon={lon}#map=16/{lat}/{lon}"
    )

    values = [
        ["latitude", lat],
        ["longitude", lon],
        ["altitude", gps["altitude"]],
        ["osm_url", osm_url],
        ["source", "EXIF GPS"],
        ["source_file", image_path.name],
    ]

    # geo_omero is optional.
    #
    # It is only added when annotations.geo_map_base_url exists in config.yaml
    # and has a non-empty value. This allows the script to be used even when no
    # local/custom geolocation web page is available.
    PAGES = CONFIG.get("pages", {})
    geo_map_base_url = PAGES.get("geo_map_base_url", "").strip()
    geo_omero_url = ""

    if geo_map_base_url:
        geo_omero_url = f"{geo_map_base_url.rstrip('/')}/{image_id}/"
        values.append(["geo_omero", geo_omero_url])

    ann = MapAnnotationWrapper(conn)
    ann.setNs(str(ANNOTATIONS["namespace"]))
    ann.setValue(values)
    ann.save()

    image.linkAnnotation(ann)

    return osm_url, geo_omero_url


def find_images(image_folder):
    """
    Find supported image files in the configured folder.

    This function only scans the top level of the folder. It does not recurse
    into subdirectories, which keeps the import behaviour predictable.

    :param image_folder: Folder containing images to import.
    :type image_folder: pathlib.Path
    :return: Sorted list of supported image files.
    :rtype: list[pathlib.Path]
    """
    return [
        p for p in sorted(image_folder.iterdir())
        if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS
    ]


def main():
    """
    Run the complete import-and-annotate workflow.

    Processing order:
    - validate the configured image folder;
    - find supported image files;
    - connect to OMERO;
    - for each image, extract GPS metadata;
    - skip images without GPS coordinates;
    - import geotagged images into OMERO;
    - add geolocation MapAnnotations to the imported Images;
    - close the OMERO connection.
    """
    image_folder = Path(IMAGES["folder"])

    if not image_folder.exists():
        raise RuntimeError(f"Image folder does not exist: {image_folder}")

    images = find_images(image_folder)

    if not images:
        print(f"No images found in {image_folder}")
        return

    print(f"Found {len(images)} image(s) in {image_folder}")
    print(
        "Connecting to OMERO "
        f"{OMERO['username']}@{OMERO['host']}:{OMERO['port']}"
    )

    conn = connect_omero()

    try:
        for image in images:
            print(f"\nProcessing {image.name}")

            gps = get_gps(image)

            if not gps:
                print("  Skipped: no GPS metadata")
                continue

            # Import first, then add the geolocation annotation to the new
            # OMERO Image ID returned by the importer.
            image_id = import_image(image)
            osm_url, geo_url = add_annotation(conn, image_id, image, gps)

            print(f"  Imported Image:{image_id}")
            print(f"  OSM: {osm_url}")

            if geo_url:
                print(f"  Geo page: {geo_url}")

    finally:
        conn.close()


if __name__ == "__main__":
    main()
