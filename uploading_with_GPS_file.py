#!/usr/bin/env python3
"""
Import images into OMERO and attach GPS metadata using a GPS LOG file.

Some cameras record GPS positions in a separate LOG file.

This script matches each image to the GPS LOG by time:

1. The image timestamp is read from EXIF DateTimeOriginal.
2. The image is imported into OMERO.
3. The GPS LOG is read from GPS log file.
4. GPS times are stored in UTC, so they are converted to local camera time using
   the offset in the LOG header, for example +0100.
5. The nearest GPS fix is selected.
6. If the nearest GPS fix is further away than max_time_difference_seconds, the
   image remains imported but no GPS annotation is created.

"""

import re
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

import yaml
from omero.gateway import BlitzGateway, MapAnnotationWrapper


CONFIG = yaml.safe_load(open("config.yaml", encoding="utf-8"))

OMERO = CONFIG["omero"]
IMAGES = CONFIG["images"]
ANNOTATIONS = CONFIG["annotations"]
GPS_LOG = CONFIG["gps_log"]

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".tif", ".tiff"}


def run(cmd):
    result = subprocess.run(cmd, text=True, capture_output=True)

    if result.returncode != 0:
        print("Command failed:")
        print(" ".join(cmd))
        print(result.stdout)
        print(result.stderr)
        raise subprocess.CalledProcessError(
            result.returncode,
            cmd,
            output=result.stdout,
            stderr=result.stderr,
        )

    return result


def exif(image, tag):
    result = subprocess.run(
        ["exiftool", "-s3", f"-{tag}", str(image)],
        text=True,
        capture_output=True,
    )

    if result.returncode != 0:
        return ""

    return result.stdout.strip().splitlines()[0] if result.stdout.strip() else ""


def get_image_datetime(image):
    value = exif(image, "DateTimeOriginal")

    if not value:
        return None

    return datetime.strptime(value, "%Y:%m:%d %H:%M:%S")


def nmea_to_decimal(value, hemisphere):
    """
    Convert NMEA ddmm.mmmm / dddmm.mmmm coordinates to decimal degrees.
    """
    raw = float(value)
    degrees = int(raw // 100)
    minutes = raw - degrees * 100
    decimal = degrees + minutes / 60

    if hemisphere in ("S", "W"):
        decimal = -decimal

    return decimal


def parse_offset_from_header(line):
    """
    Parse  LOG header line for the timezone offset, e.g.
    @OM Digital Solutions/+0100/+0100
    """
    match = re.search(r"/([+-])(\d{2})(\d{2})", line)

    if not match:
        return timedelta(0)

    sign, hours, minutes = match.groups()
    offset = timedelta(hours=int(hours), minutes=int(minutes))

    if sign == "-":
        offset = -offset

    return offset


def parse_nmea_time(value):
    """
    Parse hhmmss.s NMEA time.
    """
    return value[0:2], value[2:4], value[4:6].split(".")[0]


def parse_nmea_date(value):
    """
    Parse ddmmyy NMEA date.
    """
    day = int(value[0:2])
    month = int(value[2:4])
    year = int(value[4:6]) + 2000
    return year, month, day


def load_gps_log(log_path):
    """
    Read GPS fixes from the LOG file.

    $GPRMC records provide date, time, latitude, and longitude.
    $GPGGA records provide altitude when available.

    The GPS times are UTC. The script converts them to local camera time using
    the offset found in the LOG header, so they can be compared with the image
    EXIF DateTimeOriginal value.
    """
    log_path = Path(log_path)
    offset = timedelta(0)
    altitude_by_time = {}
    fixes = []

    lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()

    if lines and lines[0].startswith("@"):
        offset = parse_offset_from_header(lines[0])

    for line in lines:
        parts = line.split(",")

        if line.startswith("$GPGGA") and len(parts) > 9:
            gps_time = parts[1]
            altitude = parts[9]

            if gps_time and altitude:
                altitude_by_time[gps_time] = altitude

        elif line.startswith("$GPRMC") and len(parts) > 9:
            gps_time = parts[1]
            status = parts[2]
            lat = parts[3]
            lat_ref = parts[4]
            lon = parts[5]
            lon_ref = parts[6]
            gps_date = parts[9]

            if status != "A":
                continue

            if not gps_time or not gps_date or not lat or not lon:
                continue

            year, month, day = parse_nmea_date(gps_date)
            hour, minute, second = parse_nmea_time(gps_time)

            utc_dt = datetime(
                year,
                month,
                day,
                int(hour),
                int(minute),
                int(second),
            )

            local_dt = utc_dt + offset

            fixes.append(
                {
                    "datetime": local_dt,
                    "latitude": str(nmea_to_decimal(lat, lat_ref)),
                    "longitude": str(nmea_to_decimal(lon, lon_ref)),
                    "altitude": altitude_by_time.get(gps_time, "NA"),
                    "gps_utc_time": utc_dt.isoformat(sep=" "),
                    "gps_local_time": local_dt.isoformat(sep=" "),
                }
            )

    return fixes


def find_nearest_gps(image_dt, fixes, max_seconds):
    """
    Find the GPS fix closest in time to the image timestamp.

    If the closest fix is further away than max_seconds, no GPS fix is returned.
    This prevents assigning uncertain positions to photos taken while GPS logging
    was off or unavailable.
    """
    if image_dt is None:
        return None, None

    nearest = None
    nearest_diff = None

    for fix in fixes:
        diff = abs((image_dt - fix["datetime"]).total_seconds())

        if nearest is None or diff < nearest_diff:
            nearest = fix
            nearest_diff = diff

    if nearest is None or nearest_diff > max_seconds:
        return None, nearest_diff

    return nearest, nearest_diff


def connect_omero():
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
        "-d",
        str(OMERO["dataset_id"]),
    ]

    result = run(cmd)

    match = re.search(r"^Image:(\d+)$", result.stdout, re.MULTILINE)

    if not match:
        print("OMERO import output:")
        print(result.stdout)
        raise RuntimeError(f"Could not find imported image ID for {image}")

    return int(match.group(1))


