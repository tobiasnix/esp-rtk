# SPDX-License-Identifier: AGPL-3.0-only
"""Independent projected-CRS/ring contracts; synthetic coordinates, no device."""
import math
import json
import unittest
from urllib.parse import urlencode

from stakeout_ui_fixtures import fixture, run_import, validate
from stakeout_confirm_fixtures import ReopenFixture


class TestProjectedStakeout(unittest.TestCase):
    def test_all_twelve_inverse_grids_against_independent_proj(self):
        oracle = fixture("stakeout_projection_oracle.json")
        self.assertEqual([r["epsg"] for r in oracle["systems"]], [3763, *range(25828, 25839)])
        self.assertFalse(oracle["network"])
        out = run_import("""
const oracle=JSON.parse(fs.readFileSync('tests/fixtures/stakeout_projection_oracle.json','utf8'));
out.systems=oracle.systems.map(s=>{const p=stakeoutProjection(s.epsg);return {code:s.epsg,bounds:p.bounds,values:s.vectors.map(v=>p.inverse(v[0],v[1]))};});
out.origin=stakeoutProjection(3763).inverse(0,0);
""")
        largest = 0
        for expected, actual in zip(oracle["systems"], out["systems"]):
            self.assertEqual(expected["epsg"], actual["code"])
            self.assertEqual(expected["bounds"], actual["bounds"])
            self.assertEqual(oracle["grid_steps"], 5)
            self.assertEqual(len(actual["values"]), 35)
            for vector, position in zip(expected["vectors"], actual["values"]):
                self.assertIsNotNone(position, expected["epsg"])
                dx = (position[0] - vector[2]) * math.cos(math.radians(vector[3]))
                dy = position[1] - vector[3]
                # Conservative ellipsoidal metres/degree bound; tolerance precedes e8 rounding.
                largest = max(largest, math.hypot(dx, dy) * 112000)
        self.assertLess(largest, 0.0001)
        self.assertAlmostEqual(out["origin"][0], oracle["dgt_origin"][3], places=12)
        self.assertAlmostEqual(out["origin"][1], oracle["dgt_origin"][4], places=12)

    def test_public_oracle_retains_corners_edges_interior_and_near_boundaries(self):
        for system in fixture("stakeout_projection_oracle.json")["systems"]:
            west, south, east, north = system["bounds"]
            points = [(row[2], row[3]) for row in system["vectors"]]
            expected = [(round(west + (east - west) * x / 4, 12),
                         round(south + (north - south) * y / 4, 12))
                        for x in range(5) for y in range(5)]
            expected += [(round(west + (east - west) * x / 4, 12), round(lat, 12))
                         for x in range(5) for lat in (south + .001, north - .001)]
            self.assertEqual(points, expected)
            probes = system["probe_indices"]
            self.assertEqual(set(probes), {"center", "west", "east", "south", "north"})
            self.assertEqual(points[probes["west"]][0], west)
            self.assertEqual(points[probes["east"]][0], east)
            self.assertEqual(points[probes["south"]][1], south)
            self.assertEqual(points[probes["north"]][1], north)
            self.assertEqual(points[probes["center"]],
                             (round((west + east) / 2, 12), round((south + north) / 2, 12)))

    def test_bounds_axes_and_nonfinite_refuse_without_clamping(self):
        out = run_import("""
const oracle=JSON.parse(fs.readFileSync('tests/fixtures/stakeout_projection_oracle.json','utf8'));
out.bad=[];out.near=[];out.axes=[];
for(const system of oracle.systems){const p=stakeoutProjection(system.epsg),v=system.vectors[system.probe_indices.center];
 out.bad.push([p.inverse(NaN,v[1]),p.inverse(v[0],Infinity),p.inverse(1e20,0),p.inverse(0,-2e7)]);
 out.axes.push(p.inverse(v[1],v[0]));
 const at=key=>system.vectors[system.probe_indices[key]],west=at("west"),east=at("east"),south=at("south"),north=at("north");
 out.near.push([p.inverse(west[0]-100,west[1]),p.inverse(east[0]+100,east[1]),p.inverse(south[0],south[1]-100),p.inverse(north[0],north[1]+100)]);
}
out.unknown=[3857,31467,25827,25839,4326].map(stakeoutProjection);
""")
        self.assertTrue(all(value is None for rows in (out["bad"], out["near"]) for row in rows for value in row))
        self.assertEqual(out["unknown"], [None] * 5)
        # Swapped PT values can still be valid. Never guess: preserve declared E/N.
        self.assertIsNotNone(out["axes"][0])
        self.assertEqual(out["axes"][1:], [None] * 11)

    def test_crs_aliases_frames_height_and_rounding_validate_on_backend(self):
        out = run_import("""
const oracle=JSON.parse(fs.readFileSync('tests/fixtures/stakeout_projection_oracle.json','utf8'));
out.packages=[];out.positions=[];
for(const system of oracle.systems)for(const prefix of ['EPSG:','urn:ogc:def:crs:EPSG::']){
 const v=system.vectors[system.probe_indices.center],data={type:'Point',crs:{type:'name',properties:{name:prefix+system.epsg}},coordinates:[v[0],v[1],123.456],reference_frame_epoch:'2010.0'},text=JSON.stringify(data),p=normalizeGeoJson(text,{size:text.length,name:'Synthetic projection.geojson'});
 out.packages.push(buildImportPackage(p,stakeoutDefaultSelection(p),'PROJECT_ID',2000));out.positions.push(p.parts[0].positions[0]);
}
out.round=[.000000005,-.000000005,1.234567895,-1.234567895].map(e8FromDegrees);
""")
        oracle = fixture("stakeout_projection_oracle.json")
        for i, package in enumerate(out["packages"]):
            doc = validate(package)
            self.assertEqual(doc["reference_frame"], "ETRS89")
            self.assertEqual(doc["reference_frame_epoch"], "2010.0")
            target = doc["targets"][0]
            self.assertEqual(target["alt_import"], 123456)
            system = oracle["systems"][i // 2]
            expected = system["vectors"][system["probe_indices"]["center"]]
            self.assertLessEqual(abs(target["lat_e8"] / 1e8 - expected[3]), 5.01e-9)
            self.assertLessEqual(abs(target["lon_e8"] / 1e8 - expected[2]), 5.01e-9)
        self.assertEqual(out["round"], [1, 0, 123456790, -123456790])

    def test_metadata_conflict_unknown_and_unsupported_crs(self):
        out = run_import("""
const normalize=data=>normalizeGeoJson(JSON.stringify(data),{name:'Synthetic.geojson',size:500});
const base={type:'Point',coordinates:[0,0],crs:{type:'name',properties:{name:'EPSG:3763'}}};
out.bad=['WGS84','unknown','mixed','x'.repeat(41),'ETRS89\\n',17].map(reference_frame=>normalize({...base,reference_frame}).blocked);
out.epoch=normalize({...base,reference_frame_epoch:'x'.repeat(17)}).blocked;
out.unsupported=['EPSG:3857','EPSG:25827','EPSG:25839','urn:ogc:def:crs:EPSG::31467'].map(name=>normalize({...base,crs:{properties:{name}}}).blocked);
const geographic={type:'Point',coordinates:[10,51]};out.unknown=normalize(geographic);out.orphan=normalize({...geographic,reference_frame_epoch:'2010'}).blocked;
out.explicit=normalize({...geographic,reference_frame:'  ETRS89  ',reference_frame_epoch:'2010'});
out.height=[-20000,100000,-20001,100001,null].map(height=>normalize({...base,coordinates:[0,0,height]}).blocked);
""")
        self.assertTrue(all(x["code"] == "invalid_frame" for x in out["bad"]))
        self.assertEqual(out["epoch"]["code"], "invalid_frame")
        self.assertTrue(all(x["code"] == "crs_not_wgs84" for x in out["unsupported"]))
        self.assertIsNone(out["unknown"]["reference_frame"])
        self.assertIsNone(out["unknown"]["reference_frame_epoch"])
        self.assertEqual(out["orphan"]["code"], "invalid_frame")
        self.assertEqual(out["explicit"]["reference_frame"], "ETRS89")
        self.assertEqual(out["height"][:2], [None, None])
        self.assertTrue(all(x is not None for x in out["height"][2:]))

    def test_polygons_keep_every_hole_and_closure_but_not_closing_targets(self):
        out = run_import("""
const ring=(x,y)=>[[x,y,9],[x+.001,y,9],[x+.001,y+.001,9],[x,y,9]],a=ring(10,51),hole=ring(10.0001,51.0001),b=ring(11,52);
const data={type:'MultiPolygon',coordinates:[[a,hole],[b,a,hole]],reference_frame:'ETRS89'},text=JSON.stringify(data),p=normalizeGeoJson(text,{name:'Synthetic rings.geojson',size:text.length});
out.parts=p.parts;out.pkg=buildImportPackage(p,stakeoutDefaultSelection(p),'PROJECT_ID',2000);
const repeated=[a[0],a[1],a[0],a[2],a[0]];const q=normalizeGeoJson(JSON.stringify({type:'Polygon',coordinates:[repeated]}),{size:100});out.repeated=buildImportPackage(q,stakeoutDefaultSelection(q),'PROJECT_ID',2000);
out.invalid=[[],[a.slice(0,3)],[[...a.slice(0,3),[10,51.1]]],[a,null]].map(coordinates=>normalizeGeoJson(JSON.stringify({type:'Polygon',coordinates}),{size:100}));
const projected={type:'Polygon',crs:{properties:{name:'EPSG:3763'}},coordinates:[[[0,0,4],[100,0,4],[100,100,4],[0,0,4]],[[10,10],[20,10],[20,20],[10,10]]]};const r=normalizeGeoJson(JSON.stringify(projected),{size:300});out.projected=buildImportPackage(r,stakeoutDefaultSelection(r),'PROJECT_ID',2000);
""")
        self.assertEqual(len(out["parts"]), 5)
        self.assertEqual([p["geometry_index"] for p in out["parts"]], list(range(5)))
        doc = validate(out["pkg"])
        self.assertEqual(len(doc["targets"]), 15)
        self.assertEqual([p["coords_total"] for p in doc["parts"]], [4] * 5)
        self.assertTrue(all(p["coords_e8"][0] == p["coords_e8"][-1] for p in doc["parts"]))
        self.assertTrue(all(t["seq"] <= 3 for t in doc["targets"]))
        self.assertEqual(len(validate(out["repeated"])["targets"]), 4)
        self.assertTrue(all(p["blocked"]["code"] == "invalid_ring" and p["parts"] == [] for p in out["invalid"]))
        self.assertEqual(len(validate(out["projected"])["targets"]), 6)

    def test_shared_limits_generator_cancellation_and_closed_thinning(self):
        out = run_import("""
const normalize=d=>normalizeGeoJson(JSON.stringify(d),{size:4000000}),ring=[[10,51],[10.001,51],[10.001,51.001],[10,51]];
out.parts=normalize({type:'MultiPolygon',coordinates:[Array(5001).fill(ring)]});
out.positions=normalize({type:'LineString',coordinates:Array(100001).fill([10,51])});
out.shared=normalize({type:'MultiPolygon',coordinates:[Array(4999).fill(ring),[Array(80005).fill([10,51])]]});
const text=JSON.stringify({type:'LineString',coordinates:Array.from({length:2000},(_,i)=>[10+i/1e6,51])}),iterator=stakeoutNormalization(text,{size:text.length});let steps=0;while(!iterator.next().done)steps++;out.steps=steps;
const cancelled=stakeoutNormalization(text,{size:text.length});out.first=cancelled.next().done;cancelled.return();out.cancelled=cancelled.next().done;
const long=Array.from({length:1000},(_,i)=>[10+Math.cos(i/1000*2*Math.PI)*.001,51+Math.sin(i/1000*2*Math.PI)*.001]);long.push(long[0]);const p=normalize({type:'Polygon',coordinates:[long]});out.pkg=buildImportPackage(p,new Set(['0:1','0:999','0:1000']),'PROJECT_ID',4);
""")
        for key in ("parts", "positions", "shared"):
            self.assertEqual(out[key]["blocked"]["code"], "import_work_limit")
            self.assertEqual(out[key]["parts"], [])
        self.assertGreaterEqual(out["steps"], 7)
        self.assertFalse(out["first"])
        self.assertTrue(out["cancelled"])
        doc = validate(out["pkg"])
        self.assertEqual([t["seq"] for t in doc["targets"]], [2, 1000])
        self.assertEqual(len(doc["parts"][0]["coords_e8"]), 4)
        self.assertEqual(doc["parts"][0]["coords_e8"][0], doc["parts"][0]["coords_e8"][-1])


class TestProjectedExportRoundtrip(ReopenFixture, unittest.TestCase):
    def test_actual_filtered_export_preserves_frame_epoch_and_e8_without_observation_inference(self):
        original = run_import("""
const data={type:'LineString',coordinates:[[0,0,123.456],[100,100]],crs:{properties:{name:'EPSG:3763'}},reference_frame_epoch:'2010.0'},text=JSON.stringify(data),p=normalizeGeoJson(text,{size:text.length,name:'Synthetic roundtrip.geojson'});
out.pkg=buildImportPackage(p,stakeoutDefaultSelection(p),'PROJECT_ID',2000);
""")["pkg"]
        original["project_id"] = self.pid
        status, imported = self.import_(original)
        self.assertEqual(status, 200, imported)
        status, _headers, payload = self.call(
            "GET", "/api/stakeout/export?" + urlencode({"set_id": imported["set_id"]}))
        self.assertEqual(status, 200)
        out = run_import("""
const text=%s,p=normalizeGeoJson(text,{size:Buffer.byteLength(text),name:'Synthetic export.geojson'});
out.blocked=p.blocked;out.pkg=buildImportPackage(p,stakeoutDefaultSelection(p),'PROJECT_ID',2000);
const data=JSON.parse(text),check=d=>normalizeGeoJson(JSON.stringify(d),{size:1000}).blocked;
out.mixed=check({...data,stakeout_sets:[...data.stakeout_sets,{...data.stakeout_sets[0],reference_frame:'Other'}]});
out.top=check({...data,reference_frame:'Other'});
data.features[0].properties.observation={reference_frame:'Independent measured frame'};out.observation=check(data);
data.features[0].properties.reference_frame='Other';out.inconsistent=check(data);
for(const row of [...data.stakeout_sets,...data.features.map(f=>f.properties)]){delete row.reference_frame;delete row.reference_frame_epoch;}
const legacy=normalizeGeoJson(JSON.stringify(data),{size:1000});out.legacy=[legacy.blocked,legacy.reference_frame,legacy.reference_frame_epoch];
""" % json.dumps(payload.decode()))
        self.assertIsNone(out["blocked"])
        doc = validate(out["pkg"])
        self.assertEqual((doc["reference_frame"], doc["reference_frame_epoch"]), ("ETRS89", "2010.0"))
        fields = ("lon_e8", "lat_e8", "alt_import")
        self.assertEqual([[row[k] for k in fields] for row in original["targets"]],
                         [[row[k] for k in fields] for row in doc["targets"]])
        for key in ("mixed", "top", "inconsistent"):
            self.assertEqual(out[key]["code"], "invalid_frame")
        self.assertIsNone(out["observation"])
        self.assertEqual(out["legacy"], [None, None, None])


if __name__ == "__main__":
    unittest.main()
