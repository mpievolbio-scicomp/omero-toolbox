#!/usr/bin/env python3
"""
Fill an OMERO Export-to-CSV file with geolocation metadata from local images.

This script is intended for the OMERO.web scripts "Export to csv" and "Import from csv"

1. Export image rows from a dataset using the "Export to csv" script.
2. Run this script against the exported CSV and the original local image folder.
3. The script matches each OMERO CSV row to a local image by filename.
4. GPS EXIF metadata is read from the local image using exiftool.
5. New CSV columns are filled with latitude, longitude, altitude, OpenStreetMap
   URL, source information, and optionally a geo_omero page URL.
6. The resulting CSV can then be imported back into OMERO using "Import from CSV"
   to create MapAnnotations.

The script does not connect to OMERO. It only reads and writes CSV
files and extracts EXIF metadata from local image files.

The script expects a config.yaml file by default, but another config file can be
provided with --config.
"""

import argparse
import csv
import subprocess
from pathlib import Path

import yaml


# File types that this script will consider when matching CSV rows to local
# image files.
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".tif", ".tiff"}


def exif(image, tag, numeric=False):
    """
    Read one EXIF tag from an image using exiftool.

    GPS coordinates are requested in numeric format so they can be written
    directly into CSV fields and reused in OpenStreetMap URLs.

    :param image: Path to the local image file.
    :type image: pathlib.Path
    :param tag: EXIF tag name, for example GPSLatitude or GPSLongitude.
    :type tag: str
    :param numeric: Whether to request numeric output from exiftool.
    :type numeric: bool
    :return: First output line from exiftool, or an empty string if unavailable.
    :rtype: str
    """
    cmd = ["exiftool", "-s3"]

    if numeric:
        cmd.append("-n")

    cmd += [f"-{tag}", str(image)]

    result = subprocess.run(cmd, text=True, capture_output=True)
    output = result.stdout.strip()

    return output.splitlines()[0] if output else ""


