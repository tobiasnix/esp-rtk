// SPDX-License-Identifier: AGPL-3.0-only
// #118 E4 (S15-7, S40-4): the published notes of /changelog.txt inline at the firmware row, from a minimal Markdown
// subset and never through innerHTML. Subset: "# " title before the first release (dropped), "## V<x.y.z> – <date>"
// releases, "### " sections inside a release, "- " items with two-space continuation lines, paragraphs (hard wraps
// joined); anything else stays text. Every bound is checked at every append; whatever exceeds one is dropped and the
// result says so (truncated). A discarded section takes its items with it.
const CHANGELOG_LIMITS={input:65536,releases:64,sections:32,blocks:2000,chars:4000,title:200};
function changelogBlocks(source){
  const text=String(source),L=CHANGELOG_LIMITS,releases=[],intro=[];let release=null,section=null,block=null,drop=false,count=0,truncated=text.length>L.input;
  const cut=(value,size)=>{if(value.length>size)truncated=true;return value.slice(0,size);},
    push=kind=>line=>{if(count>=L.blocks){truncated=true;block=null;return;}block={kind,text:cut(line,L.chars)};(section||release||{blocks:intro}).blocks.push(block);count++;},
    item=push("item"),para=push("text");
  for(const raw of text.slice(0,L.input).replace(/\r\n?/g,"\n").split("\n")){const line=raw.trimEnd();let match;
    if((match=/^## V(\d+\.\d+\.\d+) – (\d{4}-\d{2}-\d{2})$/.exec(line))){if(releases.length>=L.releases){truncated=true;break;}releases.push(release={version:match[1],date:match[2],blocks:[],sections:[]});section=block=null;drop=false;continue;}
    if(!release&&/^# /.test(line)){block=null;continue;}
    if(release&&(match=/^### (.+)$/.exec(line))){block=null;drop=release.sections.length>=L.sections;if(drop){truncated=true;continue;}release.sections.push(section={title:cut(match[1],L.title),blocks:[]});continue;}
    if(!line.trim()){block=null;continue;}
    if(drop){truncated=true;continue;}
    if((match=/^- (.*)$/.exec(line)))item(match[1]);
    else if(block&&(block.kind==="text"||/^  \S/.test(line))){const room=L.chars-block.text.length-1,more=line.trim();if(room<more.length)truncated=true;if(room>0)block.text+=" "+more.slice(0,room);}
    else para(line.trim());
  }
  if(!releases.length)throw new Error("public_changelog_invalid");
  return {intro,releases,truncated};
}
// Inline: code spans and **bold** as elements, [text](url) as its text only (no link leaves the device page); the
// document's own words are text nodes, never dictionary lookups.
function changelogInline(value){
  const parts=[],pattern=/\x60([^\x60]+)\x60|\*\*([^*]+)\*\*|\[([^\]]+)\]\([^)]*\)/g,put=part=>parts.push(document.createTextNode(part));let at=0,match;
  while((match=pattern.exec(value))){if(match.index>at)put(value.slice(at,match.index));if(match[3]!=null)put(match[3]);else parts.push(h(match[1]!=null?"code":"strong",{textRaw:match[1]??match[2]}));at=pattern.lastIndex;}
  if(at<value.length)put(value.slice(at));return parts;
}
function changelogBlockNodes(blocks){const nodes=[];let list=null;for(const block of blocks)if(block.kind==="item"){if(!list)nodes.push(list=h("ul"));list.append(h("li",{},...changelogInline(block.text)));}else{list=null;nodes.push(h("p",{},...changelogInline(block.text)));}return nodes;}
function changelogRelease(release,open,signal){
  const date=new Date(release.date+"T12:00:00Z");
  return ui.disclosure({title:tr("changelog.published","Published V{version} · {date}",{version:release.version,date:globalThis.RtkI18n?RtkI18n.formatDate(date):release.date}),open,signal,content:[...changelogBlockNodes(release.blocks),...release.sections.map(section=>ui.disclosure({title:section.title,sub:tr("changelog.points","{n} points",{n:String(section.blocks.filter(block=>block.kind==="item").length)}),signal,content:changelogBlockNodes(section.blocks)}))]});
}
// The firmware row's disclosure (P32): nothing loads with the page; the notes load once per page instance when it opens,
// a failure (also a time-out) offers the read again, and neither a retry nor an answer after the end of the page writes. An
// oversized answer is buffered whole by api.text, then cut by changelogBlocks (truncated). node.reveal() opens it.
function changelogDisclosure(page){
  const signal=page.signal,version=(page.status.system||{}).version||"",slot=h("div",{class:"changelog-notes"}),ended=()=>signal.aborted||!slot.isConnected;let loading=null;
  const load=()=>ended()?null:loading||(loading=(async()=>{replace(slot,h("p",{role:"status",textRaw:tr("changelog.loading","Loading published release notes…")}));
    try{const parsed=changelogBlocks(await api.text("/changelog.txt?v="+encodeURIComponent(document.body.dataset.assetVersion||""),{signal}));if(ended())return;
      replace(slot,...(parsed.truncated?[notice(tr("changelog.truncated","Part of the notes is too long to show here."),"warn")]:[]),...(/-rc\d*\b/i.test(version)?[ui.callout("info",tr("changelog.candidate_short","{version} is a release candidate. The notes below belong to the last publication.",{version}),{signal})]:[]),...parsed.releases.map((release,index)=>changelogRelease(release,index===0,signal)));}
    catch(error){loading=null;if(ended())return;replace(slot,blockNotice("changelog-unavailable",tr("changelog.unavailable","Could not load this information from the device."),load));}})());
  const node=ui.disclosure({title:tr("changelog.title","Changes"),content:slot,signal,onToggle:open=>{if(open)load();}});node.dataset.changelog="";node.reveal=()=>{node.update({open:true});load();};return node;
}
