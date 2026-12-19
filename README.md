# Atlas browser filters

Small, domain-specific cosmetic filters for mobile app-promotion banners.
Reddit and Instagram selectors were tested on Android; TikTok and X are not
claimed fixed. Use with a blocker that supports the filter syntax.

The release subscription will be served from
`https://raw.githubusercontent.com/Lunary-Lab-OSS/atlas-browser-filters/published/mobile-app-nags.txt`
after the first verified release. Import that URL in a compatible blocker.
The published branch is generated from the public OCI artifact
`ghcr.io/lunary-lab-oss/atlas-browser-filters`; it is not an editing branch.
The release digest and list hash accompany the subscription.

Run `python3 -m unittest discover -s tests` and `python3 scripts/build.py v0.1.0`.
Every release is built from reviewed main, uses pinned ORAS and verifies an
anonymous pull of immutable content before the subscription is updated.
No private runners or long-lived registry credentials are needed.
The third-party subscription URLs are references, not redistributed filter
lists. This project's original code and rules are MIT-licensed.
