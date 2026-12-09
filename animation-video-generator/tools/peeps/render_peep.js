// Reads one JSON spec per line on stdin, writes one SVG per line on stdout.
// spec: {body, face, hair, facialHair, accessory}
const React = require('react');
const RDS = require('react-dom/server');
const Peep = require('react-peeps').default;
const readline = require('readline');
const rl = readline.createInterface({ input: process.stdin });
rl.on('line', (line) => {
  if (!line.trim()) return;
  const spec = JSON.parse(line);
  const el = React.createElement(Peep, {
    body: spec.body, face: spec.face, hair: spec.hair,
    facialHair: spec.facialHair || 'None', accessory: spec.accessory || 'None',
    strokeColor: '#000000', backgroundColor: '#FFFFFF', style: {},
  });
  process.stdout.write(RDS.renderToStaticMarkup(el).replace(/\n/g, ' ') + '\n');
});
