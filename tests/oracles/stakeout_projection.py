# SPDX-License-Identifier: AGPL-3.0-only
"""Regenerate synthetic #99 vectors with independent PROJ (host only, network off).

Run in the separate pyproj oracle environment, not firmware/runtime requirements.
No device/source/customer coordinates are read. The public fixture uses a 5x5
grid of EPSG area bounds and additional samples 0.001 degrees inside the north
and south edges, plus the official DGT PT-TM06 natural origin. Dense validation
grids may be generated in private evidence without publishing field-area points.
"""
import json
import math
from pathlib import Path


def pt_origin_rectifying_latitude():
    """Forward n6 at the fixed published natural origin; no runtime forward table."""
    f = 1 / 298.257222101
    n = f / (2 - f)
    e = math.sqrt(f * (2 - f))
    phi = math.radians(39 + 40 / 60 + 5.73 / 3600)
    chi = math.atan(math.sinh(math.asinh(math.tan(phi)) - e * math.atanh(e * math.sin(phi))))
    rows = [[1/2, -2/3, 5/16, 41/180, -127/288, 7891/37800],
            [13/48, -3/5, 557/1440, 281/630, -1983433/1935360],
            [61/240, -103/140, 15061/26880, 167603/181440],
            [49561/161280, -179/168, 6601661/7257600],
            [34729/80640, -3418889/1995840], [212378941/319334400]]
    alpha = [sum(v * n ** (i + j + 1) for j, v in enumerate(row))
             for i, row in enumerate(rows)]
    return chi + sum(v * math.sin(2 * (i + 1) * chi) for i, v in enumerate(alpha))


def oracle_document(steps=5):
    """Independent numeric oracle; default samples are the public fixture contract."""
    import pyproj
    from pyproj import CRS, Transformer, database, network

    network.set_network_enabled(False)
    systems = []
    for code in [3763, *range(25828, 25839)]:
        crs = CRS.from_epsg(code)
        west, south, east, north = crs.area_of_use.bounds
        forward = Transformer.from_crs(4258, code, always_xy=True)
        points = [(west + (east - west) * x / (steps - 1),
                   south + (north - south) * y / (steps - 1))
                  for x in range(steps) for y in range(steps)]
        # Include near-boundary latitude behavior as well as exact edges/corners.
        points += [(west + (east - west) * x / (steps - 1), lat)
                   for x in range(steps) for lat in (south + .001, north - .001)]
        rows = []
        for lon, lat in points:
            easting, northing = forward.transform(lon, lat, errcheck=True)
            # Sub-micrometre rounding makes the fixture stable and reviewable;
            # it remains far tighter than the unchanged 0.1 mm inverse tolerance.
            rows.append([round(easting, 6), round(northing, 6),
                         round(lon, 12), round(lat, 12)])
        middle = steps // 2
        systems.append({"epsg": code, "name": crs.name,
                        "bounds": list(crs.area_of_use.bounds), "operation": forward.description,
                        "probe_indices": {"center": middle * steps + middle,
                                          "west": middle, "east": (steps - 1) * steps + middle,
                                          "south": middle * steps, "north": middle * steps + steps - 1},
                        "vectors": rows})
    document = {"pyproj": pyproj.__version__, "proj": pyproj.proj_version_str,
                "epsg": database.get_database_metadata("EPSG.VERSION"),
                "epsg_date": database.get_database_metadata("EPSG.DATE"),
                "network": network.is_network_enabled(), "grid_steps": steps, "systems": systems,
                "pt_origin_xi0": pt_origin_rectifying_latitude(),
                "dgt_origin": [3763, 0, 0, -8.133108333333334, 39.668258333333334]}
    return document


def main():
    document = oracle_document()
    path = Path(__file__).resolve().parents[1] / "fixtures/stakeout_projection_oracle.json"
    path.write_text(json.dumps(document, separators=(",", ":")) + "\n")


if __name__ == "__main__":
    main()
