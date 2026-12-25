'use client';

import { MapPin } from 'lucide-react';
import Link from 'next/link';
import type { SitePin } from '@/lib/api/types';
import { SITE_STATUS } from './labels';
import { useT } from './context';
import { Empty } from './ui_compat';

const EARTH_KM = 6371;
const rad = (degrees: number): number => (degrees * Math.PI) / 180;

interface Located extends SitePin { lat: number; lng: number }
const isLocated = (site: SitePin): site is Located => site.lat !== null && site.lng !== null;

function distanceKm(a: Located, b: Located): number {
  const h = Math.sin(rad(b.lat - a.lat) / 2) ** 2 + Math.cos(rad(a.lat)) * Math.cos(rad(b.lat)) * Math.sin(rad(b.lng - a.lng) / 2) ** 2;
  return 2 * EARTH_KM * Math.asin(Math.min(1, Math.sqrt(h)));
}

function niceStep(span: number): number {
  const rough = span / 4;
  const power = 10 ** Math.floor(Math.log10(rough));
  return ([1, 2, 5, 10].find((factor) => factor * power >= rough) ?? 10) * power;
}

const HALO: Record<SitePin['status'], string> = { OK: 'bg-emerald/45', WATCH: 'bg-amber/50', ACTION: 'bg-crimson/50' };

/**
 * Sites at their recorded coordinates over a plain latitude/longitude grid,
 * joined by straight-line distances. A site with no coordinates is listed by
 * its zone instead of being given a position it does not have.
 */
export function SiteMap({ sites }: { sites: SitePin[] }) {
  const { t } = useT();
  const located = sites.filter(isLocated);
  const others = sites.filter((site) => !isLocated(site));
  if (sites.length === 0) return <Empty>{t('No sites have been added yet.')}</Empty>;

  const lats = located.map((site) => site.lat);
  const lngs = located.map((site) => site.lng);
  const midLat = (Math.min(...lats) + Math.max(...lats)) / 2;
  const midLng = (Math.min(...lngs) + Math.max(...lngs)) / 2;
  const squeeze = Math.cos(rad(midLat));
  // Same scale both ways, with room at the edges for the labels.
  const span = Math.max(Math.max(...lats) - Math.min(...lats), (Math.max(...lngs) - Math.min(...lngs)) * squeeze, 0.02) * 1.55;
  const x = (lng: number): number => 50 + ((lng - midLng) * squeeze * 100) / span;
  const y = (lat: number): number => 50 - ((lat - midLat) * 100) / span;
  const step = niceStep(span);
  const lines = (mid: number, half: number): number[] => {
    const first = Math.ceil((mid - half) / step) * step;
    return Array.from({ length: 12 }, (_, index) => first + index * step).filter((value) => value <= mid + half);
  };
  const degrees = (value: number): string => `${value.toFixed(Math.max(0, Math.ceil(-Math.log10(step))))}°`;

  // Each site joins its nearest neighbour already on the map.
  const links = located.slice(1).map((site, index) => {
    const nearest = located.slice(0, index + 1).reduce((best, other) => (distanceKm(site, other) < distanceKm(site, best) ? other : best));
    return { site, nearest, km: distanceKm(site, nearest) };
  });

  return (
    <div className="flex h-full flex-col gap-2">
      {located.length > 0 && (
        <div className="relative min-h-0 flex-1 overflow-hidden">
          <div className="absolute left-1/2 top-1/2 aspect-square h-full -translate-x-1/2 -translate-y-1/2">
            <svg viewBox="0 0 100 100" className="absolute inset-0 size-full overflow-visible" aria-hidden>
              <g stroke="currentColor" strokeWidth={0.2} opacity={0.22}>
                {lines(midLat, span).map((lat) => <line key={lat} x1={-150} x2={250} y1={y(lat)} y2={y(lat)} />)}
                {lines(midLng, (span / squeeze) * 2).map((lng) => <line key={lng} y1={-50} y2={150} x1={x(lng)} x2={x(lng)} />)}
              </g>
              {links.map(({ site, nearest, km }) => (
                <g key={site.id}>
                  <line x1={x(site.lng)} y1={y(site.lat)} x2={x(nearest.lng)} y2={y(nearest.lat)} stroke="currentColor" strokeWidth={0.5} strokeDasharray="1.6 1.6" opacity={0.55} />
                  <text x={(x(site.lng) + x(nearest.lng)) / 2} y={(y(site.lat) + y(nearest.lat)) / 2} fontSize={3.4} fill="currentColor" className="num" stroke="var(--shell)" strokeWidth={2.4} strokeLinejoin="round" paintOrder="stroke" textAnchor="middle">{km.toFixed(km < 10 ? 1 : 0)} km</text>
                </g>
              ))}
              <g fontSize={2.8} fill="currentColor" className="num" opacity={0.75}>
                {lines(midLat, span / 2).map((lat) => <text key={lat} x={1} y={y(lat) - 0.8}>{degrees(lat)}</text>)}
                {lines(midLng, span / 2 / squeeze).map((lng) => <text key={lng} x={x(lng) + 0.8} y={98.5}>{degrees(lng)}</text>)}
              </g>
            </svg>
            <ul>
              {located.map((site) => (
                <li key={site.id} className="absolute" style={{ left: `${x(site.lng)}%`, top: `${y(site.lat)}%` }}>
                  <Link href={`/cockpit/sites/${encodeURIComponent(site.id)}`} className="group absolute flex -translate-x-[13px] -translate-y-[26px] items-start gap-1.5">
                    <span aria-hidden className={`absolute left-0 top-3 size-[26px] rounded-full blur-[5px] ${HALO[site.status]}`} />
                    <MapPin size={26} className="relative shrink-0 fill-obsidian text-white" />
                    <span className="relative whitespace-nowrap rounded-lg bg-(--bezel) px-2.5 py-1 text-[13px] leading-tight shadow-md group-hover:underline">
                      <span className="font-medium">{site.name}</span>
                      {site.zone && <span className="block text-xs opacity-80">{site.zone}</span>}
                      <span className="sr-only">{t(SITE_STATUS[site.status]?.[0] ?? 'Unknown')}</span>
                    </span>
                  </Link>
                </li>
              ))}
            </ul>
          </div>
        </div>
      )}
      {others.length > 0 && (
        <div className="shrink-0 text-sm">
          <p className="mb-1.5 text-xs opacity-85">{t('Location not recorded, shown by zone')}</p>
          <ul className="flex flex-wrap gap-2">
            {others.map((site) => <li key={site.id}><Link href={`/cockpit/sites/${encodeURIComponent(site.id)}`} className="inline-flex items-center gap-2 rounded-full bg-(--bezel) px-3 py-1.5"><MapPin size={14} />{site.name}<span className="opacity-80">{site.zone ?? t('zone not available')}</span></Link></li>)}
          </ul>
        </div>
      )}
    </div>
  );
}
