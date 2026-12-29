// Lightweight inline SVG icons (24px grid, stroke-based).

const ICONS = {
  overview: `
    <rect x="3" y="3" width="7.5" height="8.5" rx="2"/>
    <rect x="13.5" y="3" width="7.5" height="5.5" rx="2"/>
    <rect x="3" y="14.5" width="7.5" height="6.5" rx="2"/>
    <rect x="13.5" y="11.5" width="7.5" height="9.5" rx="2"/>`,
  cooling: `
    <path d="M12 12c0-3.2 1.3-5.7 2.6-7.3a1 1 0 0 1 1.7.2c.8 1.9.8 5-.4 7.5"/>
    <path d="M12 12c2.9-1.3 5.4-.9 7.2.1a1 1 0 0 1 .1 1.7c-1.6 1.3-4.5 2.3-7.4 1.8"/>
    <path d="M12 12c.6 3.1-.5 5.5-1.9 7a1 1 0 0 1-1.7-.2c-1-1.8-1.4-4.8-.4-7.5"/>
    <path d="M12 12c-2.5 1.9-5 2-7 1.4a1 1 0 0 1-.3-1.7c1.4-1.5 4.1-2.9 7-3"/>
    <circle cx="12" cy="12" r="1.6" fill="currentColor" stroke="none"/>`,
  lcd: `
    <rect x="2.5" y="4" width="19" height="13" rx="2.5"/>
    <path d="M8 21h8M12 17v4"/>
    <path d="M7.5 12.5a4.5 4.5 0 0 1 9 0" opacity=".65"/>`,
  settings: `
    <path d="M4 7h9M17 7h3M4 17h3M11 17h9"/>
    <circle cx="15" cy="7" r="2.2"/>
    <circle cx="9" cy="17" r="2.2"/>`,
  droplet: `
    <path d="M12 2.8c3.2 4 5.8 7 5.8 10.7a5.8 5.8 0 0 1-11.6 0C6.2 9.8 8.8 6.8 12 2.8Z"/>
    <path d="M8.7 13.6a3.4 3.4 0 0 0 3.3 3.4" opacity=".65"/>`,
  thermometer: `
    <path d="M14 14.8V5a2 2 0 0 0-4 0v9.8a4 4 0 1 0 4 0Z"/>
    <path d="M12 9v7.5"/>`,
  wind: `
    <path d="M3 8h10.5a2.5 2.5 0 1 0-2.5-2.5"/>
    <path d="M3 12h16a2.5 2.5 0 1 1-2.5 2.5"/>
    <path d="M3 16h7a2 2 0 1 1-2 2"/>`,
  pump: `
    <circle cx="12" cy="12" r="8.5"/>
    <circle cx="12" cy="12" r="2.2"/>
    <path d="M12 3.5v4M12 16.5v4M3.5 12h4M16.5 12h4" opacity=".7"/>`,
  cpu: `
    <rect x="6" y="6" width="12" height="12" rx="2"/>
    <rect x="9.5" y="9.5" width="5" height="5" rx="1" opacity=".65"/>
    <path d="M9 2.5V6M15 2.5V6M9 18v3.5M15 18v3.5M2.5 9H6M2.5 15H6M18 9h3.5M18 15h3.5"/>`,
  gpu: `
    <rect x="2.5" y="6" width="19" height="12" rx="2.5"/>
    <circle cx="9.5" cy="12" r="3"/>
    <path d="M15.5 10h3M15.5 14h3M6 18v2.5M18 18v2.5"/>`,
  memory: `
    <rect x="3" y="7" width="18" height="10" rx="2"/>
    <path d="M7 10v4M11 10v4M15 10v4M19 10v4M6 17v2.5M10 17v2.5M14 17v2.5M18 17v2.5"/>`,
  sparkles: `
    <path d="M12 3.2 13.7 8l4.8 1.7-4.8 1.7L12 16.2l-1.7-4.8L5.5 9.7 10.3 8 12 3.2Z"/>
    <path d="M19 15.5l.8 2 2 .8-2 .8-.8 2-.8-2-2-.8 2-.8.8-2ZM5.2 3.5l.6 1.5 1.5.6-1.5.6-.6 1.5-.6-1.5-1.5-.6 1.5-.6.6-1.5Z"/>`,
  image: `
    <rect x="3" y="4" width="18" height="16" rx="3"/>
    <circle cx="8.5" cy="9.2" r="1.6"/>
    <path d="m4 17 4.8-4.6a1.5 1.5 0 0 1 2 0l3 2.8 1.8-1.6a1.5 1.5 0 0 1 2 0L21 17"/>`,
  film: `
    <rect x="3" y="4" width="18" height="16" rx="2.5"/>
    <path d="M7.5 4v16M16.5 4v16M3 9h4.5M3 15h4.5M16.5 9H21M16.5 15H21"/>
    <path d="m10.5 9.5 4 2.5-4 2.5v-5Z" fill="currentColor" stroke="none"/>`,
  rotate: `
    <path d="M20 11a8 8 0 0 0-14.5-4.2L4 8.5"/>
    <path d="M4 4v4.5h4.5"/>
    <path d="M4 13a8 8 0 0 0 14.5 4.2L20 15.5"/>
    <path d="M20 20v-4.5h-4.5"/>`,
  sun: `
    <circle cx="12" cy="12" r="4"/>
    <path d="M12 2.5v2.2M12 19.3v2.2M4.3 4.3l1.6 1.6M18.1 18.1l1.6 1.6M2.5 12h2.2M19.3 12h2.2M4.3 19.7l1.6-1.6M18.1 5.9l1.6-1.6"/>`,
  upload: `
    <path d="M12 16V4.5M7.5 8.5 12 4l4.5 4.5"/>
    <path d="M4 15.5v2.5A2.5 2.5 0 0 0 6.5 20.5h11a2.5 2.5 0 0 0 2.5-2.5v-2.5"/>`,
  trash: `
    <path d="M4 7h16M9.5 7V4.8a1 1 0 0 1 1-1h3a1 1 0 0 1 1 1V7"/>
    <path d="m6.2 7 .8 11.3a2 2 0 0 0 2 1.7h6a2 2 0 0 0 2-1.7L17.8 7"/>
    <path d="M10 11v5M14 11v5"/>`,
  check: `<path d="m5 12.5 4.2 4.2L19 7"/>`,
  x: `<path d="M6 6l12 12M18 6 6 18"/>`,
  chevronRight: `<path d="m9 5.5 6.5 6.5L9 18.5"/>`,
  chevronDown: `<path d="m5.5 9 6.5 6.5L18.5 9"/>`,
  chevronUp: `<path d="m5.5 15 6.5-6.5L18.5 15"/>`,
  undo: `
    <path d="M9 14 4 9l5-5"/>
    <path d="M4 9h10.5a5.5 5.5 0 0 1 0 11H11"/>`,
  redo: `
    <path d="m15 14 5-5-5-5"/>
    <path d="M20 9H9.5a5.5 5.5 0 0 0 0 11H13"/>`,
  edit: `
    <path d="M4 20h4.2L18.7 9.5a2.1 2.1 0 0 0-3-3L5.2 17 4 20Z"/>
    <path d="m13.8 6.6 3.1 3.1"/>`,
  type: `<path d="M5 6.5V4h14v2.5M12 4v16M8.5 20h7"/>`,
  square: `<rect x="4" y="4" width="16" height="16" rx="3.5"/>`,
  layers: `
    <path d="m12 3 9 5-9 5-9-5 9-5Z"/>
    <path d="m3 12 9 5 9-5M3 16l9 5 9-5"/>`,
  bar: `<path d="M5 20V11M12 20V4M19 20v-6M3 20h18"/>`,
  palette: `
    <path d="M12 3a9 9 0 1 0 0 18h1.4a1.8 1.8 0 0 0 1.3-3.1 1.8 1.8 0 0 1 1.3-3.1H18a3 3 0 0 0 3-3A9 9 0 0 0 12 3Z"/>
    <circle cx="7.7" cy="10.3" r=".9" fill="currentColor" stroke="none"/>
    <circle cx="10.6" cy="7.3" r=".9" fill="currentColor" stroke="none"/>
    <circle cx="14.5" cy="7.7" r=".9" fill="currentColor" stroke="none"/>`,
  arrowRight: `<path d="M4 12h16M14 6l6 6-6 6"/>`,
  refresh: `
    <path d="M20.5 12a8.5 8.5 0 1 1-2.6-6.1"/>
    <path d="M20.5 4v5h-5"/>`,
  alert: `
    <path d="M10.3 3.9 2.6 17.2A2 2 0 0 0 4.3 20h15.4a2 2 0 0 0 1.7-2.8L13.7 3.9a2 2 0 0 0-3.4 0Z"/>
    <path d="M12 9v4.5M12 16.8v.2"/>`,
  info: `
    <circle cx="12" cy="12" r="9"/>
    <path d="M12 11v5.5M12 7.5v.2"/>`,
  lock: `
    <rect x="4.5" y="10" width="15" height="10.5" rx="2.5"/>
    <path d="M8 10V7.5a4 4 0 0 1 8 0V10M12 14.5v2.5"/>`,
  shield: `
    <path d="M12 3 4.5 6v5.5c0 4.5 3.1 7.8 7.5 9.5 4.4-1.7 7.5-5 7.5-9.5V6L12 3Z"/>
    <path d="m8.5 12 2.4 2.4 4.6-4.8"/>`,
  shieldAlert: `
    <path d="M12 3 4.5 6v5.5c0 4.5 3.1 7.8 7.5 9.5 4.4-1.7 7.5-5 7.5-9.5V6L12 3Z"/>
    <path d="M12 8v4.5M12 15.8v.2"/>`,
  terminal: `
    <rect x="2.5" y="4" width="19" height="16" rx="2.5"/>
    <path d="m7 9 3 3-3 3M12.5 15H17"/>`,
  power: `
    <path d="M12 3v8"/>
    <path d="M6.6 6.8a8 8 0 1 0 10.8 0"/>`,
  copy: `
    <rect x="8.5" y="8.5" width="12" height="12" rx="2.5"/>
    <path d="M15.5 8.5V6A2.5 2.5 0 0 0 13 3.5H6A2.5 2.5 0 0 0 3.5 6v7A2.5 2.5 0 0 0 6 15.5h2.5"/>`,
  activity: `<path d="M2.5 12h4.2l2.4-7 5 14 2.4-7h5"/>`,
  clock: `
    <circle cx="12" cy="12" r="9"/>
    <path d="M12 7v5.2l3.4 2"/>`,
  monitor: `
    <rect x="2.5" y="3.5" width="19" height="13" rx="2.5"/>
    <path d="M8 20.5h8M12 16.5v4"/>`,
  minimize: `<path d="M5 12h14"/>`,
  maximize: `<rect x="5" y="5" width="14" height="14" rx="2"/>`,
  restore: `
    <rect x="4.5" y="8.5" width="11" height="11" rx="2"/>
    <path d="M8.5 8.5V6.5a2 2 0 0 1 2-2h7a2 2 0 0 1 2 2v7a2 2 0 0 1-2 2h-2"/>`,
  close: `<path d="M6 6l12 12M18 6 6 18"/>`,
  folder: `<path d="M3 7.5A2.5 2.5 0 0 1 5.5 5h3.2l2 2.3h7.8A2.5 2.5 0 0 1 21 9.8v7.7a2.5 2.5 0 0 1-2.5 2.5h-13A2.5 2.5 0 0 1 3 17.5v-10Z"/>`,
  minus: `<path d="M5 12h14"/>`,
  plus: `<path d="M12 5v14M5 12h14"/>`,
  bolt: `<path d="M13 2.5 5 13.5h6l-1 8 8-11h-6l1-8Z"/>`,
  spark: `<path d="M12 2.8 14 8.5l5.7 2-5.7 2-2 5.7-2-5.7-5.7-2 5.7-2 2-5.7Z"/>`,
};

