import fs from 'node:fs';
import path from 'node:path';
import { describe, expect, it } from 'vitest';

const mobileDirectory = path.resolve('public/data/mobile');

describe('mobile map data', () => {
  it('retains every route while reducing the overview payload', () => {
    const manifest = JSON.parse(fs.readFileSync(path.join(mobileDirectory, 'manifest.json'), 'utf8'));
    expect(manifest.routeCount).toBe(1173);
    expect(manifest.overviewPoints).toBeLessThan(manifest.sourcePoints * 0.4);
    expect(manifest.overviewBytes).toBeLessThan(manifest.sourceBytes * 0.2);
  });

  it('keeps route details out of mode overviews and links to individual detail files', () => {
    const bus = JSON.parse(fs.readFileSync(path.join(mobileDirectory, 'bus.json'), 'utf8'));
    expect(bus.routes).toHaveLength(1049);
    expect(bus.routes.every((route: { stops: unknown[] }) => route.stops.length === 0)).toBe(true);
    const detailPath = path.join(mobileDirectory, 'routes', bus.routes[0].detailFile);
    const detail = JSON.parse(fs.readFileSync(detailPath, 'utf8'));
    expect(detail.serviceKey).toBe(bus.routes[0].serviceKey);
    expect(detail.stops.length).toBeGreaterThan(0);
  });
});