def add_annotation(conn, image_id, image_path, image_dt, gps, log_path, time_diff):
    """
    Create and link a geolocation MapAnnotation to an OMERO Image.

    The latitude and longitude keys are kept the same as in the EXIF-based
    import script so the existing RDF/GeoSPARQL mapping can reuse them.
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
        ["source", "GPS LOG"],
        ["source_file", image_path.name],
        ["gps_log_file", Path(log_path).name],
        ["image_datetime_original", image_dt.isoformat(sep=" ")],
        ["matched_gps_local_time", gps["gps_local_time"]],
        ["matched_gps_utc_time", gps["gps_utc_time"]],
        ["time_difference_seconds", str(round(time_diff, 2))],
    ]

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
    return [
        p for p in sorted(image_folder.iterdir())
        if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS
    ]


def main():
    image_folder = Path(IMAGES["folder"])
    log_path = Path(GPS_LOG["path"])

    # Default to 45 seconds because the GPS logger usually records every
    # approximately 30 seconds. This avoids annotating photos taken during long
    # GPS logging gaps.
    max_seconds = int(GPS_LOG.get("max_time_difference_seconds", 45))

    if not image_folder.exists():
        raise RuntimeError(f"Image folder does not exist: {image_folder}")

    if not log_path.exists():
        raise RuntimeError(f"GPS LOG file does not exist: {log_path}")

    images = find_images(image_folder)
    fixes = load_gps_log(log_path)

    if not images:
        print(f"No images found in {image_folder}")
        return

    if not fixes:
        print(f"No GPS fixes found in {log_path}")
        return

    print(f"Found {len(images)} image(s)")
    print(f"Found {len(fixes)} GPS fix(es)")
    print(f"Max allowed time difference: {max_seconds} seconds")

    conn = connect_omero()

    try:
        for image in images:
            print(f"\nProcessing {image.name}")

            image_dt = get_image_datetime(image)

            image_id = import_image(image)
            print(f"  Imported Image:{image_id}")

            if image_dt is None:
                print("  No GPS annotation added: no DateTimeOriginal")
                continue

            gps, time_diff = find_nearest_gps(image_dt, fixes, max_seconds)

            if gps is None:
                print(
                    "  No GPS annotation added: "
                    f"no GPS fix within {max_seconds} seconds"
                )

                if time_diff is not None:
                    print(f"  Nearest fix was {round(time_diff, 2)} seconds away")

                continue

            osm_url, geo_url = add_annotation(
                conn,
                image_id,
                image,
                image_dt,
                gps,
                log_path,
                time_diff,
            )

            print(f"  Image time: {image_dt}")
            print(f"  Matched GPS local time: {gps['gps_local_time']}")
            print(f"  Matched GPS UTC time: {gps['gps_utc_time']}")
            print(f"  Time difference: {round(time_diff, 2)} seconds")
            print(f"  OSM: {osm_url}")

            if geo_url:
                print(f"  Geo page: {geo_url}")

    finally:
        conn.close()


if __name__ == "__main__":
    main()