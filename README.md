# tdm-data

Copies of public files from the U.S. Census Bureau, kept in one place so that
software that builds travel-model regions can fetch them dependably.

The files are attached to the release
[`acs2022`](https://github.com/sumitbindra/tdm-data/releases/tag/acs2022). Only
the small tables made here are also in the git tree (`tables/`).
[`MANIFEST.csv`](MANIFEST.csv) lists every file with its size, its SHA-256
checksum, the address it was copied from and the date.

## What is here

For each of the 50 states and the District of Columbia:

| Files | Published by the Census Bureau as | Data year |
|---|---|---|
| Block-group boundaries | TIGER/Line shapefiles | 2023 |
| Survey-area (PUMA) boundaries, for the 2020 and the 2010 areas | TIGER/Line shapefiles | 2023 and 2021 |
| A sample of households and of people | American Community Survey 5-year Public Use Microdata Sample | 2022 (2018 to 2022) |
| Jobs by block, and the lookup of blocks | LEHD Origin-Destination Employment Statistics (LODES 8), workplace file, all jobs | 2022 (Michigan: 2021) |
| Two tables of block-group figures | made here from the Census Data API: the 2020 Census (DHC) and the American Community Survey 5-year | 2020 and 2022 |

458 files, 4.25 GB.

## Names

A file's name is the address it was published at, with every `/` written `__`.
The file published at

    https://www2.census.gov/geo/tiger/TIGER2023/BG/tl_2023_08_bg.zip

is here as

    https://github.com/sumitbindra/tdm-data/releases/download/acs2022/www2.census.gov__geo__tiger__TIGER2023__BG__tl_2023_08_bg.zip

The files copied from the Census Bureau are byte for byte as published.

## The tables made here

`api.census.gov__data__2020__dec__dhc__blockgroups__<state>.csv.gz` and
`api.census.gov__data__2022__acs__acs5__blockgroups__<state>.csv.gz` hold one
row for every block group of a state (`<state>` is the state's two-digit
number). `GEOID` is the block group's code. Every other column is one count,
under the Census Bureau's own code for it, as the Data API returned it (a count
the API left empty is written 0). Nothing is recalculated.

## How the release is made

`publish.py` fetches every file listed in `MANIFEST.csv` from the address the
Census Bureau publishes it at, takes the tables from `tables/`, checks each
file against its listed size and checksum, and attaches the files to the
release. Nothing is attached unless every file passes.

The workflow "Publish the copy" runs it: Actions tab, Publish the copy, Run
workflow. It can be run again at any time. A file the release already holds as
listed is left alone.

To check the files yourself without attaching anything, run
`python publish.py --no-upload`. It needs Python 3.9 or later and nothing else.

## Gaps

- Alaska has no jobs file: the Census Bureau publishes none for Alaska for
  2017 to 2022.
- Puerto Rico and the island territories are not included.

## Source

Everything here comes from the U.S. Census Bureau. Cite the Census Bureau as
the source; its terms apply. This product uses the Census Bureau Data API but
is not endorsed or certified by the Census Bureau.

Copied on 22 December 2026.
