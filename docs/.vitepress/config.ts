import { defineConfig } from 'vitepress'

export default defineConfig({
  base: '/spotlift/',
  title: "SpotLift",
  description: "Python-Native Econometric Linear TV Attribution Engine across GA4 and Amazon AMC",
  markdown: {
    math: true
  },
  head: [
    ['link', { rel: 'icon', type: 'image/svg+xml', href: '/spotlift/favicon.svg' }],
    ['meta', { name: 'theme-color', content: '#0C1F17' }],
    ['link', { rel: 'preconnect', href: 'https://fonts.googleapis.com' }],
    ['link', { rel: 'preconnect', href: 'https://fonts.gstatic.com', crossorigin: '' }],
    ['link', { rel: 'stylesheet', href: 'https://fonts.googleapis.com/css2?family=Bricolage+Grotesque:opsz,wght@12..96,600;12..96,700;12..96,800&family=IBM+Plex+Mono:wght@400;500;600;700&family=Newsreader:ital,opsz,wght@1,6..72,400;1,6..72,500;1,6..72,600&display=swap' }],
    ['script', { type: 'application/ld+json' }, JSON.stringify({
      "@context": "https://schema.org",
      "@type": "SoftwareApplication",
      "name": "SpotLift",
      "applicationCategory": "DeveloperApplication",
      "operatingSystem": "Linux, macOS, Windows",
      "description": "Python-native econometric library for minute-by-minute Linear TV attribution across Google Analytics 4 and Amazon Marketing Cloud (AMC).",
      "installUrl": "https://github.com/flovv/spotlift",
      "offers": {
        "@type": "Offer",
        "price": "0.00",
        "priceCurrency": "EUR"
      }
    })]
  ],
  themeConfig: {
    siteTitle: 'SPOTLIFT',
    logo: { light: '/logo-light.svg', dark: '/logo-dark.svg', alt: 'SpotLift' },
    search: {
      provider: 'local'
    },
    nav: [
      { text: 'Quickstart', link: '/quickstart' },
      { text: 'Use Cases', link: '/use-cases/' },
      { text: 'Methodology', link: '/methodology' },
      { text: 'Integrations', items: [
        { text: 'Two-Way MMM Bridge', link: '/mmm' },
        { text: 'GA4 & BigQuery SQL', link: '/ga4-bigquery' },
        { text: 'Conversion-Rate Bridge', link: '/conversion-rate-bridge' },
        { text: 'Amazon AMC (Pro)', link: '/amazon-amc' },
      ]},
      { text: 'SpotLift Pro', link: '/pro' },
      { text: 'CLI', link: '/cli' },
      { text: 'API Reference', link: '/api-reference' },
      { text: 'vs. Competition', link: '/vs-tvsquared' },
      { text: 'GitHub', link: 'https://github.com/flovv/spotlift' }
    ],
    sidebar: [
      {
        text: 'Getting Started',
        items: [
          { text: 'Overview & Philosophy', link: '/index' },
          { text: '5-Minute Quickstart', link: '/quickstart' },
          { text: 'CLI Commands & Demo', link: '/cli' },
        ]
      },
      {
        text: 'Real-World Use Cases',
        items: [
          { text: 'Solutions Overview', link: '/use-cases/' },
          { text: 'Executive Decision Playbook', link: '/use-cases/client-decision-playbook' },
          { text: 'Performance Agency Post-Buy Audit', link: '/use-cases/agency-postbuy-audit' },
          { text: 'DTC E-Commerce Multi-Stage Funnel', link: '/use-cases/dtc-ecommerce-funnel' },
          { text: 'Amazon Retail Halo & Clean Room', link: '/use-cases/amazon-retail-halo' },
          { text: 'Regional Spot TV & Geo-Holdouts', link: '/use-cases/regional-spot-tv-holdouts' },
        ]
      },
      {
        text: 'Econometric Methodology',
        items: [
          { text: 'Core Econometrics & Baseline', link: '/methodology' },
          { text: 'Validation Benchmark & Limitations', link: '/benchmarks' },
          { text: 'Two-Way MMM Integration', link: '/mmm' },
          { text: 'Conversion-Rate Bridge', link: '/conversion-rate-bridge' },
          { text: 'Budget & MMM Optimizer', link: '/optimizer' },
          { text: 'vs. Competitors (EDO, TVSquared, Recast)', link: '/vs-tvsquared' },
        ]
      },
      {
        text: 'Telemetry Integrations',
        items: [
          { text: 'Google Analytics 4 & BigQuery', link: '/ga4-bigquery' },
          { text: 'Amazon AMC & Retail Halo (Pro)', link: '/amazon-amc' },
        ]
      },
      {
        text: 'Enterprise & Pro',
        items: [
          { text: 'SpotLift Pro Engine', link: '/pro' },
          { text: 'Python API Reference', link: '/api-reference' },
        ]
      }
    ],
    socialLinks: [
      { icon: 'github', link: 'https://github.com/flovv/spotlift' }
    ],
    footer: {
      message: 'Released under the MIT License.',
      copyright: 'Copyright © 2026 SpotLift Contributors'
    }
  }
})
