import DeckGL from '@deck.gl/react';
import { MapView, type MapViewState, type PickingInfo, type Position } from '@deck.gl/core';
import { PathLayer, PolygonLayer, ScatterplotLayer, TextLayer } from '@deck.gl/layers';
import { useMemo } from 'react';
import { Map } from 'react-map-gl/maplibre';
import { setWorkerUrl } from 'maplibre-gl';
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url';
import 'maplibre-gl/dist/maplibre-gl.css';
import type { ModeData, ModeId, RouteFeature, RouteStop } from './types';
import { MODE_ORDER, MODES } from './types';
import { getRouteColor } from './routeColors';

interface Props { data: Partial<Record<ModeId, ModeData>>; enabled: Set<ModeId>; explodeFactor: number; routeColorMode: 'modes' | 'lines'; viewState: MapViewState; selected: RouteFeature | null; selectedStopId: string | null; isMobile: boolean; onSelect: (route: RouteFeature | null) => void; onStopSelect: (stop: RouteStop) => void; onViewStateChange: (view: MapViewState) => void; }

const referencePlane = [[12.5, 51.95], [14.15, 51.95], [14.15, 53.15], [12.5, 53.15]] as [number, number][];
setWorkerUrl(workerUrl);

export function TransportMap({ data, enabled, explodeFactor, routeColorMode, viewState, selected, selectedStopId, isMobile, onSelect, onStopSelect, onViewStateChange }: Props) {
  const mapView = useMemo(() => new MapView({ repeat: false }), []);
  const layers = useMemo(() => {
    const plane = new PolygonLayer({ id: 'reference-plane', data: [{ polygon: referencePlane }], getPolygon: d => d.polygon, getFillColor: [10, 29, 36, 18], getLineColor: [104, 139, 147, 80], lineWidthMinPixels: 1, stroked: true, filled: true, pickable: false });
    const paths = MODE_ORDER.map((mode) => new PathLayer<RouteFeature>({
      id: `routes-${mode}`,
      data: data[mode]?.routes ?? [],
      visible: enabled.has(mode),
      getPath: route => route.path.map(([lon, lat]) => [lon, lat, MODES[mode].elevation * explodeFactor] as Position),
      getColor: route => [...(routeColorMode === 'lines' && enabled.size === 1 ? getRouteColor(route) : MODES[mode].color), selected && selected.serviceKey !== route.serviceKey ? 45 : mode === 'bus' ? 165 : mode === 'regional' ? 150 : 215],
      getWidth: mode === 'bus' ? 2.1 : 3.4,
      widthUnits: 'pixels',
      widthMinPixels: 1,
      jointRounded: !isMobile,
      capRounded: !isMobile,
      pickable: !isMobile || enabled.size === 1,
      autoHighlight: !isMobile,
      highlightColor: [255, 255, 255, 160],
      updateTriggers: { getPath: [explodeFactor], getColor: [selected?.serviceKey, routeColorMode, enabled.size] },
      transitions: isMobile ? undefined : { getPath: { duration: 900, type: 'interpolation' } },
    }));
    const selectionElevation = selected ? MODES[selected.mode].elevation * explodeFactor : 0;
    const selectedPath = selected ? new PathLayer<RouteFeature>({ id: 'selected-route', data: [selected], getPath: route => route.path.map(([lon, lat]) => [lon, lat, selectionElevation] as Position), getColor: [255, 255, 255, 245], getWidth: 7, widthUnits: 'pixels', pickable: false }) : null;
    const selectedStops = selected ? new ScatterplotLayer<RouteStop>({
      id: 'selected-stops',
      data: selected.stops,
      getPosition: stop => [...stop.position, selectionElevation] as Position,
      getRadius: stop => stop.stopId === selectedStopId ? 8 : 5,
      radiusUnits: 'pixels',
      getFillColor: stop => stop.stopId === selectedStopId ? [255, 255, 255, 255] : [7, 16, 21, 255],
      getLineColor: [...MODES[selected.mode].color, 255],
      lineWidthMinPixels: 2,
      stroked: true,
      pickable: true,
      autoHighlight: true,
      highlightColor: [255, 255, 255, 100],
      updateTriggers: { getRadius: [selectedStopId], getFillColor: [selectedStopId] },
    }) : null;
    const selectedStop = selected?.stops.find(stop => stop.stopId === selectedStopId) ?? null;
    const selectedStopLabel = selectedStop ? new TextLayer<RouteStop>({
      id: 'selected-stop-label',
      data: [selectedStop],
      getPosition: stop => [...stop.position, selectionElevation] as Position,
      getText: stop => stop.name,
      getColor: [238, 248, 247, 255],
      getSize: 13,
      sizeUnits: 'pixels',
      getPixelOffset: [0, -16],
      getTextAnchor: 'middle',
      getAlignmentBaseline: 'bottom',
      fontFamily: 'Inter, sans-serif',
      fontWeight: 700,
      background: true,
      getBackgroundColor: [5, 18, 23, 235],
      backgroundPadding: [7, 4, 7, 4],
      billboard: true,
      pickable: false,
    }) : null;
    return [isMobile ? null : plane, ...paths, selectedPath, selectedStops, selectedStopLabel].filter(Boolean);
  }, [data, enabled, explodeFactor, routeColorMode, selected, selectedStopId, isMobile]);

  return <DeckGL
    layers={layers}
    views={mapView}
    viewState={viewState}
    controller={{ dragPan: true, dragRotate: true, touchZoom: true, touchRotate: true, doubleClickZoom: true, inertia: !isMobile }}
    pickingRadius={isMobile ? 8 : 12}
    useDevicePixels={isMobile ? 1 : true}
    onViewStateChange={({ viewState: next }) => onViewStateChange(next as MapViewState)}
    onClick={(info: PickingInfo<RouteFeature | RouteStop>) => {
      if (info.object && 'stopId' in info.object) onStopSelect(info.object);
      else onSelect((info.object as RouteFeature | null) ?? null);
    }}
    getTooltip={isMobile ? undefined : ({ object }: PickingInfo<RouteFeature | RouteStop>) => {
      if (!object) return null;
      if ('stopId' in object) return { text: object.name };
      return { text: `${object.routeName} · ${MODES[object.mode].label}\n${object.termini}` };
    }}
    getCursor={({ isDragging, isHovering }) => isDragging ? 'grabbing' : isHovering ? 'pointer' : 'grab'}
  >
    <Map mapStyle="https://tiles.openfreemap.org/styles/dark" reuseMaps />
  </DeckGL>;
}
