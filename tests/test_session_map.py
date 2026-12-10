# SPDX-License-Identifier: AGPL-3.0-only
"""The session buffer follows actual capture identity, never a moving rover fix."""
import json
import os
import shutil
import subprocess
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODE = shutil.which("node")


@unittest.skipUnless(NODE, "Node required")
class TestSessionMap(unittest.TestCase):
    def test_finish_and_asset_undo_keep_history_and_late_projects_cannot_return(self):
        with open(os.path.join(ROOT, "src", "53-session-map.js"), encoding="utf-8") as handle:
            source = handle.read().split("const sessionSurvey=sessionSurveyBuffer();")[0]
        script = "const fixLonLat=()=>null;\n" + source + r'''
const assert=require("assert"),b=sessionSurveyBuffer();
const asset=n=>({kind:"asset",feature_id:"a"+n,record_order:n,inventory_epoch:"e1",coordinate:[n,n,n]});
const vertex=n=>({kind:"vertex",line_id:"l1",index:n-1,record_order:n,inventory_epoch:"e1",coordinate:[n,n,n]});
const packet=(revision,candidate,extra={})=>({revision,system:{boot_id:"b1"},
 active_project:{id:"p1",point_count:1,line_count:1},active_line:null,undo_candidate:candidate,...extra});
b.observe(packet(1,asset(1)));
for(let n=2;n<=3;n++)b.observe(packet(n,vertex(n),{active_line:{id:"l1",vertex_count:n-1}}));
b.observe(packet(4,asset(1)));
assert.deepStrictEqual(b.view().entries.map(e=>e.order),[1,2,3],"finishing reveals an older undo candidate, retaining finished vertices");
b.observe(packet(5,asset(5),{active_project:{id:"p1",point_count:2,line_count:1}}));
b.observe(packet(6,asset(1)));
assert.deepStrictEqual(b.view().entries.map(e=>e.order),[1,2,3],"undoing a later asset retains finished vertices newer than the candidate");
b.observe(packet(7,asset(7),{active_project:{id:"p2",point_count:1,line_count:1},active_line:{id:"l2",vertex_count:0}}));
b.observe(packet(6,asset(1)));
assert.deepStrictEqual(b.view().entries.map(e=>e.order),[7],"late old-project packet cannot replace the new project");
assert.strictEqual(b.view().activeLine,"l2","rendering keeps the accepted active line too");
b.observe(packet(1,{...asset(1),inventory_epoch:"e2"}));
assert.deepStrictEqual(b.view().entries.map(e=>e.order),[1],"a restored inventory accepts a lower revision");
b.observe(packet(6,asset(6)));
assert.deepStrictEqual(b.view().entries.map(e=>e.order),[1],"late pre-restore epoch cannot restore old captures");
b.observe(packet(0,{...asset(0),inventory_epoch:"e3"},{system:{boot_id:"b2"}}));
assert.deepStrictEqual(b.view().entries.map(e=>e.order),[0],"a reboot accepts a lower revision");
b.observe(packet(1,{...asset(1),inventory_epoch:"e2"}));
assert.deepStrictEqual(b.view().entries.map(e=>e.order),[0],"late previous boot cannot restore old captures");
const oldStore=packet(3,{...asset(3),inventory_epoch:"e3"},{system:{boot_id:"b2"}});
b.observe(oldStore);b.resetConnection();b.observe(oldStore);
assert.strictEqual(b.view().entries.length,0,"route-only store patches cannot reuse the previous connection snapshot");
b.observe(packet(6,asset(6)));
assert.deepStrictEqual(b.view().entries.map(e=>e.order),[6],"reconnecting to original receiver A after B is allowed");
b.resetConnection();b.observe(packet(1,{...asset(1),inventory_epoch:"e3"},{system:{boot_id:"b2"}}));
assert.deepStrictEqual(b.view().entries.map(e=>e.order),[1],"reconnecting to receiver B is allowed again");
console.log(JSON.stringify({ok:true}));
'''
        result = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {"ok": True})

    def test_bounded_capture_buffer_and_inventory_changes(self):
        with open(os.path.join(ROOT, "src", "53-session-map.js"), encoding="utf-8") as handle:
            source = handle.read().split("const sessionSurvey=sessionSurveyBuffer();")[0]
        script = "const fixLonLat=fix=>fix?[fix.lon_e8/1e8,fix.lat_e8/1e8]:null;\n" + source + r'''
const assert=require("assert"),b=sessionSurveyBuffer();
const packet=(n,extra={})=>({revision:n,system:{boot_id:"boot1"},active_project:{id:"p1",line_count:1,point_count:1},
 active_line:{id:"l1",vertex_count:n},current_fix:{lon_e8:1000+n,lat_e8:2000+n},
 undo_candidate:{kind:"vertex",line_id:"l1",index:n,record_order:n,inventory_epoch:"i1",coordinate:[10+n,20+n,30+n]},...extra});
for(let n=1;n<=150;n++)b.observe(packet(n));
assert.strictEqual(b.view().entries.length,128);
assert.deepStrictEqual(b.view().entries[0].coordinate,[33,43,53]);
const repeated=packet(150);b.observe(repeated);b.observe(repeated);
assert.strictEqual(b.view().entries.length,128);
assert.notDeepStrictEqual(b.view().entries.at(-1).coordinate,[1150,2150]);
b.observe(packet(151,{undo_candidate:{...packet(149).undo_candidate}}));
assert(b.view().entries.every(e=>e.order<=149),"undo removes discarded capture");
b.observe(packet(148));
assert.strictEqual(b.view().entries.at(-1).order,149,"late packet cannot undo a newer view");
b.observe(packet(152,{undo_candidate:{...packet(152).undo_candidate,coordinate:[1.5,2,3]}}));
assert(b.view().entries.every(e=>e.order!==152),"nonexact coordinate rejected");
b.observe(packet(153,{active_project:{id:"p2",line_count:0,point_count:0},undo_candidate:null}));
assert.strictEqual(b.view().entries.length,0);
b.observe(packet(154,{undo_candidate:{...packet(154).undo_candidate,inventory_epoch:"i2"}}));
assert.strictEqual(b.view().entries.length,1);
b.observe(packet(155,{system:{boot_id:"boot2"}}));
assert.strictEqual(b.view().entries.length,1,"device reboot starts fresh");
b.observe(packet(156,{system:{boot_id:"boot2"},active_line:null,undo_candidate:null}));
assert.strictEqual(b.view().entries.length,1,"finished line remains in session history");
b.observe(packet(157,{system:{boot_id:"boot2"},active_project:null,active_line:null,undo_candidate:null}));
assert.strictEqual(b.view().entries.length,0);
assert.strictEqual(sessionSurveyBuffer().view().entries.length,0,"new page starts empty");
const paused=sessionSurveyBuffer();
for(let n=1;n<=3;n++)paused.observe(packet(n));
paused.observe({...packet(3),revision:4,active_line:{id:"l1",vertex_count:3,state:"paused"}});
assert.strictEqual(paused.view().entries.length,3,"pause retains the session trail");
paused.observe({...packet(3),revision:5,active_line:null,undo_candidate:null});
assert.strictEqual(paused.view().entries.length,3,"finishing retains received history");
paused.observe({...packet(3),revision:6,active_line:null,undo_candidate:null,active_project:{id:"p1",line_count:0,point_count:1}});
assert.strictEqual(paused.view().entries.length,0,"deleting finished line removes its stale history");
console.log(JSON.stringify({ok:true}));
'''
        result = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {"ok": True})


class TestSessionMapColumn(unittest.TestCase):
    """#112 A5: the session map is the field map column, always open, fed by live data only."""

    def source(self):
        with open(os.path.join(ROOT, "src", "53-session-map.js"), encoding="utf-8") as handle:
            return handle.read()

    def test_session_map_mounts_into_the_given_host_without_details(self):
        source = self.source()
        self.assertIn("function mountSessionMap(host,signal){", source)
        self.assertIn("host.append(card);", source)
        for gone in ('h("details"', "sessionMapOpen", "statusRefs.hero.after(", "card.open"):
            self.assertNotIn(gone, source)
        self.assertIn('"data-field-map":"session"', source)

    def test_session_map_never_requests_project_geometry(self):
        source = self.source()
        self.assertNotIn("api.json(", source)
        self.assertNotIn("fetch(", source)
