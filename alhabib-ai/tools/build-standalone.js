/* Builds ALHABIB-AI-standalone.html: one self-contained file (CSS, JS, vendor
   libraries and images inlined) that runs even when opened on its own.
   Usage (from the alhabib-ai folder):  node tools/build-standalone.js */
'use strict';
const fs = require('fs');
const path = require('path');

const root = path.resolve(__dirname, '..');
const read = (rel) => fs.readFileSync(path.join(root, rel), 'utf8');

let html = read('index.html');
const svg = read('assets/images/mark.svg');
const logo = 'data:image/svg+xml;base64,' + Buffer.from(svg).toString('base64');

// a literal "</script" inside inlined code would close the tag early
const safeJs = (s) => s.replace(/<\/script/gi, '<\\/script');
const withLogo = (s) => s.split('assets/images/mark.svg').join(logo);

let missing = [];
html = html.replace(/<link rel="stylesheet" href="([^"]+)">/g, (m, href) => {
  if (!fs.existsSync(path.join(root, href))) { missing.push(href); return m; }
  // inline fonts referenced by the stylesheet as base64 data URIs
  const css = read(href).replace(/url\("?([^")]+\.woff2)"?\)/g, (u, rel) => {
    const file = path.join(root, path.dirname(href), rel);
    if (!fs.existsSync(file)) { missing.push(rel); return u; }
    return 'url("data:font/woff2;base64,' + fs.readFileSync(file).toString('base64') + '")';
  });
  return '<style>\n' + css + '\n</style>';
});
html = html.replace(/<script src="([^"]+)"><\/script>/g, (m, src) => {
  if (!fs.existsSync(path.join(root, src))) { missing.push(src); return m; }
  return '<script>\n' + withLogo(safeJs(read(src))) + '\n</script>';
});
html = withLogo(html);

if (missing.length) { console.error('Missing files:', missing.join(', ')); process.exit(1); }
if (/\s(src|href)="assets\//.test(html)) { console.error('Unresolved asset reference left in output'); process.exit(1); }

const out = path.join(root, 'ALHABIB-AI-standalone.html');
fs.writeFileSync(out, html);
console.log('Wrote', path.relative(process.cwd(), out), (fs.statSync(out).size / 1024).toFixed(0) + ' KB');