export function icon(name, size = 18, className = "") {
  const body = ICONS[name] || ICONS.info;
  return `<svg class="icon ${className}" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">${body}</svg>`;
}

export function logoMark(size = 28) {
  return `<svg class="logo-mark" width="${size}" height="${size}" viewBox="0 0 64 64" fill="none" aria-hidden="true" focusable="false">
    <defs>
      <linearGradient id="lum-logo-bg" x1="4" y1="2" x2="60" y2="62" gradientUnits="userSpaceOnUse">
        <stop offset="0" stop-color="#17153a"/>
        <stop offset=".56" stop-color="#0b1122"/>
        <stop offset="1" stop-color="#060c16"/>
      </linearGradient>
      <radialGradient id="lum-logo-glow" cx="55%" cy="48%" r="62%">
        <stop offset="0" stop-color="#7c6cff" stop-opacity=".34"/>
        <stop offset="1" stop-color="#7c6cff" stop-opacity="0"/>
      </radialGradient>
      <linearGradient id="lum-logo-prism" x1="22" y1="16" x2="46" y2="48" gradientUnits="userSpaceOnUse">
        <stop offset="0" stop-color="#22d3ee" stop-opacity=".34"/>
        <stop offset=".5" stop-color="#7c6cff" stop-opacity=".28"/>
        <stop offset="1" stop-color="#b36bff" stop-opacity=".42"/>
      </linearGradient>
      <linearGradient id="lum-logo-edge" x1="20" y1="14" x2="46" y2="48" gradientUnits="userSpaceOnUse">
        <stop offset="0" stop-color="#a5f3fc"/>
        <stop offset=".5" stop-color="#c4b5fd"/>
        <stop offset="1" stop-color="#e9d5ff"/>
      </linearGradient>
      <linearGradient id="lum-logo-beam-in" x1="7" y1="35" x2="24" y2="35" gradientUnits="userSpaceOnUse">
        <stop offset="0" stop-color="#f4fdff" stop-opacity=".25"/>
        <stop offset=".55" stop-color="#e8fbff"/>
        <stop offset="1" stop-color="#a5f3fc"/>
      </linearGradient>
      <linearGradient id="lum-logo-beam-cyan" x1="40" y1="34" x2="57" y2="20" gradientUnits="userSpaceOnUse">
        <stop offset="0" stop-color="#a5f3fc"/>
        <stop offset="1" stop-color="#22d3ee"/>
      </linearGradient>
      <linearGradient id="lum-logo-beam-violet" x1="40" y1="37" x2="57" y2="47" gradientUnits="userSpaceOnUse">
        <stop offset="0" stop-color="#c4b5fd"/>
        <stop offset="1" stop-color="#b36bff"/>
      </linearGradient>
    </defs>
    <rect x="2.5" y="2.5" width="59" height="59" rx="16" fill="url(#lum-logo-bg)"/>
    <rect x="2.5" y="2.5" width="59" height="59" rx="16" fill="url(#lum-logo-glow)"/>
    <rect x="3.25" y="3.25" width="57.5" height="57.5" rx="15.25" stroke="rgba(255,255,255,.16)" stroke-width="1.5"/>
    <path d="M8 35.5h16.2" stroke="url(#lum-logo-beam-in)" stroke-width="3.4" stroke-linecap="round"/>
    <path d="M29.8 14.8 46.6 44.2H15.4L29.8 14.8Z" fill="url(#lum-logo-prism)" stroke="url(#lum-logo-edge)" stroke-width="2" stroke-linejoin="round"/>
    <path d="M30.4 20.6 22.4 34.6" stroke="rgba(255,255,255,.32)" stroke-width="1.4" stroke-linecap="round"/>
    <path d="M38.6 34.2 56.2 20.6" stroke="url(#lum-logo-beam-cyan)" stroke-width="3.4" stroke-linecap="round"/>
    <path d="M39.2 37.8 56.4 46.6" stroke="url(#lum-logo-beam-violet)" stroke-width="3.4" stroke-linecap="round"/>
    <circle cx="33.8" cy="36.2" r="2.6" fill="#f4fdff"/>
    <circle cx="33.8" cy="36.2" r="6" fill="#a5f3fc" opacity=".18"/>
  </svg>`;
}

export function appIconUrl() {
  return "/img/icon-256.png";
}