def get_gps(image):
    """
    Extract GPS metadata needed for geolocation MapAnnotations.

    Latitude and longitude are required. If either value is missing, the image
    cannot be represented as a map point and the corresponding CSV row is
    skipped. Altitude is optional and is written as "NA" when unavailable.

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


def detect_delimiter(csv_path):
    """
    Detect the delimiter used by the input CSV file.

    OMERO CSV files may contain an initial line such as "sep=," or "sep=\\t".
    This function respects that line when present. If no separator line exists,
    it falls back to tab detection and then comma.

    :param csv_path: Path to the input CSV file.
    :type csv_path: pathlib.Path
    :return: Detected delimiter.
    :rtype: str
    """
    with open(csv_path, "r", encoding="utf-8-sig", newline="") as f:
        first = f.readline()

    if first.startswith("sep="):
        return first.rstrip("\n").replace("sep=", "")

    if "\t" in first:
        return "\t"

    return ","


def read_csv(csv_path, delimiter):
    """
    Read the OMERO-exported CSV file.

    If the file starts with a "sep=" line, that line is removed before passing
    the remaining content to csv.DictReader.

    :param csv_path: Path to the input CSV file.
    :type csv_path: pathlib.Path
    :param delimiter: Delimiter detected by detect_delimiter().
    :type delimiter: str
    :return: Header list, row dictionaries, and whether a sep= line existed.
    :rtype: tuple[list[str], list[dict[str, str]], bool]
    """
    with open(csv_path, "r", encoding="utf-8-sig", newline="") as f:
        lines = f.readlines()

    has_sep_line = lines and lines[0].startswith("sep=")

    if has_sep_line:
        lines = lines[1:]

    rows = list(csv.DictReader(lines, delimiter=delimiter))
    header = list(rows[0].keys()) if rows else []

    return header, rows, has_sep_line


def write_csv(output_path, header, rows, delimiter, write_sep_line=True):
    """
    Write the filled CSV file.

    The output is designed to be used with OMERO "Import from CSV". A separator
    line is written by default so spreadsheet programs and OMERO can interpret
    the delimiter consistently.

    :param output_path: Destination CSV path.
    :type output_path: pathlib.Path
    :param header: Ordered list of CSV column names.
    :type header: list[str]
    :param rows: CSV row dictionaries.
    :type rows: list[dict[str, str]]
    :param delimiter: CSV delimiter to use.
    :type delimiter: str
    :param write_sep_line: Whether to write the initial sep= line.
    :type write_sep_line: bool
    """
    with open(output_path, "w", encoding="utf-8", newline="") as f:
        if write_sep_line:
            f.write(f"sep={delimiter}\n")

        writer = csv.DictWriter(f, fieldnames=header, delimiter=delimiter)
        writer.writeheader()
        writer.writerows(rows)


def add_missing_columns(header, columns):
    """
    Append required columns to the CSV header if they are missing.

    Existing columns are preserved, so the script can be rerun on a CSV that
    already contains some or all geolocation columns.

    :param header: Existing CSV header list.
    :type header: list[str]
    :param columns: Column names required by the geolocation workflow.
    :type columns: list[str]
    """
    for col in columns:
        if col not in header:
            header.append(col)


def main():
    """
    Run the CSV-filling workflow.

    Processing order:
    - read command-line arguments;
    - load config.yaml;
    - scan the configured local image folder;
    - read the OMERO-exported CSV;
    - add missing geolocation columns;
    - match each CSV row to a local image using OBJECT_NAME;
    - extract GPS EXIF metadata from the local image;
    - fill the geolocation columns;
    - write a new CSV ready for OMERO Import from CSV.
    """
    parser = argparse.ArgumentParser(
        description="Fill an OMERO Export to CSV file with EXIF GPS metadata."
    )
    parser.add_argument("input_csv", help="CSV generated by OMERO Export to CSV")
    parser.add_argument(
        "-o",
        "--output",
        default="geodata_Image-KeyValue_filled.csv",
        help="Output CSV ready for OMERO Import from CSV",
    )
    parser.add_argument(
        "-c",
        "--config",
        default="config.yaml",
        help="Path to config.yaml",
    )

    args = parser.parse_args()

    config = yaml.safe_load(open(args.config, encoding="utf-8"))
    image_folder = Path(config["images"]["folder"])
    annotations = config["annotations"]

    if not image_folder.exists():
        raise RuntimeError(f"Image folder does not exist: {image_folder}")

    # Build a lookup table from local filenames to local paths.
    #
    # The OMERO-exported CSV identifies images using OBJECT_NAME. This script
    # assumes OBJECT_NAME matches the filename in the configured local folder.
    images_by_name = {
        p.name: p
        for p in image_folder.iterdir()
        if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS
    }

    input_csv = Path(args.input_csv)
    output_csv = Path(args.output)

    delimiter = detect_delimiter(input_csv)
    header, rows, has_sep_line = read_csv(input_csv, delimiter)

    # Optional base URL for generated geolocation map pages.
    #
    # If configured, a geo_omero column is added and filled with:
    #
    #     <geo_map_base_url>/<OBJECT_ID>/
    #
    # If not configured, the CSV is still filled with latitude/longitude and
    # OpenStreetMap information, but no geo_omero column is added.
    geo_map_base_url = annotations.get("geo_map_base_url", "").strip()

    required_columns = [
        "latitude",
        "longitude",
        "altitude",
        "osm_url",
        "source",
        "source_file",
    ]

    if geo_map_base_url:
        required_columns.append("geo_omero")

    add_missing_columns(header, required_columns)

    updated = 0
    skipped = 0

    for row in rows:
        image_name = row["OBJECT_NAME"]
        image_path = images_by_name.get(image_name)

        if image_path is None:
            print(f"Skipped: {image_name} not found in {image_folder}")
            skipped += 1
            continue

        gps = get_gps(image_path)

        if gps is None:
            print(f"Skipped: {image_name} has no GPS metadata")
            skipped += 1
            continue

        lat = gps["latitude"]
        lon = gps["longitude"]

        # Fill the CSV columns that will become MapAnnotation key-value pairs
        # when the completed CSV is imported back into OMERO.
        row["latitude"] = lat
        row["longitude"] = lon
        row["altitude"] = gps["altitude"]
        row["osm_url"] = (
            "https://www.openstreetmap.org/"
            f"?mlat={lat}&mlon={lon}#map=16/{lat}/{lon}"
        )
        row["source"] = "EXIF GPS"
        row["source_file"] = image_name

        if geo_map_base_url:
            row["geo_omero"] = (
                f"{geo_map_base_url.rstrip('/')}/{row['OBJECT_ID']}/"
            )

        print(f"Updated: {image_name}")
        updated += 1

    write_csv(output_csv, header, rows, delimiter, write_sep_line=True)

    print()
    print(f"Written: {output_csv}")
    print(f"Updated rows: {updated}")
    print(f"Skipped rows: {skipped}")


if __name__ == "__main__":
    main()

