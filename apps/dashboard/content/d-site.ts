// The parts of the website's content/d-site.ts that the glass shell reads (nav, menu, footer,
// logo labels), adapted for the hosted Diel Cloud dashboard: every site link is absolute (https://www.aeon.fun/...),
// since this app is served from its own deployment or under www.aeon.fun/connect.

const REPO = 'https://github.com/aeonfun/diel-cloud'
const SITE = 'https://www.aeon.fun'
const CONNECT = `${SITE}/connect`

export const site = {
  name: 'Diel Cloud',
  tagline: 'AI agents that ship PRs, find bugs and write your reports, 24/7.',
  repo: REPO,
  url: SITE,

  cta: {
    primary: { label: 'Run Diel Cloud', href: CONNECT },
  },

  social: {
    // count: @aeonframework followers, 2026-11-27: 133,016 (shown beside the X logo in the menu and footer).
    x: { label: 'Aeon on X', href: 'https://x.com/aeonframework', count: '+133K' },
    github: { label: 'Source on GitHub', href: REPO },
  },

  // The live site's menu, item for item (aeon-website content/d-site.ts): a full-screen field of
  // tilted pills. tilt is in degrees, applied from 900px up; rows says how many pills each desktop row holds.
  menu: {
    rows: [3, 2],
    items: [
      { label: 'Products', href: `${SITE}/products`, tilt: 6 },
      { label: 'Security', href: `${SITE}/security`, tilt: -8 },
      { label: '$AEON', href: `${SITE}/transparency`, aria: '$AEON: the token page', tilt: 8 },
      { label: 'Blog', href: `${SITE}/blog`, tilt: 7 },
      { label: 'Highlights', href: `${SITE}/highlights`, tilt: -6 },
    ],
  },

  sections: {
    finalCta: {
      headline: ['One agent', 'was never enough.'],
      cta: { label: 'Run Diel Cloud', href: CONNECT },
    },
    footer: {
      // The footer's line under the tagline; null = the close's headline. Empty, as on the live
      // site (its current copy, aeon-website content/copy-variants.ts round 7): the tagline alone.
      signoff: '' as string | null,
      // The live site's footer, column for column (aeon-website content/d-site.ts).
      columns: [
        {
          title: 'Company',
          links: [
            { label: 'Security', href: `${SITE}/security` },
            { label: '$AEON', href: `${SITE}/transparency` },
            { label: 'Blog', href: `${SITE}/blog` },
            { label: 'Highlights', href: `${SITE}/highlights` },
            { label: 'Contact us', href: `mailto:aaron@aeon.fun?subject=${encodeURIComponent('Hello Aeon')}` },
          ],
        },
        {
          title: 'Open source',
          links: [
            // `text` = the one-line pitch under each product.
            {
              label: 'Diel Cloud',
              href: REPO,
              text: 'AI agents that ship PRs, find bugs and write your reports, 24/7.',
            },
            {
              label: 'soul.md',
              href: 'https://github.com/aeonfun/soul.md',
              text: 'Build a personality for your agent.',
            },
            {
              label: 'OpenDia',
              href: 'https://github.com/aeonfun/opendia',
              text: 'Connect your browser to AI models.',
            },
            {
              label: 'MiroShark',
              href: 'https://github.com/aeonfun/MiroShark',
              text: 'Simulate anything with a swarm.',
            },
            { label: 'allbox', href: 'https://github.com/aeonfun/allbox', text: 'Run code in any cloud sandbox.' },
            {
              label: 'x402aff',
              href: 'https://github.com/aeonfun/x402aff',
              text: 'The affiliation layer for the agent economy.',
            },
            { label: 'minitor', href: 'https://github.com/aeonfun/minitor', text: 'Monitor the current thing.' },
            { label: 'All our products', href: `${SITE}/products` },
          ] as { label: string; href: string; text?: string }[],
        },
      ] as { title: string; links: { label: string; href: string; text?: string }[] }[],
      // GitHub stars per product (aeonfun repos, 2026-12-11), beside each open-source link.
      stars: { 'Diel Cloud': '806', 'soul.md': '729', OpenDia: '1.9K', MiroShark: '1.5K' } as Record<string, string>,
      legal: '© 2026 Aeon Inc.',
    },
  },

  ui: {
    skipToContent: 'Skip to content',
    home: 'Diel Cloud - home',
    beam: 'Send light out from the logo',
    openMenu: 'Open menu',
    closeMenu: 'Close menu',
    menuPages: 'Site pages',
    sections: 'Sections',
    external: 'opens in a new tab',
    primaryNav: 'Primary',
    footerNav: 'Footer',
  },

  alt: {
    emblem: 'Aeon logo: an orange star inside a white ouroboros',
  } as Record<string, string>,
}

export type Site = typeof site
