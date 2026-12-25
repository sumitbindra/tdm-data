# tdm-data

Copies of public data from U.S. federal agencies, kept in one place so that
software that builds travel-model regions can fetch them dependably: files of
the Census Bureau, and trip data and traffic counts of the Federal Highway
Administration.

The files are attached to the release
[`acs2022`](https://github.com/sumitbindra/tdm-data/releases/tag/acs2022). Only
the small tables made here are also in the git tree (`tables/`). Two lists say
what the release holds:

- [`MANIFEST.csv`](MANIFEST.csv): the files copied as published, and the
  tables, each with its size, its SHA-256 checksum, the address it was copied
  from and the date.
- [`MANIFEST.counts.csv`](MANIFEST.counts.csv): the traffic counts files, as
  the run that attached them made them.

## What is here

From the Census Bureau, for each of the 50 states and the District of Columbia:

| Files | Published by the Census Bureau as | Data year |
|---|---|---|
| Block-group boundaries | TIGER/Line shapefiles | 2023 |
| Survey-area (PUMA) boundaries, for the 2020 and the 2010 areas | TIGER/Line shapefiles | 2023 and 2021 |
| A sample of households and of people | American Community Survey 5-year Public Use Microdata Sample | 2022 (2018 to 2022) |
| Jobs by block, and the lookup of blocks | LEHD Origin-Destination Employment Statistics (LODES 8), workplace file, all jobs | 2022 (Michigan: 2021) |
| Two tables of block-group figures | made here from the Census Data API: the 2020 Census (DHC) and the American Community Survey 5-year | 2020 and 2022 |
| A table of the households in each census block | made here from the Census Data API: the 2020 Census (DHC) | 2020 |

From the Census Bureau, for the whole country:

| Files | Published by the Census Bureau as | Data year |
|---|---|---|
| Workers by the county they live in and the county they work in | Residence County to Workplace County Commuting Flows, American Community Survey 5-year | 2016 to 2020 |
| County boundaries | Cartographic boundary file, 1:500,000 | 2023 |

From the Federal Highway Administration, for the whole country:

| Files | Published by the Federal Highway Administration as | Data year |
|---|---|---|
| Trips between 583 zones in a year, by people and by trucks, each with its dictionary | NextGen NHTS origin-destination data | 2022 |
| The boundaries of those zones | NextGen NHTS origin-destination zones | 2022 |
| Traffic counts on road sections, one file a state | made here from the query service of the Highway Performance Monitoring System (HPMS) | 2024 |

514 listed files, 4.33 GB, and the traffic counts: one file for each of the 50
states, the District of Columbia and Puerto Rico, 0.97 GB together, holding
10,680,545 counted road sections.

## Names

A file's name is the address it was published at, with every `/` written `__`.
The file published at

    https://www2.census.gov/geo/tiger/TIGER2023/BG/tl_2023_08_bg.zip

is here as

    https://github.com/sumitbindra/tdm-data/releases/download/acs2022/www2.census.gov__geo__tiger__TIGER2023__BG__tl_2023_08_bg.zip

The files copied from their publishers are byte for byte as published.

## The tables made here

`api.census.gov__data__2020__dec__dhc__blockgroups__<state>.csv.gz` and
`api.census.gov__data__2022__acs__acs5__blockgroups__<state>.csv.gz` hold one
row for every block group of a state (`<state>` is the state's two-digit
number). `GEOID` is the block group's code. Every other column is one count,
under the Census Bureau's own code for it, as the Data API returned it (a count
the API left empty is written 0). Nothing is recalculated.

`api.census.gov__data__2020__dec__dhc__blocks__<state>.csv.gz` holds one row
for every census block of a state: 8,132,968 blocks in all. `GEOID` is the
block's 15-digit code, and `H3_002N` the households in it (occupied housing
units) in the 2020 Census, as the Data API returned it. In every state the
blocks of a block group add up to that block group's `H3_002N` in the table
above.

## The traffic counts made here

`services.arcgis.com__xOi1kZaI0eWDREZv__arcgis__rest__services__HPMS_National_Current__FeatureServer__0__states__<state>.parquet`
holds one row for every road section of a state that has a daily traffic
count, as the U.S. Department of Transportation's HPMS service gave it on the
day the file was made. The columns keep the service's own names, in small
letters:

| Columns | What they are |
|---|---|
| `data_year`, `state_id`, `county_id` | the year the state reported for, and the state's and county's numbers |
| `route_id`, `begin_point`, `end_point` | the state's own route, and the section's mileposts on it |
| `f_system`, `facility_type`, `nhs`, `urban_id` | the kind of road |
| `routenumber`, `routename`, `routesigning`, `routequalifier` | the route as it is signed |
| `through_lanes`, `speed_limit`, `access_control` | lanes, speed limit and access |
| `aadt`, `aadt_vd` | vehicles a day, averaged over the year, and the date of that count |
| `aadt_single_unit`, `aadt_combination` | single-unit trucks and combination trucks a day |
| `k_factor`, `dir_factor` | the design hour's traffic as a percentage of the day's, and the percentage of that hour's traffic in the busier direction |
| `geometry` | the section's line, in longitude and latitude |

The files are GeoParquet. A section without a daily count is left out. Nothing
is recalculated; coordinates are kept to six decimal places.

`…__states__index.json` gives each state's file, rows and extent (west, south,
east, north), so that a reader can tell which states' files a place needs, and
says when the files were made and when the service's data last changed. A copy
of it is kept here beside the lists.

`counts.py` makes these files. It asks the service for every counted section
in stretches of the service's own row numbers, which is the one way the
service answers quickly and for every state, and checks that it wrote as many
sections as the service says it has. These files cannot be checked against a
publisher's file, so `MANIFEST.counts.csv` lists them as the run made them.

## How the release is made

The workflow "Publish the copy" does it: Actions tab, Publish the copy, Run
workflow. It can be run again at any time.

1. `publish.py` fetches every file listed in `MANIFEST.csv` from the address
   it is published at, takes the tables from `tables/`, checks each file
   against its listed size and checksum, and attaches the files to the
   release. Nothing is attached unless every file passes. A file the release
   already holds as listed is neither fetched nor attached again.
2. `counts.py` makes the traffic counts files and attaches them, unless the
   release already holds them. Tick "Make the traffic counts again" to renew
   them. It takes about an hour.

To check the listed files yourself without attaching anything, run
`python publish.py --no-upload`. It needs Python 3.9 or later and nothing else.
`python counts.py --no-upload` makes the counts files only; it needs `pyarrow`.

## Gaps

- Alaska has no jobs file: the Census Bureau publishes none for Alaska for
  2017 to 2022.
- Puerto Rico has traffic counts and none of the Census files. The island
  territories are not included.
- The trip data's zones are whole metropolitan areas and the rest of each
  state, not counties.
- A traffic count is as the state reported it. Many are older than the data
  year (`aadt_vd` says of when), and truck counts are missing on many smaller
  roads.

## Source

Everything here comes from U.S. federal agencies: the Census Bureau, and the
Federal Highway Administration of the Department of Transportation. Cite them
as the source; their terms apply. This product uses the Census Bureau Data API
but is not endorsed or certified by the Census Bureau.

The Census files of the states were copied on 22 December 2026; the trip data,
the commuting table and the county boundaries on 23 December 2026. The traffic counts were made on 23 December 2026, from data the service
last changed on 3 November 2026.
