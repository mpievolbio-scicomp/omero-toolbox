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

The scripts share a common configuration file:

```
config.yaml
```

Typical configuration includes:

- OMERO server connection
- user credentials
- destination Dataset
- image directory
- annotation namespace
- output directory (for generated map pages)

---

## Usage


---


Future work includes:

- additional GPS logger formats
