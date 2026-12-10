# SPDX-License-Identifier: AGPL-3.0-only
"""Public WMS configuration, bounded requests and exact map inverse geometry."""
import unittest

from navigation_fixtures import run_app_node
from ui_fixtures import tr_stub
from stakeout_ui_fixtures import run_core, MAP_STUBS, MAP_PREFIXES

PREFIXES=("const IMAGERY_STORAGE=", "const DEFAULT_IMAGERY=", "function imageryPublicUrl(",
          "function imageryConfigProblem(", "function imageryConfigCopy(", "function imageryPreferences(",
          "function saveImageryPreference(", "function imageryPieces(", "function imageryWmsUrl(",
          "function imageryContains(")
STUBS=tr_stub(text=False)+"""
const location={hostname:'device.test'};
const saved=new Map(),localStorage={getItem:key=>saved.get(key)||null,setItem:(key,value)=>saved.set(key,value)};
"""


class TestImagery(unittest.TestCase):
    def node(self, body):
        out=run_app_node(PREFIXES,body,stubs=STUBS)
        self.assertEqual(out['failures'],[])
        return out

    def test_named_default_is_keyless_2016_with_explicit_open_credit(self):
        out=self.node("out.config=DEFAULT_IMAGERY;out.problem=imageryConfigProblem(DEFAULT_IMAGERY);")
        self.assertIsNone(out['problem'])
        self.assertIn('2016',out['config']['name'])
        self.assertIn('10 m',out['config']['name'])
        self.assertEqual(out['config']['license'],'https://creativecommons.org/licenses/by/4.0/')
        self.assertIn('https://cloudless.eox.at',out['config']['credit'])
        self.assertEqual(out['config']['url'],'https://tiles.maps.eox.at/map')

    def test_service_and_credit_urls_reject_schemes_credentials_and_device_proxy(self):
        out=self.node(r"""
const urls=['http://public.test/wms','javascript:alert(1)','data:image/png;base64,eA==',
'https://name:password@public.test/wms','https://public.test/wms?API_KEY=secret',
'https://public.test/wms?access_token=secret','https://public.test/wms?signature=secret',
'https://device.test/wms','https://localhost/wms','https://receiver.local/wms'];
out.invalid=urls.map(url=>Boolean(imageryConfigProblem({...DEFAULT_IMAGERY,url})));
out.invalidCredit=Boolean(imageryConfigProblem({...DEFAULT_IMAGERY,site:'javascript:alert(1)'}));
out.invalidLayer=Boolean(imageryConfigProblem({...DEFAULT_IMAGERY,layer:'a,b'}));
out.valid=imageryConfigProblem({...DEFAULT_IMAGERY,url:'https://open.test/wms?map=public.map'});
""")
        self.assertEqual(out['invalid'],[True]*10)
        self.assertTrue(out['invalidCredit'])
        self.assertTrue(out['invalidLayer'])
        self.assertIsNone(out['valid'])

    def test_wms_version_axes_and_size_cannot_be_overridden_in_base_url(self):
        out=self.node(r"""
const config={...DEFAULT_IMAGERY,url:'https://open.test/wms?request=Other&bbox=bad&WIDTH=99999&map=public.map'};
const piece=imageryPieces([10,40,11,41],99999,99999)[0],url=new URL(imageryWmsUrl(config,piece));
out.params=Object.fromEntries(url.searchParams);out.keys=[...url.searchParams.keys()];
""")
        params=out['params']
        self.assertEqual(params['VERSION'],'1.1.1')
        self.assertEqual(params['SRS'],'EPSG:4326')
        self.assertEqual(params['BBOX'],'10.0000000000,40.0000000000,11.0000000000,41.0000000000')
        self.assertEqual(params['REQUEST'],'GetMap')
        self.assertEqual(params['WIDTH'],'1024')
        self.assertEqual(params['HEIGHT'],'1024')
        self.assertEqual(params['map'],'public.map')
        self.assertNotIn('request',out['keys'])
        self.assertNotIn('bbox',out['keys'])

    def test_dateline_poles_and_invalid_extents_are_bounded(self):
        out=self.node(r"""
out.east=imageryPieces([179,80,181,91],700,700);
out.west=imageryPieces([-181,-91,-179,-80],700,700);
out.invalid=[[0,0,361,1],[0,91,1,92],[1,0,0,1],[0,0,1,0],[0,NaN,1,1],[0,0,Infinity,1]].map(box=>imageryPieces(box,700,700));
out.world=imageryPieces([-100,-90,260,90],1024,1024);
""")
        self.assertEqual([part['request'] for part in out['east']],[[179,80,180,90],[-180,80,-179,90]])
        self.assertEqual([part['request'] for part in out['west']],[[179,-90,180,-80],[-180,-90,-179,-80]])
        self.assertEqual(out['invalid'],[[]]*6)
        self.assertEqual(len(out['world']),2)
        for key in ('east','west','world'):
            for piece in out[key]:
                self.assertLessEqual(piece['width'],1024)
                self.assertLessEqual(piece['height'],1024)

    def test_device_preferences_are_bounded_and_store_only_public_source_fields(self):
        out=self.node(r"""
for(let i=0;i<20;i++)saveImageryPreference('receiver-'+i,{...DEFAULT_IMAGERY,access_payload:{secret:'must not persist'}},true);
out.rows=imageryPreferences();out.raw=localStorage.getItem(IMAGERY_STORAGE);
saveImageryPreference('receiver-19',DEFAULT_IMAGERY,false);out.first=imageryPreferences()[0];
""")
        self.assertEqual(len(out['rows']),8)
        self.assertNotIn('must not persist',out['raw'])
        self.assertNotIn('access_payload',out['raw'])
        self.assertEqual(out['first']['id'],'receiver-19')
        self.assertFalse(out['first']['enabled'])

    def test_existing_projector_inverse_is_exact_at_all_latitudes(self):
        out=run_core(r"""
out.errors=[];
for(const lon of[-179.999,0,179.999])for(const lat of[-89.9,-80,0,40,80,89.9]){
 const coordinate=[Math.round(lon*1e8),Math.round(lat*1e8),0];
 const svg=mapSvg({lines:[{id:'synthetic',name:'Synthetic',coordinates:[coordinate,[coordinate[0]+100,coordinate[1]+100,0]]}],points:[]},null,{});
 const xy=svg.project(coordinate),back=svg.unproject(xy);
 out.errors.push(Math.max(Math.abs(back[0]-coordinate[0]),Math.abs(back[1]-coordinate[1])));
}
""",stubs=MAP_STUBS,extra=MAP_PREFIXES)
        self.assertEqual(out['failures'],[])
        self.assertLess(max(out['errors']),0.0001)

    def test_csp_adds_only_image_https_permission(self):
        from support import web
        directives=dict(item.strip().split(' ',1) for item in web.CONTENT_SECURITY_POLICY.split(';'))
        self.assertEqual(directives['img-src'],"'self' data: https:")
        for name in ('script-src','style-src','connect-src','form-action'):
            self.assertEqual(directives[name],"'self'")
        self.assertEqual(directives['default-src'],"'none'")


if __name__=='__main__': unittest.main()
