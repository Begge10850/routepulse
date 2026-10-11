import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const sourceDirectory = path.join(root, 'public', 'data');
const outputDirectory = path.join(sourceDirectory, 'mobile');
const routesDirectory = path.join(outputDirectory, 'routes');
const files = ['bus.json', 'tram.json', 'ubahn.json', 'sbahn.json', 'regional-rail.json'];
const tolerance = 0.0004;

function squareSegmentDistance(point, start, end) {
  let x = start[0];
  let y = start[1];
  let dx = end[0] - x;
  let dy = end[1] - y;
  if (dx || dy) {
    const position = ((point[0] - x) * dx + (point[1] - y) * dy) / (dx * dx + dy * dy);
    if (position > 1) {
      x = end[0];
      y = end[1];
    } else if (position > 0) {
      x += dx * position;
      y += dy * position;
    }
  }
  dx = point[0] - x;
  dy = point[1] - y;
  return dx * dx + dy * dy;
}

function simplify(points) {
  if (points.length <= 2) return points;
  const markers = new Uint8Array(points.length);
  const stack = [[0, points.length - 1]];
  const squareTolerance = tolerance * tolerance;
  markers[0] = 1;
  markers[points.length - 1] = 1;
  while (stack.length) {
    const [first, last] = stack.pop();
    let maximumDistance = squareTolerance;
    let index = 0;
    for (let candidate = first + 1; candidate < last; candidate += 1) {
      const distance = squareSegmentDistance(points[candidate], points[first], points[last]);
      if (distance > maximumDistance) {
        index = candidate;
        maximumDistance = distance;
      }
    }
    if (maximumDistance > squareTolerance) {
      markers[index] = 1;
      stack.push([first, index], [index, last]);
    }
  }
  return points.filter((_, index) => markers[index]);
}

function detailFile(route) {
  return `${route.mode}/${Buffer.from(route.serviceKey).toString('base64url')}.json`;
}

fs.rmSync(outputDirectory, { recursive: true, force: true });
fs.mkdirSync(routesDirectory, { recursive: true });

const manifest = { tolerance, routeCount: 0, sourcePoints: 0, overviewPoints: 0, sourceBytes: 0, overviewBytes: 0, modes: {} };

for (const file of files) {
  const sourcePath = path.join(sourceDirectory, file);
  const sourceText = fs.readFileSync(sourcePath, 'utf8');
  const modeData = JSON.parse(sourceText);
  const modeRoutesDirectory = path.join(routesDirectory, modeData.mode);
  fs.mkdirSync(modeRoutesDirectory, { recursive: true });

  const overview = {
    mode: modeData.mode,
    routes: modeData.routes.map((route) => {
      const fileName = detailFile(route);
      fs.writeFileSync(path.join(routesDirectory, fileName), JSON.stringify(route));
      manifest.sourcePoints += route.path.length;
      const pathPoints = simplify(route.path);
      manifest.overviewPoints += pathPoints.length;
      return { ...route, path: pathPoints, stops: [], detailFile: fileName };
    }),
  };
  const overviewText = JSON.stringify(overview);
  fs.writeFileSync(path.join(outputDirectory, file), overviewText);
  manifest.routeCount += overview.routes.length;
  manifest.sourceBytes += Buffer.byteLength(sourceText);
  manifest.overviewBytes += Buffer.byteLength(overviewText);
  manifest.modes[modeData.mode] = { routes: overview.routes.length, bytes: Buffer.byteLength(overviewText) };
}

fs.writeFileSync(path.join(outputDirectory, 'manifest.json'), `${JSON.stringify(manifest, null, 2)}\n`);

if (manifest.routeCount !== 1173) throw new Error(`Expected 1173 routes, found ${manifest.routeCount}`);
if (manifest.overviewPoints >= manifest.sourcePoints) throw new Error('Mobile route geometry was not simplified');
console.log(JSON.stringify(manifest, null, 2));
