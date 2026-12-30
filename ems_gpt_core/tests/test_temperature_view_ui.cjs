const assert=require("node:assert/strict");
const fs=require("node:fs");
const path=require("node:path");
const html=fs.readFileSync(path.join(__dirname,"../webui.html"),"utf8");
assert.ok(!html.includes('id="sharedTemperaturePanel"'));
assert.ok(!html.includes('fetch("./api/temperatures"'));
