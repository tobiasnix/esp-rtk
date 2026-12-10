// SPDX-License-Identifier: AGPL-3.0-only
const fs=require("fs"),assert=require("assert");
const hook=`
globalThis.__projectsTest={render:tracking=>renderLibrary(tracking,null),archive:tracking=>renderArchive(tracking,null),signature:trackingSignature,
 tracking:()=>store.state.tracking,live:()=>store.state.live,view:()=>projectLibraryView,restore:restoreSurvey,compact:compactSurvey,
 storage:()=>storageOperation(),blocked:()=>storageOperationBlocked(),
 counts:()=>({listeners:store.listeners.size,owner:storageListeners.size,ticks:globalThis.__firstStartTicks||0})};
`;
function withProjectsFixture(mock){
  const original=mock.fixture;
  mock.fixture=route=>{
    if(new URL(route.request().url()).pathname!=="/app.js")return original(route);
    const source=fs.readFileSync("app.js","utf8"),body=source.replace(/\}\)\(\);\n$/,hook+"})();\n");
    assert.notEqual(body,source,"project test hooks inserted only into mocked asset");
    return route.fulfill({contentType:"application/javascript",body});
  };return mock;
}
function archives(mock){
  mock.tracking.archives=[0,1,2].map(index=>({id:"archive-"+index,project_id:"saved-"+index,name:"Synthetic archive "+index,point_count:3,line_count:1,schema_version:5,archived_at:1793550000,size_bytes:index*1024,sha256:"synthetic-"+index}));
}
module.exports={withProjectsFixture,archives};
