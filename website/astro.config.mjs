import { defineConfig } from 'astro/config';
import sitemap from '@astrojs/sitemap';

export default defineConfig({
  site: 'https://nova.mttbrbr.com',
  integrations: [sitemap()],
  vite: {
    // screenshots and brand files are read straight from ../docs/media (single source of truth)
    server: { fs: { allow: ['..'] } },
  },
});
