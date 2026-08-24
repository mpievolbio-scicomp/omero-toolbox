# omero-toolbox
Various tools for working with the OMERO bioimage database


# GPS annotation tools

Standalone Python utilities for importing images into OMERO and creating geolocation metadata.

The scripts extract GPS metadata either directly from image EXIF metadata or from external GPS logging files and create consistent OMERO geolocation MapAnnotations.

---

## Current tools

- **upload_geolocated_images.py**  
  Import images into OMERO and create geolocation MapAnnotations directly from EXIF GPS metadata.

- **fill_geoannotation_csv.py**  
  Fill an OMERO **Export to CSV** table with GPS metadata extracted from local image files. The resulting CSV can be imported using the standard OMERO **Import from CSV** script.

- **uploading_with_GPS_file.py**
  Import images into OMERO and create geolocation MapAnnotations using an external GPS logging file when the images do not contain GPS EXIF metadata.

- **create_geo_map_pages.py**  
  Generate simple HTML map pages for geolocated OMERO images using Leaflet and OpenStreetMap.


---

## Requirements

The tools require:

- Python 3
- OMERO Python Gateway (`omero-py`)
- ExifTool

Verify that ExifTool is available:

```bash
which exiftool
exiftool -ver
```

---

## Configuration

The scripts share a common configuration file, `config.yaml`.

Typical configuration includes:

- OMERO server connection
- user credentials
- destination Dataset
- image directory
- annotation namespace
- output directory (for generated map pages)

---

## Usage

## upload_geolocated_images.py

`upload_geolocated_images.py` imports images into OMERO and immediately adds geolocation MapAnnotations extracted from the image EXIF GPS metadata.

This script assumes that the images are locally available and will be uploaded into OMERO together with their GPS metadata in one step.

For each image in the configured local folder, the script:

1. Reads EXIF GPS metadata from the local image file using ExifTool.
2. Skips images without latitude or longitude.
3. Imports the image into the configured OMERO Dataset using the OMERO CLI.
4. Uses the newly created OMERO Image ID.
5. Creates a geolocation MapAnnotation on that Image.
6. Adds an OpenStreetMap link for the coordinates.
7. Optionally adds a `geo_omero` link if `geo_map_base_url` is configured.

### Annotation keys

The script creates the following key-value pairs:

| Key | Description |
|-----|-------------|
| `latitude` | Latitude in decimal degrees |
| `longitude` | Longitude in decimal degrees |
| `altitude` | Altitude from EXIF GPS metadata, or `NA` if unavailable |
| `osm_url` | OpenStreetMap link for the coordinates |
| `source` | Set to `EXIF GPS` |
| `source_file` | Original image filename |
| `geo_omero` | Optional link to a custom local geolocation page |

The script expects a `config.yaml` file in the current working directory.

Example:

```yaml
omero:
  host: localhost
  port: 4064
  username: omero_username
  password: "add_your_password_here"
  secure: true
  group_id: 0
  group_name: testgroup
  dataset_id: 100

images:
  folder: ./photos

annotations:
  namespace: openmicroscopy.org/omero/client/mapAnnotation/geolocation
  
pages:
  geo_map_base_url: http://localhost:8000
  output_dir: /var/www/ome-geo-map
  omero_web_base_url: http://localhost:4080
```

### config.yalm:  `omero` section

The OMERO credential are defined here, also the destination where the imported images will be stored.
The user is expected to know the ID of the Dataset before running the script.

| Parameter | Description |
|-----------|-------------|
| `host` | OMERO server hostname or IP address. |
| `port` | OMERO server port (typically `4064`). |
| `username` | OMERO username. |
| `password` | OMERO password. |
| `secure` | Use a secure connection (`true` is recommended). |
| `group_id` | OMERO group used by the BlitzGateway session for creating annotations. |
| `group_name` | OMERO group used by the OMERO CLI import command. |
| `dataset_id` | Dataset where imported images will be stored. |


### config.yalm: `images`

This section specifies the folder containing the images to import.

```yaml
images:
  folder: <path_to_photos_directory>
```
The images are expected to have GPS metadata, those images that do not have latitude and longitude metadata are ignored.

### config.yalm: `annotations`

This section defines how the geolocation MapAnnotations created by the scripts are identified inside OMERO. Using a dedicated namespace makes it easy to distinguish geolocation annotations from other OMERO metadata.

```yaml
annotations:
  namespace: openmicroscopy.org/omero/client/mapAnnotation/geolocation
```

### config.yalm: `pages` (optional)

This section is only required when generating HTML pages with `create_geo_map_pages.py`.

