import type { MapViewState } from '@deck.gl/core';
import { useEffect, useRef, useState } from 'react';
import { loadMode, loadRouteDetail } from './data';
import { LayerControls } from './LayerControls';
import { RoutePanel } from './RoutePanel';
import { TransportMap } from './TransportMap';
import type { ModeData, ModeId, RouteFeature, RouteStop } from './types';
import { MODE_ORDER, MODES } from './types';

const INITIAL_VIEW: MapViewState = { longitude: 13.32, latitude: 52.48, zoom: 7.25, pitch: 56, bearing: -18 };

export default function App() {
  const [isMobile] = useState(() => window.matchMedia('(max-width: 760px), (pointer: coarse)').matches);
  const [data, setData] = useState<Partial<Record<ModeId, ModeData>>>({});
  const [enabled, setEnabled] = useState<Set<ModeId>>(() => new Set(isMobile ? ['sbahn'] : MODE_ORDER));
  const [exploded, setExploded] = useState(false);
  const [mapTheme, setMapTheme] = useState<'atlas' | 'focus'>('atlas');
  const [routeColorMode, setRouteColorMode] = useState<'modes' | 'lines'>('modes');
  const [explodeFactor, setExplodeFactor] = useState(0);
  const [viewState, setViewState] = useState<MapViewState>(INITIAL_VIEW);
  const [selected, setSelected] = useState<RouteFeature | null>(null);
  const [selectedStopId, setSelectedStopId] = useState<string | null>(null);
  const [controlsOpen, setControlsOpen] = useState(false);
  const [loadingModes, setLoadingModes] = useState<Set<ModeId>>(() => new Set(isMobile ? ['sbahn'] : MODE_ORDER));
  const [loadingRouteName, setLoadingRouteName] = useState('');
  const [error, setError] = useState('');
  const animationRef = useRef<number | undefined>(undefined);

  useEffect(() => {
    const initialModes: readonly ModeId[] = isMobile ? ['sbahn'] : MODE_ORDER;
    Promise.all(initialModes.map(mode => loadMode(mode, isMobile ? 'mobile' : 'desktop')))
      .then((modes) => setData(Object.fromEntries(modes.map(mode => [mode.mode, mode]))))
      .catch((reason: Error) => setError(reason.message))
      .finally(() => setLoadingModes(new Set()));
  }, [isMobile]);

  useEffect(() => {
    const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    if (reduceMotion) {
      animationRef.current = requestAnimationFrame(() => setExplodeFactor(exploded ? 1 : 0));
      return () => cancelAnimationFrame(animationRef.current ?? 0);
    }
    cancelAnimationFrame(animationRef.current ?? 0);
    const from = explodeFactor;
    const to = exploded ? 1 : 0;
    const start = performance.now();
    const tick = (now: number) => {
      const progress = Math.min((now - start) / 900, 1);
      const eased = 1 - Math.pow(1 - progress, 3);
      setExplodeFactor(from + (to - from) * eased);
      if (progress < 1) animationRef.current = requestAnimationFrame(tick);
    };
    animationRef.current = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(animationRef.current ?? 0);
  // explodeFactor intentionally sampled at transition start only.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [exploded]);

  function toggleMode(mode: ModeId, value: boolean) {
    if (!value && selected?.mode === mode) setSelected(null);
    const next = new Set(enabled);
    if (value) next.add(mode); else next.delete(mode);
    setEnabled(next);
    if (value && !data[mode]) {
      setLoadingModes(current => new Set(current).add(mode));
      loadMode(mode, isMobile ? 'mobile' : 'desktop')
        .then(modeData => setData(current => ({ ...current, [mode]: modeData })))
        .catch((reason: Error) => {
          setEnabled(current => { const rollback = new Set(current); rollback.delete(mode); return rollback; });
          setError(reason.message);
        })
        .finally(() => setLoadingModes(current => { const nextLoading = new Set(current); nextLoading.delete(mode); return nextLoading; }));
    }
    if (next.size === 1) {
      const focused = [...next][0];
      const zoom = focused === 'ubahn' ? 9.2 : focused === 'tram' ? 8.4 : focused === 'sbahn' ? 8 : 7.25;
      setViewState({ longitude: 13.4, latitude: 52.51, zoom, pitch: 48, bearing: -12 });
    }
  }

  const routeCount = isMobile ? 1173 : Object.values(data).reduce((sum, mode) => sum + (mode?.routes.length ?? 0), 0);
  const focusedMode = enabled.size === 1 ? [...enabled][0] : null;
  const focusedRoutes = focusedMode ? [...(data[focusedMode]?.routes ?? [])].sort((a, b) => a.routeName.localeCompare(b.routeName, undefined, { numeric: true })) : [];

  function presentRoute(route: RouteFeature, moveCamera: boolean) {
    setSelected(route);
    setSelectedStopId(null);
    setControlsOpen(false);
    if (!moveCamera || !route.path.length) return;
    const longitudes = route.path.map(([longitude]) => longitude);
    const latitudes = route.path.map(([, latitude]) => latitude);
    const longitude = (Math.min(...longitudes) + Math.max(...longitudes)) / 2;
    const latitude = (Math.min(...latitudes) + Math.max(...latitudes)) / 2;
    const span = Math.max(Math.max(...longitudes) - Math.min(...longitudes), (Math.max(...latitudes) - Math.min(...latitudes)) * 1.6, .02);
    const zoom = Math.max(6, Math.min(12, Math.log2(3 / span) + 7));
    setViewState({ longitude, latitude, zoom, pitch: 42, bearing: -8 });
  }

  function openRoute(route: RouteFeature, moveCamera: boolean) {
    if (!isMobile || !route.detailFile) {
      presentRoute(route, moveCamera);
      return;
    }
    setLoadingRouteName(route.routeName);
    loadRouteDetail(route)
      .then(detail => presentRoute(detail, moveCamera))
      .catch((reason: Error) => setError(reason.message))
      .finally(() => setLoadingRouteName(''));
  }

  function focusRoute(route: RouteFeature) {
    openRoute(route, true);
  }

  function focusStop(stop: RouteStop) {
    setSelectedStopId(stop.stopId);
    setViewState(current => ({ ...current, longitude: stop.position[0], latitude: stop.position[1], zoom: Math.max(current.zoom, 12), transitionDuration: 650 }));
  }

  function selectRoute(route: RouteFeature | null) {
    if (route) openRoute(route, false);
    else {
      setSelected(null);
      setSelectedStopId(null);
    }
  }

  return <main>
    <div className={`map-stage theme-${mapTheme}`}><TransportMap data={data} enabled={enabled} explodeFactor={explodeFactor} routeColorMode={routeColorMode} viewState={viewState} selected={selected} selectedStopId={selectedStopId} isMobile={isMobile} onSelect={selectRoute} onStopSelect={focusStop} onViewStateChange={setViewState} /></div>
    <header className="masthead">
      <a className="brand" href="#top" aria-label="RoutePulse home"><span className="pulse-mark" />ROUTE<span>PULSE</span></a>
      <span className="prototype-label">3D network prototype</span>
    </header>
    {!selected && <section className="intro" id="top">
      <p className="eyebrow">Berlin + Brandenburg · scheduled network</p>
      <h1>See the system.<br /><em>Layer by layer.</em></h1>
      <p className="lede">Five transport networks, one shared geography. Rotate the model, separate the layers, and read the region as a connected system.</p>
      <div className="stats"><span><strong>{routeCount || '—'}</strong> representative routes</span><span><strong>5</strong> transport modes</span></div>
      <p className="select-prompt"><span>↗</span> Hover and click any route to inspect its journey</p>
    </section>}
    {selected && <RoutePanel route={selected} selectedStopId={selectedStopId} onStopSelect={focusStop} onClose={() => selectRoute(null)} />}
    {!selected && <button className="mobile-controls-toggle" type="button" aria-expanded={controlsOpen} aria-controls="map-controls" onClick={() => setControlsOpen(value => !value)}>{controlsOpen ? 'Hide controls' : 'Map controls'}</button>}
    <aside id="map-controls" className={`controls ${controlsOpen ? 'controls-open' : ''}`}>
      <button className="mobile-controls-close" type="button" aria-label="Close map controls" onClick={() => setControlsOpen(false)}>×</button>
      <LayerControls exploded={exploded} mapTheme={mapTheme} enabled={enabled} routeColorMode={routeColorMode} focusedRoutes={focusedRoutes} selectedServiceKey={selected?.serviceKey ?? ''} loadingModes={loadingModes} mobileOptimized={isMobile} onExplodedChange={setExploded} onMapThemeChange={setMapTheme} onModeChange={toggleMode} onRouteColorModeChange={setRouteColorMode} onRouteSelect={focusRoute} onReset={() => setViewState({ ...INITIAL_VIEW })} />
    </aside>
    <div className="map-hint" aria-hidden="true"><span>Drag to orbit</span><span>Scroll to zoom</span></div>
    {error && <div className="error" role="alert">{error}</div>}
    {loadingRouteName && <div className="route-loading" role="status">Loading {loadingRouteName}…</div>}
    <div className="layer-key" aria-hidden="true">{MODE_ORDER.map(mode => enabled.has(mode) && <div key={mode} style={{ '--mode-color': `rgb(${MODES[mode].color.join(',')})` } as React.CSSProperties}>{MODES[mode].label}</div>)}</div>
    <footer>Transport: VBB, CC BY 4.0 · Basemap: OpenFreeMap / OpenMapTiles / OpenStreetMap contributors</footer>
  </main>;
}
