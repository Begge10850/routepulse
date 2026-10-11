import type { ModeData, ModeId, RouteFeature } from './types';
import { MODES } from './types';

export type DataVariant = 'desktop' | 'mobile';

const modeCache = new Map<string, Promise<ModeData>>();
const routeCache = new Map<string, Promise<RouteFeature>>();

export function loadMode(mode: ModeId, variant: DataVariant = 'desktop'): Promise<ModeData> {
  const key = `${variant}:${mode}`;
  if (!modeCache.has(key)) {
    const directory = variant === 'mobile' ? 'data/mobile' : 'data';
    modeCache.set(key, fetch(`${import.meta.env.BASE_URL}${directory}/${MODES[mode].file}`).then(async (response) => {
      if (!response.ok) throw new Error(`Could not load ${MODES[mode].label} routes`);
      return response.json() as Promise<ModeData>;
    }));
  }
  return modeCache.get(key)!;
}

export function loadRouteDetail(route: RouteFeature): Promise<RouteFeature> {
  if (!route.detailFile) return Promise.resolve(route);
  if (!routeCache.has(route.detailFile)) {
    routeCache.set(route.detailFile, fetch(`${import.meta.env.BASE_URL}data/mobile/routes/${route.detailFile}`).then(async (response) => {
      if (!response.ok) throw new Error(`Could not load ${route.routeName} route details`);
      return response.json() as Promise<RouteFeature>;
    }));
  }
  return routeCache.get(route.detailFile)!;
}
