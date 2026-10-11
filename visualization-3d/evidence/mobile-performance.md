# Mobile map performance evidence

## Problem

The desktop map was stable, while iOS browsers became unresponsive after loading all five complete route files and making 1,173 route paths pickable at once.

## Implemented boundary

- Desktop retains the existing full-data, five-layer rendering path.
- Mobile begins with S-Bahn only and loads additional modes on demand.
- Mobile mode overviews contain simplified paths and no stop arrays.
- Full path, ordered stops and reported-delay data are fetched for one selected route.
- Multiple mobile modes can be displayed, but route picking is active only when one mode is visible.
- Mobile disables path interpolation, rounded path joins, inertia, canvas filters and backdrop filters.

## Recorded build measurements

The reproducible values are stored in `public/data/mobile/manifest.json`.

| Measure | Complete export | Mobile overview | Change |
| --- | ---: | ---: | ---: |
| Routes | 1,173 | 1,173 | none removed |
| Path points | 148,041 | 36,921 | 75.1% fewer |
| JSON bytes | 8,836,129 | 1,148,908 | 87.0% smaller |
| Initial S-Bahn JSON | 124,204 bytes | 19,827 bytes | 84.0% smaller |

## Verification

- `npm run data:mobile` validates the expected route count and geometry reduction.
- `npm test` checks the manifest limits, overview/detail separation and existing controls/panel behaviour.
- `npm run lint` and `npm run build` pass.
- Desktop was visually checked at 1280 × 720 with all five modes enabled; layout, controls and layer presentation remain intact.

## Remaining production validation

Real-device interaction on the reported iPhone is required after deployment. Static payload reduction and browser simulation do not prove sustained mobile frame rate or exclude an iOS-specific WebGL issue. The next evidence should record initial load, pan/zoom responsiveness, controls, Bus on-demand loading, route selection and panel closing on that phone.
