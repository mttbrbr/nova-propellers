---
layout: ../layouts/Page.astro
title: Privacy Policy
eyebrow: Legal
description: How nova.mttbrbr.com and the Nova application handle personal data.
subtitle: 'Last updated: December 1, 2026'
---

This Privacy Policy explains what personal data is processed when you visit **nova.mttbrbr.com**
("the Site"), the presentation website of Nova, and what the Nova application itself does with
your data.

In short: the Site sets no cookies and uses no analytics, and the Nova application keeps your
projects on your own computer.

## Data controller

The data controller for this Site is:

**Matteo Barbieri**  
Email: [nova@mttbrbr.com](mailto:nova@mttbrbr.com)

## Hosting and technical data

The Site is a static website hosted on **GitHub Pages**, a service of GitHub, Inc. When you visit
it, GitHub may automatically process technical information needed to deliver the pages and keep
the service secure, including:

- IP address
- browser type and version
- operating system
- date and time of the request
- pages requested

This data is processed by GitHub under its own policies:

- [GitHub Privacy Statement](https://docs.github.com/en/site-policy/privacy-policies/github-privacy-statement)
- [GitHub Pages data collection](https://docs.github.com/en/pages/getting-started-with-github-pages/about-github-pages#data-collection)

I do not have access to these server logs.

## Data collected by the Site

None. The Site has no forms, accounts, comments or newsletter. It loads **no external scripts,
fonts or stylesheets**: everything is served from the same origin.

## Cookies and local storage

The Site **does not use cookies**, `localStorage` or any other client-side storage, for tracking
or for any other purpose.

## Third-party services

The Site does **not** use analytics services, advertising networks, social-media pixels or
embedded third-party content.

It links to external services, mainly the Nova repository on **GitHub**, its releases and the
container images on **GitHub Container Registry**. When you follow these links or download Nova
from them, you leave the Site and the privacy policy of that service applies.

## The Nova application

Nova is **local-first** software. This section is informative: when you run Nova on your own
computer, I am not the controller of the data you put into it, because it never reaches me.

- Projects, airfoils, polar sets and results are stored in a local SQLite database on your machine
  (or in the Docker volume `nova_backend_data` when you use Docker).
- Nova contains **no telemetry, analytics or crash reporting**, and it requires no account.
- The desktop app runs its backend on the local loopback interface only.
- Optional integrations (OpenFAST, PyWake, DUST, CalculiX, FMUs) run software you install
  yourself, on your own machine.
- Some developer validation scripts in the repository download public reference datasets when you
  explicitly run them. Normal use of the application does not.

Projects you export as `.nova` archives contain whatever you put in them. Think about that before
sharing them.

## Your rights (GDPR)

If you are in the European Economic Area, the General Data Protection Regulation gives you the
right to access, rectify, erase, restrict, port and object to the processing of your personal
data. Because the Site itself stores no personal data about you, there is usually nothing to act
on. For the technical data processed by GitHub, you can exercise your rights directly with GitHub.
For any question or request, write to the address above.

You also have the right to lodge a complaint with a supervisory authority. In Italy this is the
[Garante per la protezione dei dati personali](https://www.garanteprivacy.it/).

## Legal basis

The limited technical processing described above is based on **legitimate interest**
(Article 6(1)(f) GDPR): delivering the Site and keeping it secure.

## Children

The Site is not directed at children and does not knowingly collect data from anyone.

## Changes to this policy

This policy may be updated from time to time. Changes are published on this page with a new
"Last updated" date, and the full history is in the
[Nova repository](https://github.com/mttbrbr/nova/commits/main/website/src/pages/privacy.md).

## Contact

For questions about this policy or about Nova: [nova@mttbrbr.com](mailto:nova@mttbrbr.com)
