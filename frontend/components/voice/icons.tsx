import type { ReactNode, SVGProps } from 'react';

/** Hand-drawn 24 px outlines, so /field does not carry an icon library. */
function icon(children: ReactNode) {
  return function Icon(props: SVGProps<SVGSVGElement>) {
    return (
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" strokeLinejoin="round" aria-hidden width="1em" height="1em" {...props}>
        {children}
      </svg>
    );
  };
}

export const MicIcon = icon(<><rect x="9" y="3" width="6" height="11" rx="3" /><path d="M5.5 11.5a6.5 6.5 0 0 0 13 0M12 18v3M9 21h6" /></>);
export const StopIcon = icon(<rect x="7" y="7" width="10" height="10" rx="2" fill="currentColor" />);
export const CheckIcon = icon(<path d="m5 12.5 4.5 4.5L19 7.5" strokeWidth={2.4} />);
export const CrossIcon = icon(<path d="M6.5 6.5l11 11M17.5 6.5l-11 11" strokeWidth={2.4} />);
export const RepeatIcon = icon(<><path d="M19 12a7 7 0 1 1-2.2-5.1" /><path d="M19.5 3.5v4.2h-4.2" /></>);
export const PlusIcon = icon(<path d="M12 5v14M5 12h14" strokeWidth={2.2} />);
export const SpeakerIcon = icon(<><path d="M4 9.5v5h3.5L12 18V6L7.5 9.5z" /><path d="M15.5 9a4.2 4.2 0 0 1 0 6M18 6.5a8 8 0 0 1 0 11" /></>);
export const CameraIcon = icon(<><path d="M4 8h3l1.6-2.5h6.8L17 8h3a1 1 0 0 1 1 1v9a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V9a1 1 0 0 1 1-1z" /><circle cx="12" cy="13" r="3.6" /></>);
export const KeypadIcon = icon(<><rect x="4" y="3.5" width="16" height="17" rx="3" /><path d="M8.5 8.5h.01M12 8.5h.01M15.5 8.5h.01M8.5 12h.01M12 12h.01M15.5 12h.01M12 15.8h.01" strokeWidth={2.6} /></>);
export const BackspaceIcon = icon(<><path d="M9 6h11v12H9l-5.5-6z" /><path d="m12.5 9.8 4.4 4.4M16.9 9.8l-4.4 4.4" /></>);
export const PhoneIcon = icon(<><rect x="7" y="3" width="10" height="18" rx="2.4" /><path d="M11 18h2" /></>);
export const CloudUpIcon = icon(<><path d="M7 18a4 4 0 0 1-.6-7.9 5.6 5.6 0 0 1 10.9-.9A4.4 4.4 0 0 1 17 18" /><path d="M12 20v-7.5M9.2 15 12 12.2 14.8 15" /></>);
export const OfficeIcon = icon(<><path d="M5 21V5l8-2v18M13 9h6v12M3 21h18" /><path d="M8 8.5h2M8 12h2M8 15.5h2M16 13h.01M16 16.5h.01" /></>);
export const AlertIcon = icon(<><path d="M12 4 2.8 19.5h18.4z" /><path d="M12 10v4.5M12 17.2h.01" /></>);
export const BackIcon = icon(<path d="M14.5 5.5 8 12l6.5 6.5" strokeWidth={2.2} />);
export const PinIcon = icon(<><path d="M12 21s6.5-5.6 6.5-11a6.5 6.5 0 0 0-13 0c0 5.4 6.5 11 6.5 11z" /><circle cx="12" cy="10" r="2.3" /></>);
export const TrashIcon = icon(<path d="M5 7h14M10 7V4.5h4V7M7 7l.8 12.5h8.4L17 7M10.2 10.5v5.5M13.8 10.5v5.5" />);
export const SignOutIcon = icon(<path d="M10 4.5H5v15h5M14.5 8l4 4-4 4M18 12H9.5" />);
export const VendorIcon = icon(<><path d="M2.5 6.5h11v10h-11zM13.5 10h4l3.5 3.3v3.2h-7.5" /><circle cx="7" cy="17.5" r="1.8" /><circle cx="17" cy="17.5" r="1.8" /></>);

const MATERIALS = {
  cement: icon(<><path d="M6.5 4h11l-1 2.5c1.2 3.5 1.6 8 1.2 13.5H6.3C5.9 14.5 6.3 10 7.5 6.5z" /><path d="M9 11.5h6M9.3 14.8h5.4" /></>),
  steel: icon(<><path d="M4 17 17 4M7 20 20 7M5.5 18.5l13-13" /><path d="m7.5 13.5 3 3M12.5 8.5l3 3" /></>),
  sand: icon(<><path d="M2.5 19h19L14.5 8c-1.2-1.9-3.8-1.9-5 0z" /><path d="M10 14h.01M13.5 12h.01M14.5 16h.01M8 17h.01" strokeWidth={2.4} /></>),
  aggregate: icon(<><path d="m3 18 2.5-5 4 .5L11 18zM12 18l1.5-5.5 4.5-.5 3 6zM8 11.5 10 7l4.5.5 1 3.5" /></>),
  brick: icon(<path d="M3 6h18v12H3zM3 10h18M3 14h18M9 6v4M15 6v4M6 10v4M12 10v4M18 10v4M9 14v4M15 14v4" />),
  diesel: icon(<><path d="M5 20V5h8v15M4 20h10M7.5 8h3v3h-3z" /><path d="M13 12h2.5v4.5a1.7 1.7 0 0 0 3.4 0V9L16.5 6.5" /></>),
  water: icon(<path d="M12 3.5s6 6.7 6 10.7a6 6 0 0 1-12 0c0-4 6-10.7 6-10.7z" />),
  worker: icon(<><path d="M5 11a7 7 0 0 1 14 0M3.5 11h17M10 4.3v3.7M14 4.3v3.7" /><path d="M7.5 11v2a4.5 4.5 0 0 0 9 0v-2M4.5 21c.7-2.5 3.7-4 7.5-4s6.8 1.5 7.5 4" /></>),
  concrete: icon(<><path d="M3 17h2M9 17h6" /><circle cx="7" cy="17.5" r="1.8" /><circle cx="17" cy="17.5" r="1.8" /><path d="M4 13 9 6l7 2.5-2 5.5zM16 17V9.5h3l2 3.5v4h-2" /></>),
  box: icon(<path d="m12 3 8 4.5v9L12 21l-8-4.5v-9zM4 7.5l8 4.5 8-4.5M12 12v9" />),
} as const;

/** Unknown names get a plain box, never a guess at another material. */
export function MaterialIcon({ name, ...props }: { name: string } & SVGProps<SVGSVGElement>) {
  const Glyph = Object.hasOwn(MATERIALS, name) ? MATERIALS[name as keyof typeof MATERIALS] : MATERIALS.box;
  return <Glyph {...props} />;
}
