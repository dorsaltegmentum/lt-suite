// SPDX-FileCopyrightText: 2026 dorsaltegmentum
// SPDX-License-Identifier: AGPL-3.0-or-later
// Generation input only. The launcher path comes from packaging/plugin.toml.
(function(a){
var fs=require('fs'),P=require('path'),R=[],L=null;
a.forEach(function(s){var v=s.slice(5);if(s.slice(0,5)=='root='){if(v.indexOf('$')==-1){if(P.isAbsolute(v)){R.push(v)}}}});
R.forEach(function(r){if(L==null){var f=P.join(r,'__LAUNCHER_REL__');if(fs.existsSync(f)){L=f}}});
if(L){require(L).main(a);return}
var m='lt-chrome did not start: '+(R.length?'no lt-chrome launcher under the plugin folder; reinstall lt-suite, or use':'this agent did not pass the plugin folder; use')+' the lt-suite-setup skill: run setup.py lt-chrome install, then setup.py lt-chrome snippet --host NAME, and merge its output into the MCP settings of this agent.';
process.stderr.write(m+'\n');
// Hosts show the error answer to initialize; many hide stderr.
process.stdin.on('end',function(){process.exit(1)}).once('data',function(d){var i=null;try{i=JSON.parse(String(d).split('\n')[0]).id}catch(z){}process.stdout.write(JSON.stringify({jsonrpc:'2.0',id:i,error:{code:-32000,message:m}})+'\n',function(){process.exit(1)})})
})(process.argv.slice(1))
