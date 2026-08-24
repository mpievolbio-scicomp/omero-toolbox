#!/usr/bin/env python3
"""
Add missing geo_omero links to existing geolocation MapAnnotations.

This standalone script reads a Dataset from config.yaml, finds Images that
already have geolocation MapAnnotations in the configured namespace, and adds
a geo_omero key when it is missing.

The script does not extract GPS metadata and does not create new geolocation
annotations. It only updates existing annotations that already contain
latitude and longitude.
"""

import yaml
from omero.gateway import BlitzGateway


CONFIG = yaml.safe_load(open("config.yaml", encoding="utf-8"))

OMERO = CONFIG["omero"]
ANNOTATIONS = CONFIG["annotations"]
PAGES = CONFIG.get("pages", {})

GEOLOCATION_NS = ANNOTATIONS["namespace"]


def connect_omero():
    """Open an OMERO connection using the settings from config.yaml."""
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


def get_geolocation_annotations(image):
    """
    Return MapAnnotations in the configured geolocation namespace.

    Other MapAnnotations are ignored so unrelated metadata is not modified.
    """
    anns = []

    for ann in image.listAnnotations():
        if "MapAnnotation" not in type(ann).__name__:
            continue

        if ann.getNs() == GEOLOCATION_NS:
            anns.append(ann)

    return anns


def has_coordinates(values):
    """Check whether the MapAnnotation contains latitude and longitude."""
    keys = {key for key, value in values}
    return "latitude" in keys and "longitude" in keys


def has_geo_omero(values):
    """Check whether the MapAnnotation already contains geo_omero."""
    keys = {key for key, value in values}
    return "geo_omero" in keys


def add_geo_omero_to_annotation(ann, image_id, geo_map_base_url):
    """
    Add geo_omero to an existing MapAnnotation.

    The existing key-value pairs are preserved and one new key-value pair is
    appended. The annotation is then saved again.
    """
    values = list(ann.getValue())

    if not has_coordinates(values):
        return "no_coordinates"

    if has_geo_omero(values):
        return "already_has_geo_omero"

    geo_omero_url = f"{geo_map_base_url.rstrip('/')}/{image_id}/"
    values.append(["geo_omero", geo_omero_url])

    ann.setValue(values)
    ann.save()

    return "updated"


def main():
    """
    Add missing geo_omero links to geolocated Images in one Dataset.

    Required config values:
    - omero.dataset_id
    - annotations.namespace
    - pages.geo_map_base_url
    """
    dataset_id = int(OMERO["dataset_id"])
    geo_map_base_url = PAGES.get("geo_map_base_url", "").strip()

    if not geo_map_base_url:
        raise RuntimeError(
            "pages.geo_map_base_url is not configured in config.yaml"
        )

    conn = connect_omero()

    updated = 0
    already_has_geo_omero = 0
    without_geolocation_annotation = 0
    without_coordinates = 0

    try:
        dataset = conn.getObject("Dataset", dataset_id)

        if dataset is None:
            raise RuntimeError(f"Dataset:{dataset_id} not found")

        print(f"Dataset: {dataset.getName()} ({dataset_id})")
        print(f"Namespace: {GEOLOCATION_NS}")
        print(f"geo_map_base_url: {geo_map_base_url}")
        print()

        for image in dataset.listChildren():
            image_id = image.getId()
            annotations = get_geolocation_annotations(image)

            if not annotations:
                print(f"Skipping Image:{image_id} — no geolocation annotation")
                without_geolocation_annotation += 1
                continue

            image_updated = False
            image_already_has_geo_omero = False
            image_without_coordinates = False

            for ann in annotations:
                status = add_geo_omero_to_annotation(
                    ann,
                    image_id,
                    geo_map_base_url,
                )

                if status == "updated":
                    image_updated = True
                elif status == "already_has_geo_omero":
                    image_already_has_geo_omero = True
                elif status == "no_coordinates":
                    image_without_coordinates = True

            if image_updated:
                print(f"Updated Image:{image_id}")
                updated += 1
            elif image_already_has_geo_omero:
                print(f"Skipping Image:{image_id} — geo_omero already present")
                already_has_geo_omero += 1
            elif image_without_coordinates:
                print(f"Skipping Image:{image_id} — no latitude/longitude")
                without_coordinates += 1

    finally:
        conn.close()

    print()
    print("Done.")
    print(f"Updated images: {updated}")
    print(f"Already had geo_omero: {already_has_geo_omero}")
    print(f"Without geolocation annotation: {without_geolocation_annotation}")
    print(f"Without latitude/longitude: {without_coordinates}")


if __name__ == "__main__":
    main()
