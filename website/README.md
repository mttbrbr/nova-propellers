# Nova website

Presentation site for Nova, published at <https://nova.mttbrbr.com>.
Built with [Astro](https://astro.build); screenshots and brand files are read from
`../docs/media`, so there is a single copy of every image.

```bash
cd website
npm install
npm run dev      # http://localhost:4321
npm run build    # static output in dist/
```

Deployment: `.github/workflows/website.yml` builds and publishes to GitHub Pages on every push
to `main` that touches `website/` or `docs/media/`. The custom domain comes from `public/CNAME`.
