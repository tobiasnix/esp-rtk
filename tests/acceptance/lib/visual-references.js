// SPDX-License-Identifier: AGPL-3.0-only
const fs=require("fs"),path=require("path"),crypto=require("crypto");
const digest=body=>crypto.createHash("sha256").update(body).digest("hex");

function writeUpdateReport(file,report){
  const body=JSON.stringify(report,null,2)+"\n";
  try{fs.writeFileSync(file,body);}catch(error){
    // If report storage itself fails, retain the complete failure record in the
    // CI log. No filesystem-only protocol can promise a report on a full disk.
    process.stderr.write("visual-update-report="+body);
    throw error;
  }
}

function publishReferences(pending,reportFile,report){
  const staged=[],touched=[];let committed=false;
  const proposedFiles=pending.map(({file,body})=>({file,sha256:digest(body)}));
  const state={...report,status:"intent",files:[],proposedFiles,failures:[...(report.failures||[])]};
  try{
    writeUpdateReport(reportFile,state);
    for(const {file,body} of pending){
      fs.mkdirSync(path.dirname(file),{recursive:true});
      const suffix=".visual-"+crypto.randomBytes(8).toString("hex"),stage=file+suffix+".stage",backup=file+suffix+".backup";
      const item={file,stage,backup,existed:fs.existsSync(file)};staged.push(item);
      fs.writeFileSync(stage,body);if(!fs.readFileSync(stage).equals(body))throw Error("Reference staging validation failed: "+file);
      if(item.existed){fs.copyFileSync(file,backup);if(!fs.readFileSync(backup).equals(fs.readFileSync(file)))throw Error("Reference backup validation failed: "+file);}
    }
    for(const item of staged){
      // Include the currently attempted file: a real I/O error can occur after
      // truncation or a partial write, unlike the injected pre-write failure.
      touched.push(item);fs.writeFileSync(item.file,fs.readFileSync(item.stage));
    }
    state.status="committed";state.files=proposedFiles;writeUpdateReport(reportFile,state);committed=true;
    return state;
  }catch(error){
    const rollbackErrors=[];
    for(const item of touched.reverse())try{
      if(item.existed)fs.renameSync(item.backup,item.file);else if(fs.existsSync(item.file))fs.unlinkSync(item.file);
    }catch(failure){rollbackErrors.push(item.file+": "+failure.message);}
    state.status=rollbackErrors.length?"rollback-failed":"rolled-back";state.files=[];
    state.failures.push("reference publication: "+error.message,...rollbackErrors.map(value=>"rollback: "+value));
    try{writeUpdateReport(reportFile,state);}catch(reportError){state.failures.push("failure report storage: "+reportError.message);process.stderr.write("visual-update-report="+JSON.stringify(state)+"\n");}
    throw Error("Reference update failed ("+state.status+"): "+state.failures.join(" | "));
  }finally{
    // This is rollback for caught I/O failures, not crash atomicity. Preserve
    // backup files if recovery itself failed so the Integrator can restore them.
    for(const item of staged){
      const cleanup=[item.stage];
      if(committed||!touched.includes(item))cleanup.push(item.backup);
      for(const file of cleanup)try{if(fs.existsSync(file))fs.unlinkSync(file);}catch(error){process.stderr.write("visual-update-cleanup="+file+": "+error.message+"\n");}
    }
  }
}
module.exports={publishReferences,writeUpdateReport};