```yaml
pages:
  output_dir: /var/www/ome-geo-map
  omero_web_base_url: http://localhost:4080
  geo_map_base_url: http://localhost:8000
```

- `output_dir` is the local directory where the generated HTML pages will be written.

One folder is created for each OMERO Image:

```text
/var/www/ome-geo-map/
├── 313/
│   └── index.html
├── 314/
│   └── index.html
└── ...
```

- `omero_web_base_url`

Base URL of the OMERO.web server.

It is used by `create_geo_map_pages.py` to generate links from each map page back to the corresponding OMERO Image, including the image thumbnail and the **Open in OMERO** link.

Example:

```text
http://localhost:4080/webclient/img_detail/<Image_ID>/
```

- `geo_map_base_url` (optional)

Public base URL where the generated HTML pages will be served.

If this value is configured, `upload_geolocated_images.py` adds an additional MapAnnotation key named `geo_omero`, allowing users to open the corresponding map page directly from OMERO.

Example:

```text
geo_omero
http://localhost:8000/313/
```

 If it is commented out,  `upload_geolocated_images.py` still imports images and creates geolocation MapAnnotations, and the optional `geo_omero` key is omitted from the MapAnnotation.

## fill_geoannotation_csv.py

`fill_geoannotation_csv.py` fills an OMERO **Export to CSV** file with GPS metadata extracted from local image files.

The script does not connect to OMERO. It only reads an OMERO-exported CSV file (generated by the OMERO `Export_to_csv` script),  the original local image directory (defined in config.yaml).

```bash
python fill_geoannotation_csv.py KeyValue_from_import_to_csv_OMERO_script.csv --output filled.csv
```

Typical use case:

- images are already in OMERO.
- GPS metadata is still available in the original local image files.
- the user wants to review or edit the CSV before importing annotations into OMERO.

## uploading_with_GPS_file.py

`uploading_with_GPS_file.py` imports local images into OMERO and adds the geolocation MapAnnotations using a separate GPS logging file.

This script is used when the images themselves do not contain GPS metadata, but a camera or GPS logger saved positions in an external `.LOG` file.

For each image in the configured local folder, the script:

1. Reads the image timestamp from EXIF `DateTimeOriginal`.
2. Imports the image into the configured OMERO Dataset.
3. Reads GPS fixes from GPS LOG file.
4. Converts GPS UTC timestamps to local camera time using the LOG header offset.
5. Finds the nearest GPS fix.
6. Adds a geolocation MapAnnotation if the time difference is within the configured threshold.

Images are still imported even if no matching GPS fix is found.

This script uses the same `config.yaml` configuration file as the `upload_geolocated_images.py`. Additionally, it 
needs the location of the GPS LOG file, which it is define in the `gps_log` section of the `config.yaml`.

```yaml
gps_log:
  path: "/path/to/your/logfile.LOG"
  max_time_difference_seconds: 45
```
To determine if a given GPS position correspond to a particular image, we have setup a default 45 seconds threshold
 because the GPS logger usually records every approximately 30 seconds. This avoids annotating photos taken during long
 GPS logging gaps.

 Key | Description |
|-----|-------------|
| `latitude` | Latitude in decimal degrees obtained from the matched GPS LOG entry |
| `longitude` | Longitude in decimal degrees obtained from the matched GPS LOG entry |
| `altitude` | Altitude from the GPS logging file, or `NA` if unavailable |
| `osm_url` | OpenStreetMap link for the matched coordinates |
| `source` | Set to `GPS LOG` |
| `source_file` | Original image filename |
| `gps_log_file` | GPS logging filename used for timestamp matching |
| `image_datetime_original` | Image timestamp read from EXIF `DateTimeOriginal` |
| `matched_gps_local_time` | GPS timestamp converted to the camera's local time using the timezone offset stored in the GPS LOG header |
| `matched_gps_utc_time` | Original GPS timestamp in UTC from the GPS logging file |
| `time_difference_seconds` | Absolute time difference (in seconds) between the image timestamp and the matched GPS fix |


The first six keys (`latitude`, `longitude`, `altitude`, `osm_url`, `source`, and `source_file`) are identical to those produced by `upload_geolocated_images.py`. 
The remaining fields document how the GPS coordinates were assigned. They provide a complete record of the matching process, making it possible to verify which GPS fix was selected for each image and how closely it matched the image acquisition time.

Currently tested:

- OM Digital / Olympus `.LOG` files containing NMEA `$GPRMC` and `$GPGGA` records.

The parser is written for NMEA-like text records, so other `.NMEA` or `.TXT` files may work if they contain compatible `$GPRMC` and `$GPGGA` lines, but this has not yet been systematically tested.



---


Future work includes:

- additional GPS logger format