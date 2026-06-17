#!/usr/bin/env python3
"""
Create Leaflet/OpenStreetMap pages for geolocated OMERO images.

This script reads images from a configured OMERO Dataset (config.yaml), looks for the
geolocation MapAnnotations created by the upload script, and generates one
static HTML page per geolocated image.

Each generated page contains:
- an OpenStreetMap/Leaflet map;
- a marker at the image GPS coordinates;
- the OMERO thumbnail;
- a link back to the OMERO image detail page;
- a link to the same location in OpenStreetMap.

The generated pages depend only on latitude and longitude annotations.
They do not require the optional "geo_omero" key to already exist on the image.

The script expects a config.yaml file in the current working directory.
"""

from pathlib import Path

import yaml
from omero.gateway import BlitzGateway


# Load settings from config.yaml.
CONFIG = yaml.safe_load(open("config.yaml", encoding="utf-8"))

OMERO = CONFIG["omero"]
ANNOTATIONS = CONFIG["annotations"]
PAGES = CONFIG["pages"]

# Namespace used by the upload/geolocation script.
#
# Only MapAnnotations with this namespace are treated as GPS annotations.
GEOLOCATION_NS = ANNOTATIONS["namespace"]

# Base URL for OMERO.web links shown inside the generated map popups.
PUBLIC_BASE_URL = PAGES["omero_web_base_url"].rstrip("/")

# Local folder where the static HTML pages will be written.
OUTPUT_DIR = Path(PAGES["output_dir"])

# Optional base URL where the generated pages will be served.
#
# This is not required for creating the local HTML files. It is only used for
# printing the browser URL of each generated page, and by the upload script when
# adding the optional "geo_omero" key to the image MapAnnotation.
GEO_MAP_BASE_URL = ANNOTATIONS.get("geo_map_base_url", "").rstrip("/")


def get_geolocation_values(image):
    """
    Return geolocation values from the image's MapAnnotation.

    The image may have many annotations. This function only reads
    MapAnnotations whose namespace matches the geolocation namespace configured
    in config.yaml.
    """
    values = {}

    for ann in image.listAnnotations():
        # Ignore non-map annotations, such as tags, comments, files, etc.
        if "MapAnnotation" not in type(ann).__name__:
            continue

        # Ignore MapAnnotations created by other workflows.
        if ann.getNs() != GEOLOCATION_NS:
            continue

        # Copy all key-value pairs from the matching geolocation annotation.
        for key, value in ann.getValue():
            values[key] = value

    return values


def create_page(image, dataset_id, lat, lon):
    """
    Create one Leaflet/OpenStreetMap HTML page for one OMERO image.

    The page is written to:

        output_dir/<image_id>/index.html

    This folder structure makes it possible to serve pages with URLs such as:

        http://localhost:8000/<image_id>/
    """
    image_id = image.getId()
    image_name = image.getName()

    # Create one folder per image so each page can be served as /<image_id>/.
    page_dir = OUTPUT_DIR / str(image_id)
    page_dir.mkdir(parents=True, exist_ok=True)

    # OMERO.web page for the image.
    detail_url = (
        f"{PUBLIC_BASE_URL}/webclient/img_detail/{image_id}/"
        f"?dataset={dataset_id}"
    )

    # OMERO.webgateway thumbnail endpoint.
    thumbnail_url = f"{PUBLIC_BASE_URL}/webgateway/render_thumbnail/{image_id}/"

    # External OpenStreetMap URL for the same coordinates.
    osm_url = (
        "https://www.openstreetmap.org/"
        f"?mlat={lat}&mlon={lon}#map=16/{lat}/{lon}"
    )

    html = f"""<!DOCTYPE html>
<html>
<head>
  <title>OMERO geolocated image {image_id}</title>
  <link rel="stylesheet" href="https://unpkg.com/leaflet/dist/leaflet.css" />
  <script src="https://unpkg.com/leaflet/dist/leaflet.js"></script>

  <style>
    body {{ margin: 0; font-family: sans-serif; }}
    #map {{ height: 100vh; width: 100%; }}
    .popup-img {{
      width: 220px;
      max-height: 180px;
      object-fit: contain;
      display: block;
      margin-bottom: 6px;
    }}
  </style>
</head>

<body>
  <div id="map"></div>

  <script>
    const lat = {lat};
    const lon = {lon};

    const thumbnailUrl = "{thumbnail_url}";
    const detailUrl = "{detail_url}";
    const osmUrl = "{osm_url}";

    const map = L.map("map").setView([lat, lon], 16);

    L.tileLayer("https://{{s}}.tile.openstreetmap.org/{{z}}/{{x}}/{{y}}.png", {{
      maxZoom: 19,
      attribution: "&copy; OpenStreetMap contributors"
    }}).addTo(map);

    const popupHtml = `
      <a href="${{detailUrl}}" target="_blank">
        <img class="popup-img" src="${{thumbnailUrl}}" />
      </a>
      <strong>OMERO image {image_id}</strong><br>
      {image_name}<br>
      <a href="${{detailUrl}}" target="_blank">Open in OMERO</a><br>
      <a href="${{osmUrl}}" target="_blank">Open in OpenStreetMap</a>
    `;

    L.marker([lat, lon])
      .addTo(map)
      .bindPopup(popupHtml)
      .openPopup();
  </script>
</body>
</html>
"""

    output_file = page_dir / "index.html"
    output_file.write_text(html, encoding="utf-8")

    return output_file


def connect_omero():
    """
    Open the OMERO connection used to read Dataset images and annotations.

    If group_id is configured, the session is switched to that OMERO group so
    the Dataset and annotations are read from the expected group context.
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


def main():
    """
    Run the complete page-generation workflow.

    Processing order:
    - connect to OMERO;
    - retrieve the configured Dataset;
    - inspect each image in the Dataset;
    - read latitude and longitude from the geolocation MapAnnotation;
    - skip images without coordinates;
    - create one static Leaflet/OpenStreetMap page per geolocated image;
    - close the OMERO connection.
    """
    conn = connect_omero()

    try:
        dataset_id = int(OMERO["dataset_id"])
        dataset = conn.getObject("Dataset", dataset_id)

        if dataset is None:
            raise RuntimeError(f"Dataset:{dataset_id} not found")

        print(f"Dataset: {dataset.getName()} ({dataset_id})")
        print(f"Output directory: {OUTPUT_DIR}")
        print()

        created = 0
        skipped = 0

        for image in dataset.listChildren():
            image_id = image.getId()

            # Read latitude/longitude from the geolocation MapAnnotation.
            # These two values are required for creating the map page.
            #
            # The optional "geo_omero" key is not required here. It is only a
            # backlink that may have been added during upload when
            # geo_map_base_url was configured.
            values = get_geolocation_values(image)
            lat = values.get("latitude")
            lon = values.get("longitude")

            if not lat or not lon:
                print(f"Skipping Image:{image_id} — no latitude/longitude")
                skipped += 1
                continue

            output_file = create_page(image, dataset_id, lat, lon)

            print(f"Created page for Image:{image_id}")
            print(f"  {output_file}")

            if GEO_MAP_BASE_URL:
                print(f"  {GEO_MAP_BASE_URL}/{image_id}/")

            created += 1

    finally:
        conn.close()

    print()
    print("Done.")
    print(f"Created pages: {created}")
    print(f"Skipped images: {skipped}")


if __name__ == "__main__":
    main()

